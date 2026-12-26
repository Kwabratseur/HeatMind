"""HeatMind: model predictive control of the heating, on the moprecont engine.

``coordinator.py`` runs a full planning cycle every 15 minutes and a live tick every minute; the
platforms show the result and hold the goals, ``services.py`` has the actions. Nothing is written to
the house until the marker switch ``switch.mpc_heating_active`` is on (default off = shadow mode).

Upgrades: the config entry has a VERSION with ``async_migrate_entry`` below; the options flow edits
rooms/house/sensors without re-running the wizard, so an update never requires filling in the wizard
again (unless the schema version changes).
"""
import datetime as dt
import logging
import time as _time   # not "time": the time platform (time.py) is set on this package as .time

from homeassistant.const import Platform
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryError
from homeassistant.helpers import config_validation as cv, entity_registry as er
from homeassistant.helpers.event import (async_call_later, async_track_point_in_utc_time,
                                         async_track_state_change_event, async_track_time_change)
from homeassistant.helpers.typing import ConfigType
from homeassistant.util import dt as dt_util

from moprecont.house import build_house, effective_config, entity_list, is_setpoint_change
from moprecont.presence import somebody_home, switch_of

from .actuators import MARKER
from .const import DOMAIN, ENT_EV_MODE, LIVE_INTERVAL
from .coordinator import HeatMindConfigEntry, MPCCoordinator
from .devices import configured_entities
from .entity import own_device
from .flow_common import repair_blinds
from .services import async_setup_services, loaded_coordinators

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
PLATFORMS = [Platform.SWITCH, Platform.SENSOR, Platform.SELECT, Platform.NUMBER, Platform.TIME]
DEFAULT_FIT_TIME = dt.time(3, 20)
APPLIANCE_SCAN_TIME = dt.time(4, 0)
FIRST_SCAN_S = 600              # the first appliance scan after a start
PRICE_JUMP = 0.05               # €/kWh: a change this large plans again at once
REPLAN_EVERY_S = 300            # ... at most this often
COMMANDS = ("clear_override", "refit", "restore", "learn_on", "learn_off")

_LOGGER = logging.getLogger(__name__)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """The actions and the dashboard's events; both work on every loaded entry."""
    async_setup_services(hass)

    async def _on_mpc_command(event: Event) -> None:
        """Dashboard-commando's (event mpc_command): clear_override (zone of alles), refit."""
        if (cmd := event.data.get("cmd")) in COMMANDS:
            for coordinator in loaded_coordinators(hass):
                await _run_command(coordinator, cmd, event.data)

    async def _on_mpc_corr(event: Event) -> None:
        """Appliance learning commands from the dashboard (AppDaemon mpc_corr)."""
        for coordinator in loaded_coordinators(hass):
            try:
                await coordinator.engine.appliance_command(event.data)
            except Exception as err:
                _LOGGER.warning("mpc_corr %s failed: %r", event.data.get("cmd"), err)
            coordinator.async_update_listeners()

    hass.bus.async_listen("mpc_command", _on_mpc_command)
    hass.bus.async_listen("mpc_corr", _on_mpc_corr)
    return True


async def _run_command(coordinator: MPCCoordinator, cmd: str, data: dict) -> None:
    engine = coordinator.engine
    if cmd == "clear_override":
        if zone := data.get("zone"):
            engine._act.setdefault("overrides", {}).pop(zone, None)
        else:
            engine._act["overrides"] = {}
        engine._dirty = True
        await engine.async_save_if_dirty()
    elif cmd == "restore":
        await engine.restore_model()
        engine._track["last_command"] = {"cmd": cmd, "t": int(_time.time())}
    elif cmd == "refit":
        result = await engine.run_fit(reason="dashboard")
        coordinator.async_set_updated_data({**(coordinator.data or {}), "fit_result": result})
    else:
        await engine.learn_command(cmd, data.get("days"))
    await coordinator.async_request_refresh()


# entities the dashboard and the engine read by a fixed id: {(platform, unique id after the entry id): id}
FIXED_IDS = {("switch", "active"): MARKER,
             ("sensor", "status"): "sensor.mpc_heating_status",
             ("sensor", "plan"): "sensor.mpc_heating_plan",
             ("sensor", "appliance_links"): "sensor.mpc_appliance_links",
             ("sensor", "appliance_correlations"): "sensor.mpc_appliance_correlations",
             ("sensor", "hf_data_quality"): "sensor.hf_data_quality"}


