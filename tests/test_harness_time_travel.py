"""Time travel: the whole cycle every 15 minutes across the clock changes and across midnight.

Daylight saving (Europe/Amsterdam) makes one day 23 and one day 25 hours long, and local-time code
(the hot-water window, presence per hour, the 48 h ring, the daily outlook, price forecasts per
hour) only meets that twice a year. These runs go through both changes and through a shower window
that crosses midnight, with the full house in control, and check that every cycle is clean and that
the times the plan works with are the local ones the user set.

Run:  python3 tests/test_harness_time_travel.py   (needs numpy and moprecont)
"""
import datetime as dt
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import houses, pipeline  # noqa: E402

TZ = dt.timezone.utc


def local(y, mo, d, h=0, mi=0):
    """Epoch of a wall-clock time in Europe/Amsterdam (the harness sets TZ)."""
    return time.mktime((y, mo, d, h, mi, 0, 0, 0, -1))


def hhmm(t):
    return time.strftime("%H:%M", time.localtime(t))


def family(now, ready="18:30", until="21:30", showers=3):
    p = houses.with_shower_plan(houses.profile("L4+"), ready=ready, until=until, showers=showers, minutes=8 if showers else 0)
    p.states["sensor.stroomprijs"] = ("0.28", {"forecast": houses.price_forecast(now=now, hours=48)})
    p.states["weather.thuis"] = ("cloudy", {"temperature": 4.0, "forecast": houses.weather_forecast(now=now, hours=72)})
    return p


def run_span(p, t0, hours, check=None, step_s=900, outlook=True):
    """Cycles every step_s from t0 for ``hours``, the same engine throughout; the forecasts are
    refreshed every hour like the real integrations do. Returns the list of (t, result)."""
    eng, hass = pipeline.make_engine(p, now=t0, marker_on=True, fitted=True, outlook=outlook)
    tank = hass.states.table["sensor.boiler_temp"]
    out = []
    t = t0
    while t < t0 + hours * 3600:
        if int(t - t0) % 3600 == 0:
            hass.states.table["sensor.stroomprijs"].attributes["forecast"] = houses.price_forecast(now=t, hours=48)
            hass.states.table["weather.thuis"].attributes["forecast"] = houses.weather_forecast(now=t, hours=72)
        tank.state = f"{50.0 - 3.0 * ((t // 900) % 4):.1f}"
        res = pipeline.run(p, now=t, eng=eng, hass=hass, marker_on=True)
        assert res.ok, f"{time.strftime('%a %d %b %H:%M %Z', time.localtime(t))}: " + "\n".join(res.problems)
        if check:
            check(t, res)
        out.append((t, res))
        t += step_s
    return out, eng


def _window_check(ready, until):
    def check(t, res):
        dl = (res.plan["extras"]["boiler"] or {}).get("deadline")
        assert dl, f"{hhmm(t)}: no deadline plan"
        assert hhmm(dl["t_ready"]) == ready, (hhmm(t), hhmm(dl["t_ready"]))
        assert hhmm(dl["t_until"]) == until, (hhmm(t), hhmm(dl["t_until"]))
        assert dl["t_ready"] < dl["t_until"] and dl["t_until"] - dl["t_ready"] <= 6 * 3600 + 1, dl
        s = res.plan["series"]
        assert s["step_s"] == 900
    return check


def _window_on_the_day(y, mo, d):
    """Single cycles across the changeover day and the day after: the window stays 18:30-21:30
    local, with the plan in it exactly then."""
    for (dd, h, mi) in ((d, 1, 0), (d, 4, 0), (d, 12, 0), (d, 18, 45), (d, 22, 0), (d + 1, 12, 0)):
        t = local(y, mo, dd, h, mi)
        res = pipeline.run(family(t), now=t, marker_on=True, fitted=True, outlook=False)
        assert res.ok, (y, mo, dd, h, mi, res.problems)
        _window_check("18:30", "21:30")(t, res)
        assert res.plan["extras"]["boiler"]["deadline"]["in_window"] == (h == 18 and mi == 45), (dd, h, mi)


