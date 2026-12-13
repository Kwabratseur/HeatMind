"""EV smart charging through the whole pipeline (harness L5: wallbox, car, cable sensor): the plan
reaches mpc.json, nothing is written to the charger until 'EV charging control' is on, then the
planned current is; a car below the minimum charges at once; unplugged means 0 A."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import houses, pipeline, stubs  # noqa: E402

CUR = "number.laadpaal_stroom"


def _ev_writes(res):
    return [x for _d, s, x in res.calls if x.get("entity_id") == CUR]


def test_plan_published_and_shadow_until_control_is_on():
    p = houses.profile("L5")
    eng, hass = pipeline.make_engine(p, marker_on=True, fitted=True)
    res = pipeline.run(p, marker_on=True, eng=eng, hass=hass, strict=False)
    ev = (res.plan.get("extras") or {}).get("ev") or {}
    assert ev.get("charge") and ev["connected"] is True and ev["soc"] == 62.0
    assert ev["cmd"] is None and _ev_writes(res) == []
    blk = res.mpc["ev_charge"]
    assert blk["soc"] == 62.0 and blk["target_pct"] == 90.0 and len(blk["steps"]) == 96
    assert blk["entities"]["control"] == "switch.mpc_heating_ev_control"
    # the hourly plan feeds the battery / outlook as the EV load
    assert len(ev["plan"]) == 37 and sum(q["w"] for q in ev["plan"]) > 0


def test_control_on_writes_the_planned_current():
    p = houses.profile("L5")
    eng, hass = pipeline.make_engine(p, marker_on=True, fitted=True)
    t = hass.states.table
    t["switch.mpc_heating_ev_control"] = stubs.FakeState("switch.mpc_heating_ev_control", "on")
    t["sensor.auto_lading"] = stubs.FakeState("sensor.auto_lading", "20", {"unit_of_measurement": "%"})
    t[CUR] = stubs.FakeState(CUR, "0", {"min": 0, "max": 32, "step": 1})
    res = pipeline.run(p, marker_on=True, eng=eng, hass=hass, strict=False)
    w = _ev_writes(res)
    assert w and w[-1]["value"] == 16.0, w                 # below the 30 % minimum: full current now
    assert "minimum" in res.mpc["ev_charge"]["reason"]
    # unplugged: 0 A
    t["sensor.laadpaal_kabel"] = stubs.FakeState("sensor.laadpaal_kabel", "cable_only")
    t[CUR] = stubs.FakeState(CUR, "16", {"min": 0, "max": 32, "step": 1})
    res = pipeline.run(p, marker_on=True, eng=eng, hass=hass, strict=False)
    assert _ev_writes(res)[-1]["value"] == 0.0
    # control off again: handed back to the maximum once
    t["switch.mpc_heating_ev_control"] = stubs.FakeState("switch.mpc_heating_ev_control", "off")
    t[CUR] = stubs.FakeState(CUR, "0", {"min": 0, "max": 32, "step": 1})
    res = pipeline.run(p, marker_on=True, eng=eng, hass=hass, strict=False)
    assert _ev_writes(res)[-1]["value"] == 16.0
    res = pipeline.run(p, marker_on=True, eng=eng, hass=hass, strict=False)
    assert _ev_writes(res) == []


def test_ev_written_while_the_heating_is_in_shadow():
    p = houses.profile("L5")
    eng, hass = pipeline.make_engine(p, marker_on=False, fitted=True)
    t = hass.states.table
    t["switch.mpc_heating_ev_control"] = stubs.FakeState("switch.mpc_heating_ev_control", "on")
    t["sensor.auto_lading"] = stubs.FakeState("sensor.auto_lading", "20", {"unit_of_measurement": "%"})
    t[CUR] = stubs.FakeState(CUR, "0", {"min": 0, "max": 32, "step": 1})
    res = pipeline.run(p, marker_on=False, eng=eng, hass=hass, strict=False)
    assert _ev_writes(res)[-1]["value"] == 16.0
    assert not [x for _d, s, x in res.calls if s == "set_temperature"]


if __name__ == "__main__":
    for name, fn in sorted({k: v for k, v in globals().items() if k.startswith("test_")}.items()):
        fn()
        print(f"  ok {name}")
