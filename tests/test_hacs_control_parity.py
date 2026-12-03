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


crit = __import__("importlib").import_module("custom_components.mpc_heating.criteria")
fan_mod = __import__("importlib").import_module("custom_components.mpc_heating.fan")
bl_mod = __import__("importlib").import_module("custom_components.mpc_heating.blinds")


def test_criteria_profiles_eigen_and_night():
    house_mod.build_house(CFG)
    st = {"select.p": "Comfort", "select.a": "Ruim", "select.c": "I", "switch.n": "on",
          "time.s": "23:00:00", "time.e": "07:00:00"}
    nums = {"number.nm": 17.5, "number.wc": 9.0, "number.b": 0.4}
    ents = {"profile": "select.p", "air": "select.a", "comfort_class": "select.c", "night": "switch.n",
            "night_start": "time.s", "night_end": "time.e", "night_min": "number.nm", "w_comfort": "number.wc", "band": "number.b"}
    cr = crit.criteria(mc, st.get, nums.get, ents)
    assert cr["profile"] == "Comfort" and cr["w"]["band"] == mc.PROFILES["Comfort"]["band"]
    assert cr["co2_target"] == 800 and cr["cls"] == "I" and cr["night_min"] == 17.5
    st["select.p"] = "Eigen"
    cr = crit.criteria(mc, st.get, nums.get, ents)
    assert cr["w"]["w_under"] == 9.0 and cr["w"]["band"] == 0.4
    grid = np.arange(NOW, NOW + 96 * 900, 900.0)
    m = crit.night_mask(grid, cr)
    assert m is not None and 0 < m.sum() < 96


def test_profile_changes_the_plan_and_fan_blinds_are_planned():
    house = house_mod.build_house(CFG)
    plan.build_model(house)
    n = 48
    grid = np.arange(NOW, NOW + n * 900, 900.0)
    inp = {"T_o": np.full(n, 22.0), "T_att": np.full(n, 22.0), "S": np.full(n, 600.0), "I": np.full(n, 300.0),
           "Qv": np.full(n, 60.0), "Iz": np.zeros((n, mc.NZ)), "price": np.full(n, 0.25)}
    sp = [20.0, 19.0]
    res = {}
    for prof in ("Comfort", "Zuinig"):
        cr = crit.criteria(mc, {"p": prof}.get, lambda e: None, {"profile": "p"})
        trm = np.full(n, 10.0)
        ctx = crit.build_ctx(mc, grid, np.tile(sp, (n, 1)), inp, inp["price"], cr, trm)
        ctx["co2"] = fan_mod.co2_model({}, 900.0, np.full(n, 30000.0))
        ctx["fan"] = fan_mod.fan_model({"levels": [20, 50, 100]}, grid, ctx["co2"], cr["co2_target"])
        ctx["blind"] = bl_mod.blind_model({"levels": [0, 50, 100]}, grid, inp["T_o"], 0)
        out = plan.run_shadow_plan(house, 3.0, 1.0, [20.0, 19.0], sp, 22.0, 22.0, horizon_h=12, inp=inp,
                                   grid=grid, ctx=ctx, weights=cr["w"])
        res[prof] = out["plan"]
        assert out["plan"]["optimised"] and out["plan"].get("fan") is not None and out["plan"].get("blind") is not None
    assert res["Comfort"]["terms"] != res["Zuinig"]["terms"]


hf = __import__("importlib").import_module("custom_components.mpc_heating.heatflows")


