"""Regressions for the runtime bugs seen on a live install (v1.7.26):

1. startup race: the first cycle after a restart ran before tado/Tuya published their states and
   planned on defaults (20 °C inside, 10 °C outside) -> house.entities_ready gates the cycle;
2. own writes flagged as manual overrides: zone_last_written was recorded *after* set_temperature,
   while the state_changed event fires during the await -> every MPC write became a 1 h override
   (and every master write a master override);
3. persisted state migration (schema 2) drops those false overrides and the pred1/pred6 samples
   that were stamped at the wrong time.

Run:  python3 tests/test_hacs_runtime_guards.py   (needs numpy)
"""
import asyncio
import importlib
import os
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PKG = os.path.join(ROOT, "custom_components", "mpc_heating")

STUBS = {
    "homeassistant/__init__.py": "",
    "homeassistant/core.py": ("class HomeAssistant: pass\nclass ServiceCall: pass\ndef callback(f): return f\n"
                              "import uuid\nclass Context:\n    def __init__(self):\n        self.id = uuid.uuid4().hex\n"),
    "homeassistant/config_entries.py": "class ConfigEntry: pass\n",
    "homeassistant/helpers/__init__.py": "",
    "homeassistant/helpers/storage.py": "class Store:\n    def __init__(self, *a): pass\n    async def async_load(self): return None\n    async def async_save(self, d): pass\n",
    "homeassistant/helpers/event.py": "def async_call_later(*a, **k): return lambda: None\n",
}


