"""Config flow wizard for the Home Heating MPC integration (fase 2 design).

Steps:
1. ``user``        - name of the entry (default "Home Heating MPC").
2. ``rooms_menu``  - menu: add another room, or continue to the house step.
3. ``room``        - one room per pass: name, floor, controlled?, climate entity, temperature
                     sensor, priors (envelope/solar/internal/emitter W/K and shares) and
                     neighbours (other rooms). Repeat via the menu; rooms can be added,
                     re-added (edit by re-adding with the same name) and skipped.
4. ``house``       - house-level: floor envelope (W/K), calibration prior, attic sensors.
5. ``sensors``     - optional sensors: outdoor temperature, heat-pump power, energy price.
6. ``advanced``    - optional extended entities: heat-pump internals (supply temp, compressor,
                     capacity), writable supply setpoint, DHW, weather forecast, PV forecast,
                     internal gains, master thermostat, battery, fallback sensors, battery kWh.

The created entry starts in shadow mode; the marker switch ``switch.mpc_heating_active``
decides whether this integration or the AppDaemon MPC is in control (docs/HACS.md).
The room list is stored as config-entry data and converted to the house description by
``house.py`` (engine format for mpc_core, huis.yaml format for house_render -> house picture).

Later phases add steps for the master thermostat, DHW/boiler, price model and weights,
mirroring the apps.yaml blocks of the AppDaemon app (docs/HACS.md §3).
"""
import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import callback

from .const import (CONF_ATTIC, CONF_CALIBRATION, CONF_FLOOR_ENVELOPE, CONF_HOUSE, CONF_ROOMS, DEFAULT_NAME,
                    DOMAIN)
from . import flow_common as fc
from .options_flow import MPCOptionsFlow, house_schema, sensors_schema



def clean_multi(value):
    """Multi-select value -> list of entity ids (empty strings dropped); None when empty."""
    if not value:
        return None
    vals = [value] if isinstance(value, str) else list(value)
    vals = [v for v in vals if isinstance(v, str) and v.strip()]
    return vals or None


class MPCConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle the config flow wizard."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(entry: config_entries.ConfigEntry) -> MPCOptionsFlow:
        """Edit rooms/house/sensors later without re-running the wizard."""
        return MPCOptionsFlow(entry)

    def __init__(self) -> None:
        self._name = DEFAULT_NAME
        self._rooms: list[dict] = []
        self._house: dict = {}
        self._sensors: dict = {}

    async def async_step_user(self, user_input=None):
        """Step 1: name."""
        if user_input is not None:
            self._name = user_input["name"]
            await self.async_set_unique_id(self._name.lower().replace(" ", "_"))
            self._abort_if_unique_id_configured()
            return await self.async_step_rooms_menu()
        schema = vol.Schema({vol.Required("name", default=DEFAULT_NAME): str})
        return self.async_show_form(step_id="user", data_schema=schema)

    async def async_step_rooms_menu(self, user_input=None):
        """Menu: add another room or continue to the house-level step.

        Note: async_show_menu dispatches the chosen option to async_step_<option>,
        so the handlers below are async_step_add_room / async_step_finish_rooms.
        """
        menu = ["add_room"]
        if self._rooms:
            menu.append("finish_rooms")
        return self.async_show_menu(step_id="rooms_menu", menu_options=menu)

    async def async_step_add_room(self, user_input=None):
        return await self.async_step_room()

    async def async_step_finish_rooms(self, user_input=None):
        return await self.async_step_house()

    async def async_step_room(self, user_input=None):
        """One room: entity pickers, validation, starting values in a collapsed section."""
        if user_input is not None:
            room = fc.room_from_input(user_input)
            errors = fc.validate_room(self.hass, room, self._rooms)
            if errors:
                return self.async_show_form(step_id="room", data_schema=fc.room_schema(self._rooms, room),
                                            errors=errors)
            self._rooms.append(room)
            return await self.async_step_rooms_menu()
        return self.async_show_form(step_id="room", data_schema=fc.room_schema(self._rooms, None))

    async def async_step_house(self, user_input=None):
        if user_input is not None:
            self._house = {CONF_FLOOR_ENVELOPE: float(user_input.get(CONF_FLOOR_ENVELOPE) or 3.0),
                           CONF_CALIBRATION: float(user_input.get(CONF_CALIBRATION) or 1.0),
                           CONF_ATTIC: list(user_input.get(CONF_ATTIC) or []),
                           "roof": user_input.get("roof") or "pitched"}
            return await self.async_step_sensors()
        return self.async_show_form(step_id="house", data_schema=house_schema({}))

    async def async_step_sensors(self, user_input=None):
        if user_input is not None:
            self._sensors = {k: v for k, v in user_input.items() if v}
            return await self.async_step_advanced()
        cur, sug = fc.with_suggestions(self.hass, {})
        return self.async_show_form(step_id="sensors", data_schema=sensors_schema(cur),
                                    description_placeholders={"suggested": fc.suggestion_text(
                                        {k: v for k, v in sug.items() if k in ("t_out", "hp_power", "price")})})

    async def async_step_advanced(self, user_input=None):
        if user_input is not None:
            data = {"name": self._name, CONF_ROOMS: fc.symmetric_neighbours(self._rooms),
                    CONF_HOUSE: self._house, **self._sensors, **fc.advanced_from_input(user_input)}
            return self.async_create_entry(title=self._name, data=data)
        cur, sug = fc.with_suggestions(self.hass, {})
        return self.async_show_form(step_id="advanced", data_schema=fc.advanced_schema(cur),
                                    description_placeholders={"suggested": fc.suggestion_text(
                                        {k: v for k, v in sug.items() if k not in ("t_out", "hp_power", "price")})})
