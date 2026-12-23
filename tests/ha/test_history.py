"""What HeatMind learns from the recorder: eight days of a real (simulated) house in Home Assistant's
own database, then the week dataset, the fit, the price model, appliances, presence and heat-pump cycles."""
import math
import time
from unittest.mock import patch

import pytest
from homeassistant.components.recorder import get_instance

from custom_components.mpc_heating import engine as engine_mod, history as hist
from harness import houses
from test_ha_setup import _setup

DAY = 86400
W = {"unit_of_measurement": "W", "device_class": "power"}
C = {"unit_of_measurement": "°C", "device_class": "temperature"}


def _live_eight_days(hass, prof, now):
    """Two rooms heated by a heat pump that runs in blocks; a fridge, a window and people coming and going."""
    room = {z: 20.0 - i for i, z in enumerate(r["climate"] for r in prof.cfg["rooms"] if r.get("climate"))}
    steps = int(8 * DAY / 900)
    for n in range(steps):
        t = now - (steps - n) * 900.0
        hour = time.localtime(t).tm_hour + time.localtime(t).tm_min / 60
        out = 5 + 4 * math.sin(2 * math.pi * (hour - 9) / 24) + 2 * math.sin(n / 170)
        on = (n % 12) < 7
        sun = max(0.0, 900 * math.sin(math.pi * (hour - 7) / 10)) if 7 < hour < 17 else 0.0

        def put(entity_id, value, attrs):
            hass.states.async_set(entity_id, value if isinstance(value, str) else f"{value:.2f}", attrs, timestamp=t)

        for i, (climate, temp) in enumerate(room.items()):
            temp += 0.25 * ((900.0 if on else 0.0) + sun * 0.4 - 55.0 * (temp - out)) / 1200.0
            room[climate] = temp
            put(climate, "heat", {"current_temperature": round(temp, 2), "temperature": 20.5 - i, "min_temp": 5, "max_temp": 30,
                                  "hvac_action": "heating" if on else "idle"})
        put(prof.cfg["t_out"], out, C)
        put(prof.cfg["hp_power"], 850.0 if on else 12.0, W)
        put(prof.cfg["hp_capacity_kw"], 3.1 if on else 0.0, {"unit_of_measurement": "kW"})
        put(prof.cfg["hp_compressor"], 40.0 if on else 0.0, {"unit_of_measurement": "Hz"})
        put(prof.cfg["hp_outlet"], 35.0 if on else 27.0, C)
        put(prof.cfg["supply_setpoint"], 35.0, {"min": 20, "max": 55})
        put(prof.cfg["solcast_now"], sun, W)
        put("sensor.fridge_power", 90.0 if n % 5 < 2 else 1.0, W)
        put("binary_sensor.window_kitchen", "on" if 60 < n % 96 < 64 else "off", {"device_class": "window"})
        put("fan.ventilatie", "on", {"percentage": 20 if int(hour) // 3 % 2 else 60})
        put("person.a", "home" if hour < 9 or hour > 17 else "not_home", {})
        if n % 4 == 0:
            put(prof.cfg["price"], 0.25 + 0.08 * math.sin(2 * math.pi * hour / 24), {"unit_of_measurement": "EUR/kWh"})


@pytest.fixture
async def lived(hass):
    prof = houses.profile("L4+")
    now = time.time() // 900 * 900
    _live_eight_days(hass, prof, now)
    await get_instance(hass).async_add_executor_job(get_instance(hass).block_till_done)
    entry = await _setup(hass, prof)
    engine = entry.runtime_data.engine
    for _ in range(200):                  # the first cycle starts a week dataset in the background
        if not engine._week_busy:
            break
        await hass.async_block_till_done(wait_background_tasks=True)
    yield entry
    await hass.config_entries.async_unload(entry.entry_id)


async def test_learning_from_the_recorder(hass, lived):
    """One long test: filling the database is the slow part."""
    engine = lived.runtime_data.engine
    assert await engine.async_refresh_week(force=True)
    assert not await engine.async_refresh_week(), "not again within the hour"
    week = engine._week
    assert len(week["grid"]) in (8 * 96, 8 * 96 + 1) and abs(float(week["T_o"][400]) - 5) < 7

    # who was home, from the history of the people
    engine._act.pop("presence_hist")
    await engine._rebuild_presence_hist()
    past = engine._act["presence_hist"]
    assert len(past) in (24 * 7 * 4 - 1, 24 * 7 * 4) and {p["present"] for p in past} == {True, False}
    for p in past[::50]:
        hour = time.localtime(p["t"] - 900).tm_hour
        if hour not in (8, 9, 17, 18):
            assert p["present"] is (hour < 9 or hour > 17), p

    # compressor starts per day
    cycles = await engine.async_compute_cycles(force=True)
    assert cycles and engine._act["cycles"] is cycles
    assert await engine.async_compute_cycles() is None, "at most every six hours"

    # appliances and rooms
    found = await engine.async_scan_appliances()
    assert found["appliances"] >= 2 and found["checked"] > 0
    learned = engine._appl()
    assert {v[0] for v in learned["appliances"].values()} >= {"sensor.fridge_power", "binary_sensor.window_kitchen"}
    assert learned["fan_bands"], "the fan stands are compared too"
    assert await engine.appliance_command({"cmd": "accept", "appliance": "fridge", "zone": "keuken"})
    assert "fridge:keuken" in learned["decisions"]
    assert await engine.appliance_command({"cmd": "scan"}) == found
    assert not await engine.appliance_command({"cmd": "unknown"})

    # the fit of the house and of the energy price
    result = await engine.run_fit(reason="test")
    assert result["ok"] and result["price_model"] and engine._track["price_model"]["n"] >= 72
    assert engine._track["fit_last"]["reason"] == "test"
    engine._fit_busy = True
    assert await engine.run_fit() == {"ok": False, "reason": "fit loopt al"}
    engine._fit_busy = False
    with patch.object(engine_mod.fitpipe_mod, "run", return_value={"ok": False, "error": "no heat"}), \
            patch.object(engine, "_fit_apply"):
        assert await engine.run_fit() == {"ok": False, "reason": "no heat"}
    # a week dataset that is still being made is waited for
    engine._week_busy = True

    async def _ready(_seconds):
        engine._week_busy = False
    with patch("asyncio.sleep", _ready):
        assert await engine._fit_dataset(engine.cfg) is not None
    # everything learned survives a restart
    plant, model = dict(engine._plant), engine._track["price_model"]
    assert await hass.config_entries.async_reload(lived.entry_id)
    await hass.async_block_till_done()
    again = lived.runtime_data.engine
    assert again._track["price_model"] == model and set(again._plant) == set(plant)
    assert again.last_fit["reason"] == "test" and set(again.last_fit) == set(engine.last_fit)


async def test_without_history(hass):
    entry = await _setup(hass, houses.profile("L-1"))
    engine = entry.runtime_data.engine
    assert await engine.run_fit() == {"ok": False, "reason": "onvoldoende historie"}
    assert engine._track["fit_last"]["error"] == "onvoldoende historie"
    assert await engine._fit_price_model({"price": "sensor.nothing"}) is None
    assert await engine._fit_price_model({}) is None
    engine._act.pop("presence_hist")
    await engine._rebuild_presence_hist()
    assert not engine._act.get("presence_hist")
    hass.states.async_set("person.a", "home")
    with patch.object(hist, "async_fetch_rows", side_effect=RuntimeError("database is locked")):
        await engine._rebuild_presence_hist()
    assert not engine._act.get("presence_hist")
    with patch.object(hist, "async_fetch_week_rows", side_effect=RuntimeError("database is locked")):
        assert not await engine.async_refresh_week(force=True)
    assert not engine._week_busy
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_long_term_statistics_are_preferred(hass):
    """Numeric sensors come from the 5-minute statistics; without those from the states."""
    now = time.time()
    hass.states.async_set("sensor.power", "100", W, timestamp=now - 600)
    await get_instance(hass).async_add_executor_job(get_instance(hass).block_till_done)
    where = "homeassistant.components.recorder.statistics.statistics_during_period"
    with patch(where, return_value={"sensor.power": [{"start": now - 900, "mean": 55.0}]}):
        rows = await hist.async_fetch_week_rows(hass, ["sensor.power"], now - 3600, now)
    assert [float(r[1]) for r in rows["sensor.power"]] == [55.0]
    with patch(where, side_effect=RuntimeError("no statistics")):
        rows = await hist.async_fetch_week_rows(hass, ["sensor.power"], now - 3600, now)
    assert [r[1] for r in rows["sensor.power"]] == ["100"]


async def test_the_weather_forecast(hass):
    """The hourly forecast, the daily one when there is no hourly, and nothing when the service fails."""
    prof = houses.profile("L4+")
    ent = prof.cfg["weather"]
    entry = await _setup(hass, prof)
    engine = entry.runtime_data.engine
    from homeassistant.core import SupportsResponse
    asked = []

    async def forecast(call):
        asked.append(call.data["type"])
        if call.data["type"] == "hourly":
            raise RuntimeError("only daily")
        return {ent: {"forecast": [{"datetime": "2026-12-20T00:00:00+00:00", "temperature": 4}]}}
    hass.services.async_register("weather", "get_forecasts", forecast, supports_response=SupportsResponse.ONLY)
    engine._weather_fc.clear()
    await engine.async_refresh_weather()
    assert asked == ["hourly", "daily", "daily"] and engine._weather_fc[ent][1][0]["temperature"] == 4
    assert engine._weather_daily[ent][1]
    await engine.async_refresh_weather()
    assert len(asked) == 3, "kept for a quarter of an hour"
    assert await hass.config_entries.async_unload(entry.entry_id)
