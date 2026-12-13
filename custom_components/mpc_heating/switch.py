"""Marker switch of the HACS integration: ``switch.mpc_heating_active`` (default off).

While this switch is ON, the AppDaemon MPC engine (``hacs_marker`` in apps.yaml) forces
itself into shadow mode, so the two systems never write to the heating at once.
Flip it OFF to hand control back to the AppDaemon MPC. See docs/HACS.md.
"""
from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .entity import device_info
from .const import ENT_BAT_CONTROL, ENT_EV_CONTROL, ENT_EV_DAYS
from .devices import ev_configured, export_cap_configured
from .const import ENT_EXPORT_CAP, ENT_LOWEST_SUPPLY
from .const import ENT_ANT_COLD, ENT_ANT_HEAT, ENT_PRECOOL, ENT_PREHEAT
from .const import DOMAIN, ENT_BOILER, ENT_DHW_PLAN, ENT_LEER_AUTO, ENT_NACHT, ENT_PRESENCE_OVERRIDE, MARKER_SWITCH_NAME
from moprecont.house import build_house, effective_config


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Add the marker switch + the control switches for this config entry."""
    async_add_entities([MPCActiveSwitch(entry), MPCControlSwitch(entry, ENT_NACHT, "Nachtverlaging", "mdi:weather-night"),
                        MPCControlSwitch(entry, ENT_PRESENCE_OVERRIDE, "Presence override (aanwezig)", "mdi:account-check"),
                        MPCControlSwitch(entry, ENT_BOILER, "MPC stuurt boilertemperatuur", "mdi:water-boiler",
                                         default=bool(_boiler_configured(entry)), gating=True),
                        MPCControlSwitch(entry, ENT_DHW_PLAN, "Warm water klaar voor het douchen", "mdi:shower-head"),
                        MPCControlSwitch(entry, ENT_LEER_AUTO, "Autoleermodus", "mdi:school-outline", default=True),
                        MPCControlSwitch(entry, ENT_PREHEAT, "Pre-heat", "mdi:radiator", default=True),
                        MPCControlSwitch(entry, ENT_PRECOOL, "Pre-cool", "mdi:snowflake", default=True),
                        MPCControlSwitch(entry, ENT_ANT_COLD, "Anticipate cold snaps", "mdi:snowflake-alert", default=True),
                        MPCControlSwitch(entry, ENT_ANT_HEAT, "Anticipate heatwaves", "mdi:weather-sunny-alert", default=True),
                        # off = the battery plan is shown but never written (shadow)
                        MPCControlSwitch(entry, ENT_BAT_CONTROL, "Battery control", "mdi:battery-sync", default=False)])
    if (effective_config(entry) or {}).get("supply_setpoint"):
        # lowest supply: the water the most demanding room needs, never above the weather curve
        async_add_entities([MPCControlSwitch(entry, ENT_LOWEST_SUPPLY, "Lowest supply temperature",
                                             "mdi:thermometer-chevron-down", default=True)])
    if export_cap_configured(entry):
        # negative sell price: HeatMind sets the inverter's export limit (off = shadow)
        async_add_entities([MPCControlSwitch(entry, ENT_EXPORT_CAP, "Export cap at negative prices",
                                             "mdi:transmission-tower-off", default=False)])
    if ev_configured(entry):
        # EV smart charging: off = the plan is shown, the charger current is never written
        days = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
        async_add_entities([MPCControlSwitch(entry, ENT_EV_CONTROL, "EV charging control", "mdi:ev-station", default=False)] +
                           [MPCControlSwitch(entry, e, f"EV ready by on {d}", "mdi:calendar-check", default=i < 5)
                            for i, (e, d) in enumerate(zip(ENT_EV_DAYS, days))])


def _boiler_configured(entry):
    cfg = effective_config(entry)
    ex = cfg.get("extras") or {}
    return bool((ex.get("boiler") or {}).get("entity") or (cfg.get("boiler") or {}).get("entity"))


class MPCControlSwitch(RestoreEntity, SwitchEntity):
    """Generieke bedienings-switch van de integratie (nachtverlaging, presence override).

    ``gating``: the switch only started to gate writes in a later version (the boiler switch used to
    be shown but ignored). A state saved before that is not restored - the default applies once -
    so nobody silently loses boiler control because of an 'off' they never chose."""

    _attr_has_entity_name = False

    def __init__(self, entry: ConfigEntry, entity_id: str, name: str, icon: str, default: bool = False,
                 gating: bool = False) -> None:
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_{entity_id.split('.', 1)[1]}"
        self._attr_device_info = device_info(entry)
        self.entity_id = entity_id
        self._attr_name = name
        self._attr_icon = icon
        self._attr_is_on = default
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

    async def async_turn_on(self, **kwargs) -> None:
        self._attr_is_on = True
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs) -> None:
        self._attr_is_on = False
        self.async_write_ha_state()


class MPCActiveSwitch(RestoreEntity, SwitchEntity):
    """Marker: this HACS integration is in control (AppDaemon MPC stays in shadow)."""

    _attr_has_entity_name = False          # keep the entity id exactly switch.mpc_heating_active
    _attr_name = MARKER_SWITCH_NAME
    _attr_icon = "mdi:heat-pump"

    def __init__(self, entry: ConfigEntry) -> None:
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_active"
        self._attr_device_info = device_info(entry)
        self._attr_is_on = False

    async def async_added_to_hass(self) -> None:
        """Restore the previous state after a restart; default is off (safe)."""
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None and last.state == "on":
            self._attr_is_on = True

    @property
    def extra_state_attributes(self) -> dict:
        """Show the shadow-mode snapshot of the coordinator, for diagnostics."""
        coordinator = self.hass.data.get(DOMAIN, {}).get(self._entry.entry_id)
        house = build_house(effective_config(self._entry))
        out = {"shadow": True, "rooms": [z["name"] for z in house.get("zones", [])],
               "uncontrolled": [u["name"] for u in house.get("uncontrolled", [])]}
        if coordinator is not None:
            out["zones"] = coordinator.data.get("zones", {})
            out["sensors"] = coordinator.data.get("sensors", {})
        return out

    async def async_turn_on(self, **kwargs) -> None:
        self._attr_is_on = True
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs) -> None:
        self._attr_is_on = False
        self.async_write_ha_state()
