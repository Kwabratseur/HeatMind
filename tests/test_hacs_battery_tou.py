"""Deye-style time-of-use driver: one slot spanning the day, HeatMind sets its target charge,
charge option and grid-charge current (and its discharge limit), a dry-run preview while Battery
control is off, and a follow check that judges direction (a discharge only covers the house).

Run: python3 tests/test_hacs_battery_tou.py
"""
import asyncio
import datetime
import importlib.util
import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location("rg_battery_tou", os.path.join(HERE, "test_hacs_runtime_guards.py"))
rg = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rg)
actuators, S, FakeStates, FakeServices, FakeEntry, _engine_with = (
    rg.actuators, rg.S, rg.FakeStates, rg.FakeServices, rg.FakeEntry, rg._engine_with)

BCFG = {"power": "number.p1_power", "tou_soc": "number.p1_soc", "tou_charge": "select.p1_charging",
        "charge_current": "number.grid_current", "volt": "sensor.bat_v", "charge_positive": False,
        "actual": "sensor.bat_power", "max_discharge_w": 8000}


def _table(control="on", **over):
    t = {"switch.mpc_heating_active": S("on"), "switch.mpc_heating_battery_control": S(control),
         "climate.bedroom": S("heat", current_temperature=20.0, temperature=20.0, min_temp=5, max_temp=30),
         "number.p1_power": S("15000", min=0, max=32000), "number.p1_soc": S("80", min=0, max=100),
         "select.p1_charging": S("Disabled", options=["Disabled", "Grid", "Generator", "Both"]),
         "number.grid_current": S("40", min=0, max=350), "sensor.bat_v": S("52.0"), "sensor.bat_power": S("0")}
    t.update(over)
    return t


def _run(table, battery, act=None):
    eng = _engine_with(table)
    if act is not None:
        eng._act.update(act)
    plan = {"zones": {"bedroom": {"sp_now": 20.0}}, "measured": {"bedroom": 20.0}, "battery": battery}
    cfg = {"extras": {"battery": dict(BCFG)}}
    hass = types.SimpleNamespace(states=FakeStates(table))
    hass.services = FakeServices(hass, lambda e, v, c: None)
    out = asyncio.run(actuators.async_apply_plan(hass, FakeEntry(), eng.house["zones"], plan, cfg, act=eng._act))
    calls = [c for c in hass.services.calls
             if "." in c[2].get("entity_id", "") and c[2]["entity_id"].split(".")[1].startswith(("p1_", "grid_"))]
    return out, calls, eng._act


def test_targets():
    t = actuators.tou_targets
    # charge 2 kW from the grid up to 85 %
    assert t({"power_w": 2000, "soc_next_pct": 84.2, "grid_w": 2500, "grid_charge": True}, 80, 52.0) == \
        {"charging": "Grid", "soc": 85, "power": 32000.0, "amps": 39.0}
    # charge from the sun (no grid import planned): no grid charging
    assert t({"power_w": 1500, "soc_next_pct": 82, "grid_w": -300}, 80, 52.0)["charging"] == "Disabled"
    # discharge: down to where the plan ends this step, never below the floor, limited to |P|
    assert t({"power_w": -2280, "soc_next_pct": 77.6, "floor_pct": 30}, 80, 52.0) == \
        {"charging": "Disabled", "soc": 77, "power": 32000.0, "amps": None}
    assert t({"power_w": -2280, "soc_next_pct": 20.0, "floor_pct": 30}, 31, 52.0)["soc"] == 30
    # hold: target = now, discharge limit 0
    assert t({"power_w": 0}, 83.4, 52.0) == {"charging": "Disabled", "soc": 84, "power": 0.0, "amps": None}
    # amps clamp to the entity's range
    assert t({"power_w": 20000, "soc_next_pct": 90}, 80, 50.0, (0, 100))["amps"] == 100.0


def test_writes_slot_targets_only_with_control():
    bat = {"soc_pct": 80.0, "cmd": {"power_w": 2000, "soc_next_pct": 84.2, "grid_w": 2500, "grid_charge": True,
                                    "min_soc_pct": 10.0}}
    out, calls, _ = _run(_table(), bat)
    assert ("select", "select_option", {"entity_id": "select.p1_charging", "option": "Grid"}) in calls
    assert ("number", "set_value", {"entity_id": "number.p1_soc", "value": 85.0}) in calls
    assert ("number", "set_value", {"entity_id": "number.grid_current", "value": 39.0}) in calls
    assert out["battery_tou"]["soc"] == 85.0 and out["battery_preview"]["charging"] == "Grid"
    # control off: preview only, nothing written
    out, calls, _ = _run(_table(control="off"), bat)
    assert calls == [] and out["battery_preview"]["soc"] == 85 and "battery_tou" not in out


def test_no_rewrite_when_unchanged():
    bat = {"soc_pct": 83.4, "cmd": {"power_w": 0}}
    out, calls, _ = _run(_table(**{"number.p1_soc": S("84", min=0, max=100), "number.p1_power": S("0", min=0, max=32000)}), bat)
    assert calls == [], calls


