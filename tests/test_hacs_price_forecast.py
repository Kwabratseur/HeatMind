"""The price forecast sensors HAEO can read: published prices first, then HeatMind's own prediction, on clock
quarters, and never HAEO's own price handed back to it.

Run: python3 -m pytest tests/test_hacs_price_forecast.py
"""
import datetime
import importlib.util
import os
import time

HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location("zr_price", os.path.join(HERE, "test_hacs_zone_readings.py"))
zr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(zr)
engine, FakeState = zr.engine, zr.FakeState

HOUR = 3600.0


def _engine(monkeypatch=None, **data):
    """An engine at 03:31 with six published hours: market price 0.10, 0.11, ... and 0.12 of tax on top."""
    now = 1797993066.0          # 31 minutes past the hour, so inside an hour and inside a quarter
    monkeypatch.setattr(time, "time", lambda: now)
    first = now // HOUR * HOUR
    prices = [[str(datetime.datetime.fromtimestamp(first + i * HOUR, datetime.timezone.utc)), 0.10 + 0.01 * i]
              for i in range(6)]
    table = dict(zr.TABLE, **{"sensor.price": FakeState("0.22"), "sensor.market": FakeState("0.10", prices=prices)})
    cfg = dict(zr.DATA, price_model={"market": "sensor.market"}, **data)
    return engine.ShadowEngine(zr.FakeHass(table), zr.FakeEntry(cfg)), first


def test_published_prices_step_on_the_hour(monkeypatch):
    eng, first = _engine(monkeypatch)
    pf = eng._price_forecasts()
    assert len(pf["t"]) == len(pf["buy"]) == 7 * 96
    assert all(t % 900 == 0 for t in pf["t"]) and pf["t"][0] == first + 1800     # 03:31 lies in the quarter of 03:30
    for t, v in zip(pf["t"], pf["buy"]):
        if t < first + 6 * HOUR:
            assert abs(v - (0.22 + 0.01 * ((t - first) // HOUR))) < 1e-9, (t - first, v)


def test_the_rest_of_the_cycle_keeps_its_own_series(monkeypatch):
    eng, _first = _engine(monkeypatch)
    mine = {"_price_band": ("band",), "_pv_raw": ("pv",), "_sell_info": {"slope": 1.0}}
    for k, v in mine.items():
        setattr(eng, k, v)
    assert eng._price_forecasts()
    assert {k: getattr(eng, k) for k in mine} == mine


def test_haeo_never_gets_its_own_price_back(monkeypatch):
    eng, _first = _engine(monkeypatch)
    monkeypatch.setattr(eng, "_platform", lambda e: "haeo" if e == "sensor.price" else None)
    assert eng._price_forecasts() == {}


def test_nothing_without_a_price_sensor(monkeypatch):
    eng, _first = _engine(monkeypatch, price=None)
    assert eng._price_forecasts() == {}


def test_a_failure_does_not_stop_the_cycle(monkeypatch):
    eng, _first = _engine(monkeypatch)
    eng._price_band = "band"

    def broken(n):
        eng._price_band = None
        raise ValueError("no weather")
    monkeypatch.setattr(eng, "_forecast_inputs", broken)
    assert eng._price_forecasts() == {} and eng._price_band == "band"


def test_step_forecast_keeps_changes_and_the_last_step():
    src = open(os.path.join(HERE, "..", "custom_components", "mpc_heating", "sensor.py")).read()
    body = "def step_forecast" + src.split("def step_forecast")[1].split("\n\n\n")[0]
    ns = {"datetime": datetime.datetime, "timezone": datetime.timezone}
    exec(body, ns)              # the module itself needs Home Assistant
    out = ns["step_forecast"]([0, 900, 1800, 2700, 3600, 4500], [0.1, 0.1, 0.1, 0.2, 0.2, 0.2])
    got = [(datetime.datetime.fromisoformat(p["time"]).timestamp(), p["value"]) for p in out]
    # each value holds until the next point; the last two quarters stay, so the last one lasts a quarter
    assert got == [(0, 0.1), (2700, 0.2), (3600, 0.2), (4500, 0.2)]
    assert ns["step_forecast"]([], []) == []