def test_zone_temp_fallback_chain_and_wall_fit():
    room = {"id": "kitchen", "name": "kitchen", "controlled": True, "climate": "climate.k", "sensor": "sensor.k_ref"}
    st = {("climate.k", "current_temperature"): 20.4}
    get = lambda e, a=None: st.get((e, a))
    assert hf.zone_temp(room, get, 5.0) == (20.4, "primary", 0.0)
    st = {("sensor.k_ref", None): 20.1}
    assert hf.zone_temp(room, get, 5.0)[1] == "fallback"
    st = {("sensor.box", None): 26.0}
    t, src, err = hf.zone_temp(room, get, 5.0, {"wall": ["sensor.box", 19.457, 0.0902, -0.0604]})
    assert src == "wall model" and abs(t - (19.457 + 0.0902 * 26 - 0.0604 * 5)) < 1e-9
    rng = np.random.default_rng(0)
    box, to = rng.uniform(20, 30, 500), rng.uniform(-5, 15, 500)
    fit = hf.fit_wall(10 + 0.4 * box - 0.05 * to + rng.normal(0, 0.1, 500), box, to)
    assert abs(fit["b"] - 0.4) < 0.02 and fit["rmse"] < 0.15


def test_heatflows_on_the_model_balance():
    house = house_mod.build_house(CFG)
    p, plant = plan.build_model(house)
    out = hf.compute(mc, p, house["rooms"], {r["id"]: 20.0 for r in house["rooms"]}, 5.0, qv=100.0,
                     gains={"heating": 2000.0, "electric": 300.0, "solar": 0.0, "people": 140.0},
                     sources={"woonkamer": ("primary", 0.0)})
    assert out["walls"] > 0 and out["vent"] > 0 and out["losses"] > out["walls"]
    assert abs(out["storage"] - (2440.0 - out["losses"])) < 0.5
    worst, attrs = hf.data_quality({"a": ("primary", 0.0), "b": ("wall model", 0.6)})
    assert worst == "wall model" and attrs["degraded_zones"] == ["b"]


cool = __import__("importlib").import_module("custom_components.mpc_heating.cooling")


def test_cooling_hand_modes_notes_and_fans():
    cfg = dict(cool.COOL_DEFAULTS, climate="climate.hp", _zone_ids=["a", "b"], _summer=False)
    d = cool.cooling_decision(cfg, now=NOW, Tz=[24.0, 22.0], upper=[24.5, 24.5], dp=12.0, cv_mode="Verwarmen")
    assert d["hand_heat"] and not d["active"] and d["hvac"] == "heat"
    d = cool.cooling_decision(cfg, now=NOW, Tz=[24.0, 22.0], upper=[24.5, 24.5], dp=12.0, cv_mode="Uit")
    assert d["active"] and d["hvac"] == "off" and d["notes"][0][0] == "uit"
    d = cool.cooling_decision(cfg, now=NOW, Tz=[24.5, 22.0], upper=[24.5, 24.5], dp=12.0, cv_mode="Koelen")
    assert d["active"] and d["running"] and any(k == "koelenwinter" for k, _ in d["notes"])
    d = cool.cooling_decision(dict(cfg, _summer=True), now=NOW, Tz=[24.5, 22.0], upper=[24.5, 24.5], dp=19.0,
                              running=True, on_t=NOW - 3600)
    assert not d["running"] and any(k == "dewpoint" for k, _ in d["notes"])
    assert cool.sub_dew_allowed(True, False) == (True, None)          # no fans entity configured
    assert cool.sub_dew_allowed(True, "off") == (False, False)
    assert cool.sub_dew_allowed(True, "12.0") == (True, True)
    assert cool.merge_cooling({"work_mode": "select.wm"}) is not None


def test_gate_veto_not_fooled_by_the_night_window():
    eng = _eng()
    n = 8
    sp = np.array([20.0, 19.0])
    ctx = {"pref": np.tile([17.0, 17.0], (n, 1)),            # night: pref drops to 'niet kouder dan'
           "lower": np.tile([17.0, 17.0], (n, 1)), "warm": np.tile(sp - 0.15 + 1.0, (n, 1)),
           "night": np.ones(n, bool)}
    assert eng._gate_veto({"ctx": ctx}, [19.9, 18.9], {}, {"S": np.zeros(n)}) is None
    assert "boven de voorkeur" in eng._gate_veto({"ctx": ctx}, [20.7, 19.7], {}, {"S": np.zeros(n)})
