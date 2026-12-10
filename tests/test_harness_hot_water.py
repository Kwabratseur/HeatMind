"""Hot water ready for the evening showers, through the whole cycle (engine, actuators, sensor data).

Replaces the fixed 'powerful 18:00-22:00' automation: the boiler is preloaded in the cheapest hours
before 'ready by', reheated during the window as far as the learned showers need, and the heat
pump's boost is used only when the normal reheat cannot keep up. The family's showers are learned
from minute samples (tank drop, bathroom humidity).

Run:  python3 tests/test_harness_hot_water.py   (needs numpy and moprecont)
"""
import datetime as dt
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import houses, pipeline  # noqa: E402

BOILER = "number.boiler_setpoint"
BOOST = "select.wp_powerful"
TUE = houses.NOW - 12 * 3600          # Tuesday 8 Dec 2026, 00:00 local


def at(h, m=0, day=0):
    return TUE + day * 86400 + h * 3600 + m * 60


def run(p, now, eng=None, hass=None):
    res = pipeline.run(p, now=now, marker_on=True, fitted=True, outlook=False, eng=eng, hass=hass)
    assert res.ok, res.problems
    return res


def cheap_afternoon(p):
    p.states["sensor.stroomprijs"] = ("0.28", {"forecast": houses.price_forecast(
        now=at(0), hours=72, cheap=(13, 14), low=0.08, peak=(17, 18, 19, 20, 21), high=0.42)})
    return p


def boiler_writes(res):
    return [d["value"] for _, _, d in res.writes_to(BOILER)]


def test_preload_happens_in_the_cheap_hours_before_ready_by():
    p = cheap_afternoon(houses.with_shower_plan(houses.profile("L4+"), showers=4, minutes=9))
    eng, hass = pipeline.make_engine(p, now=at(12), marker_on=True, fitted=True, outlook=False)
    noon = run(p, at(12), eng, hass)
    dl = noon.plan["extras"]["boiler"]["deadline"]
    # the deadline's own preload starts in the cheap hours (the price-band plan may load earlier too)
    assert 13 <= dt.datetime.fromtimestamp(dl["load_start"]).hour <= 14, dl
    assert dl["preload_c"] > 55 and dl["min_in_window"] >= 42.0, dl
    # at the load start the preload is written at once (the noon write does not hold it back for an
    # hour); the plan is re-made every cycle, so the value is the one this cycle's plan asks for
    start = dt.datetime.fromtimestamp(dl["load_start"])
    res = run(p, at(start.hour, start.minute), eng, hass)
    b = res.plan["extras"]["boiler"]
    assert boiler_writes(res) == [b["deadline"]["preload_c"]], (res.calls, b["deadline"])
    assert b["deadline"]["preload_c"] > b["deadline"]["band_now"] + 0.4, b["deadline"]
    assert "klaar om 18:30" in b["reason"], b["reason"]


def test_no_boost_outside_the_window_and_none_when_the_tank_copes():
    p = houses.with_shower_plan(houses.profile("L4+"), showers=2, minutes=6)
    res = run(p, at(12))
    assert not res.writes_to(BOOST), res.calls                  # select already 'Off', plan says off
    p.states["sensor.boiler_temp"] = "57"
    res = run(p, at(19, 30))
    b = res.plan["extras"]["boiler"]
    assert b["deadline"]["in_window"] and not b["boost"]["on"], b["boost"]


def test_boost_when_a_busy_evening_outruns_the_reheat():
    p = houses.with_shower_plan(houses.profile("L4+"), showers=6, minutes=12)
    p.states["sensor.boiler_temp"] = "44"
    eng, hass = pipeline.make_engine(p, now=at(19), marker_on=True, fitted=True, outlook=False)
    res = run(p, at(19, 0), eng, hass)
    b = res.plan["extras"]["boiler"]
    assert b["boost"]["on"], b["boost"]
    assert res.writes_to(BOOST) and res.writes_to(BOOST)[0][2]["option"] == "Powerful 30 min", res.calls
    # after the window HeatMind puts back the boost it turned on itself
    res = run(p, at(22, 0), eng, hass)
    assert [d["option"] for _, _, d in res.writes_to(BOOST)] == ["Off"], res.calls
    assert not run(p, at(22, 15), eng, hass).writes_to(BOOST)