def test_follow_check_judges_direction():
    import time
    bat = {"soc_pct": 80.0, "cmd": {"power_w": -3000, "soc_next_pct": 77, "floor_pct": 30}}
    old = {"bat_last": {"p": -3000, "t": time.time() - 900}}
    # discharging 800 W to cover a small house load: not a miss (Deye: positive = discharging)
    out, _, act = _run(_table(**{"sensor.bat_power": S("800")}), bat, act=dict(old))
    assert act.get("bat_miss") == 0
    # charging while told to discharge: a miss
    out, _, act = _run(_table(**{"sensor.bat_power": S("-1500")}), bat, act=dict(old))
    assert act.get("bat_miss") == 1


def test_follow_check_full_battery_cannot_charge_is_no_miss():
    """Cende 2026-12-18: the planner scheduled +1207 W charge while the battery was at 99-100% SOC.
    The Deye correctly did nothing (a full battery cannot charge), but the follow check counted 3
    misses and switched control off. A physically impossible setpoint is not a miss."""
    import time
    old = {"bat_last": {"p": 1207, "t": time.time() - 900}, "bat_miss": 2}
    # charge setpoint + full battery: no miss, control stays on, miss count cleared
    bat = {"soc_pct": 99.5, "cmd": {"power_w": 1207, "soc_next_pct": 100, "min_soc_pct": 80}}
    out, _, act = _run(_table(**{"sensor.bat_power": S("25")}), bat, act=dict(old))
    assert act.get("bat_miss", 0) == 0, act
    assert not out.get("battery_disabled")
    assert "battery_follow" not in out       # early return: no follow evaluation at all
    # same setpoint with room to charge: a miss when the battery does nothing -> 3rd miss -> off
    bat2 = {"soc_pct": 50.0, "cmd": {"power_w": 1207, "soc_next_pct": 55, "min_soc_pct": 80}}
    out2, _, act2 = _run(_table(**{"sensor.bat_power": S("25")}), bat2, act=dict(old))
    assert out2.get("battery_disabled")
    assert out2.get("battery_follow", {}).get("misses") == 3


def test_follow_check_at_floor_cannot_discharge_is_no_miss():
    """A discharge setpoint while the battery sits at its safety floor is physically impossible:
    the inverter correctly does nothing. Not a miss."""
    import time
    old = {"bat_last": {"p": -3000, "t": time.time() - 900}, "bat_miss": 2}
    # discharge setpoint + battery at floor: no miss, control stays on
    bat = {"soc_pct": 80.5, "cmd": {"power_w": -3000, "soc_next_pct": 78, "floor_pct": 80, "min_soc_pct": 80}}
    out, _, act = _run(_table(**{"sensor.bat_power": S("0")}), bat, act=dict(old))
    assert act.get("bat_miss", 0) == 0, act
    assert not out.get("battery_disabled")
    assert "battery_follow" not in out
    # same setpoint well above the floor: battery charges instead of discharging -> 3rd miss -> off
    bat2 = {"soc_pct": 95.0, "cmd": {"power_w": -3000, "soc_next_pct": 90, "floor_pct": 80, "min_soc_pct": 80}}
    out2, _, act2 = _run(_table(**{"sensor.bat_power": S("-1500")}), bat2, act=dict(old))
    assert out2.get("battery_disabled")
    assert out2.get("battery_follow", {}).get("misses") == 3



def _own_clock(test):
    def run():
        clock = actuators._time
        try:
            test()
        finally:
            actuators._time = clock
    run.__name__, run.__doc__ = test.__name__, test.__doc__
    return run


class _Night:
    """HeatMind's cycles and its look at the battery every minute, on a clock of its own."""

    def __init__(self, soc=22.0, bcfg=None, act=None, start=1798327046.0):
        self.now, self.soc, self.watt, self.act, self.bcfg = start, soc, 0.0, dict(act or {}), dict(BCFG, **(bcfg or {}))
        actuators._time = types.SimpleNamespace(time=lambda: self.now)

    def _hass(self):
        hass = types.SimpleNamespace(states=FakeStates(_table(**{"sensor.bat_power": S(str(-self.watt))})))      # Deye: + = discharging
        hass.services = FakeServices(hass, lambda e, v, c: None)
        return hass

    def cycle(self, order=0.0, target=None):
        """One cycle: check the last order, then give the next. False when control was switched off."""
        out = {}

        async def step(name, coro):
            await coro
            out[name] = True
        ok = asyncio.run(actuators._battery_follow_check(self._hass(), self.bcfg, self.act, out, step, soc_pct=self.soc, floor_pct=10.0))
        self.act["bat_last"] = {"p": float(order), "t": self.now, **({"soc": target} if target else {})}
        return ok

    def minutes(self, n, watt, soc=None):
        self.watt = watt
        for _ in range(n):
            self.now += 60.0
            actuators.note_battery(self._hass(), self.bcfg, self.act)
        self.soc = self.soc if soc is None else soc


