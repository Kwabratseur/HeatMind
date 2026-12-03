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
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import selector

from .const import (ADVANCED_BOOLS, ADVANCED_DOMAINS, ADVANCED_ENTITIES, ADVANCED_MULTI, ADVANCED_NUMBERS,
                    CONF_ATTIC, OUTLOOK_BOOLS, OUTLOOK_NUMBERS,
                    CONF_CALIBRATION, CONF_FLOOR_ENVELOPE, CONF_HOUSE, CONF_HP_POWER,
                    CONF_PRICE, CONF_ROOMS, CONF_T_OUT, DEFAULT_NAME, DOMAIN, ROOM_CLIMATE,
                    ROOM_CONTROLLED, ROOM_EMITTER, ROOM_ENVELOPE, ROOM_FLOOR, ROOM_INTERNAL,
                    ROOM_NAME, ROOM_NEIGHBOURS, ROOM_SENSOR, ROOM_SOLAR)
from .house import slug
from .options_flow import MPCOptionsFlow

MAX_FLOOR = 3


def _entities(hass: HomeAssistant, domain: str) -> list[str]:
    return sorted(s.entity_id for s in hass.states.async_all(domain))


def _single_selector(hass: HomeAssistant, domain: str) -> selector.SelectSelector:
    options = [selector.SelectOptionDict(value=e, label=e) for e in _entities(hass, domain)]
    return selector.SelectSelector(
        selector.SelectSelectorConfig(options=options, multiple=False, custom_value=True)
    )


def _domain_selector(hass: HomeAssistant, domains, multiple=False) -> selector.SelectSelector:
    options = sorted({e for d in domains for e in _entities(hass, d)})
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=[selector.SelectOptionDict(value=e, label=e) for e in options],
            multiple=multiple, custom_value=True)
    )


def _advanced_schema(hass: HomeAssistant, current: dict) -> vol.Schema:
    """Optional extended entities (step "advanced"); current values are suggested."""
    schema = {}
    for key in ADVANCED_ENTITIES:
        schema[vol.Optional(key, description={"suggested_value": current.get(key)})] = \
            _domain_selector(hass, ADVANCED_DOMAINS[key])
    for key in ADVANCED_MULTI:
        cur = current.get(key)
        cur = [cur] if isinstance(cur, str) else (list(cur) if cur else [])
        schema[vol.Optional(key, description={"suggested_value": cur})] = \
            _domain_selector(hass, ADVANCED_DOMAINS[key], multiple=True)
    for key in ADVANCED_NUMBERS:
        schema[vol.Optional(key, description={"suggested_value": current.get(key)})] = \
            vol.All(vol.Coerce(float), vol.Range(min=0.0))
    for key in ADVANCED_BOOLS:
        schema[vol.Optional(key, description={"suggested_value": bool(current.get(key, True))})] = \
            selector.BooleanSelector()
    return vol.Schema(schema)


def _outlook_schema(current: dict) -> vol.Schema:
    """Options step "outlook": 7-day outlook and week-planning settings (all optional)."""
    schema = {}
    for key, default in OUTLOOK_NUMBERS.items():
        v = current.get(key)
        schema[vol.Optional(key, description={"suggested_value": default if v is None else v})] = \
            vol.All(vol.Coerce(float), vol.Range(min=0.0))
    for key, default in OUTLOOK_BOOLS.items():
        v = current.get(key)
        schema[vol.Optional(key, description={"suggested_value": default if v is None else bool(v)})] = \
            selector.BooleanSelector()
    return vol.Schema(schema)


def clean_multi(value):
    """Multi-select value -> list of entity ids (empty strings dropped); None when empty."""
    if not value:
        return None
    vals = [value] if isinstance(value, str) else list(value)
    vals = [v for v in vals if isinstance(v, str) and v.strip()]
    return vals or None


