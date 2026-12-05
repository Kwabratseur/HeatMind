"""Learning modes (AppDaemon mpc_learn): sessions, auto-learning with a daily budget, slack-scaled
excitation inside the comfort band, thermostat probes, the master offset sweep and the learned
master margin, plus the mpc.json learning block.

Run:  python3 tests/test_hacs_learning.py   (needs numpy)
"""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_hacs_ring_week import _import  # noqa: E402

engine = _import("engine")
learn = __import__("importlib").import_module("moprecont.learn")
plan = __import__("importlib").import_module("moprecont.plan")
house_mod = __import__("importlib").import_module("moprecont.house")
mc = plan.mc

CFG = {"rooms": [{"name": "Woonkamer", "floor": 0, "controlled": True, "climate": "climate.wk"},
                 {"name": "Slaapkamer", "floor": 1, "controlled": True, "climate": "climate.sk"}]}
NOW = 1_796_000_400


def _plan(band=1.5):
    house = house_mod.build_house(CFG)
    p, plant = plan.build_model(house)
    n = 48
    grid = np.arange(NOW, NOW + n * 900, 900.0)
    inp = {"T_o": np.full(n, 5.0), "T_att": np.full(n, 5.0), "S": np.zeros(n), "I": np.full(n, 300.0),
           "Qv": np.full(n, 60.0), "Iz": np.zeros((n, mc.NZ)), "price": np.full(n, 0.25)}
    est = mc.Estimator(p)
    est.init(np.array([20.0, 19.0]))
    ctx = plan.build_ctx(n, [20.0, 19.0], band=band, price=inp["price"])
    sp = np.tile([20.0, 19.0], (n, 1))
    sup = np.full(n, 35.0)
    res, terms = mc.evaluate_plan((est.Ad, est.Bd), p, plant, est.T, est.d, inp, sp, sup, ctx)
    opt = {"sp": sp, "sup": sup, "res": res, "terms": terms, "optimised": True}
    return opt, ctx, grid, inp, est, p, plant


def _apply(track, auto=None, active=True, fixed=(False, False), **kw):
    opt, ctx, grid, inp, est, p, plant = _plan()
    out = learn.apply(mc, opt, ctx, grid, inp, np.array(fixed), inp["price"], sysd=(est.Ad, est.Bd), p=p,
                      plant=plant, x0=est.T, d0=est.d, track=track,
                      auto_cfg=auto or {"on": False}, active=active, now=NOW + 3600, **kw)
    return opt, ctx, out


def test_nothing_without_session_or_auto():
    opt, _ctx, (new, info, moff) = _apply({})
    assert new is opt and info is None and moff is None


def test_waits_in_shadow_mode():
    _opt, _ctx, (new, info, _m) = _apply({"learn": learn.start_session(3, NOW)}, active=False)
    assert info["state"] == "wacht"


def test_session_varies_supply_and_setpoints_inside_the_band():
    track = {"learn": learn.start_session(3, NOW)}
    opt, ctx, (new, info, moff) = _apply(track, has_master=True)
    assert info["state"] == "actief"
    assert not np.allclose(new["sup"], opt["sup"])                  # supply excitation (-4/0/+4 K)
    assert set(np.round(np.unique(new["sup"] - opt["sup"]), 1)) <= {-4.0, 0.0, 4.0}
    sp = np.asarray(new["sp"])
    assert (sp >= ctx["lower"] + mc.THERMOSTAT_OFFSET - 1e-9).all()
    assert track["learn"]["steps"] == 1
    assert moff in learn.MASTER_LEVELS                           # master sweep until x90 is known
    _o, _c, (_n, _i, moff2) = _apply({"learn": learn.start_session(3, NOW)}, has_master=True,
                                     master_gate={"x50": 0.2, "x90": 0.6})
    assert moff2 is None


def test_fixed_zone_is_left_alone():
    track = {"learn": learn.start_session(3, NOW)}
    opt, _ctx, (new, _info, _m) = _apply(track, fixed=(True, False), supply_control=False)
    assert np.allclose(np.asarray(new["sp"])[:, 0], opt["sp"][:, 0])
    assert np.allclose(new["sup"], opt["sup"])                     # no supply control configured


