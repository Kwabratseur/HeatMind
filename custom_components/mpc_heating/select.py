"""Select-entities voor de doelen-controls (profiel, CV-modus, lucht, comfortklasse).

Allemaal onderdeel van het mpc_heating-device (config entry), dus zichtbaar onder
Instellingen -> Apparaten & services -> HeatMind. De engine leest ze live in run_cycle.
"""
from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .entity import device_info
from .const import ENT_EV_MODE
from .const import (AIR_MODES, COMFORT_CLASSES, CV_MODES, DOMAIN, ENT_COMFORTKLASSE,
                    ENT_CV_MODUS, ENT_LUCHT, ENT_PROFIEL, ENT_PV_POLICY, PROFILES, ENT_BAT_MODE)
from moprecont.house import effective_config


class _MPCSelect(RestoreEntity, SelectEntity):
    _attr_has_entity_name = False

    def __init__(self, entry: ConfigEntry, entity_id: str, name: str, options: list, default: str, icon: str) -> None:
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_{entity_id.split('.', 1)[1]}"
        self._attr_device_info = device_info(entry)
        self.entity_id = entity_id
        self._attr_name = name
        self._attr_options = options
        self._attr_current_option = default
        self._attr_icon = icon

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None and last.state in self._attr_options:
            self._attr_current_option = last.state

    async def async_select_option(self, option: str) -> None:
        self._attr_current_option = option
        self.async_write_ha_state()


class _EVModeSelect(_MPCSelect):
    """EV charging mode. 'now' is a one-off (1.41): the mode it came from is kept as the attribute
    'previous', and HeatMind goes back to it once the car reaches its target or is unplugged."""

    _previous = "cheapest"

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        prev = (last.attributes.get("previous") if last is not None else None)
        if prev in self._attr_options and prev != "now":
            self._previous = prev

    async def async_select_option(self, option: str) -> None:
        if option == "now" and self._attr_current_option != "now":
            self._previous = self._attr_current_option
        await super().async_select_option(option)

    @property
    def extra_state_attributes(self) -> dict:
        return {"previous": self._previous}


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    from .devices import ev_configured
    if ev_configured(entry):
        async_add_entities([_EVModeSelect(entry, ENT_EV_MODE, "EV charging mode", ["cheapest", "solar", "now", "off"],
                                       "cheapest", "mdi:ev-plug-type2")])
    async_add_entities([
        _MPCSelect(entry, ENT_PROFIEL, "Profiel", PROFILES, "Balans", "mdi:tune"),
        _MPCSelect(entry, ENT_CV_MODUS, "CV-modus", CV_MODES, "Auto", "mdi:hvac"),
        _MPCSelect(entry, ENT_LUCHT, "Luchtkwaliteit", AIR_MODES, "Normaal", "mdi:air-filter"),
        _MPCSelect(entry, ENT_COMFORTKLASSE, "Comfortklasse (ATG)", COMFORT_CLASSES, "II", "mdi:thermometer"),
        _MPCSelect(entry, ENT_BAT_MODE, "Battery mode", ["own_use", "bill", "arbitrage"], "bill", "mdi:home-battery"),
        _MPCSelect(entry, ENT_PV_POLICY, "Solar surplus policy", ["auto", "self_consume", "export_first"],
                   _pv_default(entry), "mdi:solar-power-variant"),
    ])


def _pv_default(entry):
    try:
        v = effective_config(entry).get("pv_policy")
    except Exception:  # noqa: BLE001
        v = None
    return v if v in ("auto", "self_consume", "export_first") else "auto"
