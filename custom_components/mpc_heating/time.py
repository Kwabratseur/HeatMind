"""Time-entities voor het nachtvenster (start/eind). Onderdeel van het mpc_heating-device."""
import datetime

from homeassistant.components.time import TimeEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .entity import device_info
from .const import (DOMAIN, ENT_EV_READY, ENT_DHW_READY, ENT_DHW_READY_WE, ENT_DHW_UNTIL, ENT_DHW_UNTIL_WE, ENT_NACHT_END,
                    ENT_NACHT_START)


class _MPCTime(RestoreEntity, TimeEntity):
    _attr_has_entity_name = False

    def __init__(self, entry, entity_id, name, default, icon):
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_{entity_id.split('.', 1)[1]}"
        self._attr_device_info = device_info(entry)
        self.entity_id = entity_id
        self._attr_name = name
        self._attr_native_value = default
        self._attr_icon = icon

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None:
            try:
                self._attr_native_value = datetime.time.fromisoformat(last.state)
            except (TypeError, ValueError):
                pass

    async def async_set_value(self, value: datetime.time) -> None:
        self._attr_native_value = value
        self.async_write_ha_state()


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    async_add_entities([
        _MPCTime(entry, ENT_NACHT_START, "Nachtverlaging vanaf", datetime.time(23, 0), "mdi:weather-night"),
        _MPCTime(entry, ENT_NACHT_END, "Nachtverlaging tot", datetime.time(7, 0), "mdi:weather-sunset-up"),
        _MPCTime(entry, ENT_DHW_READY, "Warm water klaar om", datetime.time(18, 30), "mdi:shower-head"),
        _MPCTime(entry, ENT_DHW_UNTIL, "Warm water genoeg tot", datetime.time(21, 30), "mdi:shower"),
        _MPCTime(entry, ENT_DHW_READY_WE, "Warm water klaar om (weekend)", datetime.time(18, 30), "mdi:shower-head"),
        _MPCTime(entry, ENT_DHW_UNTIL_WE, "Warm water genoeg tot (weekend)", datetime.time(21, 30), "mdi:shower"),
    ])
    from .devices import ev_configured
    if ev_configured(entry):
        async_add_entities([_MPCTime(entry, ENT_EV_READY, "EV ready by", datetime.time(7, 30), "mdi:car-clock")])
