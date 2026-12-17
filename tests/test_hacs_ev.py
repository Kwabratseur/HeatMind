"""EV smart charging in the integration: the charger current is written only with 'EV charging
control' on (also while the heating is in shadow), clamped, without chatter, and handed back to
the maximum once when control is switched off; the EV device form and HeatMind's EV entities."""
import asyncio
import importlib.util
import json
import os
import types

HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location("rg_ev", os.path.join(HERE, "test_hacs_runtime_guards.py"))
rg = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rg)
actuators, S, FakeStates, FakeServices, FakeEntry, _engine_with = (
    rg.actuators, rg.S, rg.FakeStates, rg.FakeServices, rg.FakeEntry, rg._engine_with)

CUR = "number.charger_current_limit"


def _run(table, ev, act=None):
    eng = _engine_with(table)
    act = eng._act if act is None else act
    plan = {"zones": {"bedroom": {"sp_now": 20.0}}, "measured": {"bedroom": 20.0}, "extras": {"ev": ev}}
    hass = types.SimpleNamespace(states=FakeStates(table))
    hass.services = FakeServices(hass, lambda e, v, c: None)
    out = asyncio.run(actuators.async_apply_plan(hass, FakeEntry(), eng.house["zones"], plan, {}, act=act))
    calls = [c for c in hass.services.calls if c[2].get("entity_id") == CUR]
    return out, calls, act


def _table(cur="16", marker="on"):
    return {"switch.mpc_heating_active": S(marker),
            "climate.bedroom": S("heat", current_temperature=20.0, temperature=20.0, min_temp=5, max_temp=30),
            CUR: S(cur, min=0, max=32)}


def test_writes_the_current_with_control_on_even_in_shadow():
    for marker in ("on", "off"):
        out, calls, _a = _run(_table(marker=marker), {"cmd": {"entity": CUR, "amps": 0}})
        assert calls == [("number", "set_value", {"entity_id": CUR, "value": 0.0})], marker
        assert out["ev_current"] == 0.0


def test_no_write_without_command_or_when_unchanged():
    _o, calls, _a = _run(_table(), {"cmd": None})
    assert calls == []
    out, calls, _a = _run(_table(cur="16"), {"cmd": {"entity": CUR, "amps": 16}})
    assert calls == [] and out["ev_unchanged"]


def test_clamped_to_the_entity_range():
    t = _table()
    t[CUR] = S("6", min=6, max=16)
    _o, calls, _a = _run(t, {"cmd": {"entity": CUR, "amps": 32}})
    assert calls[-1][2]["value"] == 16.0


def test_unavailable_charger_is_skipped():
    t = _table()
    t[CUR] = S("unavailable")
    out, calls, _a = _run(t, {"cmd": {"entity": CUR, "amps": 10}})
    assert calls == [] and any("ev:" in x for x in out.get("skipped", []))


def test_hand_back_to_the_maximum_once_when_control_goes_off():
    act = {}
    _o, calls, act = _run(_table(cur="16"), {"cmd": {"entity": CUR, "amps": 0}}, act)
    assert act["ev_controlled"] is True
    restore = {"cmd": None, "restore": {"entity": CUR, "amps": 16}}
    _o, calls, act = _run(_table(cur="0"), restore, act)
    assert calls == [("number", "set_value", {"entity_id": CUR, "value": 16.0})]
    _o, calls, act = _run(_table(cur="0"), restore, act)          # once: the user may set it by hand
    assert calls == []


def test_ev_form_fields_and_translations():
    spec = importlib.util.spec_from_file_location("flows_for_ev", os.path.join(HERE, "test_hacs_flows.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    fc = m._load()[0]
    ev = fc.DEVICES["ev"]
    for k in ("current", "soc", "connected", "connected_states", "power", "car_target", "capacity_kwh", "phases",
              "min_a", "max_a", "price_cap"):
        assert k in ev, k
    blk = fc.device_from_input("ev", {"current": CUR, "soc": "sensor.car", "max_a": 16.0, "capacity_kwh": 78})
    assert blk == {"current": CUR, "soc": "sensor.car", "capacity_kwh": 78.0}       # defaults not stored
    assert fc.device_from_input("ev", {"soc": "sensor.car"}) is None             # soc alone: still off
    for fn in ("strings.json", "translations/en.json", "translations/nl.json"):
        d = json.load(open(os.path.join(rg.PKG, fn)))
        assert set(ev) <= set(d["options"]["step"]["dev_ev"]["data"]), fn


def test_ev_form_keeps_a_power_only_block():
    """Issue B: a measured power sensor alone must keep the EV block. The engine reads the measured
    car power from 'power' (live snapshot, week dataset, house-load split) and the 7-day outlook
    falls back to last week's measured pattern when there is no charge plan. Before, 'power' was not
    a main key and device_from_input silently dropped a block with only power+soc."""
    spec = importlib.util.spec_from_file_location("flows_for_ev_power", os.path.join(HERE, "test_hacs_flows.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    fc = m._load()[0]
    blk = fc.device_from_input("ev", {"power": "sensor.ev_charger_power_total", "soc": "sensor.car"})
    assert blk == {"power": "sensor.ev_charger_power_total", "soc": "sensor.car"}
    assert fc.device_from_input("ev", {"power": "sensor.ev_charger_power_total"}) == \
        {"power": "sensor.ev_charger_power_total"}
    assert fc.device_from_input("ev", {"soc": "sensor.car"}) is None      # soc alone still drops it


def test_ev_entities_only_when_a_current_entity_is_set():
    from custom_components.mpc_heating import devices as sw
    on = types.SimpleNamespace(entry_id="e", data={"rooms": [], "extras": {"ev": {"current": CUR}}}, options={})
    off = types.SimpleNamespace(entry_id="e", data={"rooms": [], "extras": {"ev": {"plan": "sensor.haeo"}}}, options={})
    assert sw.ev_configured(on) and not sw.ev_configured(off)


if __name__ == "__main__":
    for name, fn in sorted({k: v for k, v in globals().items() if k.startswith("test_")}.items()):
        fn()
        print(f"  ok {name}")