@_own_clock
def test_a_slot_that_ended_or_is_done_is_no_miss():
    """Cende 2026-12-27: with short charges up to the safety target the slot of 00:30 ended at 00:45 and that of
    00:45 reached its 27 % at 00:57. The battery stood still when HeatMind looked (00:47, 01:02) and, with a miss
    left over from earlier, Battery control was switched off."""
    night = _Night(act={"bat_miss": 1})
    assert night.cycle(451, 23) and night.act["bat_miss"] == 0       # 00:17: nothing was asked before: the count starts again
    night.minutes(12, 380, 23)
    night.minutes(3, 0)
    assert night.cycle(5411, 27)                                      # 00:32
    night.minutes(13, 5360, 26)
    night.minutes(2, 0)
    assert night.cycle(1353, 27) and night.act["bat_miss"] == 0       # 00:47: the slot had ended, short of its target
    night.minutes(10, 1303, 27)
    night.minutes(5, 0)
    assert night.cycle(0) and night.act["bat_miss"] == 0              # 01:02: the target was reached


@_own_clock
def test_a_battery_that_does_nothing_is_still_switched_off():
    night = _Night()
    assert night.cycle(5411, 27)
    for k in range(2):
        night.minutes(15, 0)
        assert night.cycle(5411, 27) and night.act["bat_miss"] == k + 1
    night.minutes(15, 0)
    assert not night.cycle(5411, 27)
    # it stops halfway a long charge: that is noticed too, the good start does not count for ever
    night = _Night()
    night.cycle(5411, 90)
    night.minutes(15, 5300, 26)
    for ok in (True, True, True, False):
        assert night.cycle(5411, 90) is ok
        night.minutes(15, 0)


@_own_clock
def test_only_misses_that_follow_each_other_count():
    night = _Night()
    night.cycle(5411, 90)
    for _ in range(4):                                                # a miss, then a quarter in which nothing is asked
        night.minutes(15, 0)
        assert night.cycle(0) and night.act["bat_miss"] == 1
        night.minutes(15, 0)
        assert night.cycle(5411, 90) and night.act["bat_miss"] == 0
    # control was off, or Home Assistant down, for an hour: the old order says nothing any more
    night.act["bat_miss"] = 2
    night.now += 3600
    assert night.cycle(5411, 90) and night.act["bat_miss"] == 0


@_own_clock
def test_a_discharge_slot_followed_by_a_charge_slot_is_no_miss():
    night = _Night(soc=60.0)
    night.cycle(-500)
    night.minutes(13, -900, 58)
    night.minutes(2, 3000)                                            # the inverter already began its next slot
    assert night.cycle(3000, 70) and night.act["bat_miss"] == 0
    night = _Night(soc=60.0)
    night.cycle(-500)
    night.minutes(15, 1500)                                           # it charges all the time: the wrong way
    assert night.cycle(-500) and night.act["bat_miss"] == 1


@_own_clock
def test_charging_held_back_by_the_main_fuse_is_no_miss():
    night = _Night()
    night.cycle(5411, 90)
    night.minutes(5, 0)
    night.act["fuse_clamp_last"] = {"w": 0.0, "t": night.now}
    night.minutes(10, 0)
    assert night.cycle(5411, 90) and not night.act.get("bat_miss")
    night.minutes(15, 0)                                              # the fuse had room again
    assert night.cycle(5411, 90) and night.act["bat_miss"] == 1


@_own_clock
def test_a_power_setpoint_is_still_judged_at_the_cycle():
    """A battery with a power setpoint has no slots that end: it has to hold its power."""
    night = _Night(bcfg={"driver": "power"})
    night.cycle(3000)
    night.minutes(10, 3000)
    night.minutes(5, 0)
    assert night.cycle(3000) and night.act["bat_miss"] == 1


# ---------------------------------------------------------------- 1.53.2: settings the inverter lost
class _Inverter:
    """An inverter with time slots that shows a new setting at once and reads itself out later: a setting
    it lost is then back at its old value."""

    def __init__(self, loses=(), shows=True):
        self.now, self.loses, self.shows, self.calls, self.act = _t.time() // 3600 * 3600 + 60, set(loses), shows, [], {}
        self.states = FakeStates({e: self._state(s.state, s.attributes) for e, s in _slot_table().items()})
        self.states.table["number.inv_grid_current"] = self._state("26", {"min": 0, "max": 350})
        self.real = {e: s.state for e, s in self.states.table.items()}
        self.services = self
        actuators._time = types.SimpleNamespace(time=lambda: self.now)

    def _state(self, value, attrs):
        st = S(str(value), **attrs)
        st.last_changed = datetime.datetime.fromtimestamp(self.now, datetime.timezone.utc)
        return st

    def show(self, ent, value):
        if self.states.table[ent].state != str(value):
            self.states.table[ent] = self._state(value, self.states.table[ent].attributes)

    async def async_call(self, domain, service, data, **kw):
        ent, self.now = data["entity_id"], self.now + 0.2
        value = data.get("time") or data.get("option") or data.get("value", service[5:])
        self.calls.append(ent)
        if ent not in self.loses:
            self.real[ent] = str(value)
        if self.shows:
            self.show(ent, value)

    def cycle(self, power=10372, control="on"):
        self.show("switch.mpc_heating_battery_control", control)
        t0 = self.now // 3600 * 3600
        day = {"t": [t0 + 3600 * k for k in range(24)], "dt": [3600] * 24, "p": [power] * 3 + [0] * 21,
               "soc": [60, 80, 100] + [100] * 21, "floor": [20.0] * 24, "grid": [power + 800] * 3 + [800] * 21}
        cfg = {"extras": {"battery": dict(SLOT_CFG, charge_current="number.inv_grid_current")}}
        plan = {"zones": {}, "measured": {}, "battery": {"soc_pct": 30.0, "cmd": {"power_w": power, "schedule": day, "grid_charge": True}}}
        self.calls = []
        out = asyncio.run(actuators.async_apply_plan(self, FakeEntry(), [], plan, cfg, act=self.act))
        assert "battery_sent" not in out
        return out

    def minute(self, read=False, **kw):
        self.now += 60
        if read:
            for ent, value in self.real.items():
                self.show(ent, value)
        self.calls = []
        return asyncio.run(actuators.resend_lost(self, self.act, **kw))


