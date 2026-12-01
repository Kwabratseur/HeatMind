"""Shadow-mode data coordinator for the HACS transition skeleton.

Polls the configured climate zones and sensors into a small diagnostic snapshot
(``coordinator.data``, visible via the marker switch's attributes). It never writes
to climate/number entities: control is a later phase, and until then the marker
switch decides who is in charge (docs/HACS.md, coexistence protocol).
"""
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .actuators import async_apply_plan
from .const import CONF_HP_POWER, CONF_PRICE, CONF_T_OUT, DOMAIN, SCAN_INTERVAL
from .engine import ShadowEngine
from .house import build_house, effective_config

_LOGGER = logging.getLogger(__name__)

SENSOR_KEYS = (CONF_T_OUT, CONF_HP_POWER, CONF_PRICE)


class MPCCoordinator(DataUpdateCoordinator):
    """Keeps a shadow-mode snapshot of the configured zones and sensors."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            name=f"{DOMAIN} ({entry.data.get('name', DOMAIN)})",
            update_interval=SCAN_INTERVAL,
        )
        self.entry = entry
        self.engine = ShadowEngine(hass, entry)
        self._loaded = False

    async def _async_update_data(self) -> dict:
        if not self._loaded:
            await self.engine.async_load()
            self._loaded = True
        data = {"shadow": True, "zones": {}, "sensors": {}, "plan": None}
        data["plan"] = await self.hass.async_add_executor_job(self.engine.run_cycle)
        await self.engine.async_save_if_dirty()  # engine ran in a worker thread; save on the loop
        # actuator writes ONLY when the marker switch is on (AppDaemon then sits in shadow)
        data["wrote"] = await async_apply_plan(
            self.hass, self.entry, self.engine.house.get("zones", []), data["plan"],
            effective_config(self.entry))
        zone_entities = [z["climate"] for z in build_house(effective_config(self.entry)).get("zones", [])
                         if z.get("climate")]
        for entity_id in zone_entities:
            state = self.hass.states.get(entity_id)
            if state is None:
                data["zones"][entity_id] = None
            else:
                data["zones"][entity_id] = {
                    "state": state.state,
                    "temperature": state.attributes.get("temperature"),
                    "hvac_mode": state.attributes.get("hvac_mode"),
                }
        cfg = effective_config(self.entry)
        for key in SENSOR_KEYS:
            entity_id = cfg.get(key)
            if not entity_id:
                continue
            state = self.hass.states.get(entity_id)
            data["sensors"][entity_id] = None if state is None else state.state
        return data
