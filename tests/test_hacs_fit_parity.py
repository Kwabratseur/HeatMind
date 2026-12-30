"""Fit parity (AppDaemon fit_model): the fit dataset from the week dataset, the heat-pump /
thermostat / sun / building / emitter fit with accept-reject, keeping direct measurements on a
rejection, persistence of the plant, and the internal-gains plausibility guard.

Run:  python3 tests/test_hacs_fit_parity.py   (needs numpy)
"""
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from test_hacs_ring_week import _import  # noqa: E402

engine = _import("engine")
fitdata = __import__("importlib").import_module("moprecont.fitdata")
fitpipe = __import__("importlib").import_module("moprecont.fitpipe")
plan = __import__("importlib").import_module("moprecont.plan")
house_mod = __import__("importlib").import_module("moprecont.house")
health = __import__("importlib").import_module("moprecont.health")
mc = plan.mc

CFG = {"t_out": "sensor.t_out", "hp_capacity_kw": "sensor.hp_kw", "hp_power": "sensor.hp_w",
       "hp_outlet": "sensor.outlet", "hp_compressor": "sensor.comp", "supply_setpoint": "number.sup",
       "internal_gains": ["sensor.ig"], "master": "climate.master",
       "rooms": [{"name": "Woonkamer", "floor": 0, "controlled": True, "climate": "climate.wk"},
                 {"name": "Slaapkamer", "floor": 1, "controlled": True, "climate": "climate.sk"},
                 {"name": "Zolder", "floor": 1, "controlled": False, "sensor": "sensor.zolder"}]}
END = 1_796_000_400


def _synthetic_week(days=8, seed=1):
    """A week dataset (week.py keys) simulated with the core model: thermostats hold their setpoint,
    the heat pump delivers what the emitters ask with a known stooklijn."""
    house = house_mod.build_house(CFG)
    p, plant = plan.build_model(house)
    rng = np.random.default_rng(seed)
    n = days * 96
    grid = np.arange(END - n * 900, END, 900.0)
    h = (grid % 86400) / 3600
    T_o = 5 + 4 * np.sin(2 * np.pi * (h - 9) / 24) + rng.normal(0, 0.2, n)
    S = np.maximum(0, 800 * np.sin(np.pi * (h - 7) / 10)) * (h > 7) * (h < 17)
    inp = {"T_o": T_o, "T_att": T_o, "S": S, "I": np.full(n, 300.0), "Qv": np.full(n, 60.0)}
    sp = np.column_stack([np.where((h > 7) & (h < 22), 20.5, 18.0), np.where(h < 7, 18.5, 17.0)])
    sup = np.where(h < 12, 34.0, 38.0)
    true_plant = dict(plant, stooklijn=[2.0, 1.0, -0.3])
    sysd = mc.build_system(p)
    x0 = np.full(mc.NX, 19.0)
    res = mc.simulate(sysd, p, true_plant, x0, np.zeros(mc.NZ), inp, sp, sup)
    T = res["T"][1:, :mc.NZ] + rng.normal(0, 0.05, (n, mc.NZ))
    Q = res["Q"]
    on = Q.sum(axis=1) > 50
    w = {"grid": grid, "T_o": T_o, "S": S, "I": np.full(n, 300.0), "Qv": np.full(n, 60.0),
         "Qhp": Q.sum(axis=1), "P": Q.sum(axis=1) / 3.5, "sup_sp": sup,
         "outlet": res["Tw"], "comp": np.where(on, 40.0, 0.0), "dhw": np.zeros(n),
         "master": np.full(n, 20.0), "master_T": T[:, 0],
         # the master releases the heat pump with a logistic curve around 0.3 K below its setpoint
         "master_on": (rng.random(n) < 1 / (1 + np.exp(-4 * (20.0 - T[:, 0] - 0.3)))).astype(float)}
    for i, z in enumerate(house["zones"]):
        w[f"{z['name']}|T"] = T[:, i]
        w[f"{z['name']}|sp"] = sp[:, i]
        w[f"{z['name']}|valve"] = (Q[:, i] > 50).astype(float)
    w["Zolder|T"] = T[:, 2]
    return w, house, p, plant


