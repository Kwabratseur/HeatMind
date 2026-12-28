"""The cycle itself: what the coordinator does around the engine, and houses with other equipment."""
import copy
import json
import time
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.core import CoreState, State
from homeassistant.helpers import entity_registry as er, issue_registry as ir
from pytest_homeassistant_custom_component.common import async_mock_service, mock_restore_cache

from custom_components.mpc_heating import coordinator as coord, house_page, publish
from custom_components.mpc_heating.plant_sources import sources_from_house, storage_from_house
from harness import houses
from test_ha_setup import DOMAIN, _setup, _states
from test_flows import _options, _save


@pytest.fixture
async def entry(hass):
    entry = await _setup(hass, houses.profile("L5"))
    yield entry
    if entry.state.recoverable:
        await hass.config_entries.async_unload(entry.entry_id)


async def _page(hass, name="mpc.json"):
    def _read():
        with open(hass.config.path("www", "house", name), encoding="utf-8") as fh:
            return fh.read()
    text = await hass.async_add_executor_job(_read)
    return json.loads(text) if name.endswith(".json") else text


# ------------------------------------------------------------------ the cycle
async def test_waits_for_the_entities_after_a_restart(hass):
    """Integrations come up one by one: no plan on default temperatures, but a new try every minute."""
    prof = houses.profile("L2")
    await _states(hass, prof)
    room = next(r["climate"] for r in prof.cfg["rooms"] if r.get("climate"))
    hass.states.async_set(room, "unavailable")
    entry = await _setup_again(hass, prof)
    coordinator = entry.runtime_data
    assert room in str(coordinator.data["waiting_for_entities"]) and coordinator.data["plan"] is None
    assert hass.states.get("sensor.mpc_heating_plan").state == "waiting" and coordinator._retry_cancel
    await _states(hass, prof)
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get("sensor.mpc_heating_plan").state not in ("waiting", "error")
    coordinator._started = time.time() - coord.FOLLOWUP_S - 1
    coordinator._followups = 5
    coordinator._startup_followup({})
    assert coordinator._followups == 5, "after twenty minutes the normal rhythm is enough"
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert coordinator._retry_cancel is None


async def _setup_again(hass, prof):
    from pytest_homeassistant_custom_component.common import MockConfigEntry
    entry = MockConfigEntry(domain=DOMAIN, title="HeatMind", data=prof.cfg)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def test_helpers_that_fail_never_stop_the_plan(hass, entry):
    """Weather, history, repairs, the dashboard files and the wake-up are extras: the plan goes on."""
    coordinator, engine = entry.runtime_data, entry.runtime_data.engine
    broken = RuntimeError("broken")
    engine._refit_pending = "after learning"
    engine._act["rebuild_t"] = 0
    engine.presence_known = False
    with patch.object(engine, "async_refresh_weather", AsyncMock(side_effect=broken)), \
            patch.object(coordinator._repairs, "update", side_effect=broken), \
            patch.object(engine, "append_ring", side_effect=broken), \
            patch.object(engine, "live_heatflows", side_effect=broken), \
            patch.object(engine, "build_live", side_effect=broken), \
            patch.object(engine, "run_fit", AsyncMock(return_value={"ok": True})) as fit, \
            patch.object(engine, "_rebuild_presence_hist", AsyncMock()) as rebuild, \
            patch.object(publish, "mpc_json_payload", side_effect=broken), \
            patch.object(publish, "battery_sched_hist", side_effect=broken), \
            patch("custom_components.mpc_heating.actuators.wake_heat_pump", side_effect=broken):
        await coordinator.async_refresh()
        await hass.async_block_till_done(wait_background_tasks=True)
    assert coordinator.last_update_success and not coordinator.data["plan"].get("error")
    fit.assert_awaited_once_with(reason="after learning")
    rebuild.assert_awaited_once()
    with patch.object(engine, "run_cycle", side_effect=broken):
        await coordinator.async_refresh()
    assert "broken" in coordinator.data["plan"]["error"] and hass.states.get("sensor.mpc_heating_plan").state == "error"