def test_plan_switched_off_hands_the_boost_back_once():
    p = houses.with_shower_plan(houses.profile("L4+"), showers=6, minutes=12)
    p.states["sensor.boiler_temp"] = "44"
    eng, hass = pipeline.make_engine(p, now=at(19), marker_on=True, fitted=True, outlook=False)
    run(p, at(19), eng, hass)
    hass.states.table["switch.mpc_heating_tapwater_plan"].state = "off"
    hass.states.table[BOOST].state = "Powerful 30 min"
    res = run(p, at(19, 15), eng, hass)
    assert [d["option"] for _, _, d in res.writes_to(BOOST)] == ["Off"], res.calls
    hass.states.table[BOOST].state = "Powerful 30 min"            # the family's own automation turns it on
    res = run(p, at(19, 30), eng, hass)
    assert not res.writes_to(BOOST), "HeatMind must leave a boost it did not start alone"


def test_the_familys_own_boost_is_left_alone():
    """Plan on, outside the window, the family's automation has the boost on: HeatMind did not turn
    it on, so it does not turn it off either."""
    p = houses.with_shower_plan(houses.profile("L4+"), showers=2, minutes=6)
    p.states[BOOST] = ("Powerful 30 min", {"options": ["Off", "Powerful 30 min"]})
    for h in (12, 14, 16):
        assert not run(p, at(h)).writes_to(BOOST)


def test_a_boost_option_the_select_does_not_have_is_not_sent():
    p = houses.with_shower_plan(houses.profile("L4+"), showers=6, minutes=12)
    p.cfg["extras"]["boiler"]["boost_on"] = "on"                # the form's default, not a Panasonic option
    p.states["sensor.boiler_temp"] = "44"
    res = run(p, at(19))
    assert not res.writes_to(BOOST), res.calls
    assert any("boost" in x for x in res.wrote.get("skipped", [])), res.wrote


def test_water_heater_is_not_rewritten_every_cycle():
    p = houses.with_shower_plan(houses.profile("L4+"), showers=4, minutes=9)
    p.cfg["extras"]["boiler"]["entity"] = "water_heater.boiler"
    p.states.pop("number.boiler_setpoint")
    p.states["water_heater.boiler"] = ("heat_pump", {"temperature": 50, "min_temp": 40, "max_temp": 65})
    eng, hass = pipeline.make_engine(p, now=at(14), marker_on=True, fitted=True, outlook=False)
    n = 0
    for k in range(6):
        res = run(p, at(14) + k * 900, eng, hass)
        n += len(res.writes_to("water_heater.boiler"))
    assert n <= 2, n


def test_boiler_switch_off_means_hands_off():
    p = houses.with_shower_plan(houses.profile("L4+"), showers=6, minutes=12)
    p.states["switch.mpc_heating_boiler_actief"] = ("off", {"gates_writes": True})
    p.states["sensor.boiler_temp"] = "44"
    res = run(p, at(19))
    assert not res.writes_to(BOILER) and not res.writes_to(BOOST), res.calls
    assert res.wrote.get("boiler_skipped"), res.wrote


def test_plan_stays_within_what_the_boiler_accepts():
    p = cheap_afternoon(houses.with_shower_plan(houses.profile("L4+"), showers=4, minutes=9))
    p.states["number.boiler_setpoint"] = ("50", {"min": 40, "max": 58, "step": 1})
    res = run(p, at(12))
    dl = res.plan["extras"]["boiler"]["deadline"]
    assert dl["max_c"] == 58 and dl["preload_c"] <= 58 and dl["window_c"] <= 58, dl


