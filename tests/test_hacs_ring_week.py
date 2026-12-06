"""History parity (B1-B4, F1-F3): the 48 h ring, prediction stamps, tracking, the 8-day week
dataset and backfill, and what mpc.json carries from them.

Run:  python3 tests/test_hacs_ring_week.py   (needs numpy)
"""
import importlib
import os
import sys
import tempfile
import types

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PKG = os.path.join(ROOT, "custom_components", "mpc_heating")

STUBS = {
    "homeassistant/__init__.py": "",
    "homeassistant/core.py": "class HomeAssistant: pass\nclass ServiceCall: pass\ndef callback(f): return f\n",
    "homeassistant/config_entries.py": "class ConfigEntry: pass\n",
    "homeassistant/helpers/__init__.py": "",
    "homeassistant/helpers/storage.py": "class Store:\n    def __init__(self, *a): pass\n    async def async_load(self): return None\n    async def async_save(self, d): pass\n",
}


def _import(name):
    tmp = tempfile.mkdtemp()
    for rel, content in STUBS.items():
        path = os.path.join(tmp, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(content)
    for mod in [m for m in list(sys.modules) if m == "homeassistant" or m.startswith("homeassistant.")
                or m == "custom_components" or m.startswith("custom_components.")]:
        del sys.modules[mod]
    sys.path.insert(0, tmp)
    cc = types.ModuleType("custom_components")
    cc.__path__ = [os.path.join(ROOT, "custom_components")]
    pkg = types.ModuleType("custom_components.mpc_heating")
    pkg.__path__ = [PKG]
    sys.modules["custom_components"] = cc
    sys.modules["custom_components.mpc_heating"] = pkg
    try:
        return importlib.import_module(f"custom_components.mpc_heating.{name}")
    finally:
        sys.path.remove(tmp)


engine = _import("engine")
ring = __import__("importlib").import_module("moprecont.ring")
week = __import__("importlib").import_module("moprecont.week")
ens = __import__("importlib").import_module("moprecont.ensemble")
publish = importlib.import_module("custom_components.mpc_heating.publish")

NOW = 1_796_000_400          # a 15-min boundary


# ------------------------------------------------------------------ ring
def test_stamp_predictions_at_the_time_they_predict():
    r = {}
    T = np.array([[20.0 + 0.01 * k, 18.0] for k in range(30)])
    ring.stamp_predictions(r, ["living", "bath"], T, NOW, 4)
    assert r["living|pred1"] == [[NOW + 3600, 20.04]]
    assert r["living|pred6"] == [[NOW + 6 * 3600, 20.24]]
    assert r["bath|pred6"] == [[NOW + 6 * 3600, 18.0]]


def test_tracking_compares_prediction_with_measurement_at_that_time():
    r = {}
    for k in range(40):                            # 10 h of 15-min samples
        t = NOW + k * 900
        ring.append(r, "living|T", t, 20.0, now=t)
        ring.append(r, "bath|T", t, 18.0, now=t)
    # predictions for k=8.. made 1 h / 6 h earlier: living off by +0.3 K, bath by -0.6 K
    for k in range(8, 40):
        t = NOW + k * 900
        ring.append(r, "living|pred1", t, 20.3, now=NOW)
        ring.append(r, "bath|pred1", t, 17.4, now=NOW)
    for k in range(24, 40):
        ring.append(r, "living|pred6", NOW + k * 900, 21.0, now=NOW)
    tr = ring.tracking(r, ["living", "bath"], 1, NOW + 39 * 900)
    assert abs(tr["rmse_1h"][0] - 0.3) < 1e-6 and abs(tr["rmse_1h"][1] - 0.6) < 1e-6
    assert abs(tr["rmse_1h_mean"] - 0.3) < 1e-6           # controlled zones only
    assert abs(tr["rmse_1h_unc"] - 0.6) < 1e-6
    assert tr["rmse_1h_n"] == 32
    assert abs(tr["rmse_6h"][0] - 1.0) < 1e-6 and tr["rmse_6h"][1] is None
    # predictions in the future are not judged yet
    ring.append(r, "living|pred1", NOW + 50 * 900, 30.0, now=NOW)
    assert abs(ring.tracking(r, ["living", "bath"], 1, NOW + 39 * 900)["rmse_1h"][0] - 0.3) < 1e-6


def test_append_prunes_old_and_keeps_order():
    r = {}
    ring.append(r, "x", NOW, 1.0)
    ring.append(r, "x", NOW + 6 * 3600, 3.0, now=NOW)      # a +6 h prediction
    ring.append(r, "x", NOW + 3600, 2.0, now=NOW)          # out of order -> inserted
    assert [p[0] for p in r["x"]] == [NOW, NOW + 3600, NOW + 6 * 3600]
    ring.append(r, "x", NOW + 60 * 3600, 4.0)              # 60 h later: the first ones drop out
    assert r["x"][0][0] >= NOW + 10 * 3600


def test_merge_backfill_keeps_own_values():
    r = {"To": [[NOW - 900, 5.5]]}
    added = ring.merge_backfill(r, {"To": [(NOW - 1800, 4.0), (NOW - 900, 9.9), (NOW - 60 * 3600, 1.0)]}, NOW)
    assert added == 1
    assert r["To"] == [[NOW - 1800, 4.0], [NOW - 900, 5.5]]


# ------------------------------------------------------------------ week
CFG = {"t_out": "sensor.out", "hp_power": "sensor.p", "price": "sensor.price",
       "hp_outlet": "sensor.outlet", "dhw": "binary_sensor.dhw",
       "internal_gains": ["sensor.i1", "sensor.i2"], "hp_capacity_kw": "sensor.q",
       "extras": {"fan": {"entity": "fan.v"}}}
HOUSE = {"zones": [{"id": "living", "name": "living", "climate": "climate.living"}],
         "uncontrolled": [{"id": "bath", "name": "bath", "sensor": "sensor.bath"}], "rooms": []}


def _rows():
    rows = {}
    t0 = NOW - 8 * 86400
    ts = np.arange(t0, NOW, 900)
    rows["sensor.out"] = [(t, str(5 + np.sin(t / 86400 * 2 * np.pi)), {}) for t in ts]
    rows["sensor.p"] = [(t, "2000" if (t // 3600) % 6 == 0 else "500", {}) for t in ts]
    rows["sensor.q"] = [(t, "6.0" if (t // 3600) % 6 == 0 else "1.5", {}) for t in ts]
    rows["binary_sensor.dhw"] = [(t, "on" if (t // 3600) % 24 == 7 else "off", {}) for t in ts]
    rows["sensor.i1"] = [(t, "300", {}) for t in ts]
    rows["sensor.i2"] = [(t, "100", {}) for t in ts]
    rows["climate.living"] = [(t, "heat", {"current_temperature": 20.5, "temperature": 21.0}) for t in ts]
    rows["sensor.bath"] = [(t, "18.5", {}) for t in ts]
    rows["fan.v"] = [(t, "on", {"percentage": 40}) for t in ts]
    return rows


def test_build_week_series():
    w = week.build_week(_rows(), CFG, HOUSE, NOW)
    assert len(w["grid"]) == 8 * 96
    assert np.nanmax(w["I"]) == 400.0                     # both internal-gain sensors summed
    assert "sup" not in w                                 # no supply setpoint and no outlet rows
    assert np.nanmean(w["living|T"]) == 20.5 and np.nanmean(w["living|sp"]) == 21.0
    assert np.nanmax(w["dhw_P"]) == 500.0                 # 07:00 tap-water hour: heat pump at 500 W
    cop = w["cop"][np.isfinite(w["cop"])]
    assert len(cop) and np.allclose(cop, 3.0)
    assert np.nanmax(w["fan"]) == 40.0


def test_week_profile_uses_last_week_same_time():
    w = week.build_week(_rows(), CFG, HOUSE, NOW)
    grid = np.arange(NOW, NOW + 7 * 86400, 900, dtype=float)
    prof = week.week_profile(w, "dhw", grid, 0.0)
    hours = ((grid // 3600) % 24).astype(int)
    assert np.all(prof[hours == 7] == 1.0) and np.all(prof[hours == 12] == 0.0)
    assert np.all(week.week_profile(w, "nope", grid, 60.0) == 60.0)


def test_backfill_series_fills_ring_keys():
    w = week.build_week(_rows(), CFG, HOUSE, NOW)
    bf = week.backfill_series(w, NOW)
    assert {"To", "P", "fan", "living|T", "living|sp", "bath|T"} <= set(bf)
    assert len(bf["To"]) >= 190
    r = {}
    assert ring.merge_backfill(r, bf, NOW) > 0 and len(r["living|T"]) >= 190


# ------------------------------------------------------------------ engine cycle + mpc.json
class FakeState:
    def __init__(self, state, **attrs):
        self.state = state
        self.attributes = attrs


class FakeHass:
    def __init__(self, table):
        self.states = types.SimpleNamespace(get=table.get)

    def async_create_task(self, coro):
        coro.close()


class FakeEntry:
    entry_id = "TEST"

    def __init__(self, data):
        self.data = data
        self.options = {}


DATA = {
    "rooms": [
        {"name": "Living room", "floor": 0, "controlled": True, "climate": "climate.livingroom",
         "envelope": 14.8, "solar": 0.30, "internal": 0.32, "emitter": 80},
        {"name": "bathroom", "floor": 1, "controlled": False, "sensor": "sensor.bath_temp"},
    ],
    "house": {"floor_envelope": 2.9, "calibration": 1.47},
    "t_out": "sensor.t_out", "price": "sensor.price", "hp_power": "sensor.p",
    "hp_outlet": "sensor.outlet", "supply_setpoint": "number.sup",
}
TABLE = {
    "climate.livingroom": FakeState("heat", current_temperature=21.3, temperature=21.5),
    "sensor.bath_temp": FakeState("18.2"), "sensor.t_out": FakeState("5.4"),
    "sensor.price": FakeState("0.34"), "sensor.p": FakeState("900"),
    "sensor.outlet": FakeState("34.5"), "number.sup": FakeState("unavailable"),
}


def test_cycle_carries_kpi_model_and_base_series():
    eng = engine.ShadowEngine(FakeHass(TABLE), FakeEntry(DATA))
    s = eng.run_cycle()
    assert "error" not in s, s.get("error")
    k = s["kpi"]
    assert k["cost_plan"] is not None and k["kwh_base"] is not None and k["starts_base_day"] is not None
    assert "under_kh_plan" in k
    ser = s["series"]
    assert ser.get("T_base") and len(ser["T_base"][0]) == s["steps"]
    assert ser.get("P_base") and ser.get("Tw") and ser.get("cop") and ser.get("sup_base")
    assert ser.get("lower") and ser.get("upper")
    assert s["model"]["plant_info"]["h_model"] > 0
    # predictions stamped 1 h / 6 h ahead, for both rooms
    r = eng._act["past_ring"]
    t1 = r["Living room|pred1"][-1][0]
    assert r["bathroom|pred6"][-1][0] - t1 == 5 * 3600
    # derived ring values for this cycle
    cr = eng._cycle_ring
    assert "Living room|sp_plan" in cr and "Living room|sp_base" in cr and "P_plan" in cr


def test_cycle_carries_the_rc_network():
    import json
    eng = engine.ShadowEngine(FakeHass(TABLE), FakeEntry(DATA))
    s = eng.run_cycle()
    assert "error" not in s and "network_error" not in s, (s.get("error"), s.get("network_error"))
    N = s["network"]
    rooms = [n for n in N["nodes"] if not str(n["zid"]).startswith("mass")]
    masses = [n for n in N["nodes"] if str(n["zid"]).startswith("mass")]
    assert [n["name"] for n in rooms] == ["Living room", "bathroom"] and masses
    liv = rooms[0]
    assert liv["C"] > 0 and liv["tau_h"] > 0 and liv["controlled"]
    assert set(liv["inputs"]) >= {"radiator", "zon", "intern", "ventilatie", "constant (b)", "storing (Kalman)"}
    assert "radiator" not in rooms[1]["inputs"] and rooms[1]["measured"] == 18.2
    assert all(isinstance(e["flow"], int) for e in N["edges"]) and N["H_tr"] > 0
    assert len(N["flow_hist"]) == len(N["edges"]) and all(len(h) == 96 for h in N["flow_hist"])
    assert N["flow_hist"][0][-1] == N["edges"][0]["flow"]          # this cycle's flow is in the history
    assert N["history"] and N["perf"]["tau_h"] > 0
    json.dumps(N)                                                  # mpc.json-serialisable


def test_seven_day_ensemble_outlook():
    import json
    import time as _t
    data = {**DATA, "outlook_members": 8}
    eng = engine.ShadowEngine(FakeHass(TABLE), FakeEntry(data))
    s = eng.run_cycle()
    assert "error" not in s, s.get("error")
    t0 = _t.time()
    O = eng.run_outlook(engine.effective_config(eng.entry))
    took = _t.time() - t0
    assert "error" not in O, O
    assert O["n"] == 168 and len(O["P"]["p50"]) == 168 and O["members"] == 8
    assert all(a <= b <= c for a, b, c in zip(O["P"]["p10"], O["P"]["p50"], O["P"]["p90"]))
    assert 7 <= len(O["daily"]) <= 8 and {"p10", "p50", "p90", "cost", "heat_p50", "lead"} <= set(O["daily"][0])
    assert O["zones"][0]["name"] == "Living room" and len(O["zones"][0]["p10"]) == 168
    assert O["plan_h"] == 36
    c = O["cop"]                                                  # expected COP per hour (7-day view)
    assert c is not None and len(c["p50"]) == O["n"] and len(c["heating"]) == O["n"]
    assert all(1.3 <= v <= 8 for v in c["p50"]) and all(a <= b + 1e-9 for a, b in zip(c["p10"], c["p90"]))
    assert isinstance(O["autonomy"], dict) and "coast_curve" in O["autonomy"]
    assert len(O["island"]) == 7 and "coast_h_p50" in O["island"][0]
    assert set(O["sources"]["week_kwh_sd"]) == {"T_o", "zon", "internal", "model"}
    assert O["cold_snap"] is not None and O["pareto"] is not None
    # calibration state: today's forecasts are logged once per day
    st = eng._track["outlook_state"]
    assert st["outlook_made"]["date"] and st["outlook_log"]
    json.dumps(O)
    print(f"outlook with 8 members took {took:.1f} s")


def test_health_has_the_ported_checks():
    eng = engine.ShadowEngine(FakeHass(TABLE), FakeEntry(DATA))
    g = np.arange(NOW - 8 * 86400, NOW, 900.0)
    eng._week = {"grid": g, "Living room|T": np.where(np.arange(len(g)) % 3 == 0, np.nan, 20.0),
                 "T_o": np.full(len(g), 5.0)}
    eng._track["fit_val"] = {"rmse_6h": [0.4, 0.9]}
    s = eng.run_cycle()
    ids = {c["id"]: c for c in s["health"]["checks"]}
    assert {"availability", "fit_quality", "fit_uncontrolled", "plant", "tracking", "price_model"} <= set(ids), sorted(ids)
    assert ids["availability"]["status"] == "warn" and "Living room 67 %" in ids["availability"]["detail"]
    assert ids["fit_uncontrolled"]["status"] == "warn" and "prediction" not in ids
    assert "health_extra" not in ids


def test_outdoor_long_fills_days_from_the_daily_forecast():
    import datetime as dt
    fcm = importlib.import_module("moprecont.forecast")
    t0 = float(dt.datetime(2026, 12, 3, 22, 0).timestamp())
    grid = np.arange(t0, t0 + 7 * 86400, 900.0)
    hourly = [{"datetime": dt.datetime.fromtimestamp(t0 + h * 3600).isoformat(), "temperature": 7.0} for h in range(48)]
    daily = [{"datetime": dt.datetime(2026, 12, 3 + d, 12, 0).isoformat(), "temperature": 9.0, "templow": 3.0} for d in range(6)]
    T, beyond = fcm.outdoor_long(hourly, daily, grid, t_now=7.0)
    k48 = 48 * 4
    assert np.allclose(T[:k48 - 4], 7.0, atol=0.05)            # hourly forecast first
    day5 = [i for i, t in enumerate(grid) if dt.datetime.fromtimestamp(t).date() == dt.date(2026, 12, 6)]
    hrs = np.array([dt.datetime.fromtimestamp(grid[i]).hour for i in day5])
    v = T[day5]
    assert abs(v[hrs == 15].max() - 9.0) < 0.05 and abs(v[hrs == 3].min() - 3.0) < 0.2   # cosine, max at 15 h
    assert not beyond[: len(grid) - 2 * 96].any() and beyond[-1]   # daily covers until 8 Dec
    T2, b2 = fcm.outdoor_long(hourly, [], grid, t_now=7.0)
    assert b2[k48 + 8] and not b2[k48 - 8]                       # without daily: beyond the 48 h


def test_health_goals_prefix_and_outlook_messages():
    hm = importlib.import_module("moprecont.health")
    zones = [{"id": "bedroom", "name": "bedroom"}]
    states = {"number.mpc_heating_voorkeur_bedroom": "20.5", "select.p": "Eigen"}
    get = lambda e, attribute=None: states.get(e)
    summary = {"goals": {"profile": "Eigen", "entities": {"profile": "select.p",
                                                           "zone_pref_prefix": "number.mpc_heating_voorkeur_"}}}
    outl = {"T_o": {"no_forecast_h": 120}, "pv": {"no_solcast_h": 0}, "members": 40}
    chk = {c["id"]: c for c in hm.extra_checks({}, get, summary=summary, outlook=outl, zones=zones)}
    assert chk["goals"]["status"] == "ok", chk["goals"]
    assert "outlook_weather" in chk and "48 van de 168" in chk["outlook_weather"]["title"]
    assert "outlook_sun" not in chk and "solcast" not in chk["outlook_weather"]["advice"].lower()
    states.pop("number.mpc_heating_voorkeur_bedroom")
    chk = {c["id"]: c for c in hm.extra_checks({}, get, summary=summary, outlook=outl, zones=zones)}
    assert chk["goals"]["status"] == "info" and "voorkeur_bedroom" in chk["goals"]["detail"]


def test_calibration_learns_the_band_factor():
    import datetime as dt
    st = {}
    today = dt.date(2026, 12, 10)
    g = np.arange(dt.datetime(2026, 12, 2).timestamp(), dt.datetime(2026, 12, 10).timestamp(), 900.0)
    wk = {"grid": g, "P": np.full(len(g), 500.0), "dhw": np.zeros(len(g))}      # 12 kWh per day measured
    for k in range(2, 9):
        st.setdefault("outlook_log", {})[f"2026-12-0{k}"] = {"1": [9.0, 10.0, 11.0, ens.LOG_V]}   # forecast 10 +- 0.78 sd
    cal = ens.update_cal(st, wk, today)
    assert cal["n"]["1"] == 7 and cal["factor"]["1"] == 2.56      # errors of 2 kWh = 2.56 sd -> band x2.56
    assert cal["bias"]["1"] == 2.0


def test_append_ring_supply_falls_back_to_outlet_and_logs_extra():
    eng = engine.ShadowEngine(FakeHass(TABLE), FakeEntry(DATA))
    eng.set_states({k: types.SimpleNamespace(entity_id=k, state=v.state, attributes=v.attributes)
                    for k, v in TABLE.items()})
    eng.append_ring(now=NOW, extra={"applied": 1, "P_plan": 800.0})
    r = eng._act["past_ring"]
    assert r["sup"][-1] == [NOW, 34.5]                  # setpoint unavailable -> measured outlet
    assert r["applied"][-1] == [NOW, 1] and r["P_plan"][-1] == [NOW, 800.0]


def test_append_ring_logs_uncontrolled_room_temperature():
    # regression: rooms without a thermostat only got their temperature from the 6-hourly
    # recorder backfill, so the MPC page showed no measurement for hours
    eng = engine.ShadowEngine(FakeHass(TABLE), FakeEntry(DATA))
    eng.set_states({k: types.SimpleNamespace(entity_id=k, state=v.state, attributes=v.attributes)
                    for k, v in TABLE.items()})
    eng.append_ring(now=NOW)
    assert eng._act["past_ring"]["bathroom|T"][-1] == [NOW, 18.2]


def test_mpc_json_past_from_ring_and_now_values_shape():
    r = {}
    for k in range(192):
        t = NOW - (191 - k) * 900
        ring.append(r, "Living room|T", t, 21.0, now=t)
        ring.append(r, "Living room|sp_plan", t, 20.5, now=t)
        ring.append(r, "sup_plan", t, 33.0, now=t)
        ring.append(r, "applied", t, 1, now=t)
    data = {"plan": {"steps": 4, "measured": {"Living room": 21.0}, "setpoints": {"Living room": 21.5},
                     "kpi": {"cost_plan": 1.0, "cost_base": 2.0}, "model": {"fit_time": "x", "reason": "nacht"}},
            "live": {"t_out": 5.0, "hp_power_w": 900.0, "outlet": 34.5, "tank_c": 51.0, "tank_sp": 48.0,
                     "fan_pct": 20.0, "master_sp": 19.5,
                     "zones": {"living": {"name": "Living room", "t": 21.0, "sp": 21.5}}},
            "layout": [{"name": "Living room", "floor": 0, "controlled": True}]}
    j = publish.mpc_json_payload(data, {}, True, now=NOW, ring=r, track={"rmse_1h_mean": 0.2},
                                 events=[{"t": NOW, "text": "x"}])
    assert j["n_past"] == 192
    z = j["zones"][0]
    assert z["sp_plan_past"][-1] == 20.5 and z["T"][0] == 21.0
    assert j["past"]["sup_plan"][-1] == 33.0 and j["past"]["applied"][-1] is True
    assert j["kpi"]["cost_base"] == 2.0 and j["kpi"]["rmse_1h"] == 0.2
    assert j["model"]["reason"] == "nacht"
    assert j["events"] == [{"t": NOW, "text": "x"}]
    nv = j["now_values"]
    assert nv["T"] == [21.0] and nv["sp"] == [21.5] and nv["sup"] == 34.5 and nv["P"] == 900.0
    assert nv["tank"] == 51.0 and nv["tank_sp"] == 48.0 and nv["fan"] == 20.0 and nv["master"] == 19.5


def test_ring_series_leaves_gaps():
    r = {"To": [[NOW - 10 * 3600, 3.0], [NOW, 5.0]]}
    j = publish.mpc_json_payload({"plan": {"steps": 4}, "live": {}, "layout": []}, {}, True, now=NOW, ring=r)
    To = j["past"]["To"]
    assert To[-1] == 5.0 and To[-2] is None                # 10 h gap is not drawn as a flat line


def test_statistics_rows_conversion():
    import datetime as dt
    hist = importlib.import_module("custom_components.mpc_heating.history")
    rows = hist._stat_rows([{"start": 1000.0, "mean": 7.5}, {"start": dt.datetime.fromtimestamp(1300, dt.timezone.utc), "mean": 8.0},
                            {"start": 1600.0, "mean": None}])
    assert rows == [(1000.0, 7.5, {}), (1300.0, 8.0, {})]


def test_health_flags_stale_rooms_and_scores_price_timing():
    from moprecont import health as H
    now = NOW
    ring_ = {"a|T": [[now - 60, 20.0]], "b|T": [[now - 7200, 19.0]],
             "P": [[now - 86400 + i * 900, (2000.0 if i % 96 < 24 else 0.0)] for i in range(96)],
             "price": [[now - 86400 + i * 900, (0.2 if i % 96 < 24 else 0.4)] for i in range(96)]}
    st = H.stale_rooms(ring_, ["a", "b", "c"], now)
    assert st[0]["status"] == "warn" and "b:" in st[0]["detail"] and "c: geen meting" in st[0]["detail"]
    assert H.stale_rooms({"a|T": [[now - 60, 20.0]]}, ["a"], now)[0]["status"] == "ok"
    pt = H.price_timing(ring_, now)
    assert pt["status"] == "ok" and pt["title"].startswith("Stroom ingekocht tegen 0.57")   # 0.2 / 0.35


def test_cold_snap_extends_horizon_and_terminal_value():
    eng = engine.ShadowEngine(FakeHass(TABLE), FakeEntry(DATA))
    eng._act = {"outlook": {"cold_snap": {"strength": 0.0}}}
    assert eng._snap_horizon({}) == (engine.PLAN_H, 1.0)
    eng._act = {"outlook": {"cold_snap": {"strength": 0.5}}}
    assert eng._snap_horizon({"snap_horizon_h": 72, "snap_boost": 1.5}) == (72, 1.75)
    eng._act = {"outlook": {"cold_snap": {"strength": 1.0}}}
    assert eng._snap_horizon({"snap_horizon_h": 200, "snap_boost": 5}) == (96, 3.0)

def test_water_leak_repair_raises_and_clears():
    from custom_components.mpc_heating import repairs as R
    t = R.RepairTracker(None, "e")
    leak = [{"id": "water", "status": "fail", "detail": "40 L in 2 h without a pause"}]
    assert "water_leak" in t.decide([], None, now=0, checks=leak)
    assert t.decide([], None, now=60, checks=[{"id": "water", "status": "ok"}]) == {}


def test_repairs_only_for_lasting_critical_problems():
    from custom_components.mpc_heating import repairs as R
    ok = [{"role": "Buitentemperatuur", "entity": "sensor.t", "status": "ok"},
          {"role": "Interne winst", "entity": "sensor.tv", "status": "unavailable"},      # optional: never a repair
          {"role": "Zoldertemperatuur", "entity": None, "status": "niet ingesteld"}]
    t = R.RepairTracker(None, "e")
    assert t.decide(ok, None, now=0) == {} and t.decide(ok, None, now=99999) == {}
    bad = ok + [{"role": "Thermostaat bedroom", "entity": "climate.bedroom", "status": "unavailable"}]
    assert t.decide(bad, None, now=1000) == {}                       # not yet an hour
    assert "entity_unavailable" in t.decide(bad, None, now=1000 + R.HOLD_S)
    assert t.decide(ok, None, now=1000 + R.HOLD_S + 1) == {}         # back: cleared
    for i in range(R.FAIL_CYCLES - 1):
        assert "cycle_failing" not in t.decide(ok, "boom", now=i)
    assert "cycle_failing" in t.decide(ok, "boom", now=9)
    assert t.decide(ok, None, now=10) == {}

if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)




