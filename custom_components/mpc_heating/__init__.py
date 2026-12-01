"""Home Heating MPC - HACS integration skeleton (transition phase, v0.2).

Runs strictly in shadow mode next to the AppDaemon MPC: a DataUpdateCoordinator gathers
a diagnostic snapshot of the configured rooms/sensors every 15 min, a status sensor
exposes it to Lovelace, and the marker switch ``switch.mpc_heating_active`` (default off)
tells the AppDaemon engine (``hacs_marker`` in apps.yaml) to stay in shadow mode while
this integration is in control. See docs/HACS.md.

Upgrades: the config entry has a VERSION with ``async_migrate_entry`` below; the options
flow edits rooms/house/sensors without re-running the wizard, so a HACS code update never
requires filling in the wizard again (unless the schema version changes).
"""
import datetime as dt

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .coordinator import MPCCoordinator
from .house import effective_config

try:  # removed from homeassistant.helpers.event in HA 2026.x
    from homeassistant.helpers.event import async_track_time as _track_time
except ImportError:
    _track_time = None

PLATFORMS = ["switch", "sensor"]
DEFAULT_FIT_TIME = "03:20:00"


def _schedule_daily(hass, entry, action, fit_time):
    """Run ``action`` daily at local ``fit_time``; version-proof (async_track_time was
    removed in HA 2026.x, so fall back to a chained async_track_point_in_utc_time)."""
    if _track_time is not None:
        return _track_time(hass, action, fit_time)

    def _next_occurrence():
        now = dt_util.utcnow()
        nxt = now.replace(hour=fit_time.hour, minute=fit_time.minute, second=0, microsecond=0)
        if nxt <= now:
            nxt += dt.timedelta(days=1)
        return nxt

    def _fire(now):
        hass.async_create_task(action(now))
        entry.async_on_unload(async_track_point_in_utc_time(hass, _fire, _next_occurrence()))

    return async_track_point_in_utc_time(hass, _fire, _next_occurrence())


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Domain-level services (work across all entries)."""

    async def _refresh(call: ServiceCall) -> None:
        for coordinator in hass.data.get(DOMAIN, {}).values():
            await coordinator.async_request_refresh()

    async def _fit_now(call: ServiceCall) -> None:
        for coordinator in hass.data.get(DOMAIN, {}).values():
            result = await coordinator.engine.run_fit()
            coordinator.async_set_updated_data({**(coordinator.data or {}), "fit_result": result})

    hass.services.async_register(DOMAIN, "refresh", _refresh)
    hass.services.async_register(DOMAIN, "fit_now", _fit_now)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up the Home Heating MPC integration from a config entry."""
    coordinator = MPCCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    entry.async_on_unload(entry.add_update_listener(_update_listener))

    async def _nightly_fit(now):
        result = await coordinator.engine.run_fit()
        coordinator.async_set_updated_data({**(coordinator.data or {}), "fit_result": result})

    fit_time = dt.time.fromisoformat(str(effective_config(entry).get("fit_time") or DEFAULT_FIT_TIME))
    entry.async_on_unload(_schedule_daily(hass, entry, _nightly_fit, fit_time))

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        hass.data[DOMAIN].pop(entry.entry_id, None)
    return unload_ok


async def _update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload the entry when its options change (options flow)."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Migrate old config entries on upgrade.

    v1 is the current schema; when the schema changes, bump VERSION in config_flow and
    convert entry.data here — never drop user data, so the wizard is not re-run on a
    plain HACS code update.
    """
    if entry.version == 1:
        return True
    return False
