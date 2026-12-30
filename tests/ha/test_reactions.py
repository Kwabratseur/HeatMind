"""What HeatMind does by itself: react to the house, the clock and the dashboard, and setups that fail."""
import asyncio
import datetime as dt
from unittest.mock import AsyncMock, patch

import json
import logging
import re

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import Context
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.mpc_heating import LIVE_INTERVAL, coordinator as coord
from custom_components.mpc_heating.diagnostics import async_get_config_entry_diagnostics
from harness import houses
from test_ha_setup import DOMAIN, _setup, _states


@pytest.fixture
async def entry(hass):
    entry = await _setup(hass, houses.profile("L5"))
    yield entry
    if entry.state.recoverable:
        await hass.config_entries.async_unload(entry.entry_id)


async def _tick(hass, seconds):
    async_fire_time_changed(hass, dt_util.utcnow() + dt.timedelta(seconds=seconds))
    await hass.async_block_till_done()


# ------------------------------------------------------------------ the house
async def test_charge_now_is_applied_at_once(hass, entry, caplog):
    """1.42 - 1.47: this ran in a worker thread and Home Assistant refused to start the task there, so
    'charge now' waited for the next quarter of an hour."""
    with patch.object(entry.runtime_data, "async_apply_last", AsyncMock()) as apply_last:
        for option, times in (("solar", 0), ("now", 1), ("cheapest", 1)):
            await hass.services.async_call("select", "select_option", {
                "entity_id": "select.mpc_heating_ev_mode", "option": option}, blocking=True)
            await hass.async_block_till_done()
            assert apply_last.await_count == times, option
    assert "thread" not in caplog.text


async def test_a_price_jump_plans_again_at_once(hass, entry, caplog):
    price, engine = entry.data["price"], entry.runtime_data.engine

    async def becomes(state):
        hass.states.async_set(price, state) if state else hass.states.async_remove(price)
        await hass.async_block_till_done()
        return refresh.await_count

    with patch.object(entry.runtime_data, "async_refresh", AsyncMock()) as refresh:
        await becomes("0.20")
        refresh.reset_mock()
        engine._act["replan_t"] = 0
        assert await becomes("0.23") == 0, "a small change waits for the next cycle"
        assert await becomes("unavailable") == 0
        assert await becomes("0.80") == 0, "back after an outage is not a jump"
        assert await becomes("0.30") == 1
        assert await becomes("0.80") == 1, "at most once per five minutes"
        assert await becomes(None) == 1
        engine._act["replan_t"] = 0
        assert await becomes("0.20") == 1
    assert "thread" not in caplog.text


async def test_who_is_home_is_acted_on_at_once(hass, entry):
    """Somebody comes home in a house planned as empty, or turns the switch: a plan now, not at the next quarter."""
    coordinator, act, switch = entry.runtime_data, entry.runtime_data.engine._act, "switch.mpc_heating_presence_override"
    phones = ["person.a", "device_tracker.b"]
    hass.config_entries.async_update_entry(entry, data={**entry.data, "presence": phones})
    await hass.async_block_till_done()
    coordinator, act = entry.runtime_data, entry.runtime_data.engine._act
    planned = act["presence"] = {"present": True}

    async def becomes(entity, state):
        hass.states.async_set(entity, state)
        await hass.async_block_till_done()
        return refresh.await_count

    with patch.object(coordinator, "async_refresh", AsyncMock()) as refresh:
        for e in phones:
            await becomes(e, "home")
        await becomes(switch, "off")
        assert await becomes(phones[0], "not_home") == 0, "somebody else is still home"
        assert await becomes(phones[1], "not_home") == 0, "leaving waits for the next cycle"
        planned["present"] = False
        assert await becomes(phones[0], "work") == 0
        assert await becomes(phones[0], "home") == 1, "back in a house that is planned as empty"
        await becomes(phones[0], "not_home")
        assert await becomes(phones[0], "home") == 1, "at most once per five minutes"
        await becomes(phones[0], "not_home")
        assert await becomes(switch, "on") == 2, "a turn of the switch always counts"
        planned["present"] = True
        assert await becomes(switch, "off") == 3
        planned.update(present=False, by="timer")
        act["home_t"] = 0
        assert await becomes(phones[0], "home") == 3 and await becomes(switch, "on") == 3, "I am away goes first"


