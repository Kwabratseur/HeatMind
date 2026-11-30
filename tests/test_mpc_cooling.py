"""Tests for mpc_cooling (season switch, dew point, valves) and the ventilation floor (stdlib + numpy)."""
import os
import sys
import time
from datetime import datetime, timedelta

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import mpc_core as mc
import mpc_cooling as mcc
import mpc_actuators as ma

mc.configure({"zones": [{"id": "living", "floor": 0}, {"id": "bedroom", "floor": 1}], "attic": False})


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
        self.states[eid] = {"state": state, "attributes": attributes or {}}

    def run_in(self, cb, delay, **kw):
        self.timers.append(("in", delay, cb, kw))
        return len(self.timers)

    def timer_running(self, handle):
        return False

    def cancel_timer(self, handle):
        pass

    def listen_state(self, cb, entity, **kw):
        self.timers.append(("state", entity))


class FakeCool(mcc.CoolingMixin, FakeBase):
    def __init__(self, states=None, cool=None):
        super().__init__(states)
        self.cfg = {"cooling": cool or {}}
        self.zones = [{"id": "living", "climate": "climate.living"}, {"id": "bedroom", "climate": "climate.bedroom"}]
        self.setup_cooling()

    def _write_hvac(self, hvac):        # the climate entity is stubbed via states, use the real method
        return mcc.CoolingMixin._write_hvac(self, hvac)


def day_ts(month, day, hour=12):
    return time.mktime((2027, month, day, hour, 0, 0, 0, 0, -1))


def run_days(app, t_mean, month, days, start=(6, 1)):
    """Feed one reading per day for `days` days and return the final season state."""
    summer = False
    for d in range(days):
        now = day_ts(month, start[1] + d)
        summer = app.season(t_mean, now)
    return summer


def test_season_hysteresis():
    app = FakeCool()
    assert run_days(app, 5.0, 1, 10) is False            # a cold week stays winter
    assert run_days(app, 20.0, 1, 3, start=(1, 11)) is False   # three warm days: a 7-day mean does not flip
    assert run_days(app, 24.0, 6, 8) is True            # a sustained warm spell starts summer
    assert run_days(app, 24.0, 6, 2) is True            # warm summer days stay summer
    assert run_days(app, 10.0, 9, 5) is False           # a sustained cold spell ends it
    print("test_season_hysteresis: ok")


def test_season_calendar_window():
    app = FakeCool()
    assert run_days(app, 24.0, 1, 12) is False          # warmest possible January: no cooling in winter
    assert run_days(app, 24.0, 10, 8) is False          # nor in October
    print("test_season_calendar_window: ok")


def test_dew_point_and_supply():
    app = FakeCool()
    dp = mcc.dew_point(20.0, 50.0)
    assert 9.0 < dp < 10.0, dp                          # 9.3 °C
    assert app.cool_supply(dp) == 12.3                 # dew point + 3 = 12.3, above the machine floor
    hot = mcc.dew_point(23.0, 85.0)
    assert hot > 20.0, hot
    assert app.cool_supply(hot) is None                # condensation risk: blocked
    assert app.cool_supply(None) is None
    print("test_dew_point_and_supply: ok")


def test_summer_control_writes_valves_and_hvac():
    app = FakeCool(states={
        "sensor.average_air_temperature": "22.0",
        "sensor.average_house_humidity": "50",
        "climate.heating_tuya_heat_pump_local_d0xizu": "off",
        "number.heating_tuya_heat_pump_local_d0xizu_cooling_setpoint": "12.0",
        "climate.living": {"state": "22.0", "temperature": 20.0},
        "climate.bedroom": {"state": "22.0", "temperature": 20.0},
    })
    app.summer = True
    app.st["cool_summer"] = True
    app.st["cool_off_t"] = 0                            # the min-idle time has long passed
    ctx = {"upper": np.array([[25.5, 25.5]])}
    m = {"Tz": np.array([25.1, 23.0])}                  # living threatens the band, bedroom is fine
    sp_base = np.array([[20.0, 19.0]])
    app.summer_control(None, ctx, m, sp_base, np.zeros(2, bool))
    svc = app.services
    # living opens its valve: setpoint above the room temperature, ceiling 25
    assert ("climate/set_temperature", {"entity_id": "climate.living", "temperature": 25.0}) in svc
    # bedroom follows the normal plan
    assert ("climate/set_temperature", {"entity_id": "climate.bedroom", "temperature": 19.0}) in svc
    assert ("climate/set_hvac_mode", {"entity_id": "climate.heating_tuya_heat_pump_local_d0xizu", "hvac_mode": "cool"}) in svc
    assert ("number/set_value", {"entity_id": "number.heating_tuya_heat_pump_local_d0xizu_cooling_setpoint", "value": 14.1}) in svc
    assert app.st["cool_running"] is True
    assert app.st["cool_valves"] == {"living": True, "bedroom": False}
    print("test_summer_control_writes_valves_and_hvac: ok")