def _import(name):
    tmp = tempfile.mkdtemp()
    for rel, content in STUBS.items():
        path = os.path.join(tmp, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(content)
    for mod in [m for m in list(sys.modules) if m == "homeassistant" or m.startswith("homeassistant.")
                or m == "custom_components" or m.startswith("custom_components.")]:
        del sys.modules[mod]
    sys.path.insert(0, tmp)
    cc = types.ModuleType("custom_components")
    cc.__path__ = [os.path.join(ROOT, "custom_components")]
    pkg = types.ModuleType("custom_components.mpc_heating")
    pkg.__path__ = [PKG]
    sys.modules["custom_components"] = cc
    sys.modules["custom_components.mpc_heating"] = pkg
    try:
        return importlib.import_module(f"custom_components.mpc_heating.{name}")
    finally:
        sys.path.remove(tmp)


engine = _import("engine")
house = __import__("importlib").import_module("moprecont.house")
ring_mod = __import__("importlib").import_module("moprecont.ring")
actuators = _import("actuators")


class S:
    def __init__(self, state, **attrs):
        self.state = state
        self.attributes = attrs


HOUSE = {"zones": [{"id": f"z{i}", "name": f"Z{i}", "climate": f"climate.z{i}"} for i in range(4)],
         "rooms": [], "uncontrolled": []}


def test_entities_ready_waits_for_outdoor_and_every_zone():
    cfg = {"t_out": "sensor.out", "t_out_fallback": "sensor.hp_ambient"}
    snap = {f"climate.z{i}": S("heat", current_temperature=19.5) for i in range(4)}
    ready, missing = house.entities_ready(cfg, HOUSE, snap)
    assert not ready and missing == ["sensor.out"]
    snap["sensor.hp_ambient"] = S("6.1")                   # the fallback outdoor sensor is enough
    assert house.entities_ready(cfg, HOUSE, snap)[0]
    snap["climate.z1"] = S("heat")                        # no current_temperature yet
    ready, missing = house.entities_ready(cfg, HOUSE, snap)
    assert not ready and missing == ["climate.z1"]


def test_entities_ready_without_config_is_ready():
    assert house.entities_ready({}, {"zones": []}, {})[0]


def test_migrate_act_drops_false_overrides_and_bad_pred_samples():
    act = {"overrides": {"bedroom": {"value": 15.4, "until": 9e9}, "kitchen": {"value": 19.0, "until": 9e9}},
           "zone_last_written": {"climate.bedroom": [15.4, 1.0], "climate.kitchen": [17.2, 1.0]},
           "master_override": 9e9,
           "past_ring": {"bedroom|pred6": [[1, 20.0]], "bedroom|T": [[1, 19.4]], "To": [[1, 7.0]]}}
    hs = {"zones": [{"id": "bedroom", "climate": "climate.bedroom"}, {"id": "kitchen", "climate": "climate.kitchen"}]}
    assert engine.migrate_act(act, hs) is True
    # bedroom = MPC's own value (false positive) -> dropped; kitchen differs -> a real manual change, kept
    assert set(act["overrides"]) == {"kitchen"} and act["master_override"] == 0.0
    assert set(act["past_ring"]) == {"bedroom|T", "To"}
    assert act["schema"] == engine.ACT_SCHEMA
    # second run is a no-op
    act["overrides"] = {"kitchen": {"value": 18.0, "until": 9e9}}
    assert engine.migrate_act(act, hs) is False
    assert act["overrides"]


class FakeStates:
    def __init__(self, table):
        self.table = table

    def get(self, e):
        return self.table.get(e)


class FakeServices:
    """Fires the state_changed listener *during* the call, like HA does for a blocking call."""

    def __init__(self, hass, listener):
        self.hass, self.listener = hass, listener
        self.calls = []
        self.contexts = []

    async def async_call(self, domain, service, data, blocking=False, context=None):
        self.calls.append((domain, service, dict(data)))
        self.contexts.append(context)
        if service == "set_temperature":
            self.listener(data["entity_id"], float(data["temperature"]), getattr(context, "id", None))
        await asyncio.sleep(0)


class FakeEntry:
    entry_id = "e1"
    data = {}
    options = {}


def _engine_with(table):
    eng = engine.ShadowEngine.__new__(engine.ShadowEngine)
    eng._act = {"overrides": {}, "zone_last_written": {}}
    eng._dirty = False
    eng.entry = FakeEntry()
    eng.house = {"zones": [{"id": "bedroom", "name": "bedroom", "climate": "climate.bedroom"}]}
    eng._states = house.StatesView(dict(table))
    return eng


def test_own_zone_and_master_writes_are_not_overrides(monkeypatch=None):
    table = {"switch.mpc_heating_active": S("on"),
             "climate.bedroom": S("heat", current_temperature=19.4, temperature=21.0, min_temp=5, max_temp=30),
             "climate.master": S("heat", current_temperature=19.6, temperature=19.0)}
    eng = _engine_with(table)
    cfg = {"master": "climate.master", "override_hours": 1}
    engine.effective_config = lambda entry: cfg       # note_external_change reads the config

    hass = types.SimpleNamespace(states=FakeStates(table))
    hass.services = FakeServices(hass, lambda e, v, c: eng.note_external_change(e, v, context_id=c))
    plan = {"zones": {"bedroom": {"sp_now": 20.5}}, "need_w": 2000.0,
            "measured": {"bedroom": 19.4}, "price": 0.3}
    out = asyncio.run(actuators.async_apply_plan(hass, FakeEntry(), eng.house["zones"], plan, cfg, act=eng._act))
    assert out["wrote"] is True
    assert ("climate", "set_temperature", {"entity_id": "climate.bedroom", "temperature": 20.5}) in hass.services.calls
    assert any(c[2]["entity_id"] == "climate.master" for c in hass.services.calls)
    assert eng._act["overrides"] == {}, eng._act["overrides"]
    assert all(c is not None for c in hass.services.contexts[:2])       # writes carry our own context
    assert eng._act["zone_last_written"]["climate.bedroom"][2] == hass.services.contexts[0].id
    assert not eng._act.get("master_override")
    # a real manual change afterwards is still an override
    eng.note_external_change("climate.bedroom", 17.0)
    assert eng._act["overrides"]["bedroom"]["value"] == 17.0
    assert any("handmatige wijziging bedroom" in e["text"] for e in eng._act["events"])


def test_event_log_dedupes_and_caps():
    eng = _engine_with({})
    for i in range(60):
        eng.event(f"e{i}", now=1000 + i)
    eng.event("e59", now=2000)
    ev = eng._act["events"]
    assert len(ev) == 50 and ev[-1] == {"t": 2000, "text": "e59"}


def test_preference_never_stacks_on_own_writes():
    eng = _engine_with({})
    eng._week = None
    eng.house = {"zones": [{"id": "bedroom", "name": "bedroom", "climate": "climate.bedroom"},
                           {"id": "kitchen", "name": "kitchen", "climate": "climate.kitchen"}]}
    # shadow / person / schedule value: that is the preference
    assert eng._preference_setpoints([19.0, 20.5]) == [19.0, 20.5]
    # MPC wrote 17.6 to the bedroom: the remembered preference stays the baseline (no drift)
    eng._act["zone_last_written"]["climate.bedroom"] = [17.6, 1.0]
    assert eng._preference_setpoints([17.5, 20.5]) == [19.0, 20.5]     # tado rounded 17.6 -> 17.5
    # presence/offset are applied on that baseline each cycle, never on the last write -> no ratchet
    for _ in range(5):
        assert eng._preference_setpoints([17.5, 20.5])[0] == 19.0
    # a person changes it: new preference
    eng.note_external_change("climate.bedroom", 18.0)
    assert eng._act["zone_pref"]["bedroom"] == 18.0


def test_unknown_preference_is_not_written_and_the_number_seeds_it():
    eng = _engine_with({})
    eng.house = {"zones": [{"id": "moira", "name": "moira", "climate": "climate.moira"}]}
    eng._act["zone_last_written"]["climate.moira"] = [16.4, 1.0]
    eng._week = None
    # upgrade case: the thermostat shows MPC's own value and nothing else is known
    assert eng._preference_setpoints([16.4]) == [16.4]            # planned around its current value...
    assert eng._no_pref == ["moira"]                               # ...but marked: not written
    assert "moira" not in eng._act.get("zone_pref", {})
    assert any("voorkeur moira onbekend" in e["text"] for e in eng._act["events"])
    # the zone's preference number seeds it
    eng._states = house.StatesView({"number.mpc_heating_voorkeur_moira": S("19.5")})
    assert eng._preference_setpoints([16.4]) == [19.5] and eng._no_pref == []
    assert eng._act["zone_pref"]["moira"] == 19.5
    # number back to 0 (unset): the remembered preference stays
    eng._states = house.StatesView({"number.mpc_heating_voorkeur_moira": S("0.0")})
    assert eng._preference_setpoints([16.4]) == [19.5]


def test_own_write_by_context_and_late_same_value_is_a_real_change():
    eng = _engine_with({})
    engine.effective_config = lambda entry: {"override_hours": 1}
    eng._act["zone_last_written"]["climate.bedroom"] = [21.0, 1000.0, "ctx-1"]
    # our own write reported late (cloud polling): recognised by its context
    assert eng.note_external_change("climate.bedroom", 21.0, now=1000.0 + 3600, context_id="ctx-1") is None
    # without context, a value match shortly after the write is still ours (tado rounding)
    assert eng.note_external_change("climate.bedroom", 20.5, now=1000.0 + 120) is None
    # hours later the schedule sets the same value MPC once wrote: a real change
    assert eng.note_external_change("climate.bedroom", 21.0, now=1000.0 + 3 * 3600, context_id="ctx-sched") == "bedroom"
    assert eng._act["zone_pref"]["bedroom"] == 21.0


def test_cold_check_only_counts_when_mpc_held_heat_back():
    ring = ring_mod
    r, now = {}, 1_796_000_400
    for k in range(8):
        t = now - k * 900
        ring.append(r, "applied", t, 1, now=now)
        ring.append(r, "a|T", t, 18.0, now=now)
        ring.append(r, "a|sp_base", t, 20.0, now=now)
        ring.append(r, "a|sp_plan", t, 20.0, now=now)       # MPC did not lower zone a
        ring.append(r, "b|T", t, 18.0, now=now)
        ring.append(r, "b|sp_base", t, 20.0, now=now)
        ring.append(r, "b|sp_plan", t, 19.0, now=now)       # MPC lowered zone b
    cold, cold_all = ring.cold_check(r, ["a", "b"], now, offset=0.15)
    assert cold == [0.0, 1.85] and cold_all == [1.85, 1.85]
    for k in range(8):                                     # tap-water run: not MPC's fault
        ring.append(r, "dhw", now - k * 900, 1.0, now=now)
    assert ring.cold_check(r, ["a", "b"], now, offset=0.15)[0] == [0.0, 0.0]


def test_zone_without_reading_is_not_written():
    table = {"switch.mpc_heating_active": S("on"),
             "climate.bedroom": S("heat", current_temperature=None, temperature=19.0)}
    eng = _engine_with(table)
    hass = types.SimpleNamespace(states=FakeStates(table))
    hass.services = FakeServices(hass, lambda e, v, c: None)
    plan = {"zones": {"bedroom": {"sp_now": 22.0}}, "no_reading": ["bedroom"], "need_w": 0.0}
    out = asyncio.run(actuators.async_apply_plan(hass, FakeEntry(), eng.house["zones"], plan, {}, act=eng._act))
    assert out["skipped"] == ["bedroom"] and not hass.services.calls
    plan = {"zones": {"bedroom": {"sp_now": 22.0}}, "no_pref": ["bedroom"], "need_w": 0.0}
    out = asyncio.run(actuators.async_apply_plan(hass, FakeEntry(), eng.house["zones"], plan, {}, act=eng._act))
    assert out["skipped"] == ["bedroom"] and not hass.services.calls


def test_fallback_writes_only_the_normal_zone_setpoints():
    table = {"switch.mpc_heating_active": S("on"),
             "climate.bedroom": S("heat", current_temperature=19.0, temperature=17.0, min_temp=5, max_temp=30),
             "climate.master": S("heat", current_temperature=19.0, temperature=19.0)}
    eng = _engine_with(table)
    hass = types.SimpleNamespace(states=FakeStates(table))
    hass.services = FakeServices(hass, lambda e, v, c: None)
    plan = {"fallback": "Model niet goed genoeg", "zones": {"bedroom": {"sp_now": 19.5}},
            "sup_now": 35.0, "need_w": 3000.0, "measured": {"bedroom": 19.0}}
    cfg = {"master": "climate.master", "supply_setpoint": "number.sup"}
    out = asyncio.run(actuators.async_apply_plan(hass, FakeEntry(), eng.house["zones"], plan, cfg, act=eng._act))
    assert hass.services.calls == [("climate", "set_temperature", {"entity_id": "climate.bedroom", "temperature": 19.5})]
    assert out["reason"].startswith("fallback")


def test_restart_and_reconnect_are_not_setpoint_changes():
    ok = S("heat", temperature=20.5)
    assert not house.is_setpoint_change(None, ok)                          # entity appears (restart)
    assert not house.is_setpoint_change(S("unavailable"), ok)              # reconnect
    assert not house.is_setpoint_change(S("unknown"), ok)
    assert not house.is_setpoint_change(ok, S("unavailable"))
    assert not house.is_setpoint_change(S("heat", temperature=20.5), ok)   # same setpoint
    assert not house.is_setpoint_change(S("heat"), ok)                     # no setpoint before
    assert house.is_setpoint_change(S("heat", temperature=19.0), ok)       # a real change


def test_migrate_v2_to_v3_drops_restart_overrides():
    act = {"schema": 2, "overrides": {"bedroom": {"value": 15.4, "until": 9e9}}, "master_override": 9e9}
    assert engine.migrate_act(act, {"zones": []}) is True
    assert act["overrides"] == {} and act["master_override"] == 0.0 and act["schema"] == 3


def test_presence_history_is_hourly_over_seven_days():
    eng = _engine_with({})
    now = 1_796_000_400.0                      # an hour boundary
    hist = [{"t": now - h * 3600 + q * 900, "present": h % 2 == 0} for h in range(168) for q in range(4)]
    out = eng._presence_hourly(hist, now)
    assert len(out) == 168 and out[-1]["t"] == int(now) and out[0]["t"] == int(now - 167 * 3600)
    assert out[-1]["present"] is True and out[-2]["present"] is False   # alternating hours
    assert eng._presence_hourly([], now)[0]["present"] is None


def test_split_units_get_hvac_mode_and_split_setpoints():
    table = {"switch.mpc_heating_active": S("on"),
             "climate.living": S("heat", current_temperature=26.5, temperature=21.0, min_temp=16, max_temp=30,
                                 hvac_modes=["off", "heat", "cool"]),
             "climate.bedroom": S("heat", current_temperature=19.4, temperature=20.5, min_temp=5, max_temp=30)}
    eng = _engine_with(table)
    zones = [{"id": "living", "name": "living", "climate": "climate.living"},
             {"id": "bedroom", "name": "bedroom", "climate": "climate.bedroom"}]
    cfg = {"rooms": [{"id": "living", "name": "living", "controlled": True,
                      "emitter_types": ["hvac_split"], "climate": "climate.living"},
                     {"id": "bedroom", "name": "bedroom", "controlled": True,
                      "emitter_types": ["radiator"], "climate": "climate.bedroom"}]}
    plan = {"zones": {"living": {"sp_now": 21.0}, "bedroom": {"sp_now": 20.5}},
            "extras": {"split": {"on": {"living": True},
                                 "setpoints": {"living": 24.0, "bedroom": 20.5}, "power_w": 875.0}},
            "need_w": 0.0, "measured": {"living": 26.5, "bedroom": 19.4}}
    hass = types.SimpleNamespace(states=FakeStates(table))
    hass.services = FakeServices(hass, lambda e, v, c: None)
    out = asyncio.run(actuators.async_apply_plan(hass, FakeEntry(), zones, plan, cfg, act=eng._act))
    # the hvac_split room gets the split cooling setpoint, the normal room the plan setpoint
    assert ("climate", "set_temperature", {"entity_id": "climate.living", "temperature": 24.0}) in hass.services.calls
    assert ("climate", "set_temperature", {"entity_id": "climate.bedroom", "temperature": 20.5}) in hass.services.calls
    # and the split unit is switched to cool; the radiator room is not touched
    assert ("climate", "set_hvac_mode", {"entity_id": "climate.living", "hvac_mode": "cool"}) in hass.services.calls
    assert not any(c[1] == "set_hvac_mode" and c[2]["entity_id"] == "climate.bedroom"
                   for c in hass.services.calls)
    assert out["split"] == {"living": "cool"}
    # unit off again -> hvac mode back to heat
    table["climate.living"] = S("cool", current_temperature=24.1, temperature=24.0, min_temp=16, max_temp=30,
                                hvac_modes=["off", "heat", "cool"])
    plan["extras"]["split"]["on"] = {"living": False}
    hass2 = types.SimpleNamespace(states=FakeStates(table))
    hass2.services = FakeServices(hass2, lambda e, v, c: None)
    asyncio.run(actuators.async_apply_plan(hass2, FakeEntry(), zones, plan, cfg, act=eng._act))
    assert ("climate", "set_hvac_mode", {"entity_id": "climate.living", "hvac_mode": "heat"}) in hass2.services.calls


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
