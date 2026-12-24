"""Shared entity base.

Every entity belongs to the HeatMind device and has a FIXED entity id: the engine reads its settings
by id (``switch.mpc_heating_active``, ``number.mpc_heating_offset``, ...) and so does the dashboard.
Home Assistant builds the id from the device name when an entity does not give one, so every entity
here gives one. The name, the state texts and the icon come from strings.json / icons.json.
"""
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceEntry, DeviceInfo
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import HeatMindConfigEntry, MPCCoordinator


MAKER, MODEL = "Kwabratseur", "Home Heating MPC"


def own_device(hass: HomeAssistant, entry: HeatMindConfigEntry) -> DeviceEntry:
    """The device of the integration in the registry, made when it is not there yet. The fields are written out:
    Home Assistant 2027.12 no longer unpacks a DeviceInfo."""
    return dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, identifiers={(DOMAIN, entry.entry_id)},
                                                  name=entry.title or "HeatMind MPC", manufacturer=MAKER, model=MODEL)


def device_info(entry: HeatMindConfigEntry) -> DeviceInfo:
    """DeviceInfo of the integration's device (the same one as own_device),
    so all sensors, numbers, selects, switches and times show under Settings -> Devices -> HeatMind."""
    return DeviceInfo(identifiers={(DOMAIN, entry.entry_id)}, name=entry.title or "HeatMind MPC",
                      manufacturer=MAKER, model=MODEL)


class HeatMindEntity(Entity):
    """An entity of the HeatMind device with a fixed id and a translated name."""

    _attr_has_entity_name = True

    def __init__(self, entry: HeatMindConfigEntry, entity_id: str, key: str, unique: str | None = None,
                 placeholders: dict[str, str] | None = None) -> None:
        """``key``: the translation key; ``unique``: the part of the unique id after the entry id
        (default: the object id)."""
        self._entry = entry
        self.entity_id = entity_id
        self._attr_unique_id = f"{entry.entry_id}_{unique or entity_id.split('.', 1)[1]}"
        self._attr_translation_key = key
        if placeholders:
            self._attr_translation_placeholders = placeholders
        self._attr_device_info = device_info(entry)


class HeatMindCoordinatorEntity(CoordinatorEntity[MPCCoordinator], HeatMindEntity):
    """A HeatMind entity that follows the coordinator (the 15-minute cycle and the 60-s live tick)."""

    def __init__(self, coordinator: MPCCoordinator, entry: HeatMindConfigEntry, entity_id: str, key: str,
                 unique: str | None = None, placeholders: dict[str, str] | None = None) -> None:
        CoordinatorEntity.__init__(self, coordinator)
        HeatMindEntity.__init__(self, entry, entity_id, key, unique, placeholders)