@callback
def _fix_entity_ids(hass: HomeAssistant, entry: HeatMindConfigEntry) -> None:
    """Older versions left the id of these entities to Home Assistant, and newer Home Assistant
    versions then put the device name in front (sensor.heatmind_mpc_heating_status): rename them back.

    Only ever touches entities this integration created (platform mpc_heating, unique_id
    exactly ``{entry_id}_{uid}``, belonging to this config entry): a user-configured input
    sensor (price, outdoor temperature, ...) must never be renamed or re-created."""
    reg = er.async_get(hass)
    device_id = own_device(hass, entry).id
    for (platform, uid), want in FIXED_IDS.items():
        eid = reg.async_get_entity_id(platform, DOMAIN, f"{entry.entry_id}_{uid}")
        if not eid or eid == want or reg.async_get(want) is not None:
            continue
        own = reg.async_get(eid)
        if own is None or own.device_id != device_id or own.config_entry_id != entry.entry_id:
            _LOGGER.warning("%s (unique id %s) is not of this config entry: not renamed", eid, uid)
            continue
        reg.async_update_entity(eid, new_entity_id=want)
        _LOGGER.info("entity id %s restored to %s", eid, want)


@callback
def _link_entities_to_device(hass: HomeAssistant, entry: HeatMindConfigEntry) -> None:
    """Koppel de geconfigureerde input-entities aan het mpc_heating-device, zodat ze onder
    Instellingen -> Apparaten & services -> HeatMind te zien zijn. Entities die al aan een
    ander device hangen (bijv. climate.* van de thermostaat-integratie) blijven staan waar ze zijn."""
    device = own_device(hass, entry)
    reg = er.async_get(hass)
    for eid in configured_entities(effective_config(entry)):
        own = reg.async_get(eid)
        if own and own.device_id is None and hass.states.get(eid) is not None:
            reg.async_update_entity(eid, device_id=device.id)


async def async_setup_entry(hass: HomeAssistant, entry: HeatMindConfigEntry) -> bool:
    """Set up HeatMind from a config entry."""
    if not build_house(effective_config(entry)).get("rooms"):
        # nothing to plan for, and waiting does not help: the user has to add a room
        raise ConfigEntryError(translation_domain=DOMAIN, translation_key="no_rooms")
    for part in ("data", "options"):
        if fixed := repair_blinds(getattr(entry, part)):
            hass.config_entries.async_update_entry(entry, **{part: fixed})
    coordinator = MPCCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    entry.async_on_unload(entry.add_update_listener(_update_listener))
    _track_daily(hass, entry)
    _track_live(hass, entry)
    _track_house(hass, entry)
    _fix_entity_ids(hass, entry)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    _link_entities_to_device(hass, entry)
    return True


@callback
def _track_daily(hass: HomeAssistant, entry: HeatMindConfigEntry) -> None:
    """The nightly fit and the appliance scan, at a local time."""
    coordinator = entry.runtime_data

    async def _nightly_fit(_now: dt.datetime) -> None:
        result = await coordinator.engine.run_fit()
        coordinator.async_set_updated_data({**(coordinator.data or {}), "fit_result": result})

    async def _appliance_scan(_now: dt.datetime) -> None:
        try:
            await coordinator.engine.async_scan_appliances()
        except Exception as err:
            _LOGGER.warning("appliance scan failed: %r", err)
        coordinator.async_update_listeners()

    fit_time = dt_util.parse_time(str(effective_config(entry).get("fit_time"))) or DEFAULT_FIT_TIME
    for at, action in ((fit_time, _nightly_fit), (APPLIANCE_SCAN_TIME, _appliance_scan)):
        entry.async_on_unload(async_track_time_change(hass, action, hour=at.hour, minute=at.minute, second=0))
    entry.async_on_unload(async_call_later(hass, FIRST_SCAN_S, _appliance_scan))


@callback
def _track_live(hass: HomeAssistant, entry: HeatMindConfigEntry) -> None:
    """Near-realtime updates (live.json): every LIVE_INTERVAL only the measured fields, without a full
    15-min cycle. Each tick schedules the next one when it is done, so ticks never overlap; one cancel
    handle that is replaced every tick (an unload callback per tick grew the list by ~1440 a day)."""
    coordinator = entry.runtime_data
    unloaded = False

    async def _live_tick(_now: dt.datetime) -> None:
        nonlocal cancel
        try:
            await coordinator.async_update_live()
        except Exception:
            _LOGGER.exception("the live values could not be updated")
        # an unload during the await must not leave a stray 60-s loop on the old coordinator
        if not unloaded:
            cancel = async_track_point_in_utc_time(hass, _live_tick, dt_util.utcnow() + LIVE_INTERVAL)

    @callback
    def _stop() -> None:
        nonlocal unloaded
        unloaded = True
        cancel()

    cancel = async_track_point_in_utc_time(hass, _live_tick, dt_util.utcnow() + LIVE_INTERVAL)
    entry.async_on_unload(_stop)


