"""Offline test of step 2: the RC network from huis.yaml, with uncontrolled rooms.

Builds the network for huis_voorbeeld.yaml at the package root (5 controlled zones, 2 uncontrolled rooms, 3 floors, no attic),
generates 8 days of data from a 'true' model, fits the model and checks that
- the uncontrolled rooms get no emitter heat and are predicted from their neighbours,
- the fit recovers the true behaviour (open loop and closed loop),
- simulate / optimise / the Kalman filter work with NC setpoint columns and NZ room temperatures.
Run: python3 tests/test_network.py
"""
import ast
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import mpc_core as mc  # noqa: E402
import house_discovery as hd  # noqa: E402


def engine_zones():
    """The zones in DEFAULTS of mpc_engine.py (without importing AppDaemon)."""
    src = open(os.path.join(os.path.dirname(HERE), "mpc_engine.py")).read()
    node = [n for n in ast.parse(src).body if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "DEFAULTS"][0]
    keys = [ast.literal_eval(k) for k in node.value.keys]
    return ast.literal_eval(node.value.values[keys.index("zones")])


def weather(n, seed=3):
    """Eight winter days: outdoor temperature, sun, internal gains, ventilation."""
    rng = np.random.default_rng(seed)
    hh = (np.arange(n) / 4) % 24
    day = np.arange(n) // 96
    To = 3 + 3 * np.sin(2 * np.pi * (hh - 9) / 24) + np.repeat(rng.normal(0, 2, day.max() + 1), 96)[:n]
    S = np.maximum(0, np.sin(np.pi * (hh - 8.5) / 8)) * ((hh > 8.5) & (hh < 16.5)) * np.repeat(rng.uniform(150, 900, day.max() + 1), 96)[:n]
    return {"T_o": To, "S": S, "I": 350 + 150 * ((hh > 17) & (hh < 23)), "Qv": np.full(n, 80.0)}, hh


