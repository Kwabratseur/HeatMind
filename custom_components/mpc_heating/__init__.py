"""Home Heating MPC - HACS integration skeleton (transition phase).

This build runs strictly in shadow mode next to the AppDaemon MPC: it gathers a
diagnostic snapshot of the configured zones/sensors every 15 min and exposes the
marker switch ``switch.mpc_heating_active`` (default off). While that switch is on,
the AppDaemon engine forces itself into shadow mode (``hacs_marker`` in apps.yaml),
so the two never write to the heating at once. See docs/HACS.md in the repository.
"""
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import DOMAIN
from .coordinator import MPCCoordinator

PLATFORMS = ["switch"]


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up the Home Heating MPC integration from a config entry."""
    coordinator = MPCCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        hass.data[DOMAIN].pop(entry.entry_id, None)
    return unload_ok