AMPS = "number.inv_grid_current"


@_own_clock
def test_a_setting_the_inverter_lost_is_sent_again():
    """Cende 2026-12-27: of 15 settings in a row the inverter dropped the last two. The charge current stayed
    26 A instead of 195 A, so it charged at 1.3 kW until the next cycle."""
    inv = _Inverter(loses=[AMPS])
    inv.cycle()
    wanted = inv.states.get(AMPS).state
    assert len(inv.calls) > 5 and AMPS in inv.calls[-2:] and float(wanted) > 190
    assert inv.minute() == [] and inv.calls == []                     # it still shows what was sent
    inv.loses.clear()
    assert inv.minute(read=True) == ["battery_charge_current"] and inv.calls == [AMPS]     # only what is missing
    assert inv.real[AMPS] == wanted
    assert inv.minute(read=True) == [] and inv.calls == []
    assert inv.act["bat_resent"]["n"] == 1 and inv.cycle()["battery_resent"]["last"] == ["battery_charge_current"]
    assert inv.calls == []                                            # nothing left for the cycle to repair


@_own_clock
def test_a_setting_that_stays_lost_is_not_sent_for_ever():
    inv = _Inverter(loses=[AMPS])
    inv.cycle()
    assert [len(inv.minute(read=True)) for _ in range(6)] == [1, 1, 1, 0, 0, 0]
    inv.cycle()                                                       # the next cycle begins again
    assert inv.calls == [AMPS] and len(inv.minute(read=True)) == 1


@_own_clock
def test_what_somebody_else_set_is_not_a_loss():
    inv = _Inverter()
    inv.cycle()
    inv.real[AMPS] = "100"                                            # by hand, or rounded by the device
    assert inv.minute(read=True) == [] and inv.calls == []


@_own_clock
def test_nothing_is_sent_again_without_control_or_room_on_the_fuse():
    inv = _Inverter(loses=[AMPS])
    inv.cycle()
    assert inv.minute(read=True, headroom_w=6000.0) == []             # the car began to charge: 10 kW does not fit now
    assert inv.minute(read=True, headroom_w=14000.0) == ["battery_charge_current"]
    for ent in ("switch.mpc_heating_battery_control", "switch.mpc_heating_active"):
        inv.real[ent] = "off"
        assert inv.minute(read=True) == []
        inv.real[ent] = "on"
    assert inv.minute(read=True) == ["battery_charge_current"]
    # the fuse guard lowered the charge current itself: the plan's current does not come back within the cycle
    inv.cycle()
    cfg = {"extras": {"battery": dict(SLOT_CFG, charge_current=AMPS)}}
    out = asyncio.run(actuators.apply_fuse_clamp(inv, cfg, 1360.0, act=inv.act))
    assert out == {"fuse_clamp_amps": True} and inv.states.get(AMPS).state == "26.0"
    assert inv.minute() == []
    # Home Assistant was down for a while: the old order says nothing any more
    inv = _Inverter(loses=[AMPS])
    inv.cycle()
    inv.now += 3600
    assert inv.minute(read=True) == []


@_own_clock
def test_a_device_that_shows_a_setting_only_after_its_read_out_gets_the_time():
    inv = _Inverter(shows=False)
    inv.cycle()
    assert [inv.minute() for _ in range(4)] == [[]] * 4               # nothing is known yet
    assert inv.minute(read=True) == []                                # and all of it arrived
    inv = _Inverter(loses=[AMPS], shows=False)
    inv.cycle()
    inv.loses.clear()
    assert [len(inv.minute(read=k == 3)) for k in range(6)] == [0, 0, 0, 0, 1, 0]


