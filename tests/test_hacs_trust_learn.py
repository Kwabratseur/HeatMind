"""Tests for the fase-3 safety/learning ports: trust.py (authority/safety/blend),
learn.py (probe decisions), appliances.py (power-temp correlation). Pure modules.

Run:  python3 tests/test_hacs_trust_learn.py   (needs numpy)
"""
import importlib.util
import os

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.join(os.path.dirname(HERE), "custom_components", "mpc_heating")


def _load(name):
    spec = importlib.util.spec_from_file_location(f"mpc_heating_{name}", os.path.join(PKG, name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


trust = _load("trust")
learn = _load("learn")
appl = _load("appliances")

CFG = {"trust_rmse": [0.4, 1.0], "fallback_rmse": 1.5, "fallback_cycles": 3, "zone_hold_hours": 2,
       "learn_auto": True, "learn_auto_scale": 0.25, "learn_auto_budget": 0.15,
       "learn_probe_target": 40, "probe_min_hours": 6, "probe_cost": 0.01}


def test_alpha_from_rmse():
    a = trust.alpha_from_rmse([None, None], 3, 0.4, 1.0)
    assert (a == 1.0).all(), "weinig samples -> volle trust"
    a = trust.alpha_from_rmse([0.7, 2.0], 10, 0.4, 1.0)
    assert 0.0 < a[0] < 1.0 and a[1] == 0.0


def test_authority_holds_bad_zone():
    track = {"rmse_1h": [0.7, 5.0], "rmse_1h_n": 10, "cold": [0.0, 0.0], "holds": {}}
    auth = trust.authority(track, ["living", "kitchen"], now=1000.0, cfg=CFG)
    assert auth["held"][1] and not auth["held"][0]
    assert auth["alpha"][1] == 0.0 and auth["alpha"][0] > 0
    assert "kitchen" in track["holds"]
    # hold loopt af na zone_hold_hours; met gezonde rmse wordt de zone niet opnieuw vastgezet
    track["rmse_1h"] = [0.5, 0.5]
    auth2 = trust.authority(track, ["living", "kitchen"], now=1000.0 + 3 * 3600, cfg=CFG)
    assert not auth2["held"][1], "hold verlopen + gezonde rmse -> weer onder MPC"
    track["rmse_1h"] = [0.5, 5.0]
    auth3 = trust.authority(track, ["living", "kitchen"], now=1000.0 + 4 * 3600, cfg=CFG)
    assert auth3["held"][1], "slechte rmse -> opnieuw hold"


def test_safety_hard():
    assert trust.safety_hard({"fitted": False}, CFG, 0) is not None
    assert trust.safety_hard({"fitted": True, "fit_val": {"rmse_6h": [0.5, 0.6]}}, CFG, 0) is None
    bad = {"fitted": True, "rmse_1h_mean": 2.0, "rmse_1h_n": 10}
    assert trust.safety_hard(bad, CFG, 2) is None, "nog niet fallback_cycles halen"
    assert trust.safety_hard(bad, CFG, 3) is not None, "3x slecht -> fallback"


def test_blend_sp():
    sp_plan = np.full((4, 2), 23.0)
    sp_base = np.full((4, 2), 21.0)
    out = trust.blend_sp(sp_plan, sp_base, [1.0, 0.0], 1.0)
    assert np.allclose(out[:, 0], 23.0) and np.allclose(out[:, 1], 21.0)


def test_decide_probe():
    track = {"alpha_mean": 0.9, "alpha": [0.9, 0.95], "probes": {}}
    p = learn.decide_probe(1000.0, track, ["living", "kitchen"], CFG)
    assert p is not None and p[0] == 0 and abs(p[1]) > 0
    learn.register_probe(track, 1000.0, CFG)
    assert learn.decide_probe(1000.0 + 100, track, ["living", "kitchen"], CFG) is None, "min interval"
    assert learn.decide_probe(1000.0 + 7 * 3600, track, ["living", "kitchen"], CFG) is not None, "na interval weer"
    track2 = {"alpha_mean": 0.5, "probes": {}}
    assert learn.decide_probe(2000.0, track2, ["a"], CFG) is None, "lage trust -> geen probe"
    cfg_off = dict(CFG, learn_auto=False)
    assert learn.decide_probe(2000.0, track, ["a"], cfg_off) is None
    track3 = {"alpha_mean": 0.9, "alpha": [0.9], "probes": {"used_today": 0.2, "day": 2000.0 // 86400}}
    assert learn.decide_probe(2000.0, track3, ["a"], CFG) is None, "budget op"


def test_register_probe_budget():
    track = {}
    learn.register_probe(track, 1000.0, CFG)
    learn.register_probe(track, 2000.0, CFG)
    assert abs(track["probes"]["used_today"] - 0.02) < 1e-9


def test_correlate_power_temp():
    n = 200
    rng = np.random.default_rng(1)
    p = 1000 + 800 * np.sin(np.arange(n) / 12.0) + rng.normal(0, 50, n)
    dp = np.gradient(p)
    # zone temp integrates the power *derivative* (so dT/dt correlates with dP/dt)
    t = np.zeros((n, 2))
    for i in range(1, n):
        t[i, 0] = t[i - 1, 0] + 0.01 * dp[i] + rng.normal(0, 0.02)
        t[i, 1] = t[i - 1, 1] + rng.normal(0, 0.02)
    out = appl.correlate_power_temp(p, t)
    assert out is not None and len(out) == 2
    assert out[0]["corr"] is not None and out[0]["corr"] > 0.5, "gekoppelde zone correleert"
    assert out[1]["corr"] is not None and abs(out[1]["corr"]) < 0.3, "ongekoppelde zone niet"
    assert appl.correlate_power_temp(p[:10], t[:10]) is None, "te weinig data -> None"


if __name__ == "__main__":
    for name, fn in sorted({k: v for k, v in globals().items() if k.startswith("test_")}.items()):
        fn()
        print(f"  ok {name}")
    print("test_hacs_trust_learn: alle tests geslaagd")