def run(verbose=True):
    # huis_voorbeeld.yaml sits at the package root in the flat layout (git repo / zip v2); older zips kept it in tests/
    huis_pad = os.path.join(os.path.dirname(HERE), "huis_voorbeeld.yaml")
    if not os.path.exists(huis_pad):
        huis_pad = os.path.join(HERE, "huis_voorbeeld.yaml")
    h = hd.load_house(huis_pad, engine_zones())
    info = mc.configure({"zones": h["rooms"], "attic": bool(h["attic_sensors"])})
    assert info == {"zones": 5, "uncontrolled": 2, "floors": 3, "neighbours": 5, "vertical": 6}, info
    assert mc.ZONES[mc.NC:] == ["top_floor_office", "bathroom"] and not mc.ATTIC
    assert list(mc.TOP) == [False] * 5 + [True, False]          # only office resident is under the roof
    kinds = {k for _, _, _, k in mc.network_edges(mc.default_params())}
    assert "dak" in kinds and "vloer/plafond" in kinds and "plafond" not in kinds
    n = 8 * 96
    d, hh = weather(n)
    d["T_att"] = d["T_o"].copy()                                  # no attic: the roof sees outdoor air
    pt = mc.default_params()                                      # 'true' house
    pt["Cz"] = pt["Cz"] * np.array([1.3, 1.0, 0.8, 1.1, 0.9, 1.6, 0.7])
    pt["k_env"] = pt["k_env"] * 0.85
    pt["Hc"] = pt["Hc"] * 1.4
    pt["Kv"] = pt["Kv"] * 1.5
    plant = dict(mc.DEFAULT_PLANT, stooklijn=[2, 1.0, -0.2], leak=0.15)
    assert len(plant["UA"]) == mc.NC
    sp = np.tile([21.0, 20.5, 18.5, 20.0, 19.0], (n, 1)) - 2.0 * ((hh < 7) | (hh >= 23))[:, None]
    x0 = np.array([20.5, 20, 18.5, 19.5, 19, 17.5, 19.5, 19.5, 18.5, 17.0])
    rt = mc.simulate(mc.build_system(pt), pt, plant, x0, np.zeros(mc.NZ), d, sp, np.full(n, 40.0))
    assert rt["Q"].shape == (n, mc.NC) and rt["T"].shape == (n + 1, mc.NX)
    rng = np.random.default_rng(1)
    d["Tz"] = rt["T"][:-1, :mc.NZ] + 0.03 * rng.standard_normal((n, mc.NZ))
    d["Tz"][100:130, 5] = np.nan                                  # an uncontrolled sensor drops out for a while
    d["Qrad"], d["sp"], d["sup_sp"] = rt["Q"], sp, np.full(n, 40.0)
    train = {k: v[:6 * 96] for k, v in d.items()}
    val = {k: v[6 * 96 - 1:] for k, v in d.items()}
    prior_sc = mc.score(mc.default_params(), val)
    p_fit, _ = mc.fit_building(train, iters=15)
    sc = mc.score(p_fit, val)
    vst = mc.make_segments(len(val["T_o"]) - 1, 96, 24, ~np.isnan(val["Tz"][:, :mc.NC]).any(axis=1))
    cl = mc.closed_loop_score(p_fit, plant, val, vst)
    if verbose:
        print("prior  6h rmse per room:", np.round(prior_sc["rmse_6h"], 2))
        print("fitted 6h rmse per room:", np.round(sc["rmse_6h"], 2), "closed loop", round(cl, 3))
        print("Kv true/fit", round(float(pt["Kv"][0]), 1), round(float(p_fit["Kv"][0]), 1),
              " Hc true/fit", round(float(pt["Hc"][0]), 1), round(float(p_fit["Hc"][0]), 1))
    # open loop starts each 24 h segment with the mass nodes guessed from the room temperatures, which is
    # what limits the 6 h error here; closed loop (what MPC uses) is much tighter
    assert max(sc["rmse_6h"]) < 0.5 and cl < 0.15
    assert all(a < b for a, b in zip(sc["rmse_6h"], prior_sc["rmse_6h"]))
    assert max(sc["rmse_6h"][mc.NC:]) < max(prior_sc["rmse_6h"][mc.NC:])
    # Kalman filter and optimiser with the new sizes
    est = mc.Estimator(p_fit)
    y = d["Tz"][0].copy()
    y[6] = np.nan
    est.init(y)
    for k in range(8):
        known, hv = mc.zone_heat_inputs(p_fit, d["S"][k], d["I"][k], d["Qv"][k], est.T[:mc.NZ])
        q = mc.pad_q(d["Qrad"][k]) + known + hv * (d["T_o"][k] - est.T[:mc.NZ])
        est.step(d["T_o"][k], d["T_att"][k], q, d["Tz"][k])
    N = 144
    inp = {k: d[k][:N] for k in ("T_o", "T_att", "S", "I", "Qv")}
    w = dict(mc.DEFAULT_WEIGHTS)
    pref, lower, upper = mc.comfort_band(sp[:N], w["band"], np.full(N, 19.0), np.full(N, 25.0))
    ctx = {"pref": pref, "lower": lower, "upper": upper, "price_eff": np.full(N, 0.25)}
    o = mc.optimise((est.Ad, est.Bd), p_fit, plant, est.T, est.d, inp, sp[:N], np.full(N, 40.0), ctx, sup_limits=(28, 50))
    assert o["sp"].shape == (N, mc.NC) and o["res"]["T"].shape == (N + 1, mc.NX)
    # parameters carried over from the old 5-zone model by room id and floor level
    old = {"Cz": [1.0e6, 1.1e6, 1.2e6, 1.3e6, 1.4e6], "Cm": [3e7, 2e7], "g": [0.3, 0.25, 0.17, 0.11, 0.17]}
    pm = mc.params_from_json(old, ["living", "kitchen", "bedroom", "study", "guest"], [0, 1])
    assert list(pm["Cz"][:5]) == old["Cz"] and pm["Cm"][0] == 3e7 and pm["Cm"][1] == 2e7
    assert abs(pm["g"].sum() - sum(old["g"])) < 1e-9
    return {"house": h, "p_fit": p_fit, "p_true": pt, "data": d, "plant": plant, "score": sc, "prior": prior_sc,
            "closed_loop": cl, "opt": o}


if __name__ == "__main__":
    run()
    print("ok")