@_own_clock
def test_a_new_cycle_goes_before_what_was_lost():
    inv = _Inverter(loses=[AMPS])
    inv.cycle()
    inv.minute(read=True)
    inv.cycle(power=0)                                                # the plan stopped charging
    assert not any(o["key"] == "battery_charge_current" for o in inv.act["bat_sent"].values())
    assert inv.minute(read=True) == []
    # a cycle that begins while settings are sent again: the rest of the old ones is dropped
    inv = _Inverter()
    before = dict(inv.real)
    inv.cycle()
    inv.real = before
    sent, call = [], inv.async_call

    async def begins(domain, service, data, **kw):
        sent.append(data["entity_id"])
        inv.act["bat_sent"] = {}
        await call(domain, service, data, **kw)
    inv.async_call = begins
    inv.minute(read=True)
    assert len(sent) == 1


@_own_clock
def test_a_write_that_fails_is_tried_again():
    inv = _Inverter()
    call = inv.async_call

    async def fails(domain, service, data, **kw):
        if data["entity_id"] == AMPS:
            raise TimeoutError
        await call(domain, service, data, **kw)
    inv.async_call = fails
    assert "battery_charge_current" in inv.cycle()["errors"]
    assert [len(inv.minute()) for _ in range(5)] == [0, 0, 0, 0, 1]   # fails again: only a line in the log
    inv.async_call = call
    assert [len(inv.minute()) for _ in range(5)] == [0, 0, 0, 0, 1] and float(inv.real[AMPS]) > 190


# ---------------------------------------------------------------- 1.38: whole-day slots and reserve
import time as _t

SLOT_CFG = {"power": "number.inv_program_1_power", "tou_soc": "number.inv_program_1_soc",
            "tou_charge": "select.inv_program_1_charging", "tou_time": "time.inv_program_1_time",
            "tou_count": 6, "charge_current": "number.grid_current", "volt": "sensor.bat_v",
            "grid_charge": "switch.inv_grid_charging", "charge_positive": False, "actual": "sensor.bat_power",
            "max_w": 3000, "max_discharge_w": 8000}


def _slot_table(control="on"):
    t = _table(control=control)
    for n, hh in enumerate(["01:00", "05:00", "09:00", "13:00", "17:00", "21:00"], start=1):
        t[f"time.inv_program_{n}_time"] = S(hh + ":00")
        t[f"number.inv_program_{n}_soc"] = S("80", min=0, max=100)
        t[f"number.inv_program_{n}_power"] = S("15000", min=0, max=32000)
        t[f"select.inv_program_{n}_charging"] = S("Disabled", options=["Disabled", "Grid", "Generator", "Both"])
    t["switch.inv_grid_charging"] = S("off")
    return t


def _sched_day(t0):
    # now hold at 60 for 3 h, discharge to 30 for 3 h, hold, grid charge 02-05 to 90, hold
    rows = [(0, 60, 500)] * 3 + [(-2000, 50, 0), (-2000, 40, 0), (-2000, 30, 0)] + [(0, 30, 300)] * 6 + \
           [(3000, 60, 3500), (3000, 75, 3500), (3000, 90, 3500)] + [(0, 90, 400)] * 9
    return {"t": [t0 + 3600 * k for k in range(24)], "dt": [3600] * 24, "p": [r[0] for r in rows],
            "soc": [r[1] for r in rows], "floor": [20.0] * 24, "grid": [r[2] for r in rows]}


def _run_slots(table, bat, act=None):
    eng = _engine_with(table)
    if act is not None:
        eng._act.update(act)
    plan = {"zones": {"bedroom": {"sp_now": 20.0}}, "measured": {"bedroom": 20.0}, "battery": bat}
    cfg = {"extras": {"battery": dict(SLOT_CFG)}}
    hass = types.SimpleNamespace(states=FakeStates(table))
    hass.services = FakeServices(hass, lambda e, v, c: None)
    out = asyncio.run(actuators.async_apply_plan(hass, FakeEntry(), eng.house["zones"], plan, cfg, act=eng._act))
    calls = [c for c in hass.services.calls if ".inv_" in c[2].get("entity_id", "") or "grid_current" in c[2].get("entity_id", "")]
    return out, calls, eng._act


def test_slot_entities_derived():
    hass = types.SimpleNamespace(states=FakeStates(_slot_table()))
    ids = actuators.slot_entities(hass, "number.inv_program_1_soc", 6)
    assert ids[5] == "number.inv_program_6_soc"
    assert actuators.slot_entities(hass, "number.inv_program_1_soc", 7) is None
    assert actuators.battery_driver({"tou_soc": "x"}) == "slots" and actuators.battery_driver({"reserve": "x"}) == "reserve"
    assert actuators.battery_driver({"power": "x"}) == "power" and actuators.battery_driver({"driver": "power", "tou_soc": "x"}) == "power"