@pytest.mark.parametrize("person, starts", [
    (None, "on"), (("unknown", {"device_trackers": []}), "on"), (("home", {"device_trackers": ["device_tracker.phone"]}), "off")])
async def test_the_switch_somebody_is_home_starts_on_where_nothing_else_can_tell(hass, person, starts):
    """Off means nobody is home in a home without phones: a new house must not begin colder for that."""
    if person:
        hass.states.async_set("person.a", *person)
    entry = await _setup(hass, houses.profile("L0"))
    assert hass.states.get("switch.mpc_heating_presence_override").state == starts
    await entry.runtime_data.async_refresh()
    said = entry.runtime_data.engine._act["presence"]
    assert said["present"] is True and said["drop_applied_k"] == 0, said
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_a_person_changing_the_thermostat_is_noticed(hass, entry):
    room = next(r["climate"] for r in entry.data["rooms"] if r.get("climate"))
    old = hass.states.get(room)
    with patch.object(entry.runtime_data.engine, "note_external_change") as noted:
        hass.states.async_set(room, old.state, {**old.attributes, "current_temperature": 18.1})
        await hass.async_block_till_done()
        noted.assert_not_called()
        hass.states.async_set(room, old.state, {**old.attributes, "temperature": 23.5}, context=Context(id="by_hand"))
        await hass.async_block_till_done()
        noted.assert_called_once_with(room, 23.5, context_id="by_hand")


# ------------------------------------------------------------------ the clock
async def test_the_nightly_fit_runs_at_local_time(hass, freezer):
    """The time in the options is the time on the clock in the house, in summer and winter."""
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    freezer.move_to("2026-01-14 23:00:00+00:00")
    prof = houses.profile("L1")
    prof.cfg["fit_time"] = "03:20"
    entry = await _setup(hass, prof)
    engine = entry.runtime_data.engine
    with patch.object(engine, "run_fit", AsyncMock(return_value={"ok": True})) as fit, \
            patch.object(engine, "async_scan_appliances", AsyncMock(side_effect=RuntimeError("no recorder"))) as scan:
        for at, fits, scans in (("02:19:30", 0, 1), ("02:20:00", 1, 1), ("03:00:00", 1, 2), ("03:20:00", 1, 2)):
            freezer.move_to(f"2026-01-15 {at}+00:00")
            async_fire_time_changed(hass)
            await hass.async_block_till_done()
            assert (fit.await_count, scan.await_count) == (fits, scans), at
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_a_wrong_fit_time_falls_back(hass):
    prof = houses.profile("L0")
    prof.cfg["fit_time"] = "late"
    entry = await _setup(hass, prof)
    assert entry.state is ConfigEntryState.LOADED
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_live_ticks_go_on_after_an_error_and_stop_at_unload(hass, entry, freezer):
    with patch.object(entry.runtime_data, "async_update_live", AsyncMock(side_effect=[RuntimeError("x"), None, None])) as live:
        for n in (1, 2):
            freezer.tick(LIVE_INTERVAL + dt.timedelta(seconds=1))
            async_fire_time_changed(hass)
            await hass.async_block_till_done()
            assert live.await_count == n
        assert await hass.config_entries.async_unload(entry.entry_id)
        freezer.tick(LIVE_INTERVAL * 3)
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
        assert live.await_count == 2


# ------------------------------------------------------------------ the dashboard's events
async def test_dashboard_commands(hass, entry):
    engine, coordinator = entry.runtime_data.engine, entry.runtime_data

    async def fire(kind, **data):
        hass.bus.async_fire(kind, data)
        await hass.async_block_till_done()

    with patch.object(coordinator, "async_request_refresh", AsyncMock()) as refresh:
        engine._act["overrides"] = {"living": 1, "kitchen": 2}
        await fire("mpc_command", cmd="clear_override", zone="living")
        assert engine._act["overrides"] == {"kitchen": 2}
        await fire("mpc_command", cmd="clear_override")
        assert engine._act["overrides"] == {}
        with patch.object(engine, "restore_model", AsyncMock()) as restore:
            await fire("mpc_command", cmd="restore")
        restore.assert_awaited_once()
        assert engine._track["last_command"]["cmd"] == "restore"
        with patch.object(engine, "run_fit", AsyncMock(return_value={"ok": True})):
            await fire("mpc_command", cmd="refit")
        assert coordinator.data["fit_result"] == {"ok": True}
        await fire("mpc_command", cmd="learn_on", days=1)
        assert engine._track["learn"]["days"] == 1
        assert refresh.await_count == 5
        await fire("mpc_command", cmd="format_disk")
        assert refresh.await_count == 5
    with patch.object(engine, "appliance_command", AsyncMock(side_effect=[None, RuntimeError("x")])) as appliance:
        await fire("mpc_corr", cmd="accept")
        await fire("mpc_corr", cmd="accept")
        assert appliance.await_count == 2


