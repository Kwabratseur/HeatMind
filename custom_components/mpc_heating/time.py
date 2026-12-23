"""Time entities: the night window, hot water ready-by times and the EV's ready-by time."""
import datetime

from homeassistant.components.time import TimeEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .const import (ENT_DHW_READY, ENT_DHW_READY_WE, ENT_DHW_UNTIL, ENT_DHW_UNTIL_WE, ENT_EV_READY, ENT_NACHT_END,
                    ENT_NACHT_START)
from .coordinator import HeatMindConfigEntry
from .devices import ev_configured
from .entity import HeatMindEntity

PARALLEL_UPDATES = 0        # a new time only changes this entity; nothing is sent to a device


class _MPCTime(HeatMindEntity, RestoreEntity, TimeEntity):
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, entry: HeatMindConfigEntry, entity_id: str, key: str, default: datetime.time) -> None:
        super().__init__(entry, entity_id, key)
        self._attr_native_value = default

    async def async_added_to_hass(self) -> None:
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
    hass: HomeAssistant, entry: HeatMindConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """The time settings; the EV's only with a car charger HeatMind can steer."""
    async_add_entities([
        _MPCTime(entry, ENT_NACHT_START, "night_start", datetime.time(23, 0)),
        _MPCTime(entry, ENT_NACHT_END, "night_end", datetime.time(7, 0)),
        _MPCTime(entry, ENT_DHW_READY, "hot_water_ready", datetime.time(18, 30)),
        _MPCTime(entry, ENT_DHW_UNTIL, "hot_water_until", datetime.time(21, 30)),
        _MPCTime(entry, ENT_DHW_READY_WE, "hot_water_ready_weekend", datetime.time(18, 30)),
        _MPCTime(entry, ENT_DHW_UNTIL_WE, "hot_water_until_weekend", datetime.time(21, 30)),
    ])
    if ev_configured(entry):
        async_add_entities([_MPCTime(entry, ENT_EV_READY, "ev_ready", datetime.time(7, 30))])