async def test_the_learned_model_is_written_with_the_plan(hass, entry):
    """model.json is for HeatMind Lab; without it the other files are written as always."""
    coordinator, engine = entry.runtime_data, entry.runtime_data.engine
    model = await _page(hass, "model.json")
    assert model["schema"] == 1 and len(model["state"]["T"]) == len(model["rooms"]) and model["params"] and model["plant"]
    before = (await _page(hass, "live.json"))["t"]
    with patch("moprecont.publish.model_json_payload", side_effect=RuntimeError("x")), \
            patch("custom_components.mpc_heating.publish.live_json_payload", return_value={"t": before + 60}):
        await coordinator.async_refresh()
        await hass.async_block_till_done()
    assert (await _page(hass, "live.json"))["t"] == before + 60 and await _page(hass, "model.json") == model


async def test_live_values_between_two_plans(hass, entry):
    coordinator, engine = entry.runtime_data, entry.runtime_data.engine
    plan = coordinator.data["plan"]
    with patch.object(engine, "sample_hot_water", side_effect=RuntimeError("x")), \
            patch.object(engine, "fuse_guard_now", return_value={"clamp_w": 1500.0}), \
            patch("custom_components.mpc_heating.actuators.apply_fuse_clamp", AsyncMock()) as clamp:
        await coordinator.async_update_live()
    assert clamp.await_args.args[2] == 1500.0 and coordinator.data["live"]["fuse_guard"] == {"clamp_w": 1500.0}
    assert coordinator.data["plan"] is plan and coordinator.data["shadow"] is True
    with patch.object(engine, "fuse_guard_now", side_effect=RuntimeError("x")):
        await coordinator.async_update_live()
    assert (await _page(hass, "live.json"))["t"]
    coordinator._loaded = False
    with patch.object(engine, "set_states") as states:
        await coordinator.async_update_live()
    states.assert_not_called()


async def test_what_the_battery_does_is_looked_at_every_minute(hass, entry):
    """A time slot can end between two cycles: what the battery did until then counts for 'does it follow'."""
    coordinator, act = entry.runtime_data, entry.runtime_data.engine._act
    cfg = copy.deepcopy(coord.effective_config(entry))
    cfg["extras"]["battery"].update(actual="sensor.accu_vermogen", charge_positive=False)
    act["bat_last"], act["bat_seen"] = {"p": 3000.0, "t": time.time() - 900}, {"t": time.time() - 900}
    with patch.object(coord, "effective_config", return_value=cfg):
        for watt in ("-2900", "0", "unavailable"):
            hass.states.async_set("sensor.accu_vermogen", watt)
            await coordinator.async_update_live()
            assert act["bat_seen"]["w"] == 2900.0


async def test_a_battery_setting_the_device_lost_is_sent_again(hass, entry):
    """Every minute, with the marker and Battery control on, and only when it fits the main fuse."""
    coordinator, engine = entry.runtime_data, entry.runtime_data.engine
    calls = async_mock_service(hass, "number", "set_value")
    power = entry.data["extras"]["battery"]["power"]
    order = {"entity_id": power, "value": 5000}
    hass.states.async_set("switch.mpc_heating_active", "on")
    hass.states.async_set("switch.mpc_heating_battery_control", "on")
    engine._act.update(bat_last={"p": 5000.0, "t": time.time()}, bat_sent={power: {
        "key": "battery", "was": "0", "t": time.time(), "n": 0, "call": ["number", "set_value", order]}})
    hass.states.async_set(power, "5000", hass.states.get(power).attributes)
    await coordinator.async_update_live()
    assert not calls
    hass.states.async_set(power, "0", hass.states.get(power).attributes)          # what the device really has
    for room, sent in ((3000.0, 0), (9000.0, 1)):
        with patch.object(engine, "fuse_guard_now", return_value={"headroom_w": room, "clamp_w": None}):
            await coordinator.async_update_live()
        assert [c.data for c in calls] == [order] * sent


