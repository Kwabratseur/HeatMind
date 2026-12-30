"""Config flow wizard of HeatMind.

Steps:
1. ``user``        - name of the entry.
2. ``rooms_menu``  - menu: add another room, or continue to the house step.
3. ``room``        - one room per pass: name, floor, controlled?, climate entity, temperature
                     sensor, priors (envelope/solar/internal/emitter W/K and shares) and
                     neighbours (other rooms). Repeat via the menu.
4. ``house``       - the building: type, year, roof, attic sensors, insulation, first guesses.
5. ``heating``     - what heats the rooms and the hot water.
6. ``heating_details`` - the fields that fit that source: its meter or power, the supply, hot water, storage.
7. ``energy``      - prices, feed-in, solar, grid, battery, appliances.
8. ``weather``     - outdoor temperature and forecast.
9. ``presence``    - who is home.

The forms themselves are in flow_common (one for the wizard and the options). ``reconfigure`` (the entry's menu -> Reconfigure) picks other core sensors for an existing entry;
everything else is in the options flow. The created entry starts in shadow mode: nothing is written
until ``switch.mpc_heating_active`` is on.
"""
import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import callback

from . import flow_common as fc
from .const import CONF_ROOMS, DEFAULT_NAME, DOMAIN
from .options_flow import MPCOptionsFlow


NEXT = dict(zip(fc.FORMS, fc.FORMS[1:]))       # the order of the forms; power failure is in the options


class MPCConfigFlow(fc.Forms, config_entries.ConfigFlow, domain=DOMAIN):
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
        self._data: dict = {}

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

    async def _after(self, form):
        if form != "presence":
            return await getattr(self, f"async_step_{NEXT[form]}")()
        data = {"name": self._name, CONF_ROOMS: fc.symmetric_neighbours(self._rooms), **self._data}
        return self.async_create_entry(title=self._name, data=fc.sync_room_blinds(data, data[CONF_ROOMS]))

    async def async_step_reconfigure(self, user_input=None):
        """Other core sensors for an existing entry (a replaced sensor, another price source)."""
        entry = self._get_reconfigure_entry()
        stored = {**entry.data, **entry.options}
        core = fc.core_sensors(stored)
        cur = {k: stored.get(k) for k in core}
        errors = {}
        if user_input is not None:
            if not (errors := self._entity_errors(user_input, cur)):
                # the options win over the data: leave one place that holds these sensors
                keep = {k: v for k, v in entry.data.items() if k not in core}
                self.hass.config_entries.async_update_entry(
                    entry, data={**keep, **{k: v for k, v in user_input.items() if v}},
                    options={k: v for k, v in entry.options.items() if k not in core})
                if entry.state is not config_entries.ConfigEntryState.LOADED:
                    self.hass.config_entries.async_schedule_reload(entry.entry_id)     # no update listener yet
                return self.async_abort(reason="reconfigure_successful")
            cur = user_input
        return self.async_show_form(step_id="reconfigure", data_schema=vol.Schema(dict(fc._field(k, cur) for k in core)), errors=errors)
