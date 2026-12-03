"""Control parity with AppDaemon: compressor cycles, gate veto, persistent disturbance, warm start.

Run:  python3 tests/test_hacs_control_parity.py   (needs numpy)
"""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_hacs_ring_week import _import  # noqa: E402

engine = _import("engine")
cyc = __import__("importlib").import_module("custom_components.mpc_heating.cycles")
plan = sys.modules["custom_components.mpc_heating.plan"]
house_mod = sys.modules["custom_components.mpc_heating.house"]
mc = plan.mc
CFG = {"rooms": [{"name": "Woonkamer", "floor": 0, "controlled": True, "climate": "climate.wk"},
                 {"name": "Slaapkamer", "floor": 1, "controlled": True, "climate": "climate.sk"}]}
NOW = 1_796_000_400.0


def test_cycles_count_starts_short_runs_and_mpc_share():
    rows = []
    t0 = NOW - 4 * 86400
    for d in range(4):
        for k in range(6):                       # 6 starts per day, the first one short (5 min)
            ts = t0 + d * 86400 + k * 3 * 3600
            rows += [(ts, 40.0), (ts + (300 if k == 0 else 3600), 0.0)]
    share = {}
    from datetime import datetime
    for d in range(4):
        share[datetime.fromtimestamp(t0 + d * 86400 + 3600).date().isoformat()] = [90, 96] if d % 2 else [0, 96]
    out = cyc.compute(rows, "Hz", share, NOW)
    assert out["days"] and all(x["starts"] == 6 and x["short"] == 1 for x in out["days"])
    assert out["mpc_avg"] == 6 and out["normal_avg"] == 6
    assert cyc.threshold("W") == 300.0 and cyc.threshold("Hz") == 5.0


def _eng():
    eng = engine.ShadowEngine.__new__(engine.ShadowEngine)
    eng.house = house_mod.build_house(CFG)
    plan.build_model(eng.house)
    eng._act = {}
    return eng


def test_gate_veto_warm_house_hot_room_and_sun():
    eng = _eng()
    n = 8
    ctx = {"pref": np.tile([20.0, 19.0], (n, 1)), "lower": np.tile([19.0, 18.0], (n, 1)), "warm": np.tile([21.0, 20.0], (n, 1))}
    out = {"ctx": ctx}
    assert eng._gate_veto(out, [20.0, 19.0], {}, {"S": np.zeros(n)}) is None
    assert "boven de voorkeur" in eng._gate_veto(out, [20.8, 19.6], {}, {"S": np.zeros(n)})
    assert "te warm in Woonkamer" == eng._gate_veto(out, [21.6, 18.0], {}, {"S": np.zeros(n)})
    assert eng._gate_veto(out, [21.6, 17.2], {}, {"S": np.zeros(n)}) is None      # another room really cold
    assert "zon op de ramen" in eng._gate_veto(out, [20.0, 19.0], {}, {"S": np.full(n, 2000.0)})


def test_persistent_disturbance_and_warm_start():
    eng = _eng()
    ring = eng._act.setdefault("past_ring", {})
    ring["Woonkamer|d"] = [[NOW - k * 900, 200.0] for k in range(60)]
    ring["Slaapkamer|d"] = [[NOW - k * 900, -900.0] for k in range(60)]
    d = eng._persistent_disturbance(["Woonkamer", "Slaapkamer"], now=NOW)
    assert d[0] == 160.0 and d[1] == -400.0
    assert eng._persistent_disturbance(["Woonkamer"], now=NOW + 3 * 86400) is None
    eng._prev_dec = ({"shift": [1.0, 2.0, 3.0], "sup": [30.0, 32.0, 34.0], "zoff": [0.5, 0.0]}, NOW - 900)
    t_block = (NOW // 7200 + 1) * 7200
    eng._prev_dec = (eng._prev_dec[0], t_block - 900)
    sh = eng._shift_decisions(now=t_block)
    assert sh["shift"] == [2.0, 3.0, 3.0] and sh["zoff"] == [0.5, 0.0]
    assert eng._shift_decisions(now=t_block + 900)["shift"] == [1.0, 2.0, 3.0]
    assert eng._shift_decisions(now=t_block + 7200) is None


def test_plan_with_disturbance_and_warm_start_runs():
    house = house_mod.build_house(CFG)
    out = plan.run_shadow_plan(house, 3.0, 1.0, [20.0, 19.0], [20.0, 19.0], 5.0, 5.0, horizon_h=4,
                               d_slow=np.array([150.0, -50.0]), supply_control=False)
    assert out["plan"].get("optimised")
    assert np.allclose(np.asarray(out["plan"]["sup"]), np.asarray(out["plan"]["sup"])[0])   # no supply variation
    out2 = plan.run_shadow_plan(house, 3.0, 1.0, [20.0, 19.0], [20.0, 19.0], 5.0, 5.0, horizon_h=4,
                                est=out["est"], p=out["p"], plant=out["plant"], init=out["plan"]["decisions"])
    assert out2["plan"].get("optimised")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