def test_auto_learning_budget_pauses():
    track = {}
    _o, _c, (_n, info, _m) = _apply(track, auto={"on": True, "scale": 0.25, "budget": 0.15})
    assert info["state"] == "auto" and track["learn_auto"]["steps"] == 1
    track["learn_auto"]["cost_eur"] = 0.2
    _o, _c, (new, info, _m) = _apply(track, auto={"on": True, "scale": 0.25, "budget": 0.15})
    assert info["state"] == "pauze" and "dagbudget" in info["text"]


def test_session_end_keeps_history():
    track = {"learn": learn.start_session(0.5, NOW)}
    assert not learn.session_expired(track, NOW + 3600)
    assert learn.session_expired(track, NOW + 13 * 3600)
    rec = learn.finish_session(track, "periode voorbij", NOW + 13 * 3600)
    assert rec["why"] == "periode voorbij" and "learn" not in track
    assert track["learn_history"][-1]["days"] == 0.5


def test_probe_zones_from_the_fit():
    fl = {"plant_info": {"th_offset_n": [55, 12]}}
    assert learn.probe_zones(fl, [False, False], 2) == {1}
    assert learn.probe_zones(fl, [False, True], 2) == set()
    assert learn.probe_zones({}, [False, False], 2) == {0, 1}


def test_master_margin_from_release_curve():
    assert learn.master_margin(None, 0.8) == 0.8
    assert learn.master_margin({"x90": 0.2}) == 0.8
    assert learn.master_margin({"x90": 1.1}) == 1.4


def test_payload_shape_for_the_dashboard():
    track = {"learn": learn.start_session(3, NOW), "master_gate": {"x50": 0.2, "x90": 0.6},
             "fit_last": {"plant_info": {"th_offset_n": [50, 20]}}, "learn_hist": [{"t": 1}]}
    out = learn.payload(track, {"state": "actief"}, {"on": True, "scale": 0.25, "budget": 0.15}, True,
                        {"th_offset": [0.1, 0.2]}, "2026-12-01T03:20")
    assert out["active"] and out["days"] == 3 and out["prev_model"] == "2026-12-01T03:20"
    assert out["th_offset_n"] == [50, 20] and out["master_gate"]["x90"] == 0.6
    assert out["auto"]["active"] is False                       # a session suspends auto-learning


def test_engine_learn_commands():
    import asyncio

    class _Store:
        async def async_save(self, d):
            self.saved = d

    eng = engine.ShadowEngine.__new__(engine.ShadowEngine)
    eng._track, eng._act, eng._p, eng._plant, eng.last_fit = {}, {}, None, {}, None
    eng._prev_model, eng._dirty, eng._refit_pending, eng.store = None, False, None, _Store()
    eng._states = None
    eng._st = lambda e: None
    asyncio.run(eng.learn_command("learn_on", 2))
    assert eng._track["learn"]["days"] == 2 and eng._track["last_command"]["cmd"] == "learn_on"
    asyncio.run(eng.learn_command("learn_off"))
    assert "learn" not in eng._track and eng._refit_pending == "na leermodus"
    assert eng._track["learn_history"][-1]["why"] == "handmatig gestopt"


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)


def test_week_pattern_follows_last_week():
    eng = engine.ShadowEngine.__new__(engine.ShadowEngine)
    eng._act = {}
    t0 = 1_796_000_400.0
    for k in range(4 * 24 * 8):                       # 8 days: 21 °C 07-22 h, 18 °C otherwise
        t = t0 + k * 900
        h = (k // 4) % 24
        eng._record_pattern("kitchen", 21.0 if 7 <= h < 22 else 18.0, now=t)
    now = t0 + 8 * 86400 + 8 * 3600                    # 08:00 + 8 days -> last week 08:00
    assert eng._week_pattern("kitchen", now=now) == 21.0
    assert eng._week_pattern("kitchen", now=now + 15 * 3600) == 18.0
    eng._act["overrides"] = {"kitchen": {"value": 25}}
    n = len(eng._act["pref_hist"]["kitchen"])
    eng._record_pattern("kitchen", 25.0, now=now + 86400)
    assert len(eng._act["pref_hist"]["kitchen"]) == n  # a manual change does not count for next week