def test_water_heater_boiler_is_set_with_its_own_service():
    p = houses.profile("L4+")
    p.cfg["extras"]["boiler"]["entity"] = "water_heater.boiler"
    p.states.pop("number.boiler_setpoint")
    p.states["water_heater.boiler"] = ("heat_pump", {"temperature": 50, "min_temp": 40, "max_temp": 58})
    res = run(p, at(12))
    calls = res.writes_to("water_heater.boiler")
    assert calls and calls[0][:2] == ("water_heater", "set_temperature"), res.calls
    assert 40 <= calls[0][2]["temperature"] <= 58, calls


def test_the_family_showers_are_learned_from_minute_samples():
    """Ten evenings of minute samples (tank and bathroom humidity) through the engine, as the live
    tick feeds them: typical minutes, drop per shower and the busy evenings come out, and the plan
    covers a busy evening instead of the median one."""
    p = houses.with_shower_plan(houses.profile("L4+"))
    eng, hass = pipeline.make_engine(p, now=at(17, day=-10), marker_on=True, fitted=True, outlook=False)
    tank = hass.states.table["sensor.boiler_temp"]
    rh = hass.states.table["sensor.badkamer_rv"]
    for day in range(-10, 0):
        n = 5 if day % 3 == 0 else 3
        starts = [at(18, 40, day) + i * 35 * 60 for i in range(n)]
        T, h = 55.0, 60.0
        for m in range(17 * 60, 23 * 60):
            t = at(0, m, day)
            running = any(s <= t < s + 10 * 60 for s in starts)
            T = T - 1.1 if running else min(55.0, T + (0.4 if m % 3 == 0 else 0.0))
            h = min(97.0, h + 2.5) if running else max(60.0, h - 0.8)
            tank.state, rh.state = f"{round(T * 2) / 2:.1f}", f"{h:.0f}"
            with pipeline.clock(t):
                eng.set_states({s.entity_id: s for s in hass.states.async_all()})
                eng.sample_hot_water(t)
    res = run(p, at(12), eng, hass)
    sh = res.plan["extras"]["boiler"]["showers"]
    assert sh["learned"] and sh["events"] >= 30, sh
    assert 8.5 <= sh["minutes"] <= 11.5, sh
    assert sh["n_evening"] == 3 and sh["n_evening_hi"] >= 4.5, sh
    dl = res.plan["extras"]["boiler"]["deadline"]
    assert dl["demand_k"] >= 4.5 * sh["drop_k"] - 0.5, (dl["demand_k"], sh)
    assert any("Douche gemeten" in e["text"] for e in eng._act.get("events") or [])


def test_tank_at_target_when_the_overnight_cheap_window_ends():
    """Issue #95: 'hot water ready by' set to the end of the overnight cheap window — the preload
    must happen inside the cheap window (01:00-06:00), not in the evening peak."""
    p = houses.with_shower_plan(houses.profile("L4+"), ready="06:00", until="08:00", showers=4, minutes=9)
    p.states["sensor.stroomprijs"] = ("0.28", {"forecast": houses.price_forecast(
        now=at(0), hours=72, cheap=(1, 2, 3, 4, 5), low=0.08, peak=(17, 18, 19, 20, 21), high=0.42)})
    eng, hass = pipeline.make_engine(p, now=at(0, 30), marker_on=True, fitted=True, outlook=False)
    res = run(p, at(0, 30), eng, hass)
    dl = res.plan["extras"]["boiler"]["deadline"]
    start = dt.datetime.fromtimestamp(dl["load_start"])
    frm = dt.datetime.fromtimestamp(dl["load_from"])
    to = dt.datetime.fromtimestamp(dl["load_to"])
    ready = dt.datetime.fromtimestamp(dl["t_ready"])
    assert ready.hour == 6, f"ready-by is the end of the cheap window, got {ready}"
    assert 1 <= start.hour < 6 and frm.hour >= 1 and to.hour <= 6, \
        f"preload must be inside the cheap window 01:00-06:00, got {frm}-{to}"
    assert dl["tank_at_ready"] >= dl["target"] - 0.5, dl
    assert dl["preload_c"] > 55, dl


if __name__ == "__main__":
    for name, fn in sorted({k: v for k, v in globals().items() if k.startswith("test_")}.items()):
        fn()
        print(f"  ok {name}")
