"""Tests for the fase-3 parity ports: fan.py, blinds.py, cooling.py, dhw.py, ev.py
(pure ports of the AppDaemon fan/CO2, blinds, summer-cooling, DHW/boiler and EV-plan logic).

Run:  python3 tests/test_hacs_extras.py   (needs numpy)
"""
import importlib.util
import os

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.join(os.path.dirname(HERE), "custom_components", "mpc_heating")


def _load(name):
    if name in ("blinds", "control", "live", "criteria", "network", "fan", "heatflows", "forecast", "dhw", "plan", "ring", "cooling", "fitpipe", "price", "fitdata", "learn", "appliances", "outlook", "ev", "ensemble", "pareto", "cycles", "health", "trust", "house"):   # moved to the moprecont library
        return __import__("importlib").import_module("moprecont." + name)
    spec = importlib.util.spec_from_file_location(f"mpc_heating_{name}", os.path.join(PKG, name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


fan = _load("fan")
blinds = _load("blinds")
cooling = _load("cooling")
dhw = _load("dhw")
ev = _load("ev")


# ------------------------------------------------------------------ fan
def test_fan_need_base_picks_smallest_covering_level():
    levels = [20, 35, 50, 75, 100]
    base = fan.fan_need_base(levels, 0.0, 1.89, [15000.0], 1000.0, 45.0, 420.0)
    # need = 15000/(1000-420) - 45 = 25.9 - 45 < 0 -> lowest level
    assert base[0] == 20.0, base
    base = fan.fan_need_base(levels, 0.0, 1.89, [200000.0], 1000.0, 45.0, 420.0)
    # need = 344.8 - 45 = 299.8 m3/h -> qv(100)=189 < need -> still capped at max level
    assert base[0] == 100.0, base
    base = fan.fan_need_base(levels, 0.0, 1.89, [80000.0], 1000.0, 45.0, 420.0)
    # need = 137.9 - 45 = 92.9 -> qv: 20->37.8, 35->66.2, 50->94.5 >= 92.9 -> 50 %
    assert base[0] == 50.0, base


def test_fan_floor_guards():
    cfg = dict(fan.FAN_DEFAULTS, demand_guard=99, rh_guard_delta=10.0, co2_guard_ppm=1200)
    assert fan.fan_floor(cfg, demand=100)[0] == 100.0
    assert fan.fan_floor(cfg, rh=12.0)[0] == 100.0
    assert fan.fan_floor(cfg, co2_vals=[1300.0])[0] == 100.0
    assert fan.fan_floor(cfg, co2_vals=[900.0]) == (None, None)
    assert fan.fan_floor(cfg) == (None, None)


def test_fan_decision_override_floor_and_base():
    cfg = fan.merge_fan({"entity": "fan.x", "levels": [20, 50, 100], "qv_per_pct": 2.0})
    lvl, why = fan.fan_decision(cfg, now=1000.0, cur=50.0, override_until=2000.0)
    assert lvl == 50.0 and why == "handmatig gewijzigd"
    lvl, why = fan.fan_decision(cfg, now=1000.0, cur=20.0, co2_vals=[1500.0])
    assert lvl == 100.0 and "CO2" in why
    lvl, why = fan.fan_decision(cfg, now=1000.0, cur=20.0, E=15000.0, target=1000.0)
    assert lvl == 20.0 and why == "CO2-behoefte", (lvl, why)
    lvl, why = fan.fan_decision(cfg, now=1000.0, cur=35.0, active=False)
    assert lvl == 35.0 and why == "fan niet onder MPC"
    assert fan.merge_fan(None) is None
    assert fan.merge_fan({"co2": "sensor.x"}) is None  # no entity -> off


# ------------------------------------------------------------------ blinds
def test_daylight_winter_night_and_day():
    # 2026-12-01 00:30 UTC (night in NL) vs 12:00 UTC (day)
    import datetime
    night = int(datetime.datetime(2026, 12, 1, 0, 30, tzinfo=datetime.timezone.utc).timestamp())
    day = int(datetime.datetime(2026, 12, 1, 12, 0, tzinfo=datetime.timezone.utc).timestamp())
    d = blinds.daylight([night, day], lat=52.2, lon=6.9)
    assert not d[0] and d[1], d


def test_blind_decision_night_day_warm_override():
    cfg = blinds.merge_blinds({"entity": "cover.x"})
    now = 1767225600.0
    pos, fixed, why = blinds.blind_decision(cfg, now=now, day=False, cur=100.0)
    assert pos == 0.0 and fixed, (pos, fixed, why)          # night -> closed
    pos, fixed, why = blinds.blind_decision(cfg, now=now, day=True, tmax_today=10.0, cur=0.0)
    assert pos == 100.0 and fixed, (pos, fixed, why)        # cold day -> open
    pos, fixed, why = blinds.blind_decision(cfg, now=now, day=True, tmax_today=22.0, cur=100.0,
                                            last_move=0.0)
    assert pos == 0.0 and not fixed, (pos, fixed, why)      # warm day -> shade, throttled move
    pos, fixed, why = blinds.blind_decision(cfg, now=now, day=True, tmax_today=22.0, cur=100.0,
                                            last_move=now - 900)   # within min_move_minutes
    assert pos is None and not fixed, (pos, fixed, why)
    pos, fixed, why = blinds.blind_decision(cfg, now=now, day=True, tmax_today=10.0, cur=40.0,
                                            override_until=now + 5000)
    assert pos == 40.0 and why == "handmatig bediend"


# ------------------------------------------------------------------ cooling
def test_dew_point():
    assert abs(cooling.dew_point(20.0, 50.0) - 9.3) < 0.5
    assert cooling.dew_point(None, 50.0) is None
    assert cooling.dew_point(20.0, None) is None


def test_season_update_hysteresis_and_persist():
    cfg = dict(cooling.COOL_DEFAULTS)
    daily = {}
    now = 1767225600.0  # 2026-01-01, outside months window -> never summer
    summer, pending, trm = cooling.season_update(daily, now, cfg, summer=False, pending=None)
    assert summer is False and pending is None
    # warm days inside the window (June), EN 16798-1 mean >= 18
    import datetime
    now = datetime.datetime(2026, 6, 15, 12, 0).timestamp()
    daily = {(datetime.date(2026, 6, d)).isoformat(): [20.0, 1] for d in range(9, 16)}
    summer, pending, trm = cooling.season_update(daily, now, cfg, summer=False, pending=None)
    assert trm is not None and trm >= 18.0
    assert summer is False and pending == {"to": True, "t": now}   # needs persist_h first
    summer, pending, trm = cooling.season_update(daily, now + 13 * 3600, cfg, summer=False,
                                                pending=pending)
    assert summer is True and pending is None


def test_cool_supply_blocked_by_dew_point():
    cfg = dict(cooling.COOL_DEFAULTS)
    assert cooling.cool_supply(None, cfg) is None                       # no dew point -> block
    assert cooling.cool_supply(19.5, cfg) is None                       # dp+3 > supply_max 20 -> block
    assert cooling.cool_supply(10.0, cfg) == 13.0                       # dp+3, above supply_min
    assert cooling.cool_supply(10.0, cfg, sub_dew=True) == 12.0        # sub-dew floor


def test_cooling_decision_valves_and_compressor():
    cfg = dict(cooling.COOL_DEFAULTS)
    cfg["_summer"] = True
    cfg["_zone_ids"] = ["living"]
    now = 1767225600.0
    # warm room above upper-on_k -> valve opens, compressor starts (first start allowed)
    dec = cooling.cooling_decision(cfg, now=now, Tz=[22.5], upper=[21.0], dp=10.0,
                                   valves={}, running=False, on_t=0.0, off_t=0.0, swaps={},
                                   sp_base=[21.0])
    assert dec["valves"]["living"] is True and dec["running"] is True and dec["hvac"] == "cool"
    assert dec["setpoints"]["living"] == round(min(25.0, 22.5 + 1.5), 1)
    assert dec["supply"] == 13.0
    # min_run: no need anymore but compressor just started -> stays on
    dec2 = cooling.cooling_decision(cfg, now=now + 600.0, Tz=[20.0], upper=[21.0], dp=10.0,
                                    valves=dec["valves"], running=True, on_t=now, off_t=0.0,
                                    swaps=dec["swaps"], sp_base=[21.0])
    assert dec2["running"] is True, "min_run_min protects the running compressor"
    # blocked by dew point -> stops
    dec3 = cooling.cooling_decision(cfg, now=now + 3600.0, Tz=[22.5], upper=[21.0], dp=25.0,
                                    valves=dec["valves"], running=True, on_t=now, off_t=0.0,
                                    swaps=dec2["swaps"], sp_base=[21.0])
    assert dec3["running"] is False and dec3["blocked"] is True and dec3["hvac"] == "off"
    # hand Uit
    dec4 = cooling.cooling_decision(cfg, now=now, Tz=[22.5], upper=[21.0], dp=10.0,
                                    valves={"living": True}, running=True, cv_mode="uit")
    assert dec4["hvac"] == "off" and dec4["running"] is False
    # not summer, auto -> inactive (heating plan rules)
    cfg2 = dict(cfg, _summer=False)
    dec5 = cooling.cooling_decision(cfg2, now=now, Tz=[22.5], upper=[21.0], dp=10.0, valves={},
                                    running=False, sp_base=[21.0])
    assert dec5["active"] is False and dec5["hvac"] == "heat"


# ------------------------------------------------------------------ dhw
def test_comfort_until_detects_big_draw():
    cfg = dict(dhw.DHW_DEFAULTS)
    now = 1767225600.0
    grid = list(np.arange(now - 3600, now + 900, 300.0))
    vals = [55.0] * (len(grid) - 2) + [44.0, 43.5]   # ~11.5 K drop -> shower
    until, drop = dhw.comfort_until(grid, vals, cfg, now, prev_until=0.0)
    assert drop >= 10.0 and until > now, (drop, until)
    assert abs(until - (grid[-1] + 900 + 2 * 3600)) < 1.0, until
    # small noise only -> no floor
    until2, drop2 = dhw.comfort_until(grid, ([55.0, 54.5, 54.0, 54.4] * 4)[:len(grid)], cfg, now)
    assert drop2 < 10.0 and until2 == 0.0


def test_boiler_plan_bands_very_cheap_and_comfort_floor():
    cfg = dict(dhw.DHW_DEFAULTS)
    grid = np.arange(1767225600.0, 1767225600.0 + 96 * 900, 900.0)
    price = np.full(96, 0.01)
    price[:4] = 0.50                   # now expensive vs the coming 24 h -> rank ~0.96 -> lowest band 45
    plan = dhw.boiler_plan(grid, price, cfg, comfort_until_ts=0.0)
    assert plan and plan[0][1] == 45.0, plan[0]
    price = np.full(96, 0.50)          # flat: rank 0 = cheapest -> top band 60
    plan = dhw.boiler_plan(grid, price, cfg, comfort_until_ts=0.0)
    assert plan[0][1] == 60.0, plan[0]
    price = np.full(96, 0.01)          # very cheap -> max
    plan = dhw.boiler_plan(grid, price, cfg, comfort_until_ts=0.0)
    assert plan[0][1] == 60.0, plan[0]
    price = np.full(96, 0.01)
    price[:4] = 0.50
    plan = dhw.boiler_plan(grid, price, cfg, comfort_until_ts=grid[0] + 3600)
    assert plan[0][1] == 50.0, plan[0]   # comfort floor lifts 45 -> 50


def test_boiler_write_min_move_except_comfort():
    cfg = dict(dhw.DHW_DEFAULTS)
    plan = [(1767225600, 55.0, 0.3)]
    sp, why, ok = dhw.boiler_write(plan, cfg, now=1767225600.0, last_write=1767225600.0 - 600,
                                   comfort_until_ts=0.0, cur=50.0)
    assert sp is None and not ok and why == "min_move_minutes"
    sp, why, ok = dhw.boiler_write(plan, cfg, now=1767225600.0, last_write=1767225600.0 - 600,
                                   comfort_until_ts=1767225600.0 + 3600, cur=50.0)
    assert ok and sp == 55.0 and "comfortvloer" in why   # comfort floor may write immediately
    sp, why, ok = dhw.boiler_write(plan, cfg, now=1767225600.0, last_write=0.0,
                                   comfort_until_ts=0.0, cur=54.8)
    assert sp is None and not ok and why == "verschil < 0.5 K"


# ------------------------------------------------------------------ ev
def test_ev_plan_resamples_forecast():
    grid = np.arange(1767225600.0, 1767225600.0 + 8 * 900, 900.0)
    fc = [{"time": "2026-01-01T00:00:00+00:00", "value": 3.7},
          {"time": "2026-01-01T01:00:00+00:00", "value": 0.0}]
    arr = ev.ev_plan(fc, grid)
    assert arr.shape == (8,)
    assert abs(arr[0] - 3700.0) < 1.0, arr[0]
    assert np.isnan(arr[-1]) or arr[-1] == 0.0
    assert ev.ev_plan(None, grid).shape == (8,) and np.isnan(ev.ev_plan(None, grid)[0])
    assert np.isnan(ev.ev_plan([{"time": "not-a-time", "value": 1.0}], grid)[0])


if __name__ == "__main__":
    fails = 0
    for name, fn in sorted({k: v for k, v in globals().items() if k.startswith("test_")}.items()):
        try:
            fn()
            print(f"  ok {name}")
        except AssertionError as err:
            fails += 1
            print(f"  FAIL {name}: {err!r}")
    if fails:
        raise SystemExit(1)
    print("test_hacs_extras: alle tests geslaagd")
