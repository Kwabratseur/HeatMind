"""Select entities for the goals (profile, CV mode, air quality, comfort class, battery and solar policy).

Part of the mpc_heating device; the engine reads them live in run_cycle. The option values are the
engine's own identifiers, so they stay the same in every language.
"""
from homeassistant.components.select import SelectEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from moprecont.house import effective_config

from .const import (AIR_MODES, COMFORT_CLASSES, CV_MODES, ENT_BAT_MODE, ENT_COMFORTKLASSE, ENT_CV_MODUS,
                    ENT_EV_MODE, ENT_LUCHT, ENT_PROFIEL, ENT_PV_POLICY, PROFILES)
from .coordinator import HeatMindConfigEntry
from .devices import ev_configured
from .entity import HeatMindEntity

PARALLEL_UPDATES = 0        # a choice only changes this entity; nothing is sent to a device
PV_POLICIES = ["auto", "self_consume", "export_first"]


class _MPCSelect(HeatMindEntity, RestoreEntity, SelectEntity):

    def __init__(self, entry: HeatMindConfigEntry, entity_id: str, key: str, options: list, default: str,
                 category: EntityCategory | None = None) -> None:
        super().__init__(entry, entity_id, key)
        self._attr_options = options
        self._attr_current_option = default
        self._attr_entity_category = category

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
    hass: HomeAssistant, entry: HeatMindConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """The goal selects; the EV mode only with a car charger HeatMind can steer."""
    conf = EntityCategory.CONFIG
    if ev_configured(entry):
        async_add_entities([_EVModeSelect(entry, ENT_EV_MODE, "ev_mode", ["cheapest", "solar", "now", "off"], "cheapest")])
    async_add_entities([
        _MPCSelect(entry, ENT_PROFIEL, "profile", PROFILES, "Balans"),
        _MPCSelect(entry, ENT_CV_MODUS, "cv_mode", CV_MODES, "Auto"),
        _MPCSelect(entry, ENT_LUCHT, "air_quality", AIR_MODES, "Normaal", conf),
        _MPCSelect(entry, ENT_COMFORTKLASSE, "comfort_class", COMFORT_CLASSES, "II", conf),
        _MPCSelect(entry, ENT_BAT_MODE, "battery_mode", ["own_use", "bill", "arbitrage"], "bill", conf),
        _MPCSelect(entry, ENT_PV_POLICY, "pv_policy", PV_POLICIES, _pv_default(entry), conf),
    ])


def _pv_default(entry: HeatMindConfigEntry) -> str:
    v = effective_config(entry).get("pv_policy")
    return v if v in PV_POLICIES else "auto"
