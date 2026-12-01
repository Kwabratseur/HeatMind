"""Tests for the need-based fan planning base (stdlib + numpy, no Home Assistant)."""
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import mpc_core as mc
import mpc_actuators as ma

mc.configure({"zones": [{"id": "living", "floor": 0}], "attic": False})

LEVELS = [20, 35, 50, 75, 100]          # FAN_DEFAULTS
QV = [1.89 * L for L in LEVELS]         # default CVE curve a=0, b=1.89


class FakeBase:
    def __init__(self, states=None):
        self.states = states or {}
        self.services = []
        self.events = []
        self.logs = []
        self.written = {}
        self.st = {}
        self.timers = []

    def log(self, text, **kw):
        self.logs.append(text)

    def event(self, text):
        self.events.append(text)

    def get_state(self, entity_id=None, attribute=None):
        v = self.states.get(entity_id)
        if isinstance(v, dict):
            return v.get(attribute if attribute else "state")
        return v

    def call_service(self, service, **kw):
        self.services.append((service, kw))

    def set_state(self, eid, state, attributes=None):
        self.states[eid] = {"state": state}

    def run_in(self, cb, delay, **kw):
        self.timers.append(("in", delay, cb, kw))
        return len(self.timers)

    def timer_running(self, handle):
        return False

    def cancel_timer(self, handle):
        pass

    def listen_state(self, cb, entity, **kw):
        self.timers.append(("state", entity))


class FakeFan(ma.ActuatorMixin, FakeBase):
    def __init__(self, states=None):
        super().__init__(states)
        self.fan_cfg = ma._merge(ma.FAN_DEFAULTS, {"entity": "fan.test"})
        self.mode = lambda: "active"


def co2_model(E, C0=534.0):
    return {"C0": C0, "E": np.asarray(E, float), "qinf": 45.0, "V": 268.0, "cout": 420.0}


def test_night_is_the_minimum():
    # two sleepers ~12 500 ppm·m³/h: the lowest level alone keeps that far under the 1200 ppm target
    base = ma.fan_need_base(LEVELS, 0.0, 1.89, np.array([12500.0]), 1200, 45.0, 420.0)
    assert base[0] == 20.0


def test_cooking_hour_steps_up():
    # 80 000 ppm·m³/h needs 80000/780 - 45 = 57.6 m³/h -> 35 % (66.2 m³/h); 60 000 still fits the minimum
    base = ma.fan_need_base(LEVELS, 0.0, 1.89, np.array([60000.0]), 1200, 45.0, 420.0)
    assert base[0] == 20.0
    base = ma.fan_need_base(LEVELS, 0.0, 1.89, np.array([80000.0]), 1200, 45.0, 420.0)
    assert base[0] == 35.0


def test_visitors_max_out():
    # 150 000 needs 147.4 m³/h -> only 100 % (189 m³/h) reaches that
    base = ma.fan_need_base(LEVELS, 0.0, 1.89, np.array([150000.0]), 1200, 45.0, 420.0)
    assert base[0] == 100.0


def test_stricter_target_needs_more():
    # "Normaal" (1000 ppm) with 100 000: needs 100000/580 - 45 = 127.4 -> 75 % (141.8 m³/h)
    base = ma.fan_need_base(LEVELS, 0.0, 1.89, np.array([100000.0]), 1000, 45.0, 420.0)
    assert base[0] == 75.0


def test_per_step_and_zero():
    base = ma.fan_need_base(LEVELS, 0.0, 1.89, np.array([0.0, 12500.0, 80000.0, 150000.0]), 1200, 45.0, 420.0)
    assert list(base) == [20.0, 20.0, 35.0, 100.0]


def test_fitted_curve_shifts_the_levels():
    # a fitted curve with an offset: Qv(20) = 60 already covers 31.9 -> the base drops to the minimum
    base = ma.fan_need_base(LEVELS, 60.0, 1.2, np.array([60000.0]), 1200, 45.0, 420.0)
    assert base[0] == 20.0


def test_fan_model_uses_the_need_base():
    # last week's fan level (the old base) may have been 100 % all night: the new base ignores it
    app = FakeFan({"fan.test": {"state": "on", "percentage": 12},
                   "input_boolean.mpc_ventilatie_actief": "on"})
    app.week = {"fan": np.full(96, 100.0)}          # would have produced a 100 % plan before
    grid = np.arange(8) * 900.0 + time.time()
    m = app.fan_model(grid, None, time.time(), co2_model([12500.0] * 8), 1200)
    assert list(m["base"]) == [20.0] * 8
    assert (m["fixed"] == 20.0).all()        # active mode, no override, no guard: follows the need base


def test_fan_model_without_co2_starts_at_the_minimum():
    app = FakeFan({"fan.test": {"state": "on", "percentage": 75},
                   "input_boolean.mpc_ventilatie_actief": "on"})
    grid = np.arange(8) * 900.0 + time.time()
    m = app.fan_model(grid, None, time.time(), None, 1200)
    assert list(m["base"]) == [20.0] * 8


def test_fan_model_manual_override_fixes_the_first_hour():
    app = FakeFan({"fan.test": {"state": "on", "percentage": 12},
                   "input_boolean.mpc_ventilatie_actief": "on"})
    app.st["fan_override"] = time.time() + 3600
    grid = np.arange(16) * 900.0 + time.time()
    m = app.fan_model(grid, None, time.time(), co2_model([80000.0] * 16), 1200)
    assert m["fixed"][0] == 12.0 and m["fixed"][-1] == 35.0
    assert (m["fixed"][:4] == 12.0).all()           # only the first hour, the rest follows the need base
    assert m["base"][-1] == 35.0                    # and the free steps plan on need, not on habit


def test_fan_model_shadow_holds_the_current_level():
    app = FakeFan({"fan.test": {"state": "on", "percentage": 75},
                   "input_boolean.mpc_ventilatie_actief": "on"})
    app.mode = lambda: "shadow"
    grid = np.arange(8) * 900.0 + time.time()
    m = app.fan_model(grid, None, time.time(), co2_model([12500.0] * 8), 1200)
    assert (m["fixed"][:4] == 75.0).all() and m["fixed"][4] == 20.0


if __name__ == "__main__":
    test_night_is_the_minimum()
    test_cooking_hour_steps_up()
    test_visitors_max_out()
    test_stricter_target_needs_more()
    test_per_step_and_zero()
    test_fitted_curve_shifts_the_levels()
    test_fan_model_uses_the_need_base()
    test_fan_model_without_co2_starts_at_the_minimum()
    test_fan_model_manual_override_fixes_the_first_hour()
    test_fan_model_shadow_holds_the_current_level()
    print("10/10 ok")