def test_fitdata_maps_the_week_to_the_appdaemon_dataset():
    w, house, p, plant = _synthetic_week()
    d = fitdata.build(w, CFG, house, mc, plant)
    n = len(w["grid"])
    assert d["Tz"].shape == (n, 3) and d["sp"].shape == (n, 2) and d["valve"].shape == (n, 2)
    for k in ("T_o", "T_att", "Qhp", "Pel", "dhw", "Tw_meas", "sup_sp", "S", "I", "Qv", "master_on"):
        assert len(d[k]) == n, k
    assert np.array_equal(d["T_att"], d["T_o"])            # no attic sensor: roof sees outdoor air
    assert np.isnan(d["Tw_meas"][w["comp"] == 0]).all()     # outlet only counts while the compressor runs
    assert d["heat_source"] == "thermal"
    assert set(d["avail"]) >= {"thermostaten", "buitentemperatuur", "warmtevermogen"}


def test_heat_source_follows_the_data_not_the_config():
    w, house, p, plant = _synthetic_week()
    assert fitdata.heat_source(CFG, w) == "thermal"
    w2 = {k: v for k, v in w.items() if k != "Qhp"}          # configured sensor renamed / never reported
    assert fitdata.heat_source(CFG, w2) == "electric"
    w3 = {k: v for k, v in w2.items() if k != "P"}
    assert fitdata.heat_source(CFG, w3) == "nominal"
    d = fitdata.build(w3, CFG, house, mc, plant)
    assert d["heat_source"] == "nominal" and not d["caps"]["hp_thermal"]
    assert d["Qhp"].sum() > 0                                 # valves x nominal output, not zero
    res = fitpipe.run(mc, d, p, dict(plant), fitdata.caps(CFG), CFG, {"fitted": True, "mismatch": 0})
    assert res["ok"] and "skipped" in res["pinfo"]           # no heat-pump fit on estimated heat


def test_fit_refuses_without_any_heat_input():
    w, house, p, plant = _synthetic_week()
    w = {k: v for k, v in w.items() if k not in ("Qhp", "P")}
    for z in house["zones"]:
        w[f"{z['name']}|valve"] = np.zeros(len(w["grid"]))
    d = fitdata.build(w, CFG, house, mc, plant)
    res = fitpipe.run(mc, d, p, dict(plant), fitdata.caps(CFG), CFG, {"fitted": True, "mismatch": 0})
    assert not res["ok"] and "geen thermostaat vroeg om warmte" in res["error"]


def test_dhw_detection_from_outlet_and_tank_rise():
    n = 8
    week = {"outlet": np.array([35, 35, 50, 50, 35, 35, 35, 35.0]), "sup_sp": np.full(n, 35.0),
            "comp": np.full(n, 40.0)}
    assert list(fitdata.dhw_series(week, {}, n)) == [0, 0, 1, 1, 0, 0, 0, 0]
    week = {"tank": np.array([40, 40, 42, 44, 44, 44, 44, 44.0])}      # +2 K per 15 min = 8 K/h
    assert list(fitdata.dhw_series(week, {}, n)) == [0, 0, 1, 1, 0, 0, 0, 0]
    week = {"dhw": np.array([0, 1, 1, 0, np.nan, 0, 0, 0])}             # binary fallback
    assert list(fitdata.dhw_series(week, {}, n)) == [0, 1, 1, 0, 0, 0, 0, 0]


def test_fit_pipeline_first_fit_is_accepted_and_learns_the_plant():
    w, house, p, plant = _synthetic_week()
    d = fitdata.build(w, CFG, house, mc, plant)
    res = fitpipe.run(mc, d, p, dict(plant), fitdata.caps(CFG), CFG, {"fitted": False, "mismatch": 0})
    assert res["ok"], res.get("error")
    assert res["accepted"]
    st = res["plant"]["stooklijn"]
    assert abs(st[0] - 2.0) < 0.5 and abs(st[2] + 0.3) < 0.1, st
    assert len(res["plant"]["th_offset"]) == mc.NC
    assert res["gate"] is not None and res["gate"]["x50"] is not None
    assert res["pinfo"]["usable"] > 30
    assert "overgenomen" in fitpipe.message(res)
    # a second fit against the fitted model must be clearly better to replace it
    res2 = fitpipe.run(mc, d, res["p_new"], res["plant"], fitdata.caps(CFG), CFG, {"fitted": True, "mismatch": 0})
    assert res2["ok"] and not res2["accepted"]
    assert "niet overgenomen" in fitpipe.message(res2)