def test_spring_forward():
    """Night of Sun 28 Mar 2027: there is no 02:00-03:00. Cycles 22:00-06:00 with the outlook on."""
    t0 = local(2027, 3, 27, 22)
    runs, eng = run_span(family(t0), t0, 7)
    hours = [time.localtime(t).tm_hour for t, _ in runs]
    assert 2 not in hours and 3 in hours, hours
    pres = eng._act.get("presence_hist") or []
    assert all(b["t"] > a["t"] for a, b in zip(pres, pres[1:])), "presence history out of order"
    _window_on_the_day(2027, 3, 28)


def test_fall_back():
    """Night of Sun 31 Oct 2027: 02:00-03:00 happens twice. Cycles 22:00-06:00 with the outlook on."""
    t0 = local(2027, 10, 30, 22)
    runs, eng = run_span(family(t0), t0, 9)
    twice = [t for t, _ in runs if time.localtime(t).tm_mday == 31 and time.localtime(t).tm_hour == 2]
    assert len(twice) == 8, [time.strftime("%H:%M %Z", time.localtime(t)) for t in twice]
    ring = eng._act.get("past_ring") or {}
    for k, pts in ring.items():
        ts = [p[0] for p in pts]
        assert ts == sorted(ts), f"ring {k} out of order"
    _window_on_the_day(2027, 10, 31)


def test_shower_window_across_midnight_on_the_long_night():
    """A late window (22:30-00:30) on the night the clocks go back: in the window after midnight
    the plan must still be in it (boost, reheat), not preloading for the next evening."""
    t0 = local(2027, 10, 30, 20)
    seen = {}

    def check(t, res):
        dl = res.plan["extras"]["boiler"]["deadline"]
        lt = time.localtime(t)
        h = lt.tm_hour + lt.tm_min / 60
        if lt.tm_mday == 30 and h >= 22.5 or lt.tm_mday == 31 and h < 0.5:
            assert dl["in_window"], (time.strftime("%a %H:%M", lt), hhmm(dl["t_ready"]), hhmm(dl["t_until"]))
            seen["in"] = seen.get("in", 0) + 1
        elif lt.tm_mday == 31 and 1 <= h < 20:
            assert not dl["in_window"] and hhmm(dl["t_ready"]) == "22:30", (time.strftime("%a %H:%M", lt), dl)
    run_span(family(t0, ready="22:30", until="00:30"), t0, 8, check, outlook=False)
    assert seen.get("in") == 8, seen


def test_a_week_of_midnights_keeps_the_shower_days_apart():
    """Seven days of cycles with an evening shower each: one shower day per date, the per-evening
    figures see seven evenings, and the learned profile stays 96 quarters long."""
    t0 = local(2027, 3, 22, 12)                      # Mon 22 Mar: the week runs over the spring change
    p = family(t0, showers=0)                        # learn them
    eng, hass = pipeline.make_engine(p, now=t0, marker_on=True, fitted=True, outlook=False)
    tank, rh = hass.states.table["sensor.boiler_temp"], hass.states.table["sensor.badkamer_rv"]
    for day in range(7):
        base = t0 + day * 86400
        for m in range(6 * 60, 8 * 60, 1):           # 18:00 -> 20:00 in minutes, cycles every quarter
            t = base + m * 60
            lt = time.localtime(t)
            shower = lt.tm_hour == 19 and lt.tm_min < 9
            tank.state = f"{(46.0 - lt.tm_min * 1.0) if shower else 52.0:.1f}"
            rh.state = f"{(62 + lt.tm_min * 3) if shower else 60:.0f}"
            with pipeline.clock(t):
                eng.set_states({s.entity_id: s for s in hass.states.async_all()})
                eng.sample_hot_water(t)
            if m % 15 == 0:
                res = pipeline.run(p, now=t, eng=eng, hass=hass, marker_on=True)
                assert res.ok, (time.strftime("%a %H:%M", lt), res.problems)
    sh = eng._act["showers"]
    assert len(sh["events"]) == 7, [time.strftime("%a %H:%M", time.localtime(e["t"])) for e in sh["events"]]
    stats = res.plan["extras"]["boiler"]["showers"]
    assert stats["days"] >= 6 and stats["n_evening"] == 1, stats
    prof = eng._act.get("shower_profile")
    assert prof is None or len(prof) == 96


if __name__ == "__main__":
    for name, fn in sorted({k: v for k, v in globals().items() if k.startswith("test_")}.items()):
        t = time.time()
        fn()
        print(f"  ok {name} ({time.time() - t:.0f} s)")