def test_whole_day_slots_written_and_then_quiet():
    t0 = _t.time() // 3600 * 3600
    bat = {"soc_pct": 60.0, "cmd": {"power_w": 0, "schedule": _sched_day(t0), "grid_charge": True}}
    out, calls, act = _run_slots(_slot_table(), bat)
    assert ("switch", "turn_on", {"entity_id": "switch.inv_grid_charging"}) in calls   # master switch on
    assert out["battery_preview"]["slots"] and act.get("bat_slot_cur")
    # apply the writes to the table (any time zone: some starts may already match)
    tab = _slot_table()
    for dom, svc, data in calls:
        e = data["entity_id"]
        if svc == "set_value" and "time" in data:
            tab[e] = S(data["time"])
        elif svc == "set_value":
            tab[e] = S(str(data["value"]), **{k: v for k, v in tab[e].attributes.items()})
        elif svc == "select_option":
            tab[e] = S(data["option"], options=tab[e].attributes["options"])
        elif svc in ("turn_on", "turn_off"):
            tab[e] = S(svc[5:])
    starts = [str(tab[f"time.inv_program_{n}_time"].state)[:5] for n in range(1, 7)]
    assert starts == sorted(starts) and len(set(starts)) == 6, starts       # ascending, distinct
    grid = [n for n in range(1, 7) if tab[f"select.inv_program_{n}_charging"].state == "Grid"]
    assert len(grid) == 1                                                   # the night charge slot
    assert tab[f"number.inv_program_{grid[0]}_soc"].state in ("90", "90.0")
    # run again: nothing new to write
    out2, calls2, _ = _run_slots(tab, bat, act=dict(act))
    assert calls2 == [], calls2
    # control off: preview only
    out3, calls3, _ = _run_slots(_slot_table(control="off"), bat)
    assert calls3 == [] and out3["battery_preview"]["slots"]


def test_slot_charge_current_follows_the_fuse():
    """A grid-charging slot writes the current for the power the fuse allows now (the engine's
    fuse-clamped command), not the slot's planned power."""
    t0 = _t.time() // 3600 * 3600
    sched = _sched_day(t0 - 12 * 3600)          # now in the grid-charge hours (3000 W planned)
    tab = _slot_table()
    tab["number.grid_current"] = S("0", min=0, max=350)
    bat = {"soc_pct": 60.0, "cmd": {"power_w": 3000, "schedule": sched, "grid_charge": True}}
    out, calls, _ = _run_slots(tab, bat)
    full = [c for c in calls if c[2]["entity_id"] == "number.grid_current"]
    assert full and full[-1][2]["value"] == 58, full                 # 3000 W / 52 V
    bat = {"soc_pct": 60.0, "cmd": {"power_w": 1000, "schedule": sched, "grid_charge": True}}
    out, calls, _ = _run_slots(tab, bat)
    cut = [c for c in calls if c[2]["entity_id"] == "number.grid_current"]
    assert cut and cut[-1][2]["value"] == 20 and out.get("battery_fuse_w") == 1000, (cut, out)


def test_slot_follows_the_plan_step_and_the_check_uses_the_slot():
    """A grid-charge slot spanning several plan steps: the current follows the plan's step (not the
    slot's average); with no charge in this step the current goes to 0. The follow check then
    compares with what was written, so a merged slot no longer trips it."""
    t0 = _t.time() // 3600 * 3600
    sched = _sched_day(t0 - 12 * 3600)
    tab = _slot_table()
    tab["number.grid_current"] = S("0", min=0, max=350)
    out, calls, act = _run_slots(tab, {"soc_pct": 60.0, "cmd": {"power_w": 5200, "schedule": sched, "grid_charge": True}})
    cur = [c for c in calls if c[2]["entity_id"] == "number.grid_current"]
    assert cur[-1][2]["value"] == 100 and out["battery_slot_expect"] == 5200, (cur, out)   # 5200 W / 52 V
    assert act["bat_last"]["p"] == 5200 and act["bat_last"]["soc"] == 90        # done at the slot's target charge
    out, calls, act = _run_slots(tab, {"soc_pct": 60.0, "cmd": {"power_w": 0, "schedule": sched, "grid_charge": True}})
    cur = [c for c in calls if c[2]["entity_id"] == "number.grid_current"]
    assert all(c[2]["value"] == 0 for c in cur) and out["battery_slot_expect"] == 0, (cur, out)   # already 0: no write


def test_reserve_driver():
    t0 = _t.time() // 3600 * 3600
    sched = _sched_day(t0)
    table = _table()
    table["number.pw_reserve"] = S("20", min=0, max=100)
    table["switch.pw_grid"] = S("on")
    eng = _engine_with(table)
    plan = {"zones": {"bedroom": {"sp_now": 20.0}}, "measured": {"bedroom": 20.0},
            "battery": {"soc_pct": 60.0, "cmd": {"power_w": 0, "schedule": sched}}}
    cfg = {"extras": {"battery": {"reserve": "number.pw_reserve", "grid_charge": "switch.pw_grid"}}}
    hass = types.SimpleNamespace(states=FakeStates(table))
    hass.services = FakeServices(hass, lambda e, v, c: None)
    out = asyncio.run(actuators.async_apply_plan(hass, FakeEntry(), eng.house["zones"], plan, cfg, act=eng._act))
    calls = [c for c in hass.services.calls if ".pw_" in c[2].get("entity_id", "")]
    assert ("number", "set_value", {"entity_id": "number.pw_reserve", "value": 60.0}) in calls     # hold
    assert ("switch", "turn_off", {"entity_id": "switch.pw_grid"}) in calls
    assert out["battery_preview"]["action"] == "hold"