def test_summer_control_blocked_by_dew_point():
    app = FakeCool(states={
        "sensor.average_air_temperature": "24.0",
        "sensor.average_house_humidity": "90",         # dew point ~22: non-condensing cooling impossible
        "climate.heating_tuya_heat_pump_local_d0xizu": "cool",
        "climate.living": {"state": "25.1", "temperature": 25.0},
        "climate.bedroom": {"state": "23.0", "temperature": 19.0},
    })
    app.summer = True
    app.st["cool_summer"] = True
    app.st["cool_running"] = True
    app.st["cool_on_t"] = time.time()                   # just started: min run would keep it on ...
    ctx = {"upper": np.array([[25.5, 25.5]])}
    m = {"Tz": np.array([25.1, 23.0])}
    app.summer_control(None, ctx, m, np.array([[20.0, 19.0]]), np.zeros(2, bool))
    svc = app.services
    # ... but the dew point beats the compressor protection
    assert ("climate/set_hvac_mode", {"entity_id": "climate.heating_tuya_heat_pump_local_d0xizu", "hvac_mode": "off"}) in svc
    assert app.st["cool_running"] is False
    print("test_summer_control_blocked_by_dew_point: ok")


def test_summer_control_winter_guard():
    app = FakeCool()
    app.summer = False                                  # winter: nothing is ever written
    app.summer_control(None, {"upper": np.array([[20.0, 20.0]])}, {"Tz": np.array([26.0, 26.0])},
                       np.array([[20.0, 20.0]]), np.zeros(2, bool))
    assert app.services == []
    print("test_summer_control_winter_guard: ok")


def test_hvac_unavailable_no_writes():
    app = FakeCool(states={"climate.heating_tuya_heat_pump_local_d0xizu": "unavailable",
                           "sensor.average_air_temperature": "22.0",
                           "sensor.average_house_humidity": "50",
                           "climate.living": {"state": "25.1", "temperature": 25.0},
                           "climate.bedroom": {"state": "25.1", "temperature": 25.0}})
    app.summer = True
    app.st["cool_summer"] = True
    app.st["cool_off_t"] = 0
    ctx = {"upper": np.array([[25.5, 25.5]])}
    app.summer_control(None, ctx, {"Tz": np.array([25.1, 25.1])}, np.array([[20.0, 20.0]]), np.zeros(2, bool))
    svc = app.services
    assert not any(s == "climate/set_hvac_mode" for s, kw in svc)     # the wake mechanism (next cycle) has to bring the entity back first
    assert app.st["cool_running"] is True      # the decision stands, the write follows once available
    print("test_hvac_unavailable_no_writes: ok")


class FloorApp(ma.ActuatorMixin, FakeBase):
    def mode(self):
        return "active"

    def fan_active(self):
        return True

    def __init__(self, states):
        super().__init__(states)
        self.cfg = {}
        self.fan_cfg = dict(ma.FAN_DEFAULTS)
        self.fan_cfg["entity"] = "fan.itho"
        self.fan_cfg["demand"] = "sensor.calculated_fan_setting"
        self.fan_cfg["rh_guard"] = "sensor.delta_humidity_bathroom_indoor"
        self.fan_cfg["co2_guard"] = ["sensor.co2"]
        self.fan_cfg["demand_guard"] = 99