def test_rejected_fit_keeps_thermostat_offsets_and_sun_ratio():
    cur = {"UA": [50.0, 40.0], "th_offset": [0.1, 0.2], "sol_ratio": 1.0}
    new = {"UA": [90.0, 90.0], "th_offset": [0.3, 0.4], "sol_ratio": 0.4, "sol_ratio_h": [0.4] * 24}
    out = fitpipe.kept_on_reject(cur, new, [0.33, None], 2, 0.15)
    assert out["UA"] == [50.0, 40.0]                       # the building/emitter part stays
    assert out["th_offset"] == [0.33, 0.2]                 # measured zone updated, unmeasured kept
    assert out["sol_ratio"] == 0.4 and len(out["sol_ratio_h"]) == 24


def test_plant_json_roundtrip_and_topology_change():
    plant = dict(mc.DEFAULT_PLANT, UA=[np.float64(55.0)] * mc.NC, eta=np.float64(0.41))
    js = fitpipe.plant_to_json(plant)
    assert isinstance(js["eta"], float) and isinstance(js["UA"][0], float)
    back = fitpipe.plant_from_json(js, mc.DEFAULT_PLANT, mc.NC)
    assert back["UA"] == [55.0] * mc.NC
    assert fitpipe.plant_from_json(dict(js, UA=[1.0] * (mc.NC + 1)), mc.DEFAULT_PLANT, mc.NC) is None


def test_internal_gains_guard_caps_and_warns():
    assert fitdata.internal_max({}) == 2000.0
    assert fitdata.internal_max({"internal_gains_max": 3500}) == 3500.0
    assert fitdata.cap_internal(9100.0, 2000.0) == 2000.0
    a = fitdata.cap_internal(np.array([500.0, 9000.0, np.nan, -20.0]), 2000.0)
    assert a[0] == 500.0 and a[1] == 2000.0 and np.isnan(a[2]) and a[3] == 0.0
    n = 96
    week = {"grid": np.arange(n) * 900.0, "I": np.full(n, 5000.0)}
    out = health.extra_checks({}, lambda e: None, week=week, now=n * 900.0)
    chk = [c for c in out if c.get("id") == "internal_gains"]
    assert chk and chk[0]["status"] == "warn"
    week["I"] = np.full(n, 450.0)
    out = health.extra_checks({}, lambda e: None, week=week, now=n * 900.0)
    assert [c for c in out if c.get("id") == "internal_gains"][0]["status"] == "ok"


class _Store:
    def __init__(self):
        self.saved = None

    async def async_save(self, d):
        self.saved = d


def _bare_engine(p, plant):
    eng = engine.ShadowEngine.__new__(engine.ShadowEngine)
    eng._p, eng._plant, eng._est, eng.last_fit = p, dict(plant), object(), None
    eng._track, eng._act, eng._prev_model, eng._dirty = {"fitted": True}, {}, None, False
    eng.store = _Store()
    return eng


