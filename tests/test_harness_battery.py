"""The all-electric house (harness profile L5: PV, 32 kWh battery, dynamic sell price, EV, grid
status) through the whole cycle: the battery plan in the outlook with a reason per hour and the
trade-off sweep, the battery block on mpc.json, battery writes only with 'Battery control' on, the
trading slider and safety target taking effect, and a power cut: rooms to the backup temperature,
the boiler held at its minimum, nothing written to the battery.

Run:  python3 -m pytest tests/test_harness_battery.py   (needs numpy and moprecont)
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import houses, pipeline, stubs  # noqa: E402

BAT = "number.omvormer_vermogen"


def _ok(res, what):
    assert res.ok, f"{what}: " + "\n".join(res.problems)


def _with(p, **states):
    for k, v in states.items():
        p.states[k] = v
    return p


def test_l5_plans_the_battery_with_reasons_and_tradeoff():
    p = houses.profile("L5")
    res = pipeline.run(p)
    _ok(res, "L5")
    assert res.level == 5
    bat = (res.plan.get("outlook") or {}).get("battery") or {}
    H = len(bat.get("plan_w") or [])
    assert H >= 24 and len(bat["reasons"]) == H and len(bat["sell_h"]) == H
    assert min(bat["soc_kwh"]) >= 0.1 * 32 - 1e-6                 # default safety 10 %
    assert len((bat.get("tradeoff") or {}).get("points") or []) == 15
    blk = res.plan.get("battery") or {}
    assert blk["cap_kwh"] == 32 and blk["soc_pct"] == 60 and blk["control"] is False
    assert blk["sell_now"] == 0.16 and blk["now"]["reason"]
    assert res.mpc.get("battery", {}).get("cap_kwh") == 32         # published for the dashboard
    assert res.calls == []                                          # shadow


def test_battery_written_only_with_control_on():
    p = houses.profile("L5")
    eng, hass = pipeline.make_engine(p, marker_on=True, fitted=True)
    res = pipeline.run(p, marker_on=True, eng=eng, hass=hass)
    _ok(res, "control off")
    assert res.writes_to(BAT) == [] and res.writes_to("switch.omvormer") == []
    hass.states.table["switch.mpc_heating_battery_control"] = stubs.FakeState("switch.mpc_heating_battery_control", "on")
    hass.states.table["number.mpc_heating_battery_safety"] = stubs.FakeState("number.mpc_heating_battery_safety", "20")
    res = pipeline.run(p, marker_on=True, eng=eng, hass=hass)
    _ok(res, "control on")
    cmd = (res.plan.get("battery") or {}).get("cmd") or {}
    w = res.writes_to(BAT)
    if abs(cmd.get("power_w", 0)) >= 100:
        assert w and abs(w[-1][2]["value"] - cmd["power_w"]) < 1e-6
    # the safety target goes to the inverter's minimum charge (10 -> 20 %)
    assert ("number", "set_value", {"entity_id": "number.omvormer_min_soc", "value": 20.0}) in res.calls
    assert {x["entity_id"] for _d, _s, x in res.writes_to("number.omvormer")} <= {BAT, "number.omvormer_min_soc"}


def test_trading_and_safety_entities_change_the_plan():
    p = houses.profile("L5")
    eng, hass = pipeline.make_engine(p)
    t = hass.states.table
    t["number.mpc_heating_battery_safety"] = stubs.FakeState("number.mpc_heating_battery_safety", "50")
    t["number.mpc_heating_battery_trading"] = stubs.FakeState("number.mpc_heating_battery_trading", "0")
    res = pipeline.run(p, eng=eng, hass=hass)
    _ok(res, "safety 50, own use")
    bat = res.plan["outlook"]["battery"]
    assert min(bat["soc_kwh"]) >= 16.0 - 0.15 or min(bat["floor_kwh"]) >= 16.0 - 1e-6
    assert bat["trading"] == 0.0 and res.plan["battery"]["cmd"]["grid_charge"] is False
    assert res.plan["battery"]["safety_pct"] == 50.0


def test_power_cut_backup_mode():
    p = houses.profile("L5")
    eng, hass = pipeline.make_engine(p, marker_on=True, fitted=True)
    t = hass.states.table
    t["binary_sensor.net_aanwezig"] = stubs.FakeState("binary_sensor.net_aanwezig", "off")
    t["switch.mpc_heating_battery_control"] = stubs.FakeState("switch.mpc_heating_battery_control", "on")
    res = pipeline.run(p, marker_on=True, eng=eng, hass=hass, strict=False)
    blk = res.plan.get("battery") or {}
    assert blk["backup"]["active"] and blk["cmd"] is None
    assert res.writes_to(BAT) == []
    sps = [x["temperature"] for _d, s, x in res.calls if s == "set_temperature" and x["entity_id"] != "climate.master"]
    assert sps and max(sps) <= 18.0 + 1e-6
    # grid back: normal again
    t["binary_sensor.net_aanwezig"] = stubs.FakeState("binary_sensor.net_aanwezig", "on")
    res = pipeline.run(p, marker_on=True, eng=eng, hass=hass, strict=False)
    assert not res.plan["battery"]["backup"]["active"]
