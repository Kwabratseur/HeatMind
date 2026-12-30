"""Battery stage 3 in the integration: the export cap writes (number or switch, only with its switch
on, the normal value back once when switched off), the fuse / margin / export fields of the forms
and their translations."""
import asyncio
import importlib.util
import json
import os
import types

HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location("rg_bat3", os.path.join(HERE, "test_hacs_runtime_guards.py"))
rg = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rg)
actuators, S, FakeStates, FakeServices, FakeEntry, _engine_with = (
    rg.actuators, rg.S, rg.FakeStates, rg.FakeServices, rg.FakeEntry, rg._engine_with)

LIM = "number.inverter_export_limit"


def _run(table, blk, act):
    eng = _engine_with(table)
    plan = {"zones": {"bedroom": {"sp_now": 20.0}}, "measured": {"bedroom": 20.0}, "export_cap": blk}
    hass = types.SimpleNamespace(states=FakeStates(table))
    hass.services = FakeServices(hass, lambda e, v, c: None)
    out = asyncio.run(actuators.async_apply_plan(hass, FakeEntry(), eng.house["zones"], plan, {}, act=act))
    return out, [c for c in hass.services.calls if c[2].get("entity_id") in (LIM, "switch.zero_export")]


def _t(lim="5000", sw="off", marker="off"):
    return {"switch.mpc_heating_active": S(marker), LIM: S(lim, min=0, max=5000), "switch.zero_export": S(sw),
            "climate.bedroom": S("heat", current_temperature=20.0, temperature=20.0, min_temp=5, max_temp=30)}


def test_caps_at_negative_price_and_restores_once():
    act = {}
    blk = {"active": True, "entity": LIM, "normal": 5000.0, "cmd": {"entity": LIM, "value": 0.0}}
    out, calls = _run(_t(), blk, act)
    assert calls == [("number", "set_value", {"entity_id": LIM, "value": 0.0})] and act["export_capped"]
    off = {"active": True, "entity": LIM, "normal": 5000.0, "cmd": None}       # switch turned off
    _o, calls = _run(_t(lim="0"), off, act)
    assert calls == [("number", "set_value", {"entity_id": LIM, "value": 5000.0})]
    _o, calls = _run(_t(lim="0"), off, act)
    assert calls == []


def test_zero_export_switch_and_no_chatter():
    act = {}
    blk = {"active": True, "entity": "switch.zero_export", "cmd": {"entity": "switch.zero_export", "value": "on"}}
    _o, calls = _run(_t(sw="off"), blk, act)
    assert calls == [("switch", "turn_on", {"entity_id": "switch.zero_export"})]
    _o, calls = _run(_t(sw="on"), blk, act)
    assert calls == []
    _o, calls = _run(_t(lim="0"), {"active": False, "entity": LIM, "normal": 5000.0,
                                   "cmd": {"entity": LIM, "value": 5000.0}}, {})
    assert calls == [("number", "set_value", {"entity_id": LIM, "value": 5000.0})]


def test_fields_and_translations():
    spec = importlib.util.spec_from_file_location("flows_for_bat3", os.path.join(HERE, "test_hacs_flows.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    fc = m._load()[0]
    assert {"margin", "export_limit", "export_limit_on", "export_limit_off"} <= set(fc.DEVICES["battery"])
    assert {"main_fuse_a", "main_phases"} <= set(fc.form_keys("energy", {}))
    for fn in ("strings.json", "translations/en.json", "translations/nl.json"):
        d = json.load(open(os.path.join(rg.PKG, fn)))
        st = d["options"]["step"]
        assert {"margin", "export_limit", "export_limit_on", "export_limit_off"} <= set(st["dev_battery"]["data"])
        assert {"main_fuse_a", "main_phases"} <= set(st["energy"]["sections"]["grid"]["data"])


def test_export_cap_switch_only_with_an_export_limit():
    from custom_components.mpc_heating import devices as dv
    on = types.SimpleNamespace(entry_id="e", data={"rooms": [], "extras": {"battery": {"export_limit": LIM}}}, options={})
    off = types.SimpleNamespace(entry_id="e", data={"rooms": [], "extras": {"battery": {}}}, options={})
    assert dv.export_cap_configured(on) and not dv.export_cap_configured(off)


if __name__ == "__main__":
    for name, fn in sorted({k: v for k, v in globals().items() if k.startswith("test_")}.items()):
        fn()
        print(f"  ok {name}")