def _multi_sensor_selector(hass: HomeAssistant) -> selector.SelectSelector:
    options = [selector.SelectOptionDict(value=e, label=e) for e in _entities(hass, "sensor")]
    return selector.SelectSelector(
        selector.SelectSelectorConfig(options=options, multiple=True, custom_value=True)
    )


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
        """Menu option add_room -> show the (empty) room form."""
        return await self.async_step_room()

    async def async_step_finish_rooms(self, user_input=None):
        """Menu option finish_rooms -> continue to the house-level step."""
        return await self.async_step_house()

    async def async_step_room(self, user_input=None):
        """One room: identity, role, entities, priors, neighbours."""
        if user_input is not None:
            room = dict(user_input)
            room[ROOM_FLOOR] = int(room.get(ROOM_FLOOR) or 0)
            room[ROOM_CONTROLLED] = bool(room.get(ROOM_CONTROLLED, True))
            for k in (ROOM_ENVELOPE, ROOM_SOLAR, ROOM_INTERNAL, ROOM_EMITTER):
                if room.get(k) is not None:
                    room[k] = float(room[k])
            room[ROOM_NEIGHBOURS] = list(room.get(ROOM_NEIGHBOURS) or [])
            # re-adding a room with the same name edits it
            self._rooms = [r for r in self._rooms if slug(r.get(ROOM_NAME)) != slug(room[ROOM_NAME])]
            self._rooms.append(room)
            return await self.async_step_rooms_menu()
        others = [r[ROOM_NAME] for r in self._rooms]
        neighbour_options = [selector.SelectOptionDict(value=n, label=n) for n in others]
        schema = vol.Schema({
            vol.Required(ROOM_NAME): str,
            vol.Required(ROOM_FLOOR, default="0"): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[selector.SelectOptionDict(value=str(i), label=f"niveau {i}") for i in range(MAX_FLOOR + 1)])
            ),
            vol.Required(ROOM_CONTROLLED, default=True): bool,
            vol.Optional(ROOM_CLIMATE): _single_selector(self.hass, "climate"),
            vol.Optional(ROOM_SENSOR): _single_selector(self.hass, "sensor"),
            vol.Required(ROOM_ENVELOPE, default=8.0): vol.Coerce(float),
            vol.Required(ROOM_SOLAR, default=0.1): vol.All(vol.Coerce(float), vol.Range(min=0.0, max=1.0)),
            vol.Required(ROOM_INTERNAL, default=0.1): vol.All(vol.Coerce(float), vol.Range(min=0.0, max=1.0)),
            vol.Required(ROOM_EMITTER, default=40.0): vol.Coerce(float),
            vol.Optional(ROOM_NEIGHBOURS, default=[]): selector.SelectSelector(
                selector.SelectSelectorConfig(options=neighbour_options, multiple=True)
            ),
        })
        return self.async_show_form(step_id="room", data_schema=schema)

    async def async_step_house(self, user_input=None):
        """House-level step: floor envelope, calibration prior, attic sensors."""
        if user_input is not None:
            self._house = {CONF_FLOOR_ENVELOPE: float(user_input.get(CONF_FLOOR_ENVELOPE) or 3.0),
                           CONF_CALIBRATION: float(user_input.get(CONF_CALIBRATION) or 1.0),
                           CONF_ATTIC: list(user_input.get(CONF_ATTIC) or [])}
            return await self.async_step_sensors()
        schema = vol.Schema({
            vol.Required(CONF_FLOOR_ENVELOPE, default=3.0): vol.Coerce(float),
            vol.Required(CONF_CALIBRATION, default=1.0): vol.Coerce(float),
            vol.Optional(CONF_ATTIC, default=[]): _multi_sensor_selector(self.hass),
        })
        return self.async_show_form(step_id="house", data_schema=schema)

    async def async_step_sensors(self, user_input=None):
        """Step: optional basic sensors; continues to the advanced step."""
        if user_input is not None:
            self._sensors = dict(user_input)
            return await self.async_step_advanced()
        schema = vol.Schema({
            vol.Optional(CONF_T_OUT): _single_selector(self.hass, "sensor"),
            vol.Optional(CONF_HP_POWER): _single_selector(self.hass, "sensor"),
            vol.Optional(CONF_PRICE): _single_selector(self.hass, "sensor"),
        })
        return self.async_show_form(step_id="sensors", data_schema=schema)

    async def async_step_advanced(self, user_input=None):
        """Step: optional extended entities (heat-pump internals, DHW, battery, EV, ...);
        creates the (shadow-mode) entry."""
        if user_input is not None:
            data = {"name": self._name, CONF_ROOMS: self._rooms, CONF_HOUSE: self._house}
            for key in (CONF_T_OUT, CONF_HP_POWER, CONF_PRICE):
                if self._sensors.get(key):
                    data[key] = self._sensors[key]
            for key in ADVANCED_ENTITIES:
                if user_input.get(key):
                    data[key] = user_input[key]
            for key in ADVANCED_MULTI:
                v = clean_multi(user_input.get(key))
                if v:
                    data[key] = v
            for key in ADVANCED_NUMBERS:
                if user_input.get(key) is not None:
                    data[key] = float(user_input[key])
            for key in ADVANCED_BOOLS:
                if user_input.get(key) is not None:
                    data[key] = bool(user_input[key])
            return self.async_create_entry(title=self._name, data=data)
        return self.async_show_form(step_id="advanced", data_schema=_advanced_schema(self.hass, {}))
