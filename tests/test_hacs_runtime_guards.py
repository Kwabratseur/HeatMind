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
    "homeassistant/core.py": "class HomeAssistant: pass\nclass ServiceCall: pass\ndef callback(f): return f\n",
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
house = sys.modules["custom_components.mpc_heating.house"]
actuators = _import("actuators")


class S:
    def __init__(self, state, **attrs):
        self.state = state
        self.attributes = attrs


HOUSE = {"zones": [{"id": f"z{i}", "name": f"Z{i}", "climate": f"climate.z{i}"} for i in range(4)],
         "rooms": [], "uncontrolled": []}


def test_entities_ready_waits_for_outdoor_and_half_the_zones():
    cfg = {"t_out": "sensor.out"}
    snap = {f"climate.z{i}": S("heat", current_temperature=19.5) for i in range(4)}
    ready, missing = house.entities_ready(cfg, HOUSE, snap)
    assert not ready and missing == ["sensor.out"]
    snap["sensor.out"] = S("7.8")
    assert house.entities_ready(cfg, HOUSE, snap)[0]
    # 2 of 4 thermostats still unavailable is acceptable (half), 3 of 4 is not
    snap["climate.z0"] = S("unavailable")
    snap["climate.z1"] = S("heat")                   # no current_temperature yet
    assert house.entities_ready(cfg, HOUSE, snap)[0]
    snap["climate.z2"] = S("unknown")
    ready, missing = house.entities_ready(cfg, HOUSE, snap)
    assert not ready and set(missing) == {"climate.z0", "climate.z1", "climate.z2"}


def test_entities_ready_without_config_is_ready():
    assert house.entities_ready({}, {"zones": []}, {})[0]


def test_migrate_act_drops_false_overrides_and_bad_pred_samples():
    act = {"overrides": {"bedroom": {"value": 15.4, "until": 9e9}}, "master_override": 9e9,
           "past_ring": {"bedroom|pred6": [[1, 20.0]], "bedroom|T": [[1, 19.4]], "To": [[1, 7.0]]}}
    assert engine.migrate_act(act) is True
    assert act["overrides"] == {} and act["master_override"] == 0.0
    assert set(act["past_ring"]) == {"bedroom|T", "To"}
    assert act["schema"] == engine.ACT_SCHEMA
    # second run is a no-op
    act["overrides"] = {"kitchen": {"value": 18.0, "until": 9e9}}
    assert engine.migrate_act(act) is False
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

    async def async_call(self, domain, service, data, blocking=False):
        self.calls.append((domain, service, dict(data)))
        if service == "set_temperature":
            self.listener(data["entity_id"], float(data["temperature"]))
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
    return eng


def test_own_zone_and_master_writes_are_not_overrides(monkeypatch=None):
    table = {"switch.mpc_heating_active": S("on"),
             "climate.bedroom": S("heat", current_temperature=19.4, temperature=21.0, min_temp=5, max_temp=30),
             "climate.master": S("heat", current_temperature=19.6, temperature=19.0)}
    eng = _engine_with(table)
    cfg = {"master": "climate.master", "override_hours": 1}
    engine.effective_config = lambda entry: cfg       # note_external_change reads the config

    hass = types.SimpleNamespace(states=FakeStates(table))
    hass.services = FakeServices(hass, lambda e, v: eng.note_external_change(e, v))
    plan = {"zones": {"bedroom": {"sp_now": 20.5}}, "need_w": 2000.0,
            "measured": {"bedroom": 19.4}, "price": 0.3}
    out = asyncio.run(actuators.async_apply_plan(hass, FakeEntry(), eng.house["zones"], plan, cfg, act=eng._act))
    assert out["wrote"] is True
    assert ("climate", "set_temperature", {"entity_id": "climate.bedroom", "temperature": 20.5}) in hass.services.calls
    assert any(c[2]["entity_id"] == "climate.master" for c in hass.services.calls)
    assert eng._act["overrides"] == {}, eng._act["overrides"]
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


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
