"""Switches: the marker ``switch.mpc_heating_active`` (default off) and the control switches.

While the marker is ON this integration is in control; an old AppDaemon MPC engine (``hacs_marker`` in
apps.yaml) then forces itself into shadow mode, so the two never write to the heating at once.
"""
from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from moprecont.house import build_house, effective_config
from moprecont.presence import detectors

from .const import (ENT_ANT_COLD, ENT_ANT_HEAT, ENT_BAT_CONTROL, ENT_BOILER, ENT_DHW_PLAN, ENT_EV_CONTROL,
                    ENT_EV_DAYS, ENT_EXPORT_CAP, ENT_LEER_AUTO, ENT_LOWEST_SUPPLY, ENT_NACHT, ENT_PRECOOL,
                    ENT_PREHEAT, ENT_PRESENCE_OVERRIDE, ENT_USUAL)
from .actuators import MARKER
from .coordinator import HeatMindConfigEntry
from .devices import ev_configured, export_cap_configured
from .entity import HeatMindEntity

PARALLEL_UPDATES = 0        # a switch only changes this entity; the next cycle acts on it
WEEKDAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")


async def async_setup_entry(
    hass: HomeAssistant, entry: HeatMindConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """The marker switch and the control switches; some only with the device they belong to."""
    conf = EntityCategory.CONFIG
    ents: list[SwitchEntity] = [
        MPCActiveSwitch(entry),
        MPCControlSwitch(entry, ENT_NACHT, "night_setback"),
        # one more resident: on = somebody is home, whatever the phones say. Starts on in a home where nothing
        # else can tell who is home, because there off means that nobody is
        MPCControlSwitch(entry, ENT_PRESENCE_OVERRIDE, "presence_override", default=not detectors(
            effective_config(entry).get("presence"), hass.states.get, hass.states.async_entity_ids("person"))),
        MPCControlSwitch(entry, ENT_BOILER, "boiler_control", default=bool(_boiler_configured(entry)), gating=True),
        MPCControlSwitch(entry, ENT_DHW_PLAN, "hot_water_plan"),
        MPCControlSwitch(entry, ENT_LEER_AUTO, "auto_learning", default=True, category=conf),
        MPCControlSwitch(entry, ENT_PREHEAT, "preheat", default=True, category=conf),
        MPCControlSwitch(entry, ENT_PRECOOL, "precool", default=True, category=conf),
        MPCControlSwitch(entry, ENT_ANT_COLD, "anticipate_cold_snap", default=True, category=conf),
        MPCControlSwitch(entry, ENT_ANT_HEAT, "anticipate_heatwave", default=True, category=conf),
        # on = heat as without the optimiser, to measure what it saves; drawn days turn it on and off by themselves
        MPCControlSwitch(entry, ENT_USUAL, "usual_control", category=conf),
        # off = the battery plan is shown but never written (shadow)
        MPCControlSwitch(entry, ENT_BAT_CONTROL, "battery_control"),
    ]
    if effective_config(entry).get("supply_setpoint"):
        # lowest supply: the water the most demanding room needs, never above the weather curve
        ents.append(MPCControlSwitch(entry, ENT_LOWEST_SUPPLY, "lowest_supply", default=True, category=conf))
    if export_cap_configured(entry):
        # negative sell price: HeatMind sets the inverter's export limit (off = shadow)
        ents.append(MPCControlSwitch(entry, ENT_EXPORT_CAP, "export_cap", category=conf))
    if ev_configured(entry):
        # EV smart charging: off = the plan is shown, the charger current is never written
        ents.append(MPCControlSwitch(entry, ENT_EV_CONTROL, "ev_control"))
        ents += [MPCControlSwitch(entry, e, f"ev_day_{d}", default=i < 5, category=conf)
                 for i, (e, d) in enumerate(zip(ENT_EV_DAYS, WEEKDAYS))]
    async_add_entities(ents)


def _boiler_configured(entry: HeatMindConfigEntry) -> bool:
    cfg = effective_config(entry)
    ex = cfg.get("extras") or {}
    return bool((ex.get("boiler") or {}).get("entity") or (cfg.get("boiler") or {}).get("entity"))


class MPCControlSwitch(HeatMindEntity, RestoreEntity, SwitchEntity):
    """A control switch of the integration (night setback, somebody is home, battery control, ...).

    ``gating``: the switch only started to gate writes in a later version (the boiler switch used to
    be shown but ignored). A state saved before that is not restored - the default applies once -
    so nobody silently loses boiler control because of an 'off' they never chose."""

    def __init__(self, entry: HeatMindConfigEntry, entity_id: str, key: str, default: bool = False,
                 gating: bool = False, category: EntityCategory | None = None) -> None:
        super().__init__(entry, entity_id, key)
        self._attr_is_on = default
        self._attr_entity_category = category
        self._gating = gating
        if gating:
            # 'configured': whether there was something to gate when the state was saved. An 'off'
            # saved while no boiler existed is not a choice about a boiler added later.
            self._attr_extra_state_attributes = {"gates_writes": True, "configured": bool(default)}

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None and last.state in ("on", "off"):
            if self._gating and not (last.attributes.get("gates_writes") and last.attributes.get("configured")):
                return
            self._attr_is_on = last.state == "on"

    async def async_turn_on(self, **kwargs: Any) -> None:
        self._attr_is_on = True
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        self._attr_is_on = False
        self.async_write_ha_state()


class MPCActiveSwitch(HeatMindEntity, RestoreEntity, SwitchEntity):
    """Marker: this integration is in control (an old AppDaemon MPC stays in shadow)."""

    def __init__(self, entry: HeatMindConfigEntry) -> None:
        super().__init__(entry, MARKER, "active", unique="active")
        self._attr_is_on = False

    async def async_added_to_hass(self) -> None:
        """Restore the previous state after a restart; default is off (safe)."""
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None and last.state == "on":
            self._attr_is_on = True

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Show the snapshot of the coordinator, for diagnostics."""
        house = build_house(effective_config(self._entry))
        data = self._entry.runtime_data.data or {}
        return {"shadow": not self._attr_is_on, "rooms": [z["name"] for z in house.get("zones", [])],
                "uncontrolled": [u["name"] for u in house.get("uncontrolled", [])],
                "zones": data.get("zones", {}), "sensors": data.get("sensors", {})}

    async def async_turn_on(self, **kwargs: Any) -> None:
        self._attr_is_on = True
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        self._attr_is_on = False
        self.async_write_ha_state()