# ---------------------------------------------------------------- 1.41.3: sell / export work mode

def _sell_setup(power_w=-3000, grid0=-1500, wm_state="Zero Export To CT", peak_state=None):
    t0 = _t.time() // 3600 * 3600
    sched = _sched_day(t0)
    sched["p"][0] = power_w
    sched["grid"][0] = grid0
    tab = _slot_table()
    tab["select.inv_work_mode"] = S(wm_state, options=["Zero Export To CT", "Sell First"])
    bcfg = dict(SLOT_CFG, work_mode="select.inv_work_mode", work_sell="Sell First", work_zero="Zero Export To CT")
    if peak_state is not None:
        tab["switch.inv_peak_shaving"] = S(peak_state)
        bcfg["peak_shaving"] = "switch.inv_peak_shaving"
    bat = {"soc_pct": 60.0, "cmd": {"power_w": power_w, "schedule": sched, "grid_charge": False}}
    return tab, bcfg, bat


def _run_sell(tab, bcfg, bat, act=None):
    eng = _engine_with(tab)
    if act is not None:
        eng._act.update(act)
    plan = {"zones": {"bedroom": {"sp_now": 20.0}}, "measured": {"bedroom": 20.0}, "battery": bat}
    cfg = {"extras": {"battery": bcfg}}
    hass = types.SimpleNamespace(states=FakeStates(tab))
    hass.services = FakeServices(hass, lambda e, v, c: None)
    out = asyncio.run(actuators.async_apply_plan(hass, FakeEntry(), eng.house["zones"], plan, cfg, act=eng._act))
    return out, hass, eng


def test_work_mode_sell_written_on_sell_step():
    tab, bcfg, bat = _sell_setup()
    eng = _engine_with(tab)
    plan = {"zones": {"bedroom": {"sp_now": 20.0}}, "measured": {"bedroom": 20.0}, "battery": bat}
    cfg = {"extras": {"battery": bcfg}}
    hass = types.SimpleNamespace(states=FakeStates(tab))
    hass.services = FakeServices(hass, lambda e, v, c: None)
    asyncio.run(actuators.async_apply_plan(hass, FakeEntry(), eng.house["zones"], plan, cfg, act=eng._act))
    wm = [c for c in hass.services.calls if c[2].get("entity_id") == "select.inv_work_mode"]
    assert wm == [("select", "select_option", {"entity_id": "select.inv_work_mode", "option": "Sell First"})], wm


def test_work_mode_zero_export_written_when_not_selling():
    tab, bcfg, bat = _sell_setup(power_w=0, grid0=500, wm_state="Sell First")   # hold step, mode still sell
    eng = _engine_with(tab)
    plan = {"zones": {"bedroom": {"sp_now": 20.0}}, "measured": {"bedroom": 20.0}, "battery": bat}
    cfg = {"extras": {"battery": bcfg}}
    hass = types.SimpleNamespace(states=FakeStates(tab))
    hass.services = FakeServices(hass, lambda e, v, c: None)
    asyncio.run(actuators.async_apply_plan(hass, FakeEntry(), eng.house["zones"], plan, cfg, act=eng._act))
    wm = [c for c in hass.services.calls if c[2].get("entity_id") == "select.inv_work_mode"]
    assert wm == [("select", "select_option", {"entity_id": "select.inv_work_mode", "option": "Zero Export To CT"})], wm


def test_peak_shaving_off_on_sell_step_and_quiet_when_unchanged():
    tab, bcfg, bat = _sell_setup(peak_state="on")
    _, hass, _ = _run_sell(tab, bcfg, bat)
    ps = [c for c in hass.services.calls if c[2].get("entity_id") == "switch.inv_peak_shaving"]
    assert ps == [("switch", "turn_off", {"entity_id": "switch.inv_peak_shaving"})], ps
    tab["switch.inv_peak_shaving"] = S("off")
    _, hass2, _ = _run_sell(tab, bcfg, bat)
    ps2 = [c for c in hass2.services.calls if c[2].get("entity_id") == "switch.inv_peak_shaving"]
    assert ps2 == [], ps2


def test_peak_shaving_restored_when_not_selling():
    tab, bcfg, bat = _sell_setup(power_w=0, grid0=500, peak_state="off")
    _, hass, _ = _run_sell(tab, bcfg, bat)
    ps = [c for c in hass.services.calls if c[2].get("entity_id") == "switch.inv_peak_shaving"]
    assert ps == [("switch", "turn_on", {"entity_id": "switch.inv_peak_shaving"})], ps


