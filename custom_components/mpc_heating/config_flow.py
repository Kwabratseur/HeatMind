"""Config flow wizard of HeatMind.

Steps:
1. ``user``        - name of the entry.
2. ``rooms_menu``  - menu: add another room, or continue to the house step.
3. ``room``        - one room per pass: name, floor, controlled?, climate entity, temperature
                     sensor, priors (envelope/solar/internal/emitter W/K and shares) and
                     neighbours (other rooms). Repeat via the menu.
4. ``house``       - house-level: floor envelope (W/K), calibration prior, attic sensors.
5. ``sensors``     - optional sensors: outdoor temperature, heat-pump power, energy price.
6. ``advanced``    - optional extended entities: heat-pump internals (supply temp, compressor,
                     capacity), writable supply setpoint, DHW, weather forecast, PV forecast,
                     internal gains, master thermostat, battery, fallback sensors, battery kWh.

``reconfigure`` (the entry's menu -> Reconfigure) picks other core sensors for an existing entry;
everything else is in the options flow. The created entry starts in shadow mode: nothing is written
until ``switch.mpc_heating_active`` is on.
"""
import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import callback

from . import flow_common as fc
from .const import CONF_HOUSE, CONF_ROOMS, DEFAULT_NAME, DOMAIN
from .options_flow import CORE_SENSORS, MPCOptionsFlow, house_from_input, house_schema, sensors_schema


class MPCConfigFlow(fc.CheckedFlow, config_entries.ConfigFlow, domain=DOMAIN):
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
            errors = {**self._entity_errors(room), **fc.validate_room(self.hass, room, self._rooms)}
            if errors:
                return self.async_show_form(step_id="room", data_schema=fc.room_schema(self._rooms, room),
                                            errors=errors)
            self._rooms.append(room)
            return await self.async_step_rooms_menu()
        return self.async_show_form(step_id="room", data_schema=fc.room_schema(self._rooms, None))

    async def async_step_house(self, user_input=None):
        if user_input is not None:
            self._house = house_from_input(user_input)
            return await self.async_step_sensors()
        return self.async_show_form(step_id="house", data_schema=house_schema({}, self._rooms))

    async def async_step_sensors(self, user_input=None):
        errors = {}
        cur, sug = fc.with_suggestions(self.hass, {})
        if user_input is not None:
            if not (errors := self._entity_errors(user_input)):
                self._sensors = {k: v for k, v in user_input.items() if v}
                return await self.async_step_advanced()
            cur, sug = user_input, {}
        return self.async_show_form(step_id="sensors", data_schema=sensors_schema(cur), errors=errors,
                                    description_placeholders={"suggested": fc.suggestion_text(
                                        {k: v for k, v in sug.items() if k in CORE_SENSORS})})

    async def async_step_advanced(self, user_input=None):
        errors, where = {}, {}
        cur, sug = fc.with_suggestions(self.hass, {})
        if user_input is not None:
            values = fc.advanced_from_input(user_input)
            errors, where = self._section_errors(values)
            if not errors:
                data = {"name": self._name, CONF_ROOMS: fc.symmetric_neighbours(self._rooms), CONF_HOUSE: self._house,
                        "plant_room": self._house.get("plant_room"), **self._sensors, **values}
                return self.async_create_entry(title=self._name, data=fc.sync_room_blinds(data, data[CONF_ROOMS]))
            cur, sug = values, {}
        return self.async_show_form(step_id="advanced", data_schema=fc.advanced_schema(cur), errors=errors,
                                    description_placeholders={**where, "suggested": fc.suggestion_text(
                                        {k: v for k, v in sug.items() if k not in CORE_SENSORS})})

    async def async_step_reconfigure(self, user_input=None):
        """Other core sensors for an existing entry (a replaced sensor, another price source)."""
        entry = self._get_reconfigure_entry()
        cur = {k: {**entry.data, **entry.options}.get(k) for k in CORE_SENSORS}
        errors = {}
        if user_input is not None:
            if not (errors := self._entity_errors(user_input, cur)):
                # the options win over the data: leave one place that holds these sensors
                keep = {k: v for k, v in entry.data.items() if k not in CORE_SENSORS}
                self.hass.config_entries.async_update_entry(
                    entry, data={**keep, **{k: v for k, v in user_input.items() if v}},
                    options={k: v for k, v in entry.options.items() if k not in CORE_SENSORS})
                if entry.state is not config_entries.ConfigEntryState.LOADED:
                    self.hass.config_entries.async_schedule_reload(entry.entry_id)     # no update listener yet
                return self.async_abort(reason="reconfigure_successful")
            cur = user_input
        return self.async_show_form(step_id="reconfigure", data_schema=sensors_schema(cur), errors=errors)