def test_floor_only_up():
    app = FloorApp({"fan.itho": {"state": "on", "percentage": 35},
                    "sensor.calculated_fan_setting": "100"})
    val, why = app.fan_floor()
    assert val == 100.0 and "ventilatielogica" in why
    app._fan_floor_now({})
    assert ("fan/set_percentage", {"entity_id": "fan.itho", "percentage": 100}) in app.services
    assert app.st["fan_guard_until"] > time.time() + 1500
    # already at 100: never down, and no second write
    app2 = FloorApp({"fan.itho": {"state": "on", "percentage": 100},
                     "sensor.calculated_fan_setting": "100"})
    app2._fan_floor_now({})
    assert app2.services == []
    print("test_floor_only_up: ok")


def test_floor_triggers_and_soft_demand():
    app = FloorApp({"fan.itho": {"state": "on", "percentage": 35},
                    "sensor.calculated_fan_setting": "52"})     # soft demand: below the hard threshold
    assert app.fan_floor() == (None, None)
    app._fan_floor_now({})
    assert app.services == []
    app.states["sensor.co2"] = "1300"
    val, why = app.fan_floor()
    assert val == 100.0 and "CO2" in why
    app.states["sensor.co2"] = "700"
    app.states["sensor.delta_humidity_bathroom_indoor"] = "12"
    val, why = app.fan_floor()
    assert val == 100.0 and "vochtig" in why
    print("test_floor_triggers_and_soft_demand: ok")


def test_floor_respects_manual_override():
    app = FloorApp({"fan.itho": {"state": "on", "percentage": 35},
                    "sensor.calculated_fan_setting": "100"})
    app.st["fan_override"] = time.time() + 1800
    app._fan_floor_now({})
    assert app.services == []                     # a person just changed the fan: hands off
    print("test_floor_respects_manual_override: ok")


def test_publish_fan_sp():
    app = FloorApp({"fan.itho": {"state": "on", "percentage": 35},
                    "sensor.calculated_fan_setting": "20"})
    app.publish_fan_sp({"fan": np.array([35.0, 20.0])}, "active")
    s = app.states["sensor.ventilation_sp"]
    assert s["state"] == "35"
    app.states["sensor.calculated_fan_setting"] = "100"
    app.publish_fan_sp({"fan": np.array([35.0])}, "active")
    assert app.states["sensor.ventilation_sp"]["state"] == "100"      # the floor wins
    app.states["sensor.calculated_fan_setting"] = "20"
    app.st["fan_override"] = time.time() + 600
    app.publish_fan_sp({"fan": np.array([35.0])}, "active")
    assert app.states["sensor.ventilation_sp"]["state"] == "35"       # but a manual change freezes the plan
    print("test_publish_fan_sp: ok")


def test_cool_override_and_veto():
    # no helper: always auto, the season decides
    app = FakeCool()
    app.summer = False
    assert app.cool_override() == ("auto", "auto")
    assert app.cool_heat_veto() is False
    app.summer = True
    assert app.cool_heat_veto() is True
    # the helper decides; unknown or Dutch options are mapped; Auto is NOT a hand mode
    for val, want, bron in [("Auto", "auto", "auto"), ("Koelen", "cool", "hand"), ("Uit", "off", "hand"),
                            ("verwarmen", "heat", "hand"), ("onbekend", "auto", "auto")]:
        app = FakeCool(states={"input_select.mpc_cv_modus": val})
        app.summer = False
        assert app.cool_override() == (want, bron), val
        assert app.cool_heat_veto() == (want in ("cool", "off")), val
    # hand Verwarmen beats even the summer veto
    app = FakeCool(states={"input_select.mpc_cv_modus": "Verwarmen"})
    app.summer = True
    assert app.cool_heat_veto() is False
    assert app.cool_hand_heat_write() is None            # just writes, no crash
    print("test_cool_override_and_veto: ok")


