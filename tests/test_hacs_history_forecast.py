"""Fase 3 tests for the pure parts of history.py and forecast.py (custom_components/mpc_heating):
recorder rows -> DT-grid series (gap handling), fit dataset shape, weather/price/solcast
forecast parsing -> per-step optimiser inputs.

Run:  python3 tests/test_hacs_history_forecast.py   (needs numpy)
"""
import importlib.util
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PKG = os.path.join(ROOT, "custom_components", "mpc_heating")
sys.path.insert(0, os.path.join(PKG, "core"))

import numpy as np

from moprecont.core import mpc_core as mc  # noqa: E402


def _load(name):
    if name in ("blinds", "control", "live", "criteria", "network", "fan", "heatflows", "forecast", "dhw", "plan", "ring", "cooling", "fitpipe", "price", "fitdata", "learn", "appliances", "outlook", "ev", "ensemble", "pareto", "cycles", "health", "trust", "house"):   # moved to the moprecont library
        return __import__("importlib").import_module("moprecont." + name)
    spec = importlib.util.spec_from_file_location(name, os.path.join(PKG, name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


hist = _load("history")
fc = _load("forecast")
plan = _load("plan")

def _configure():
    # mpc_core is one shared module (moprecont): configure this test house again before using it
    mc.configure({"zones": [
        {"id": "living", "name": "Woonkamer", "floor": 0, "controlled": True, "climate": "climate.living"},
        {"id": "kitchen", "name": "Keuken", "floor": 0, "controlled": True, "climate": "climate.kitchen"},
    ], "floor_envelope": 3.0, "calibration": 1.0, "attic": False})


_configure()


def test_series_from_rows_gap_handling():
    grid = np.arange(0, 6 * 3600, mc.DT, dtype=float)
    rows = [(0, "5.0", {}), (3600, "6.0", {}), (5 * 3600, "7.5", {})]   # big gap after 1 h
    s = hist.series_from_rows(rows, grid)
    assert s[0] == 5.0 and abs(s[4] - 6.0) < 1e-9          # 1 h sample valid at 1 h
    assert np.isnan(s[13]), "gap > max_age (2 h) -> NaN"   # 11700 s: last sample 3600 s, age 8100 s
    assert s[20] == 7.5                                     # 18000 s: sample at 18000 s, age 0
    s2 = hist.series_from_rows(rows, grid, max_age=10 * 3600)
    assert s2[13] == 6.0, "binnen max_age wordt de laatste sample carried"


def test_build_fit_data_shapes():
    grid = np.arange(0, 2 * 86400, mc.DT, dtype=float)
    rows = {}
    rows["t_out"] = [(t, str(5 + 5 * np.sin(t / 86400 * 2 * np.pi)), {}) for t in grid[::4]]
    for z in ("climate.living", "climate.kitchen"):
        rows[z] = [(t, "heat", {"current_temperature": 20 + 0.5 * np.sin(t / 43200), "hvac_action": "heating"})
                   for t in grid[::4]]
    data = hist.build_fit_data(rows, grid, [{"climate": "climate.living"}, {"climate": "climate.kitchen"}],
                               [], t_att_default=10.0)
    assert data is not None
    assert data["Tz"].shape == (len(grid), 2)
    assert data["T_o"].shape == (len(grid),)
    assert data["Qrad"].shape == (len(grid), mc.NZ)
    assert not np.isnan(data["T_o"]).all()


def test_fit_grid_aligned_for_arbitrary_end():
    # live bug (v1.0.15): grid filtered with `grid % DT == 0` on an unaligned start -> empty grid
    for end in (1796167290, 1796167291, 1796167290 - 449):
        g = hist.fit_grid(end, 8)
        assert 8 * 24 * 4 <= len(g) <= 8 * 24 * 4 + 1, (end, len(g))
        assert len(g) > 0 and (g % mc.DT == 0).all(), (end, g[:3])
        assert end - g[-1] < mc.DT


def test_build_fit_data_rejects_without_outdoor():
    grid = np.arange(0, 3600, mc.DT, dtype=float)
    rows = {"climate.living": [(0, "heat", {"current_temperature": 20.0})]}
    assert hist.build_fit_data(rows, grid, [{"climate": "climate.living"}], []) is None


def test_build_fit_data_tolerates_sparse_climate_rows():
    # live case: Tado-style climate entities only report on change (gaps up to ~8 h in the
    # recorder). With the old 2 h max_age no 24 h fit segment survived; the fit path carries
    # samples up to 6 h (FIT_MAX_AGE_S).
    grid = np.arange(0, 4 * 86400, mc.DT, dtype=float)
    rows = {"t_out": [(t, str(5 + 5 * np.sin(t / 86400 * 2 * np.pi)), {}) for t in grid[::2]]}
    for z in ("climate.living", "climate.kitchen"):
        rows[z] = [(t, "heat", {"current_temperature": 20 + 0.5 * np.sin(t / 43200),
                                "hvac_action": "heating"})
                   for t in range(0, 4 * 86400, 3 * 3600)]   # every 3 h, like the real recorder rows
    data = hist.build_fit_data(rows, grid, [{"climate": "climate.living"}, {"climate": "climate.kitchen"}],
                               [], t_att_default=10.0)
    assert data is not None
    valid = ~np.isnan(data["Tz"][:, :2]).any(axis=1)
    assert valid.mean() > 0.9, f"sparse climate rows must still cover >90%: {valid.mean():.2f}"
    starts = mc.make_segments(len(grid) - 1, 4 * 24, 4 * 12, valid)
    assert len(starts) >= 3, f"24 h fit segments: {len(starts)}"


def test_weather_forecast_parsing():
    grid = np.arange(1_000_000, 1_000_000 + 6 * 3600, mc.DT, dtype=float)
    attrs = {"temperature": 8.0, "forecast": [
        {"datetime": "2026-12-01T12:00:00+00:00", "temperature": 4.0},
        {"datetime": "2026-12-01T18:00:00+00:00", "temperature": 1.0},
    ]}
    import datetime as dt
    t0 = dt.datetime.fromisoformat("2026-12-01T12:00:00+00:00").timestamp()
    grid = np.arange(t0, t0 + 24 * 3600, mc.DT, dtype=float)
    s = fc.weather_to_t_out(attrs, grid)
    assert s.shape == (len(grid),)
    assert s[0] == 4.0 and s[-1] == 1.0, "buiten de forecast -> laatste punt"


def test_price_forecast_parsing_variants():
    import datetime as dt
    t0 = dt.datetime(2026, 12, 1, tzinfo=dt.timezone.utc).timestamp()
    grid = np.arange(t0, t0 + 4 * 3600, mc.DT, dtype=float)
    a = fc.price_to_series({"forecast": [{"start": "2026-12-01T00:00:00+00:00", "value": 0.10},
                                          {"start": "2026-12-01T01:00:00+00:00", "value": 0.40}]}, grid)
    assert a[0] == 0.10 and a[4] == 0.40
    b = fc.price_to_series({"prices": [0.2, 0.3, 0.5]}, grid, default=0.9)
    assert b[0] == 0.2 and b[4] == 0.3 and b[-1] == 0.5
    c = fc.price_to_series({}, grid, default=0.9)
    assert (c == 0.9).all()


def test_make_forecast_inputs_shapes():
    n = 24 * mc.STEPS_PER_H
    grid = np.arange(0, n * mc.DT, mc.DT, dtype=float)
    inp = fc.make_forecast_inputs(grid, np.full(n, 5.0), np.full(n, 0.3), np.full(n, 100.0))
    assert inp["T_o"].shape == (n,) and inp["Iz"].shape == (n, mc.NZ) and inp["price"].shape == (n,)
    assert (inp["T_att"] == inp["T_o"]).all()        # without an attic sensor the roof sees the outdoor air (moprecont 1.32)


def test_plan_with_forecast_inputs_runs():
    _configure()
    house = {"rooms": [
        {"id": "living", "name": "Woonkamer", "floor": 0, "controlled": True, "climate": "climate.living",
         "envelope": 14.8, "solar": 0.3, "internal": 0.3, "emitter": 80.0, "neighbours": ["kitchen"]},
        {"id": "kitchen", "name": "Keuken", "floor": 0, "controlled": True, "climate": "climate.kitchen",
         "envelope": 11.6, "solar": 0.25, "internal": 0.3, "emitter": 60.0, "neighbours": ["living"]}],
        "zones": [], "uncontrolled": [], "attic_sensors": [], "notes": []}
    house["zones"] = [dict(r) for r in house["rooms"]]
    n = 12 * mc.STEPS_PER_H
    grid = np.arange(0, n * mc.DT, mc.DT, dtype=float)
    inp = fc.make_forecast_inputs(grid, np.linspace(5, 0, n), np.linspace(0.4, 0.1, n), np.zeros(n))
    out = plan.run_shadow_plan(house, 2.9, 1.0, [20.5, 19.8], [21.0, 20.5], 5.0, 10.0,
                               horizon_h=12, inp=inp, grid=grid)
    assert out["plan"].get("optimised") is True
    assert out["plan"]["res"]["T"].shape[0] == n + 1


if __name__ == "__main__":
    for name, fn in sorted({k: v for k, v in globals().items() if k.startswith("test_")}.items()):
        fn()
        print(f"  ok {name}")
    print("test_hacs_history_forecast: alle tests geslaagd")
