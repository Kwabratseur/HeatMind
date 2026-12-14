"""Deye-style time-of-use driver: one slot spanning the day, HeatMind sets its target charge,
charge option and grid-charge current (and its discharge limit), a dry-run preview while Battery
control is off, and a follow check that judges direction (a discharge only covers the house).

Run: python3 tests/test_hacs_battery_tou.py
"""
import asyncio
import importlib.util
import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location("rg_battery_tou", os.path.join(HERE, "test_hacs_runtime_guards.py"))
rg = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rg)
actuators, S, FakeStates, FakeServices, FakeEntry, _engine_with = (
    rg.actuators, rg.S, rg.FakeStates, rg.FakeServices, rg.FakeEntry, rg._engine_with)

BCFG = {"power": "number.p1_power", "tou_soc": "number.p1_soc", "tou_charge": "select.p1_charging",
        "charge_current": "number.grid_current", "volt": "sensor.bat_v", "charge_positive": False,
        "actual": "sensor.bat_power", "max_discharge_w": 8000}


def _table(control="on", **over):
    t = {"switch.mpc_heating_active": S("on"), "switch.mpc_heating_battery_control": S(control),
         "climate.bedroom": S("heat", current_temperature=20.0, temperature=20.0, min_temp=5, max_temp=30),
         "number.p1_power": S("15000", min=0, max=32000), "number.p1_soc": S("80", min=0, max=100),
         "select.p1_charging": S("Disabled", options=["Disabled", "Grid", "Generator", "Both"]),
         "number.grid_current": S("40", min=0, max=350), "sensor.bat_v": S("52.0"), "sensor.bat_power": S("0")}
    t.update(over)
    return t


def _run(table, battery, act=None):
    eng = _engine_with(table)
    if act is not None:
        eng._act.update(act)
    plan = {"zones": {"bedroom": {"sp_now": 20.0}}, "measured": {"bedroom": 20.0}, "battery": battery}
    cfg = {"extras": {"battery": dict(BCFG)}}
    hass = types.SimpleNamespace(states=FakeStates(table))
    hass.services = FakeServices(hass, lambda e, v, c: None)
    out = asyncio.run(actuators.async_apply_plan(hass, FakeEntry(), eng.house["zones"], plan, cfg, act=eng._act))
    calls = [c for c in hass.services.calls if c[2].get("entity_id", "").split(".")[1].startswith(("p1_", "grid_"))]
    return out, calls, eng._act


def test_targets():
    t = actuators.tou_targets
    # charge 2 kW from the grid up to 85 %
    assert t({"power_w": 2000, "soc_next_pct": 84.2, "grid_w": 2500, "grid_charge": True}, 80, 52.0) == \
        {"charging": "Grid", "soc": 85, "power": 32000.0, "amps": 39.0}
    # charge from the sun (no grid import planned): no grid charging
    assert t({"power_w": 1500, "soc_next_pct": 82, "grid_w": -300}, 80, 52.0)["charging"] == "Disabled"
    # discharge: down to where the plan ends this step, never below the floor, limited to |P|
    assert t({"power_w": -2280, "soc_next_pct": 77.6, "floor_pct": 30}, 80, 52.0) == \
        {"charging": "Disabled", "soc": 77, "power": 2300.0, "amps": None}
    assert t({"power_w": -2280, "soc_next_pct": 20.0, "floor_pct": 30}, 31, 52.0)["soc"] == 30
    # hold: target = now, discharge limit 0
    assert t({"power_w": 0}, 83.4, 52.0) == {"charging": "Disabled", "soc": 84, "power": 0.0, "amps": None}
    # amps clamp to the entity's range
    assert t({"power_w": 20000, "soc_next_pct": 90}, 80, 50.0, (0, 100))["amps"] == 100.0


def test_writes_slot_targets_only_with_control():
    bat = {"soc_pct": 80.0, "cmd": {"power_w": 2000, "soc_next_pct": 84.2, "grid_w": 2500, "grid_charge": True,
                                    "min_soc_pct": 10.0}}
    out, calls, _ = _run(_table(), bat)
    assert ("select", "select_option", {"entity_id": "select.p1_charging", "option": "Grid"}) in calls
    assert ("number", "set_value", {"entity_id": "number.p1_soc", "value": 85.0}) in calls
    assert ("number", "set_value", {"entity_id": "number.grid_current", "value": 39.0}) in calls
    assert out["battery_tou"]["soc"] == 85.0 and out["battery_preview"]["charging"] == "Grid"
    # control off: preview only, nothing written
    out, calls, _ = _run(_table(control="off"), bat)
    assert calls == [] and out["battery_preview"]["soc"] == 85 and "battery_tou" not in out


def test_no_rewrite_when_unchanged():
    bat = {"soc_pct": 83.4, "cmd": {"power_w": 0}}
    out, calls, _ = _run(_table(**{"number.p1_soc": S("84", min=0, max=100), "number.p1_power": S("0", min=0, max=32000)}), bat)
    assert calls == [], calls


def test_follow_check_judges_direction():
    import time
    bat = {"soc_pct": 80.0, "cmd": {"power_w": -3000, "soc_next_pct": 77, "floor_pct": 30}}
    old = {"bat_last": {"p": -3000, "t": time.time() - 900}}
    # discharging 800 W to cover a small house load: not a miss (Deye: positive = discharging)
    out, _, act = _run(_table(**{"sensor.bat_power": S("800")}), bat, act=dict(old))
    assert act.get("bat_miss") == 0
    # charging while told to discharge: a miss
    out, _, act = _run(_table(**{"sensor.bat_power": S("-1500")}), bat, act=dict(old))
    assert act.get("bat_miss") == 1


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
