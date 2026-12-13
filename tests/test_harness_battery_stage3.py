"""Battery stage 3 through the whole pipeline (harness L5): the 15-minute re-plan, the export cap at
a negative sell price, the main fuse capping a grid-charging battery, the forecast margin."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import houses, pipeline, stubs  # noqa: E402

LIM = "number.omvormer_terugleverlimiet"


def _l5(**cfg):
    p = houses.profile("L5")
    p.cfg["extras"]["battery"].update(cfg.pop("battery", {}))
    p.cfg.update(cfg)
    return p


def test_quarter_replan_and_next_steps_on_quarters():
    p = _l5()
    res = pipeline.run(p, strict=False)
    blk = res.plan["battery"]
    assert blk["replan"] is True
    assert all(n["t"] % 900 == 0 for n in blk["next"])


def test_export_cap_written_at_a_negative_sell_price():
    p = _l5()
    p.states["sensor.terugleverprijs"] = ("-0.04", {})
    eng, hass = pipeline.make_engine(p, marker_on=True, fitted=True)
    res = pipeline.run(p, marker_on=True, eng=eng, hass=hass, strict=False)
    assert res.plan["export_cap"]["active"] and res.plan["export_cap"]["cmd"] is None      # switch off: shadow
    assert not [x for _d, s, x in res.calls if x.get("entity_id") == LIM]
    hass.states.table["switch.mpc_heating_export_cap"] = stubs.FakeState("switch.mpc_heating_export_cap", "on")
    res = pipeline.run(p, marker_on=True, eng=eng, hass=hass, strict=False)
    w = [x for _d, s, x in res.calls if x.get("entity_id") == LIM]
    assert w and w[-1]["value"] == 0.0
    assert res.mpc["export_cap"]["active"] is True and "cmd" not in res.mpc["export_cap"]


def test_fuse_caps_the_battery_charge_command():
    p = _l5(main_fuse_a=16, main_phases=1)          # 3.68 kW connection, meter imports 600 W
    eng, hass = pipeline.make_engine(p, marker_on=True, fitted=True)
    res = pipeline.run(p, marker_on=True, eng=eng, hass=hass, strict=False)
    blk = res.plan["battery"]
    assert blk["fuse"]["fuse_w"] == 3680 and blk["fuse"]["import_w"] == 600
    assert _l5() and pipeline.run(_l5(), strict=False).plan["battery"]["fuse"]["fuse_w"] == 17250
    if blk["cmd"]["power_w"] > 0:
        assert blk["cmd"]["power_w"] <= 0.95 * 3680 - 600 + 1


def test_outlook_carries_the_forecast_margin():
    res = pipeline.run(_l5(), strict=False)
    bp = res.plan["outlook"]["battery"]
    assert len(bp["margin_h"]) == len(bp["buy_h"]) and min(bp["margin_h"]) >= 0


if __name__ == "__main__":
    for name, fn in sorted({k: v for k, v in globals().items() if k.startswith("test_")}.items()):
        fn()
        print(f"  ok {name}")