# ------------------------------------------------------------------ setup
async def test_no_rooms_is_a_clear_error(hass):
    entry = MockConfigEntry(domain=DOMAIN, data={"name": "Empty"})
    entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_ERROR and entry.error_reason_translation_key == "no_rooms"


async def test_a_first_cycle_that_hangs_is_tried_again(hass, caplog):
    prof = houses.profile("L0")
    await _states(hass, prof)
    entry = MockConfigEntry(domain=DOMAIN, data=prof.cfg)
    entry.add_to_hass(hass)

    async def hang(_self):
        await asyncio.sleep(60)

    with patch.object(coord, "CYCLE_TIMEOUT_S", 0.01), patch.object(coord.MPCCoordinator, "_cycle", hang):
        assert not await hass.config_entries.async_setup(entry.entry_id)
        assert entry.state is ConfigEntryState.SETUP_RETRY and "took too long" in entry.reason
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    # later on a cycle that hangs keeps the last plan
    plan = entry.runtime_data.data["plan"]
    with patch.object(coord, "CYCLE_TIMEOUT_S", 0.01), patch.object(coord.MPCCoordinator, "_cycle", hang):
        await entry.runtime_data.async_refresh()
    assert entry.runtime_data.last_update_success and entry.runtime_data.data["plan"] is plan
    assert entry.runtime_data.data["wrote"] == {"wrote": False, "reason": "cycle timeout"}
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_an_entry_of_a_newer_version_is_left_alone(hass):
    entry = MockConfigEntry(domain=DOMAIN, data=houses.profile("L0").cfg, version=2)
    entry.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.MIGRATION_ERROR


# ------------------------------------------------------------------ entities
async def test_entities_without_a_value_are_unavailable(hass, entry):
    """No plan or measurement: unavailable, not an old number. The switches and goals keep working."""
    coordinator = entry.runtime_data
    ids = {"sensor.mpc_heating_heat_pump_power_forecast", "sensor.mpc_heating_buy_price_forecast", "sensor.hf_total_losses"}
    assert not [e for e in ids if hass.states.get(e).state == "unavailable"]
    coordinator.engine.price_forecasts = {}
    coordinator.async_set_updated_data({"plan": None, "live": {}, "wrote": {}})
    await hass.async_block_till_done()
    assert {e for e in ids if hass.states.get(e).state == "unavailable"} == ids
    assert hass.states.get("switch.mpc_heating_active").state == "off"
    with patch.object(coordinator, "_cycle", side_effect=RuntimeError("engine broke")):
        await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get("sensor.mpc_heating_status").state == "unavailable"
    assert hass.states.get("switch.mpc_heating_active").state == "off"
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert not [e for e in ids if hass.states.get(e).state == "unavailable"]


async def test_the_status_follows_the_switch_at_once(hass, entry):
    for action, state in (("turn_on", "active"), ("turn_off", "shadow")):
        await hass.services.async_call("switch", action, {"entity_id": "switch.mpc_heating_active"}, blocking=True)
        await hass.async_block_till_done()
        assert hass.states.get("sensor.mpc_heating_status").state == state
        assert hass.states.get("switch.mpc_heating_active").attributes["shadow"] is (state == "shadow")


async def test_room_losses_are_off_by_default_and_can_be_switched_on(hass, entry):
    reg = er.async_get(hass)
    losses = [e for e in er.async_entries_for_config_entry(reg, entry.entry_id) if e.translation_key == "room_heat_loss"]
    assert losses and all(e.disabled_by is er.RegistryEntryDisabler.INTEGRATION for e in losses)
    reg.async_update_entity(losses[0].entity_id, disabled_by=None)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    state = hass.states.get(losses[0].entity_id)
    assert float(state.state) and state.attributes["unit_of_measurement"] == "W"