async def test_a_full_cycle_is_forced_when_none_came(hass, entry):
    coordinator = entry.runtime_data
    with patch.object(coordinator, "async_refresh", AsyncMock()) as refresh:
        coordinator._watchdog()
        assert refresh.await_count == 0
        coordinator._last_cycle = time.time() - coord.WATCHDOG_S - 60
        coordinator._watchdog()
        coordinator._watchdog()
        await hass.async_block_till_done()
        assert refresh.await_count == 1


async def test_the_last_plan_is_applied_again(hass, entry):
    """'Charge now' uses the plan that is there; without a usable plan a new one is made."""
    coordinator = entry.runtime_data
    before = coordinator.last_cycle
    await coordinator.async_apply_last()
    assert coordinator.last_cycle == before and coordinator.data["wrote"]["wrote"] is False
    coordinator.data = {**coordinator.data, "plan": {"error": "x"}}
    await coordinator.async_apply_last()
    assert coordinator.last_cycle > before


async def test_dashboard_files_that_cannot_be_written(hass, entry, caplog):
    with patch.object(house_page, "render_house_page", side_effect=RuntimeError("no picture")):
        await entry.runtime_data.async_refresh()
    assert await _page(hass) and "no picture" in caplog.text
    old = await _page(hass, "live.json")
    with patch("homeassistant.util.file.write_utf8_file", side_effect=OSError("disk is full")):
        await entry.runtime_data.async_refresh()
    assert entry.runtime_data.last_update_success and await _page(hass, "live.json") == old


# ------------------------------------------------------------------ repairs and incidents
async def test_repairs(hass, entry):
    tracker, issues = entry.runtime_data._repairs, ir.async_get(hass)

    def open_now():
        return {i.translation_key for i in issues.issues.values() if i.domain == DOMAIN and i.active}
    gone = [{"entity": "climate.a", "status": "ontbreekt", "role": "Thermostaat Woonkamer"},
            {"entity": "sensor.x", "status": "ontbreekt", "role": "Batterij"}, {"entity": None}]
    tracker.update(gone, None, now=0)
    assert open_now() == set(), "a short outage is not a repair"
    tracker.update(gone, None, now=4000)
    assert open_now() == {"entity_unavailable"}
    for _ in range(10):
        tracker.update([], "engine broke", now=5000)
    assert open_now() == {"cycle_failing"}
    tracker.update([], None, now=6000, checks=[{"id": "water", "status": "fail", "detail": "3 l/h at night"}])
    assert open_now() == {"water_leak"}
    tracker.update([], None, now=7000)
    assert open_now() == set()


# ------------------------------------------------------------------ entities
async def test_a_broken_saved_value_is_ignored(hass):
    """After a restart a goal gets its last value back, unless that is not a value any more."""
    hass.set_state(CoreState.not_running)
    mock_restore_cache(hass, [State("number.mpc_heating_offset", "lots"), State("number.mpc_heating_band", "900"),
                              State("time.mpc_heating_nacht_start", "late"), State("time.mpc_heating_nacht_end", "06:45:00"),
                              State("select.mpc_heating_battery_mode", "gone"), State("switch.mpc_heating_active", "on")])
    entry = await _setup(hass, houses.profile("L5"))
    assert float(hass.states.get("number.mpc_heating_offset").state) < 5
    assert float(hass.states.get("number.mpc_heating_band").state) < 10
    assert hass.states.get("time.mpc_heating_nacht_end").state == "06:45:00"
    assert hass.states.get("time.mpc_heating_nacht_start").state.count(":") == 2
    assert hass.states.get("select.mpc_heating_battery_mode").state in ("own_use", "bill", "arbitrage")
    assert hass.states.get("switch.mpc_heating_active").state == "on"
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_status_with_an_older_airco_state(hass, entry):
    """The engine state of older versions held one value for all rooms."""
    engine, coordinator = entry.runtime_data.engine, entry.runtime_data
    engine._act.update(split_running=1, split_swaps=3)
    with patch.object(type(engine), "cfg", {**engine.cfg, "extras": {"split": {"units": [{"zone": "a"}]}}}, create=True):
        coordinator.async_update_listeners()
    await hass.async_block_till_done()
    assert hass.states.get("sensor.mpc_heating_status").state == "shadow"