@callback
def _track_house(hass: HomeAssistant, entry: HeatMindConfigEntry) -> None:
    """React to the house at once: a changed thermostat, a price jump, somebody who comes home, 'charge now'. These callbacks
    run on the event loop (@callback): they start tasks, which a worker thread may not do."""
    coordinator = entry.runtime_data
    cfg = effective_config(entry)

    def _on(entity_ids: list[str], action) -> None:
        if entity_ids:
            entry.async_on_unload(async_track_state_change_event(hass, entity_ids, action))

    @callback
    def _setpoint_changed(event: Event[EventStateChangedData]) -> None:
        """A manual setpoint change (a person in HA, not our own writes) -> zone/master override."""
        new = event.data["new_state"]
        if new is not None and is_setpoint_change(event.data["old_state"], new):
            coordinator.engine.note_external_change(new.entity_id, float(new.attributes["temperature"]),
                                                    context_id=new.context.id)

    @callback
    def _price_changed(event: Event[EventStateChangedData]) -> None:
        """prijspiek -> direct herplannen (max 1x per 5 min), i.p.v. wachten op de 15-min cyclus."""
        new, old = event.data["new_state"], event.data["old_state"]
        if new is None or old is None:
            return
        try:
            was, now = float(old.state), float(new.state)
        except ValueError:
            return
        act, t = coordinator.engine._act, _time.time()
        if abs(now - was) > PRICE_JUMP and t - float(act.get("replan_t") or 0.0) > REPLAN_EVERY_S:
            act["replan_t"] = t
            coordinator.engine.event(f"prijspiek {was:.3f}->{now:.3f} EUR/kWh -> herplan nu")
            entry.async_create_task(hass, coordinator.async_refresh(), "mpc_heating price jump")

    @callback
    def _ev_mode_changed(event: Event[EventStateChangedData]) -> None:
        """EV 'nu laden' -> direct het laatste plan toepassen, niet wachten op de volgende cyclus."""
        new = event.data["new_state"]
        if new is not None and new.state == "now":
            entry.async_create_task(hass, coordinator.async_apply_last(), "mpc_heating charge now")

    people = entity_list(cfg.get("presence")) or sorted(hass.states.async_entity_ids("person"))
    switch = switch_of(cfg)

    @callback
    def _who_is_home_changed(event: Event[EventStateChangedData]) -> None:
        """Somebody comes home in a house that is planned as empty, or turns the switch: plan again now. When
        the last one leaves the next cycle is soon enough, so a phone without signal for a moment does nothing."""
        new, old = event.data["new_state"], event.data["old_state"]
        if new is None or old is None or new.state == old.state:
            return
        act, t = coordinator.engine._act, _time.time()
        planned = act.get("presence") or {}
        home = somebody_home(cfg, hass.states.get, people)[0]
        if planned.get("by") in ("timer", "holiday") or (home is False) == (planned.get("present") is False):
            return                    # "I am away" and a holiday stay, and nothing changes for the rooms
        by_hand = new.entity_id == switch and {old.state, new.state} == {"on", "off"}
        if by_hand or (home and t - float(act.get("home_t") or 0.0) > REPLAN_EVERY_S):
            act["home_t"] = t
            coordinator.engine.event("iemand thuis -> herplan nu" if home else "niemand thuis -> herplan nu")
            entry.async_create_task(hass, coordinator.async_refresh(), "mpc_heating who is home")

    thermostats = [z["climate"] for z in build_house(cfg).get("zones", []) if z.get("climate")]
    _on(thermostats + ([cfg["master"]] if cfg.get("master") else []), _setpoint_changed)
    price = cfg.get("price") or ((cfg.get("extras") or {}).get("price") or {}).get("entity")
    _on([price] if price else [], _price_changed)
    _on([ENT_EV_MODE], _ev_mode_changed)
    _on([*people, switch], _who_is_home_changed)


async def async_unload_entry(hass: HomeAssistant, entry: HeatMindConfigEntry) -> bool:
    """Unload a config entry; the listeners stop through entry.async_on_unload."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def _update_listener(hass: HomeAssistant, entry: HeatMindConfigEntry) -> None:
    """Reload the entry when its options change, then run a cycle at once: the first refresh of the new
    setup ran before the goal entities were back, this one plans with them and publishes the new
    rooms/entities/layout (sensor attrs, mpc.json/live.json)."""
    if await hass.config_entries.async_reload(entry.entry_id):
        await entry.runtime_data.async_request_refresh()


async def async_migrate_entry(hass: HomeAssistant, entry: HeatMindConfigEntry) -> bool:
    """Migrate old config entries on upgrade.

    v1 is the current schema; when the schema changes, bump VERSION in config_flow and
    convert entry.data here — never drop user data, so the wizard is not re-run on a
    plain HACS code update.
    """
    return entry.version == 1
