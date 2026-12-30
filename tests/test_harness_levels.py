"""Every capability level through the whole cycle (engine, actuators, mpc.json, live.json, house
picture): no error, no warning, the right level, the right 'what is missing for the next level',
and in shadow mode not a single write.

Includes the install from the Mastodon report of 8 Dec 2026 (one room + a loft/outside sensor,
right after setup, before the sensors reported): the house picture crashed on a None value and
the dashboard never got its house_gen file. See tests/harness for the fixtures.

Run:  python3 tests/test_harness_levels.py   (needs numpy and moprecont)
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import houses, pipeline  # noqa: E402

# what the health report must say is missing for the next level (moprecont.health ROLES)
NEXT = {
    "L-1": ["Buitentemperatuur"],
    "L0": ["Elektrisch vermogen warmtepomp"],
    "L1": ["tweede kamer met thermostaat", "setpoint of warmtevraag per kamer (van de thermostaat)"],
    "L2": ["Thermisch vermogen warmtepomp", "Aanvoertemperatuur",
           "Aanvoer-setpoint (schrijven)"],
    # the L3 house has a price sensor without a forecast attribute: that has to be named too
    "L3": ["Ventilatiedebiet", "Zonnewinst ramen", "Interne winst",
           "prijsverwachting (forecast-attribuut op de prijssensor)"],
    "L4": ["EV-laadplan", "Batterij-vermogen (schrijven)", "Thuisbatterij (laadtoestand + capaciteit)"],
    "L4+": ["Batterij-vermogen (schrijven)"],
    "L5": [],
}


def _assert_ok(res, what):
    assert res.ok, f"{what}: " + "\n".join(res.problems)


def test_every_level_in_shadow_mode():
    for name in houses.PROFILES:
        p = houses.profile(name)
        res = pipeline.run(p)
        _assert_ok(res, name)
        assert res.level == p.level, f"{name}: level {res.level}, expected {p.level}"
        assert sorted(res.health.get("next") or []) == sorted(NEXT[name]), \
            f"{name}: next {res.health.get('next')}"
        assert res.calls == [], f"{name}: shadow mode wrote {res.calls}"
        assert res.mpc and res.live_json and "<svg" in res.house_html
        rooms = {z["id"] for k in ("zones", "uncontrolled") for z in res.mpc.get(k) or []}
        assert not res.model_json or {r["id"] for r in res.model_json["rooms"]} == rooms, name


def test_every_level_active_before_and_after_the_first_fit():
    for name in houses.PROFILES:
        for fitted in (False, True):
            p = houses.profile(name)
            res = pipeline.run(p, marker_on=True, fitted=fitted, outlook=False)
            _assert_ok(res, f"{name} fitted={fitted}")
            zones = {r["climate"] for r in p.cfg["rooms"] if r.get("climate")}
            written = {x["entity_id"] for d, s, x in res.calls}
            if res.level >= 0:
                assert zones <= written, f"{name}: zones not written: {zones - written}"
            if not fitted:
                # before the first fit only the normal setpoints go out, nothing MPC-specific
                assert written <= zones, f"{name}: wrote {written - zones} before any fit"


def _fresh(p, outside=True, loft=True, room=True):
    """Sensors that exist but have not reported yet (state unknown, attributes None)."""
    if outside:
        p.states["sensor.buiten"] = "unknown"
    if loft:
        p.states["sensor.zolder"] = "unknown"
    if room:
        p.states["climate.woonkamer"] = ("heat", {"current_temperature": None, "temperature": None,
                                                  "hvac_action": None})
    return p


def test_fresh_install_one_room_and_loft_sensor():
    """The 8 Dec 2026 report: one room + loft/outside sensor right after setup, for every kind of
    installation (an indoor heat pump draws its flow temperature, which is None at that moment)."""
    for variant in houses.INSTALLS:
        for parts in ((True, True, True), (False, True, False), (False, True, True), (True, False, False)):
            p = _fresh(houses.with_install(houses.profile("L0"), variant), *parts)
            res = pipeline.run(p, outlook=False)
            _assert_ok(res, f"fresh install, {variant}, unknown outside/loft/room={parts}")
            assert "<svg" in res.house_html
            if parts[0]:
                assert res.waiting, "the coordinator should still be waiting for the outdoor sensor"
                st = {e["entity"]: e["status"] for e in res.health["entities"]}
                assert st["sensor.buiten"] == "unavailable", st


def test_every_installation_on_the_full_house():
    for variant in houses.INSTALLS:
        res = pipeline.run(houses.with_install(houses.profile("L4+"), variant), marker_on=True,
                           fitted=True, outlook=False)
        _assert_ok(res, variant)


def test_fresh_install_then_values_arrive():
    p = houses.profile("L0")
    p.states["sensor.buiten"] = "unknown"
    eng, hass = pipeline.make_engine(p, outlook=False)
    res = pipeline.run(p, eng=eng, hass=hass)
    _assert_ok(res, "before the first reading")
    hass.states.table["sensor.buiten"].state = "3.5"
    res = pipeline.run(p, eng=eng, hass=hass, now=houses.NOW + 900)
    _assert_ok(res, "after the first reading")
    assert res.plan["t_out"] == 3.5
    assert res.health["level"] == 0


def test_a_day_of_cycles_on_the_full_house():
    """96 quarters with the tank cooling and a shower in the evening: history-dependent code
    (shower detection, tank history, ring, trust tracking) runs on its own output."""
    p = houses.profile("L4+")
    eng, hass = pipeline.make_engine(p, marker_on=True, fitted=True, outlook=False)
    tank = hass.states.table["sensor.boiler_temp"]
    rh = hass.states.table["sensor.badkamer_rv"]
    t0 = houses.NOW
    for k in range(96):
        t = t0 + k * 900
        hour = (k * 0.25 + 12) % 24
        v = 52.0 - 0.05 * k
        if 19.0 <= hour < 19.5:
            v -= 12.0                       # a shower: the tank drops, the bathroom gets humid
            rh.state = "88"
        else:
            rh.state = "60"
        tank.state = f"{v:.1f}"
        res = pipeline.run(p, eng=eng, hass=hass, now=t, marker_on=True)
        _assert_ok(res, f"cycle {k}")
    assert eng._act.get("shower_events"), "the evening shower was not detected"


if __name__ == "__main__":
    for name, fn in sorted({k: v for k, v in globals().items() if k.startswith("test_")}.items()):
        fn()
        print(f"  ok {name}")