def test_engine_applies_accept_and_reject_and_restores():
    import asyncio
    w, house, p, plant = _synthetic_week()
    d = fitdata.build(w, CFG, house, mc, plant)
    eng = _bare_engine(p, plant)
    res = fitpipe.run(mc, d, p, dict(plant), fitdata.caps(CFG), CFG, {"fitted": True, "mismatch": 0})
    res["accepted"] = True
    eng._fit_apply(res, "2026-12-03T03:00")
    assert eng._p is res["p_new"] and eng._est is None
    assert eng._prev_model and eng._prev_model["params"]
    assert eng._track["fit_last"]["accepted"] and eng._track["mismatch"] == 0
    assert eng._track["learn_hist"][-1]["x50"] is not None
    assert eng._track["param_history"]
    model = eng._model_block()
    assert model["restorable"] and model["plant_info"]["usable"] > 30
    # a rejected attempt counts a mismatch and keeps the building
    p_fit = eng._p
    res2 = dict(res, accepted=False, plant=dict(res["plant"], sol_ratio=0.5), th=[0.4, None])
    eng._fit_apply(res2, "2026-12-04T03:00")
    assert eng._p is p_fit and eng._track["mismatch"] == 1
    assert eng._plant["sol_ratio"] == 0.5 and eng._plant["th_offset"][0] == 0.4
    # restore goes back to the model before the accepted fit, and is persisted
    out = asyncio.run(eng.restore_model())
    assert out["ok"] and eng._p is not p_fit
    assert eng.store.saved["prev_model"]["params"]           # a second restore can undo it
    assert "plant" in eng.store.saved


def test_health_writes_week_learning_and_overrides():
    now = 1_796_000_400.0
    ev = [{"t": now - 3600 * i, "text": "handmatige wijziging kitchen: 20 °C"} for i in range(7)]
    out = health.extra_checks({"master": "climate.m"}, lambda e, attribute=None: None, week=None, now=now,
                              wrote={"wrote": True, "supply": 33.0, "supply_writable": False},
                              events=ev, act={"master_writes": {"n": 30}},
                              track={"learn_auto": {"day": int(now // 86400), "steps": 4, "cost_eur": 0.02}})
    ids = {c["id"]: c for c in out}
    assert ids["writes"]["status"] == "warn" and "supply" in ids["writes"]["detail"]
    assert ids["week"]["status"] == "info"
    assert ids["learning"]["status"] == "ok"
    assert ids["overrides"]["status"] == "warn"
    assert ids["master_writes"]["status"] == "warn"
    n = 4 * 96
    wk = {"grid": now - 900 * np.arange(n)[::-1], "T_o": np.where(np.arange(n) > n - 200, 5.0, np.nan)}
    out = health.extra_checks({}, lambda e, attribute=None: None, week=wk, now=now)
    assert {c["id"] for c in out} >= {"recorder"}


def test_tank_profile_and_forecast_reload_cycle():
    dhw = sys.modules.get("moprecont.dhw") or __import__("importlib").import_module("moprecont.dhw")
    n = 8 * 96
    g = 1_796_000_400.0 - 900 * np.arange(n)[::-1]
    T = np.empty(n); frac = np.zeros(n); t = 50.0; load = False
    for i in range(n):
        if not load and t < 45:
            load = True
        if load:
            t = min(50.0, t + 3.0); frac[i] = 1.0
            load = t < 50.0
        else:
            t -= 0.2
        T[i] = t
    prof = dhw.tank_profile({"grid": g, "tank": T, "dhw_frac": frac, "tank_sp": np.full(n, 50.0)})
    assert abs(prof["rise"] - 3.0) < 0.6 and abs(prof["drop"][3] - 0.2) < 0.05 and 3 < prof["hyst"] < 7
    pred = dhw.tank_forecast(np.arange(96) * 900.0 + g[-1], 48.0, np.full(96, 50.0), prof)
    assert len(pred) == 96 and min(pred) > 40 and max(pred) <= 50.0
    assert any(b > a for a, b in zip(pred, pred[1:]))          # it reloads


def test_no_window_sensor_uses_pv_as_sun_input():
    # regression: without solar_gain the fit saw S = 0, so g stayed at the equal prior (1/NZ per
    # room) and the sun-per-PV ratio was pinned at 0.05, hiding the sun from the plan
    w, house, p, plant = _synthetic_week()
    w["solcast"] = w.pop("S")
    d = fitdata.build(w, CFG, house, mc, plant)
    assert d.get("S_proxy") and np.allclose(d["S"], np.nan_to_num(w["solcast"]))
    w2, *_ = _synthetic_week()
    w2["solcast"] = w2["S"] * 3
    d2 = fitdata.build(w2, CFG, house, mc, plant)
    assert not d2.get("S_proxy")                        # a real window sensor is used as before

if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)


