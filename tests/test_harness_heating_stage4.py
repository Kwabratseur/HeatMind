"""Heating stage 4 through the pipeline: the felt-comfort slider shifts the air setpoints written to
the thermostats; the lowest-supply info is published; the switch and number exist in the translations."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import houses, pipeline, stubs  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.join(HERE, "..", "custom_components", "mpc_heating")


def _sps(res):
    return {x["entity_id"]: x["temperature"] for _d, s, x in res.calls if s == "set_temperature"}


def test_felt_weight_raises_the_air_setpoints_on_a_cold_day():
    p = houses.profile("L4")
    eng, hass = pipeline.make_engine(p, marker_on=True, fitted=True)
    base = pipeline.run(p, marker_on=True, eng=eng, hass=hass, strict=False)
    assert base.plan.get("felt") is None
    hass.states.table["number.mpc_heating_felt_weight"] = stubs.FakeState("number.mpc_heating_felt_weight", "1.0")
    res = pipeline.run(p, marker_on=True, eng=eng, hass=hass, strict=False)
    felt = res.plan["felt"]
    assert felt["weight"] == 1.0 and felt["zones"]
    for zid, z in felt["zones"].items():
        if z["felt_sp"] is not None:
            assert z["felt_minus_air"] <= 0.0 and z["air_sp"] >= z["felt_sp"]
    assert res.mpc["felt"]["weight"] == 1.0


def test_supply_block_is_published_when_supply_is_controlled():
    p = houses.profile("L4")
    res = pipeline.run(p, strict=False)
    assert "supply" in res.mpc          # None until k is learned from the week's data


def test_learned_room_needs_lower_the_supply_baseline():
    import time
    p = houses.profile("L4")
    eng, hass = pipeline.make_engine(p, marker_on=True, fitted=True)
    nz = len(eng.house["zones"])
    eng._track["supply_k"] = {"t": time.time(), "k": [0.4] * nz, "n": [100] * nz}
    res = pipeline.run(p, marker_on=True, eng=eng, hass=hass, strict=False)
    sup = res.mpc["supply"]
    assert sup["lead"] in [z["id"] for z in eng.house["zones"]]
    assert sup["base_now"] <= (sup["curve_now"] or 99) and sup["base_now"] >= 22.0
    hass.states.table["switch.mpc_heating_lowest_supply"] = stubs.FakeState("switch.mpc_heating_lowest_supply", "off")
    res = pipeline.run(p, marker_on=True, eng=eng, hass=hass, strict=False)
    assert res.mpc["supply"] is None


def test_control_fields_and_translations():
    for fn in ("strings.json", "translations/en.json", "translations/nl.json"):
        d = json.load(open(os.path.join(PKG, fn)))
        assert {"supply_margin_k", "supply_lowest_c", "supply_above_curve_k"} <= set(d["options"]["step"]["control"]["data"])


if __name__ == "__main__":
    for name, fn in sorted({k: v for k, v in globals().items() if k.startswith("test_")}.items()):
        fn()
        print(f"  ok {name}")
