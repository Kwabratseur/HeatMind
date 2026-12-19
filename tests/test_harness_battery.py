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
    assert len((bat.get("tradeoff") or {}).get("points") or []) == 20
    blk = res.plan.get("battery") or {}
    limit = bat["max_w"]
    assert max(bat["plan_w"]) <= limit and min(bat["plan_w"]) >= -limit
    assert max(blk["cmd"]["schedule"]["p"]) <= limit
    assert min(blk["cmd"]["schedule"]["p"]) >= -limit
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
    # a real cut: the grid meter reads nothing
    for e in ("sensor.net_afname_t1", "sensor.net_afname_t2"):
        t[e] = stubs.FakeState(e, "0.0", {"unit_of_measurement": "kW"})
    t["switch.mpc_heating_battery_control"] = stubs.FakeState("switch.mpc_heating_battery_control", "on")
    res = pipeline.run(p, marker_on=True, eng=eng, hass=hass, strict=False)
    assert [i["kind"] for i in res.plan["incidents"]["open"]] == ["backup"]
    assert any(i["kind"] == "backup" for i in res.mpc["incidents"]["open"])
    blk = res.plan.get("battery") or {}
    assert blk["backup"]["active"] and blk["cmd"] is None
    assert res.writes_to(BAT) == []
    sps = [x["temperature"] for _d, s, x in res.calls if s == "set_temperature" and x["entity_id"] != "climate.master"]
    assert sps and max(sps) <= 18.0 + 1e-6
    # grid back: normal again
    t["binary_sensor.net_aanwezig"] = stubs.FakeState("binary_sensor.net_aanwezig", "on")
    res = pipeline.run(p, marker_on=True, eng=eng, hass=hass, strict=False)
    assert not res.plan["battery"]["backup"]["active"]
    assert res.plan["incidents"]["open"] == [] and res.plan["incidents"]["recent"][0]["end"] is not None


def test_grid_status_down_but_meter_imports_is_not_a_power_cut():
    """Cende 2026-12-12: a battery inverter in island mode (not wired to the house) reported 'no grid'
    for 5 hours and HeatMind held every room at 18 °C. With the grid meter still importing, the house
    keeps its normal plan and the timeline shows the doubt."""
    p = houses.profile("L5")
    eng, hass = pipeline.make_engine(p, marker_on=True, fitted=True)
    t = hass.states.table
    t["binary_sensor.net_aanwezig"] = stubs.FakeState("binary_sensor.net_aanwezig", "off")   # meter: 600 W import
    res = pipeline.run(p, marker_on=True, eng=eng, hass=hass, strict=False)
    assert not res.plan["battery"]["backup"]["active"]
    sps = [x["temperature"] for _d, s, x in res.calls if s == "set_temperature" and x["entity_id"] != "climate.master"]
    assert sps and max(sps) > 18.0
    assert [i["kind"] for i in res.plan["incidents"]["open"]] == ["grid_doubt"]
    assert res.plan["incidents"]["open"][0]["v"]["w"] == 600


def test_tariff_meters_and_haeo_hafo_comparison():
    """L5 has a smart meter with import/export per tariff and HAEO + HAFO running next to it."""
    p = houses.profile("L5")
    res = pipeline.run(p)
    _ok(res, "L5 compare")
    cmp_ = res.plan["battery"]["compare"]
    soc = cmp_["soc"]
    assert soc["hours"] >= 24 and soc["kwh"][0] == round(0.60 * 32, 2)
    assert soc["mean_abs_diff_kwh"] is not None and 0 <= soc["same_direction"] <= 1
    load = cmp_["load"]
    assert load["w"][0] == 750 and load["kwh_24h_other"] == 18.0 and load["kwh_24h_heatmind"] > 0
    assert cmp_["cost"]["eur"] == 31.2
    # electric health checks ran and found nothing wrong with the meters
    ids = {c["id"]: c for c in res.health.get("checks") or []}
    assert "grid_power" not in ids or ids["grid_power"]["status"] == "ok"
    assert ids.get("battery_soc", {}).get("status") == "ok"
    # grid meter: 0.6 kW import on tariff 2, no export -> charging counts as from the grid
    eng, hass = pipeline.make_engine(p)
    assert eng._grid_w(eng._effective_cfg() if hasattr(eng, "_effective_cfg") else p.cfg) == 600.0


def test_wrong_grid_sign_is_flagged():
    p = houses.profile("L5")
    p.cfg["house_power"] = "sensor.huis_vermogen"
    p.states.update({"sensor.pv_vermogen": "5000", "sensor.huis_vermogen": "600",
                     "sensor.net_afname_t2": ("3.5", {"unit_of_measurement": "kW"})})
    p.cfg.pop("grid_export")
    res = pipeline.run(p, strict=False)
    ids = {c["id"]: c for c in res.health.get("checks") or []}
    assert ids["grid_power"]["status"] == "warn"


if __name__ == "__main__":
    for name, fn in sorted({k: v for k, v in globals().items() if k.startswith("test_")}.items()):
        fn()
        print(f"  ok {name}")