# ------------------------------------------------------------------ diagnostics
async def test_diagnostics(hass, entry):
    report = await async_get_config_entry_diagnostics(hass, entry)
    assert report["house"]["zones"] == len([r for r in entry.data["rooms"] if r.get("controlled")])
    assert report["health"]["level"] == 5 and report["cycle"]["error"] is None
    hass.config_entries.async_update_entry(entry, data={**entry.data, "presence": ["person.someone"]})
    await hass.async_block_till_done()
    assert await hass.config_entries.async_unload(entry.entry_id)
    stopped = MockConfigEntry(domain=DOMAIN, title="Stopped", data={**entry.data})
    report = await async_get_config_entry_diagnostics(hass, stopped)
    assert report["entry"]["version"] == 1 and report["house"]["rooms"] == []
    assert "someone" not in str(report)


async def test_diagnostics_do_not_say_whose_house_it_is(hass, entry):
    """Safe to attach to an issue: no room name, no entity id of the house, no person or token, anywhere in the file."""
    rooms = [dict(r) for r in entry.data["rooms"]]
    stored = {**entry.data, "rooms": rooms, "holiday_calendar": "calendar.jones_family", "notify_entity": "notify.mobile_app_jane",
              "extras": {**(entry.data.get("extras") or {}), "somewhere": {"token": "s3cret", "url": "https://jones.example"}}}
    hass.states.async_set(entry.data["t_out"], "4.5", {"unit_of_measurement": "°C", "device_class": "temperature"})
    for e in (entry, MockConfigEntry(domain=DOMAIN, title="Jones", data=stored)):
        report = await async_get_config_entry_diagnostics(hass, e)
        text = json.dumps(report).lower()
        ids = {v for v in _strings(dict(e.data)) if hass.states.get(v)}
        assert ids and not [i for i in ids if i.lower() in text and "mpc_heating" not in i]
        assert not [r["name"] for r in rooms if re.search(rf"\b{re.escape(r['name'].lower())}\b", text)]
        assert not [w for w in ("jones", "jane", "s3cret") if w in text]
    # and still enough to answer it: what stands there, how the heat is known, what arrived
    report = await async_get_config_entry_diagnostics(hass, entry)
    assert report["installation"]["heat"]["type"] == "heat_pump" and report["heat"]["ways"][-1] == "nominal"
    outdoor = report["entities"][report["entry"]["data"]["t_out"]]
    assert outdoor == {"state": 4.5, "unit_of_measurement": "°C", "device_class": "temperature"}
    entry.runtime_data.engine._week = {"grid": [0, 900, 1800, 2700], "P": [100.0, float("nan"), 300.0, 500.0], f"{rooms[0]['name']}|T": [20.0] * 4}
    week = (await async_get_config_entry_diagnostics(hass, entry))["week"]
    assert week == {"P": {"arrived": 0.75, "low": 100.0, "middle": 300.0, "high": 500.0},
                    "Room 1|T": {"arrived": 1.0, "low": 20.0, "middle": 20.0, "high": 20.0}}


async def test_the_debug_report_tells_the_round_with_or_without_names(hass, entry):
    async def ask(**data):
        answer = await hass.services.async_call(DOMAIN, "debug_report", data, blocking=True, return_response=True)
        return answer[entry.entry_id]["text"]

    logging.getLogger("moprecont.engine").warning("%s did not answer at http://10.0.0.8/", entry.data["t_out"])
    room, plain, named = entry.data["rooms"][0]["name"], await ask(), await ask(anonymise=False)
    for text in (plain, named):
        log = text.split("## Log")[1]
        assert "started: moprecont" in log and " read: outside" in log and " heat: heat_pump" in log and " wrote: " in log
        assert "WARNING" in log and "10.0.0.8" not in text and len(text) < 65000
        assert '"home_assistant"' in text and "not told" not in log
    assert entry.data["t_out"] in named and room in named
    assert entry.data["t_out"] not in plain and not re.search(rf"\b{re.escape(room)}\b", plain, re.I)
    assert (await async_get_config_entry_diagnostics(hass, entry))["log"]


async def test_the_log_stops_with_the_entry(hass, entry):
    act = entry.runtime_data.engine._act
    assert await hass.config_entries.async_unload(entry.entry_id)
    before = len(act["debug"])
    logging.getLogger("moprecont.engine").warning("after it stopped")
    assert len(act["debug"]) == before


def _strings(x):
    if isinstance(x, dict):
        x = list(x.values())
    return [x] if isinstance(x, str) else [s for v in x for s in _strings(v)] if isinstance(x, (list, tuple)) else []