async def test_the_status_carries_no_hourly_series(hass, entry):
    """It changes every minute, and a database such as InfluxDB saves all of it every time; the pages read mpc.json."""
    plan = entry.runtime_data.data["plan"]
    week = [0.1] * 168
    plan["outlook"] = {"t": 1, "ahead_h": 12, "cold_snap": {"strength": 0}, "island": [{"hours_p50": 30}], "P": {"p50": week}, "price": {"central": week},
                       "zones": {"a": week}, "battery": {"cap_kwh": 10, "week_saving_eur": 2, "soc_kwh": week}}
    entry.runtime_data.async_update_listeners()
    await hass.async_block_till_done()
    told = hass.states.get("sensor.mpc_heating_status").attributes
    assert told["outlook"] == {"t": 1, "ahead_h": 12, "cold_snap": {"strength": 0}, "island": [{"hours_p50": 30}],
                               "battery": {"cap_kwh": 10, "week_saving_eur": 2}}
    assert told["battery"] == plan.get("battery") and "battery" not in told["plan"] and told["plan"]["zones"]
    assert plan["outlook"]["P"]["p50"] == week, "the data itself stays whole"
    kept = hass.states.get("sensor.mpc_heating_plan").attributes
    assert kept.get("battery") == plan.get("battery")


async def test_a_tank_of_97280_degrees_is_no_reading(hass):
    from custom_components.mpc_heating import actuators
    hass.states.async_set("sensor.tank", "97280", {"unit_of_measurement": "°C"})
    assert actuators._num(hass.states.get("sensor.tank")) is None and actuators._num(None) is None
    hass.states.async_set("sensor.tank", "51.5", {"unit_of_measurement": "°C"})
    assert actuators._num(hass.states.get("sensor.tank")) == 51.5


# ------------------------------------------------------------------ houses with other equipment
async def test_district_heat_with_storage_and_airco(hass):
    """Every optional part at once: district heating, a buffer with a solar collector, an airco per room,
    label values, a flow meter and a cover."""
    prof = houses.profile("L4+")
    prof.cfg["house"] = {"floor_envelope": 10, "heat_source": "district", "dhw_source": "same", "boiler_eta": 0.98,
                         "storage_volume_l": 300, "storage_kind": "buffer", "storage_sensor": "sensor.buffer", "collector_m2": 4,
                         "plant_room": prof.cfg["rooms"][0]["name"]}
    prof.cfg.update(wall_rc=4.5, roof_rc=6, window_u=1.1, cv_flow="sensor.flow")
    prof.cfg["rooms"][0].update(emitter_types=["radiator", "hvac_split"], split_cap_w=2500, blinds=["cover.a"])
    prof.states["sensor.buffer"] = ("41", {"unit_of_measurement": "°C"})
    prof.states["sensor.flow"] = ("310", {"unit_of_measurement": "L/h"})
    prof.states["cover.a"] = ("open", {"current_position": 100})
    entry = await _setup(hass, prof)
    engine = entry.runtime_data.engine
    assert entry.runtime_data.data["plan"].get("error") is None
    split = engine._effective_cfg()["extras"]["split"]["units"][0]
    assert split["cap_w"] == 2500.0 and hass.states.get("sensor.mpc_heating_status").attributes["split"]["units"][0]["zone"]
    html = await _page(hass, "house_gen.html")
    assert "<svg" in html
    for flow in ("on", "off", "unavailable", "much"):
        hass.states.async_set("sensor.flow", flow)
        await entry.runtime_data.async_refresh()
        assert entry.runtime_data.data["plan"].get("error") is None
    assert await hass.config_entries.async_unload(entry.entry_id)


