"""Config flow wizard for the Home Heating MPC integration.

Steps:
1. ``user``    - name of the entry (default "Home Heating MPC").
2. ``zones``   - multi-select of climate entities, one per controlled zone (required).
3. ``sensors`` - optional single sensors: outdoor temperature, heat-pump power, energy price.

The created entry starts in shadow mode; the marker switch ``switch.mpc_heating_active``
decides whether this integration or the AppDaemon MPC is in control (docs/HACS.md).
Later phases add steps for the master thermostat, DHW/boiler, price model and weights,
mirroring the apps.yaml blocks of the AppDaemon app.
"""
import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.helpers import selector

from .const import CONF_HP_POWER, CONF_PRICE, CONF_T_OUT, CONF_ZONES, DEFAULT_NAME, DOMAIN


def _entities(hass: HomeAssistant, domain: str) -> list[str]:
    return sorted(s.entity_id for s in hass.states.async_all(domain))


def _single_sensor_selector(hass: HomeAssistant) -> selector.SelectSelector:
    options = [selector.SelectOptionDict(value=e, label=e) for e in _entities(hass, "sensor")]
    return selector.SelectSelector(
        selector.SelectSelectorConfig(options=options, multiple=False, custom_value=True)
    )


class MPCConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle the config flow wizard."""

    VERSION = 1

    def __init__(self) -> None:
        self._name = DEFAULT_NAME
        self._zones: list[str] = []

    async def async_step_user(self, user_input=None):
        """Step 1: name."""
        if user_input is not None:
            self._name = user_input["name"]
            await self.async_set_unique_id(self._name.lower().replace(" ", "_"))
            self._abort_if_unique_id_configured()
            return await self.async_step_zones()
        schema = vol.Schema({vol.Required("name", default=DEFAULT_NAME): str})
        return self.async_show_form(step_id="user", data_schema=schema)

    async def async_step_zones(self, user_input=None):
        """Step 2: climate entities of the controlled zones."""
        if user_input is not None:
            self._zones = user_input[CONF_ZONES]
            return await self.async_step_sensors()
        options = [selector.SelectOptionDict(value=e, label=e) for e in _entities(self.hass, "climate")]
        schema = vol.Schema({
            vol.Required(CONF_ZONES, default=[]): selector.SelectSelector(
                selector.SelectSelectorConfig(options=options, multiple=True)
            ),
        })
        return self.async_show_form(step_id="zones", data_schema=schema)

    async def async_step_sensors(self, user_input=None):
        """Step 3: optional sensors; creates the (shadow-mode) entry."""
        if user_input is not None:
            data = {"name": self._name, CONF_ZONES: self._zones}
            for key in (CONF_T_OUT, CONF_HP_POWER, CONF_PRICE):
                if user_input.get(key):
                    data[key] = user_input[key]
            return self.async_create_entry(title=self._name, data=data)
        schema = vol.Schema({
            vol.Optional(CONF_T_OUT): _single_sensor_selector(self.hass),
            vol.Optional(CONF_HP_POWER): _single_sensor_selector(self.hass),
            vol.Optional(CONF_PRICE): _single_sensor_selector(self.hass),
        })
        return self.async_show_form(step_id="sensors", data_schema=schema)