def test_sub_dew_and_fans_interlock():
    # helper off: the dew point blocks as before
    app = FakeCool(states={"input_boolean.mpc_koelen_onder_dauwpunt": "off"})
    hot = mcc.dew_point(23.0, 85.0)                      # > 20 °C: impossible without fans
    assert app.sub_dew_allowed() == (False, None)
    assert app.cool_supply(hot) is None
    # helper on without a fans entity: allowed, the supply follows the demand to the floor
    app = FakeCool(states={"input_boolean.mpc_koelen_onder_dauwpunt": "on"})
    assert app.sub_dew_allowed() == (True, None)
    assert app.cool_supply(hot) == 12.0
    assert app.cool_supply(None) == 12.0
    # with a fans entity: it has to actually run
    app = FakeCool(states={"input_boolean.mpc_koelen_onder_dauwpunt": "on"}, cool={"fans": "switch.convectoren"})
    app.states["switch.convectoren"] = "on"
    assert app.sub_dew_allowed() == (True, True)
    assert app.cool_supply(hot) == 12.0
    app.states["switch.convectoren"] = "off"
    assert app.sub_dew_allowed() == (False, False)
    assert app.cool_supply(hot) is None                 # falls back to non-condensing
    app.states["switch.convectoren"] = "8.0"            # a power sensor above fans_min_w
    assert app.sub_dew_allowed() == (True, True)
    app.states["switch.convectoren"] = "3.0"            # below it
    assert app.sub_dew_allowed() == (False, False)
    app.states["switch.convectoren"] = "unavailable"
    assert app.sub_dew_allowed() == (False, False)
    print("test_sub_dew_and_fans_interlock: ok")


def test_write_hvac_via_select():
    # climate unavailable, select available: the select is the real switch
    app = FakeCool(states={"select.tuya_heat_pump_local_d0xizu_work_mode": "Hot Water + Heating",
                           "climate.heating_tuya_heat_pump_local_d0xizu": "unavailable"})
    assert app._write_hvac("cool") is True
    assert ("select/select_option", {"entity_id": "select.tuya_heat_pump_local_d0xizu_work_mode",
                                     "option": "Hot Water + Cooling"}) in app.services
    assert any("work mode" in e for e in app.events)
    # heat and off map to their own work modes
    app2 = FakeCool(states={"select.tuya_heat_pump_local_d0xizu_work_mode": "Hot Water + Cooling"})
    assert app2._write_hvac("heat") is True
    assert ("select/select_option", {"entity_id": "select.tuya_heat_pump_local_d0xizu_work_mode",
                                     "option": "Hot Water + Heating"}) in app2.services
    assert app2._write_hvac("off") is True
    assert ("select/select_option", {"entity_id": "select.tuya_heat_pump_local_d0xizu_work_mode",
                                     "option": "Hot Water"}) in app2.services
    # both unavailable: no write at all
    app3 = FakeCool(states={"climate.heating_tuya_heat_pump_local_d0xizu": "unavailable"})
    assert app3._write_hvac("cool") is False
    # no duplicate write when the select already sits on the target
    app4 = FakeCool(states={"select.tuya_heat_pump_local_d0xizu_work_mode": "Hot Water + Cooling"})
    assert app4._write_hvac("cool") is True
    assert app4.services == []
    print("test_write_hvac_via_select: ok")


def test_publish_winter_with_dew_point():
    app = FakeCool(states={"sensor.average_air_temperature": "22.0", "sensor.average_house_humidity": "50"})
    app.summer = False
    app.publish_cooling()
    s = app.states["sensor.mpc_cooling"]
    assert s["state"] == "winter"
    assert 10.5 < s["attributes"]["dauwpunt"] < 11.5    # dew point of 22 °C / 50 %: now also in winter
    assert s["attributes"]["modus"] == "auto" and s["attributes"]["modus_bron"] == "auto"
    assert s["attributes"]["sub_dew"] is False and s["attributes"]["fans_ok"] is None
    # hand modes show up in the state and attributes
    app = FakeCool(states={"input_select.mpc_cv_modus": "Koelen"})
    app.summer = False
    app.publish_cooling()
    s = app.states["sensor.mpc_cooling"]
    assert s["state"] == "koelen (hand, geen vraag)"
    assert s["attributes"]["modus"] == "koelen" and s["attributes"]["modus_bron"] == "hand"
    app = FakeCool(states={"input_select.mpc_cv_modus": "Uit"})
    app.publish_cooling()
    assert app.states["sensor.mpc_cooling"]["state"] == "uit (hand)"
    print("test_publish_winter_with_dew_point: ok")


