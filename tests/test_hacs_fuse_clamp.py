"""60-s fuse guard actuator path (apply_fuse_clamp): driver-aware emergency clamp. A power driver
gets the W setpoint; a Deye slots/TOU driver gets the grid-charge current floor(clamp_w / volt) A
— writing bcfg["power"] there would set slot 1's *discharge* limit and leave grid charging
untouched (the pre-1.41.4 bug). Reserve drivers have no charge-current entity: skipped.

Run: python3 tests/test_hacs_fuse_clamp.py
"""
import asyncio
import importlib.util
import os
import types

HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location("rg_fuse", os.path.join(HERE, "test_hacs_runtime_guards.py"))
rg = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rg)
actuators, S, FakeStates, FakeServices = rg.actuators, rg.S, rg.FakeStates, rg.FakeServices


def _table(**over):
    t = {"switch.mpc_heating_active": S("on"), "switch.mpc_heating_battery_control": S("on"),
         "number.p1_power": S("15000", min=0, max=32000),
         "number.grid_current": S("40", min=0, max=350),
         "sensor.bat_v": S("52.0")}
    t.update(over)
    return t


def _run(table, bcfg, clamp_w):
    hass = types.SimpleNamespace(states=FakeStates(table))
    hass.services = FakeServices(hass, lambda e, v, c: None)
    act = {}
    out = asyncio.run(actuators.apply_fuse_clamp(hass, {"extras": {"battery": dict(bcfg)}},
                                                 clamp_w, act=act))
    return out, hass.services.calls, act


SLOTS = {"tou_soc": "number.p1_soc", "power": "number.p1_power",
         "charge_current": "number.grid_current", "volt": "sensor.bat_v"}


def test_power_driver_writes_setpoint():
    out, calls, act = _run(_table(), {"power": "number.p1_power"}, 6630.0)
    assert out and out.get("fuse_clamp"), out
    assert calls == [("number", "set_value", {"entity_id": "number.p1_power", "value": 6630.0})], calls
    assert act["fuse_clamp_last"]["w"] == 6630.0


def test_slots_driver_writes_charge_current_not_power():
    # clamp 6630 W at 52 V -> floor(6630/52) = 127 A; the discharge limit stays untouched
    out, calls, act = _run(_table(), SLOTS, 6630.0)
    assert out and out.get("fuse_clamp_amps"), out
    assert calls == [("number", "set_value", {"entity_id": "number.grid_current", "value": 127.0})], calls
    assert all(c[2].get("entity_id") != "number.p1_power" for c in calls), calls
    assert act["fuse_clamp_last"]["w"] == 6630.0


def test_slots_driver_clamp_zero_and_floor():
    # 0 W -> 0 A; 100 W at 52 V -> floor(1.92) = 1 A (a safety clamp never rounds up)
    out, calls, _ = _run(_table(), SLOTS, 0.0)
    assert calls and calls[0][2]["value"] == 0.0, calls
    out, calls, _ = _run(_table(), SLOTS, 100.0)
    assert calls and calls[0][2]["value"] == 1.0, calls


def test_slots_driver_without_charge_current_skips():
    out, calls, _ = _run(_table(), {"tou_soc": "number.p1_soc", "power": "number.p1_power"}, 5000.0)
    assert out is None and calls == [], (out, calls)


def test_reserve_driver_skipped():
    out, calls, _ = _run(_table(), {"reserve": "number.p1_reserve"}, 5000.0)
    assert out is None and calls == [], (out, calls)


def test_control_off_never_writes():
    t = _table(**{"switch.mpc_heating_battery_control": S("off")})
    for bcfg in ({"power": "number.p1_power"}, SLOTS):
        out, calls, _ = _run(t, bcfg, 5000.0)
        assert out is None and calls == [], (bcfg, out, calls)


def test_marker_off_never_writes():
    t = _table(**{"switch.mpc_heating_active": S("off")})
    out, calls, _ = _run(t, {"power": "number.p1_power"}, 5000.0)
    assert out is None and calls == [], (out, calls)


def test_no_change_no_write():
    # already at the clamp (within tolerance): zero service calls
    t = _table(**{"number.p1_power": S("6630", min=0, max=32000)})
    out, calls, _ = _run(t, {"power": "number.p1_power"}, 6630.0)
    assert out is None and calls == [], (out, calls)
    t = _table(**{"number.grid_current": S("127", min=0, max=350)})
    out, calls, _ = _run(t, SLOTS, 6630.0)
    assert out is None and calls == [], (out, calls)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
