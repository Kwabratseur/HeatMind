"""Tests for the near-realtime live snapshot (live.py, the live.json equivalent) and for the
override/quota decisions added to control.py (override_until, master_write_decision) plus the
weather-dependent supply baseline parameter of plan.run_shadow_plan.

Run:  python3 tests/test_hacs_live.py   (needs numpy)
"""
import importlib.util
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CORE = os.path.join(ROOT, "custom_components", "mpc_heating", "core")
sys.path.insert(0, CORE)

from moprecont.core import mpc_core as mc  # noqa: E402


def _load(name):
    if name in ("blinds", "control", "live", "criteria", "network", "fan", "heatflows", "forecast", "dhw", "plan", "ring", "cooling", "fitpipe", "price", "fitdata", "learn", "appliances", "outlook", "ev", "ensemble", "pareto", "cycles", "health", "trust", "house"):   # moved to the moprecont library
        return __import__("importlib").import_module("moprecont." + name)
    spec = importlib.util.spec_from_file_location(
        f"mpc_heating_{name}", os.path.join(ROOT, "custom_components", "mpc_heating", name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


live = _load("live")
ctl = _load("control")
plan = _load("plan")

HOUSE = {
    "rooms": [{"id": "living", "name": "Woonkamer", "floor": 0, "controlled": True,
               "climate": "climate.living", "envelope": 14.8, "solar": 0.3, "internal": 0.3,
               "emitter": 80.0, "neighbours": []}],
    "zones": [{"id": "living", "name": "Woonkamer", "climate": "climate.living", "floor": 0,
               "envelope": 14.8, "solar": 0.3, "internal": 0.3, "emitter": 80.0}],
    "uncontrolled": [], "attic_sensors": [], "notes": [],
}


def test_live_snapshot_contents():
    states = {"sensor.outdoor": "7.5", "sensor.price": "0.31", "sensor.hp_w": "1200",
              "climate.living": ("heat", {"temperature": 21.0, "current_temperature": 20.6,
                                          "hvac_action": "heating"}),
              "fan.vent": ("on", {"percentage": 35}), "sensor.tank": "52.0",
              "sensor.bat": "64"}
    def gs(e, attribute=None):
        if e not in states:
            return None
        v = states[e]
        if attribute:
            return v[1].get(attribute) if isinstance(v, tuple) else None
        return v[0] if isinstance(v, tuple) else v
    cfg = {"t_out": "sensor.outdoor", "price": "sensor.price", "hp_power": "sensor.hp_w",
           "battery_capacity_kwh": 32, "battery_soc": "sensor.bat",
           "extras": {"fan": {"entity": "fan.vent"}, "boiler": {"tank": "sensor.tank"}}}
    out = live.build_live(cfg, HOUSE["zones"], gs, marker_on=True, next_cycle_in_s=612,
                          track={"rmse_1h_mean": 0.4}, now=1767200000.0)
    assert out["mode"] == "active" and out["marker"] is True
    assert out["t_out"] == 7.5 and out["price"] == 0.31 and out["hp_power_w"] == 1200.0
    assert out["next_cycle_in_s"] == 612 and out["rmse_1h_mean"] == 0.4
    z = out["zones"]["living"]
    assert z["sp"] == 21.0 and z["t"] == 20.6 and z["hvac_action"] == "heating"
    assert out["fan_pct"] == 35 and out["tank_c"] == 52.0
    assert out["battery_soc"] == 64.0 and abs(out["battery_kwh"] - 20.48) < 1e-6
    import json
    json.dumps(out)                                    # must be JSON-serialisable for the attribute


def test_live_shadow_mode_and_fallback():
    out = live.build_live({"t_out": "sensor.outdoor"}, [], lambda e, attribute=None: "5.0",
                          marker_on=False, track={"fallback_reason": "vangnet"}, now=1767200000.0)
    assert out["mode"] == "shadow" and out["t_out"] == 5.0 and out["fallback"] == "vangnet"
    assert out["zones"] == {}


def test_override_until():
    now = 1767200000.0
    assert ctl.override_until(now, 1.0, None) == now + 3600
    nxt = now + 5 * 3600
    assert ctl.override_until(now, 1.0, nxt) == nxt, "next pattern change inside the window wins"
    far = now + 20 * 3600
    assert ctl.override_until(now, 1.0, far) == now + 3600, "beyond max_h -> minimum"


def test_master_write_decision_quota_and_override():
    now = 1767200000.0
    day = "2026-12-02"
    writes = {}
    ok, why = ctl.master_write_decision(now, writes, day, quota=2)
    assert ok and why is None and writes == {"day": day, "n": 0}
    writes["n"] = 2
    ok, why = ctl.master_write_decision(now + 3600, writes, day, quota=2)
    assert not ok and "dagbudget" in why
    ok, why = ctl.master_write_decision(now + 7200, {"day": day, "n": 0}, day, quota=2,
                                        override_until_ts=now + 10800)
    assert not ok and "handmatig" in why
    ok, why = ctl.master_write_decision(now + 7200, {"day": day, "n": 0}, day, quota=2,
                                        last_write_ts=now + 7000)
    assert not ok and "30 min" in why
    # new day resets the counter
    ok, why = ctl.master_write_decision(now + 86400, writes, "2026-12-03", quota=2)
    assert ok and writes["day"] == "2026-12-03" and writes["n"] == 0


def test_run_shadow_plan_accepts_supply_baseline():
    n_h = 6
    sup_base = np.linspace(30.0, 34.0, n_h * mc.STEPS_PER_H)
    out = plan.run_shadow_plan(HOUSE, 2.9, 1.0, zone_temps=[20.5], zone_setpoints=[21.0],
                               t_out=5.0, t_att=10.0, price=0.25, horizon_h=n_h, sup_base=sup_base)
    assert out["plan"].get("optimised") is True
    sup = out["plan"].get("sup")
    assert sup is not None and len(sup) > 0
    # without sup_base the constant default is used (baseline fallback path)
    out2 = plan.run_shadow_plan(HOUSE, 2.9, 1.0, zone_temps=[20.5], zone_setpoints=[21.0],
                                t_out=5.0, t_att=10.0, price=0.25, horizon_h=n_h)
    assert out2["plan"].get("optimised") is True


if __name__ == "__main__":
    for name, fn in sorted({k: v for k, v in globals().items() if k.startswith("test_")}.items()):
        fn()
        print(f"  ok {name}")