def test_sources_and_storage_of_the_house_form():
    house = {"heat_source": "gas_boiler", "boiler_eta": 0.9, "storage_volume_l": 200, "storage_sensor": "sensor.t", "collector_m2": 3}
    assert sources_from_house(house) == [{"use": "space", "type": "gas_boiler", "eta": 0.9}, {"use": "dhw", "type": "gas_boiler", "eta": 0.9}]
    assert storage_from_house(house) == {"volume_l": 200.0, "kind": "system", "sensor": "sensor.t", "collector_m2": 3.0}
    assert storage_from_house({}) is None


async def test_price_forecasts_that_fail_leave_the_plan_alone(hass, entry):
    engine = entry.runtime_data.engine
    with patch.object(engine, "_forecast_inputs", side_effect=RuntimeError("x")):
        assert engine._price_forecasts() == {}
    reg = er.async_get(hass)
    reg.async_get_or_create("sensor", "haeo", "p", suggested_object_id="haeo_price")
    assert engine._platform("sensor.haeo_price") == "haeo" and engine._platform("sensor.nothing") is None
    options = await _save(hass, await _options(hass, entry), entry)
    assert options["rooms"]


async def test_an_open_incident_is_reported_and_taken_back(hass, entry):
    """After an hour a notice in Home Assistant and on the phone; it disappears when the problem is over."""
    from custom_components.mpc_heating.incident_notify import async_followup
    from pytest_homeassistant_custom_component.common import async_mock_service
    create = async_mock_service(hass, "persistent_notification", "create")
    dismiss = async_mock_service(hass, "persistent_notification", "dismiss")
    phone = async_mock_service(hass, "notify", "send_message")
    engine, now = entry.runtime_data.engine, time.time()
    data = {"wrote": {"errors": {"zone:climate.a": "offline"}, "battery_disabled": True},
            "plan": {"incidents": {"notify": [{"kind": "write_failed", "text": "cannot write"}], "open": [{"kind": "write_failed"}]}}}
    with patch.object(engine, "incident") as incident:
        await async_followup(hass, engine, {"notify_entity": "notify.phone"}, data)
        await hass.async_block_till_done()
    assert [c.args[0] for c in incident.call_args_list] == ["write_failed", "battery_disabled"]
    assert create[0].data["message"] == phone[0].data["message"] == "cannot write" and not dismiss
    recent = [{"kind": "write_failed", "start": now - 9000, "end": now - 60, "notified": True}]
    await async_followup(hass, engine, {}, {"plan": {"incidents": {"recent": recent}}})
    await hass.async_block_till_done()
    assert dismiss[0].data["notification_id"] == create[0].data["notification_id"]
    await async_followup(hass, None, {}, {"wrote": {"battery_disabled": True}})      # never breaks the cycle


async def test_house_wide_blinds_without_room_covers(hass):
    """A blinds block of the devices form without covers per room still shows in the picture."""
    prof = houses.profile("L4+")
    room = prof.cfg["rooms"][0]["name"]
    prof.cfg["extras"]["blinds"] = {"entity": "cover.a", "covers": ["cover.a", "cover.b"], "zone": room}
    prof.cfg["buffer_temp"] = "sensor.buffer"
    prof.states["sensor.buffer"] = ("warm", {})
    prof.states["cover.a"] = prof.states["cover.b"] = ("open", {"current_position": 100})
    entry = await _setup(hass, prof)
    with patch.object(house_page.hrv2, "doorsnede", wraps=house_page.hrv2.doorsnede) as draw:
        await entry.runtime_data.async_refresh()
    assert next(k for k in draw.call_args.args[0]["kamers"] if k["naam"] == room)["blinds"] == ["cover.a", "cover.b"]
    assert await hass.config_entries.async_unload(entry.entry_id)