def test_publish_cool_w_while_running():
    # fase 3: while the compressor cools, the measured capacity lands in attribute cool_w (abs W);
    # without a run, or with an invalid reading, the lane stays away (None)
    cap = "sensor.tuya_heat_pump_local_d0xizu_heating_cooling_capacity"
    app = FakeCool(states={"sensor.average_air_temperature": "24.0",
                           "sensor.average_house_humidity": "50", cap: "-820"})
    app.summer = True
    app.st["cool_running"] = True
    app.publish_cooling()
    assert app.states["sensor.mpc_cooling"]["attributes"]["cool_w"] == 820
    app.st["cool_running"] = False                 # geen compressor: geen baan
    app.publish_cooling()
    assert app.states["sensor.mpc_cooling"]["attributes"]["cool_w"] is None
    app.st["cool_running"] = True
    app.states[cap] = "unavailable"                # ongeldige meting: geen baan
    app.publish_cooling()
    assert app.states["sensor.mpc_cooling"]["attributes"]["cool_w"] is None
    print("test_publish_cool_w_while_running: ok")


def test_summer_control_hand_modes():
    # hand Uit in winter: everything off except hot water, with a one-time note
    app = FakeCool(states={"input_select.mpc_cv_modus": "Uit",
                           "select.tuya_heat_pump_local_d0xizu_work_mode": "Hot Water + Heating"})
    app.summer = False
    ctx = {"upper": np.array([[25.5, 25.5]])}
    app.summer_control(None, ctx, {"Tz": np.array([26.0, 26.0])}, np.array([[20.0, 20.0]]), np.zeros(2, bool))
    assert app.st["cool_valves"] == {"living": False, "bedroom": False}
    assert app.st["cool_running"] is False and app.st["cool_need"] is False
    assert ("select/select_option", {"entity_id": "select.tuya_heat_pump_local_d0xizu_work_mode",
                                     "option": "Hot Water"}) in app.services
    assert any("handmatig op Uit" in e for e in app.events)
    assert not any(s == "climate/set_temperature" for s, kw in app.services)   # no valve writes
    # hand Koelen in winter: the cooling regime runs on request, with a one-time note
    app2 = FakeCool(states={"input_select.mpc_cv_modus": "Koelen",
                            "select.tuya_heat_pump_local_d0xizu_work_mode": "Hot Water + Heating",
                            "sensor.average_air_temperature": "22.0",
                            "sensor.average_house_humidity": "50",
                            "climate.living": {"state": "25.1", "temperature": 25.0},
                            "climate.bedroom": {"state": "23.0", "temperature": 19.0}})
    app2.summer = False
    app2.st["cool_off_t"] = 0
    app2.summer_control(None, ctx, {"Tz": np.array([25.1, 23.0])}, np.array([[20.0, 19.0]]), np.zeros(2, bool))
    assert app2.st["cool_running"] is True and app2.st["cool_valves"]["living"] is True
    assert ("select/select_option", {"entity_id": "select.tuya_heat_pump_local_d0xizu_work_mode",
                                     "option": "Hot Water + Cooling"}) in app2.services
    assert any("buiten het zomerseizoen" in e for e in app2.events)
    # a second cycle does not repeat the notes (6 h debounce)
    n = len([e for e in app2.events if "buiten het zomerseizoen" in e])
    app2.summer_control(None, ctx, {"Tz": np.array([25.1, 23.0])}, np.array([[20.0, 19.0]]), np.zeros(2, bool))
    assert len([e for e in app2.events if "buiten het zomerseizoen" in e]) == n
    print("test_summer_control_hand_modes: ok")


if __name__ == "__main__":
    test_season_hysteresis()
    test_season_calendar_window()
    test_dew_point_and_supply()
    test_summer_control_writes_valves_and_hvac()
    test_summer_control_blocked_by_dew_point()
    test_summer_control_winter_guard()
    test_hvac_unavailable_no_writes()
    test_floor_only_up()
    test_floor_triggers_and_soft_demand()
    test_floor_respects_manual_override()
    test_publish_fan_sp()
    test_cool_override_and_veto()
    test_sub_dew_and_fans_interlock()
    test_write_hvac_via_select()
    test_publish_winter_with_dew_point()
    test_summer_control_hand_modes()
    print("16/16 ok")