def test_sell_with_peak_shaving_on_is_not_a_follow_miss():
    import time as tt
    tab, bcfg, bat = _sell_setup(wm_state="Sell First", peak_state="on")
    tab["sensor.bat_power"] = S("-1500")
    act = {"bat_slot_action": "sell", "bat_last": {"p": -3000, "t": tt.time() - 900}}
    _, _, eng = _run_sell(tab, bcfg, bat, act)
    assert eng._act.get("bat_miss", 0) == 0
    tab["switch.inv_peak_shaving"] = S("off")
    act = {"bat_slot_action": "sell", "bat_last": {"p": -3000, "t": tt.time() - 900}, "bat_miss": 0}
    _, _, eng2 = _run_sell(tab, bcfg, bat, act)
    assert eng2._act.get("bat_miss") == 1


def test_sell_in_zero_export_mode_is_not_a_follow_miss():
    # anti-pingpong: a sell slot while the inverter is still in zero-export mode cannot export —
    # the mode write is in flight, so this must not count as the battery refusing to follow
    import time as tt
    tab, bcfg, bat = _sell_setup()
    eng = _engine_with(tab)
    eng._act.update({"bat_slot_action": "sell", "bat_last": {"p": -3000, "t": tt.time() - 900}})
    tab["sensor.bat_power"] = S("-1500")                   # told to discharge/sell, measures charging (clipped at CT)
    plan = {"zones": {"bedroom": {"sp_now": 20.0}}, "measured": {"bedroom": 20.0}, "battery": bat}
    cfg = {"extras": {"battery": bcfg}}
    hass = types.SimpleNamespace(states=FakeStates(tab))
    hass.services = FakeServices(hass, lambda e, v, c: None)
    asyncio.run(actuators.async_apply_plan(hass, FakeEntry(), eng.house["zones"], plan, cfg, act=eng._act))
    assert eng._act.get("bat_miss", 0) == 0
    # same situation without the sell flag (plain discharge miss) still counts
    eng._act.update({"bat_slot_action": "discharge", "bat_miss": 0,
                     "bat_last": {"p": -3000, "t": tt.time() - 900}})   # setpoint old enough to judge
    hass2 = types.SimpleNamespace(states=FakeStates(tab))
    hass2.services = FakeServices(hass2, lambda e, v, c: None)
    asyncio.run(actuators.async_apply_plan(hass2, FakeEntry(), eng.house["zones"], plan, cfg, act=eng._act))
    assert eng._act.get("bat_miss") == 1


def test_slot_plan_follows_the_schedule():
    t0 = _t.time() // 3600 * 3600
    bat = {"soc_pct": 60.0, "plan": {"buy_h": [0.1] * 4 + [0.45] * 4 + [0.2] * 16},
           "cmd": {"power_w": 0, "schedule": _sched_day(t0)}}
    sp = actuators._slot_plan(None, SLOT_CFG, bat, {})
    assert sp and sp["slots"] and sp["slots"][sp["now"]]


def test_slot_plan_keep_requires_the_same_action():
    t0 = _t.time() // 3600 * 3600
    bat = {"soc_pct": 60.0, "plan": {"buy_h": [0.2] * 24},
           "cmd": {"power_w": 0, "schedule": _sched_day(t0)}}
    baseline = actuators._slot_plan(None, SLOT_CFG, bat, {})
    action = baseline["slots"][baseline["now"]]["action"]
    old = {"bat_slot_cur": t0 - 1800, "bat_slot_action": action}
    kept = actuators._slot_plan(None, SLOT_CFG, bat, old)
    assert kept["current"] == t0 - 1800
    old["bat_slot_action"] = "discharge" if action != "discharge" else "hold"
    changed = actuators._slot_plan(None, SLOT_CFG, bat, old)
    assert changed == baseline


def test_late_keep_preserves_grid_charge_and_writes_it():
    t0 = _t.time() // 900 * 900
    rows = []
    for k in range(96):
        if k == 0:
            rows.append((-2328, 21.2, 9100))
        elif 26 <= k < 30:
            rows.append((7000, 36.6 + (k - 26) * 5, 8000))
        else:
            rows.append((0, 21.2 if k < 26 else 60.0, 500))
    sch = {"t": [t0 + k * 900 for k in range(96)], "dt": [900] * 96,
           "p": [r[0] for r in rows], "soc": [r[1] for r in rows],
           "floor": [20.0] * 96, "grid": [r[2] for r in rows]}
    bat = {"soc_pct": 23.0, "plan": {"buy_h": [0.3] * 24},
           "cmd": {"power_w": -2328, "schedule": sch, "grid_charge": True}}
    old = {"bat_slot_cur": t0 - 22 * 3600, "bat_slot_action": "discharge"}
    sp = actuators._slot_plan(None, SLOT_CFG, bat, old)
    assert any(s["grid"] for s in sp["slots"])
    assert sp["slots"][sp["now"]]["action"] == "discharge"
    out, calls, act = _run_slots(_slot_table(), bat, old)
    assert any(c[0] == "select" and c[1] == "select_option" and c[2].get("option") == "Grid" for c in calls)
    assert ("switch", "turn_on", {"entity_id": "switch.inv_grid_charging"}) in calls
    assert out["battery_preview"]["slots"]
    assert act["bat_slot_action"] == "discharge"


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
