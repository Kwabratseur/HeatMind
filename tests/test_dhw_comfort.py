"""Tests for the DHW comfort floor in mpc_price.py (BoilerMixin).

A shower drains the tank: the tank temperature drops many degrees within minutes, while normal
noise, sensor glitches and boiler loading stay far below the threshold. These tests replay
synthetic step-held tank signals through dhw_comfort / dhw_plan / publish_dhw.

Run:  python3 tests/test_dhw_comfort.py   (or via pytest)
"""
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import mpc_price as mp


class FakeApp(mp.BoilerMixin):
    """Only what BoilerMixin needs: a step-held per-minute tank signal and app plumbing."""

    def __init__(self, tank, cur=45.0, toggle="on", t0=None):
        self.args = {}
        self.st = {}
        self.events = []
        self.calls = []
        self.states = {}
        self.written = {}
        self.cur = cur
        self.toggle = toggle
        self.tank = np.asarray(tank, float)
        self.t0 = t0 if t0 is not None else time.time() - 75 * 60

    def series(self, entity, grid, dt=900):
        out = np.full(len(grid), np.nan)
        idx = np.where(np.isfinite(self.tank))[0]
        for i, t in enumerate(grid):
            s0, s1 = (t - self.t0) / 60, (t - self.t0 + dt) / 60
            acc_t = acc_v = 0.0
            for n, k in enumerate(idx):
                hold_end = idx[n + 1] if n + 1 < len(idx) else k + 1
                a, b = max(k, s0), min(hold_end, s1)
                if b > a:
                    acc_t += b - a
                    acc_v += self.tank[k] * (b - a)
            if acc_t > 0.2 * dt / 60:
                out[i] = acc_v / acc_t
        return out

    def get_state(self, e):
        return self.toggle if e == "input_boolean.mpc_boiler_actief" else self.cur

    def set_state(self, e, state=None, attributes=None):
        self.states[e] = (state, attributes)

    def call_service(self, srv, entity_id=None, value=None):
        self.calls.append((entity_id, value))

    def log(self, *a, **k):
        pass

    def event(self, msg):
        self.events.append(msg)


def shower_tank(flat=59, drop_k=33, recover_to=42, minutes_before=30):
    """Flat tank, a 15-minute draw `minutes_before` minutes ago, then slow recovery."""
    tank = [flat] * minutes_before
    for _ in range(15):
        tank.append(tank[-1] - drop_k / 15.0)
    while tank[-1] < recover_to:
        tank.append(tank[-1] + 0.8)
    return tank + [recover_to] * 90


def test_shower_triggers():
    app = FakeApp(shower_tank())
    until, drop = app.dhw_comfort()
    assert drop >= 10, drop
    assert until > time.time(), until
    assert len(app.events) == 1, app.events


def test_no_duplicate_event():
    app = FakeApp(shower_tank())
    until1, _ = app.dhw_comfort()
    until2, _ = app.dhw_comfort()
    assert until2 == until1
    assert len(app.events) == 1, app.events


def test_recovery_above_peak_detected():
    app = FakeApp(shower_tank(recover_to=61))
    until, drop = app.dhw_comfort()
    assert drop >= 10 and until > time.time(), (drop, until)


def test_noise_and_small_draws_ignored():
    app = FakeApp([59, 59, 58, 57, 59, 58, 57, 59, 59, 58, 57, 58, 59, 58, 57, 59] * 8)
    until, drop = app.dhw_comfort()
    assert drop < 10 and until == 0, (drop, until)
    small = [59] * 30 + [59 - 1.2 * i for i in range(1, 6)] + [53] * 40
    app2 = FakeApp(small)
    until2, drop2 = app2.dhw_comfort()
    assert drop2 < 10 and until2 == 0, (drop2, until2)


def test_sensor_glitch_clamped():
    tank = shower_tank()
    tank[10] = 97280.0                                    # a real recorder glitch from this sensor
    tank[11] = -1234.0
    app = FakeApp(tank)
    _, drop = app.dhw_comfort()
    assert 10 <= drop < 60, drop                          # the glitch itself must not count as a draw


def test_expired_floor_off():
    # no draw in the window and a stored deadline in the past: the floor stays off
    app = FakeApp([59] * 120)
    app.st["dhw_comfort_until"] = time.time() - 3600
    until, drop = app.dhw_comfort()
    assert drop < 10, drop
    assert until == app.st["dhw_comfort_until"], until    # kept, not extended
    assert until < time.time()


def test_publish_dhw_floor():
    app = FakeApp(shower_tank(), cur=45.0)
    now = int(time.time() // 900) * 900
    grid = np.arange(now, now + 96 * 900, 900, dtype=float)
    price = np.linspace(0.60, 0.10, 96)                   # now expensive -> price says 45
    app.publish_dhw(grid, price, "active")
    state, attrs = app.states["sensor.mpc_dhw_setpoint"]
    assert state == 50.0, state                           # floor lifts it
    assert "comfortvloer" in attrs["reason"], attrs["reason"]
    assert attrs["comfort_until"], attrs
    assert app.calls == [("number.tuya_heat_pump_local_d0xizu_hot_water_temperature", 50.0)], app.calls
    assert len([e for e in app.events if "Tapwater" in e]) == 1


def test_publish_dhw_floor_minimum_only():
    app = FakeApp(shower_tank(), cur=60.0)
    now = int(time.time() // 900) * 900
    grid = np.arange(now, now + 96 * 900, 900, dtype=float)
    app.publish_dhw(grid, np.full(96, 0.04), "active")    # very cheap -> 60
    assert app.states["sensor.mpc_dhw_setpoint"][0] == 60.0
    assert app.calls == [], app.calls                     # already hot, nothing to write


def test_publish_dhw_no_draw():
    app = FakeApp([59] * 120, cur=45.0)
    now = int(time.time() // 900) * 900
    grid = np.arange(now, now + 96 * 900, 900, dtype=float)
    price = np.linspace(0.60, 0.10, 96)
    app.publish_dhw(grid, price, "active")
    state, attrs = app.states["sensor.mpc_dhw_setpoint"]
    assert state < 50, state                              # pure price logic
    assert attrs["comfort_until"] is None
    assert app.calls == [], app.calls


def test_plan_shows_floor_hours():
    app = FakeApp(shower_tank())
    now = int(time.time() // 900) * 900
    grid = np.arange(now, now + 96 * 900, 900, dtype=float)
    plan = app.dhw_plan(grid, np.linspace(0.60, 0.10, 96))
    warm = [p for p in plan if p[1] >= 50]
    assert 2 <= len(warm) <= 3, len(warm)                 # ~2 h at the floor
    assert plan[-1][1] < 50, plan[-1]                     # after that, price bands again


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    failed = []
    for fn in fns:
        try:
            fn()
            print(f"OK   {fn.__name__}")
        except AssertionError as err:
            print(f"FAIL {fn.__name__}: {err!r}")
            failed.append(fn.__name__)
        except Exception as err:
            print(f"ERROR {fn.__name__}: {err!r}")
            failed.append(fn.__name__)
    print("FAILURES:", failed if failed else "none")
    sys.exit(1 if failed else 0)
