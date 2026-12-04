"""Options flow: edit rooms / house / sensors AFTER setup, without re-running the wizard.

The initial config flow only runs once; everything editable lives here (pre-filled from
the entry). Rooms use the same add/edit menu loop as the config flow. Options are merged
over entry.data by house.effective_config(), so old entries keep working and upgrades
never require filling in the wizard again unless the entry schema version changes
(see async_migrate_entry in __init__.py).
"""
import voluptuous as vol

from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers import selector

from .const import (ADVANCED_BOOLS, ADVANCED_DOMAINS, ADVANCED_ENTITIES, ADVANCED_MULTI, ADVANCED_NUMBERS,
                    CONF_ATTIC, OUTLOOK_BOOLS, OUTLOOK_NUMBERS,
                    CONF_CALIBRATION, CONF_FLOOR_ENVELOPE, CONF_HOUSE, CONF_HP_POWER,
                    CONF_PRICE, CONF_ROOMS, CONF_T_OUT, ROOM_CLIMATE, ROOM_CONTROLLED, ROOM_EMITTER,
                    ROOM_ENVELOPE, ROOM_FLOOR, ROOM_INTERNAL, ROOM_NAME, ROOM_NEIGHBOURS, ROOM_SENSOR,
                    ROOM_SOLAR)
from .house import slug

MAX_FLOOR = 3


def _entities(hass, domain: str) -> list[str]:
    return sorted(s.entity_id for s in hass.states.async_all(domain))


def _single_selector(hass, domain: str) -> selector.SelectSelector:
    options = [selector.SelectOptionDict(value=e, label=e) for e in _entities(hass, domain)]
    return selector.SelectSelector(
        selector.SelectSelectorConfig(options=options, multiple=False, custom_value=True)
    )


def _domain_selector(hass, domains, multiple=False) -> selector.SelectSelector:
    options = sorted({e for d in domains for e in _entities(hass, d)})
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=[selector.SelectOptionDict(value=e, label=e) for e in options],
            multiple=multiple, custom_value=True)
    )


def _advanced_schema(hass, current: dict) -> vol.Schema:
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


class MPCOptionsFlow(config_entries.OptionsFlow):
    """Edit rooms/house/sensors of an existing entry."""

    def __init__(self, entry: config_entries.ConfigEntry) -> None:
        self._entry = entry
        data = {**entry.data, **entry.options}
        self._rooms: list[dict] = [dict(r) for r in data.get(CONF_ROOMS, [])]
        self._house: dict = dict(data.get(CONF_HOUSE, {}))
        self._sensors: dict = {k: data[k] for k in (CONF_T_OUT, CONF_HP_POWER, CONF_PRICE) if data.get(k)}
        self._advanced: dict = {k: data[k] for k in (*ADVANCED_ENTITIES, *ADVANCED_MULTI, *ADVANCED_NUMBERS, *ADVANCED_BOOLS)
                                if data.get(k) is not None}
        self._outlook: dict = {k: data[k] for k in (*OUTLOOK_NUMBERS, *OUTLOOK_BOOLS) if data.get(k) is not None}
        self._extras: dict = {k: (dict(v) if isinstance(v, dict) else v) for k, v in (data.get("extras") or {}).items()}
        self._cooling: dict = dict(self._extras.get("cooling") or {})

    async def async_step_init(self, user_input=None):
        return await self.async_step_rooms_menu()

    async def async_step_rooms_menu(self, user_input=None):
        """Menu; async_show_menu dispatches options to async_step_<option>."""
        menu = ["add_room", "remove_room"] if self._rooms else ["add_room"]
        menu.append("finish_rooms")
        menu.append("advanced")
        menu.append("cooling")
        menu.append("extras")
        return self.async_show_menu(step_id="rooms_menu", menu_options=menu)

    async def async_step_add_room(self, user_input=None):
        return await self.async_step_room()

    async def async_step_finish_rooms(self, user_input=None):
        return await self.async_step_house()

    async def async_step_advanced(self, user_input=None):
        """Menu option advanced -> the extended-entities form; afterwards to extras."""
        if user_input is not None:
            for key in (*ADVANCED_ENTITIES, *ADVANCED_NUMBERS, *ADVANCED_BOOLS):
                if user_input.get(key) not in (None, ""):
                    self._advanced[key] = user_input[key]
                else:
                    self._advanced.pop(key, None)
            for key in ADVANCED_MULTI:
                v = clean_multi(user_input.get(key))
                if v:
                    self._advanced[key] = v
                else:
                    self._advanced.pop(key, None)
            return await self.async_step_outlook()
        return self.async_show_form(step_id="advanced", data_schema=_advanced_schema(self.hass, self._advanced))

    async def async_step_outlook(self, user_input=None):
        """7-day outlook / week planning settings (defaults shown); afterwards to extras."""
        if user_input is not None:
            for key, default in OUTLOOK_NUMBERS.items():
                v = user_input.get(key)
                if v is None or float(v) == float(default):
                    self._outlook.pop(key, None)        # default: not stored, so a new default applies
                else:
                    self._outlook[key] = float(v)
            for key, default in OUTLOOK_BOOLS.items():
                v = user_input.get(key)
                if v is None or bool(v) == default:
                    self._outlook.pop(key, None)
                else:
                    self._outlook[key] = bool(v)
            return await self.async_step_cooling()
        return self.async_show_form(step_id="outlook", data_schema=_outlook_schema(self._outlook))

    async def async_step_cooling(self, user_input=None):
        """Menu option cooling -> dedicated form for the extras.cooling block (was JSON-only)."""
        if user_input is not None:
            cooling: dict = {}
            if user_input.get("cooling_enabled", True):
                for form_key, cfg_key in (("cooling_climate", "climate"), ("cooling_setpoint", "setpoint"),
                                          ("cooling_t_indoor", "t_indoor"), ("cooling_rh_indoor", "rh_indoor"),
                                          ("cooling_work_mode", "work_mode")):
                    v = user_input.get(form_key)
                    if v:
                        cooling[cfg_key] = v
            self._cooling = cooling
            return await self.async_step_extras()
        cur = self._cooling
        schema = vol.Schema({
            vol.Required("cooling_enabled", default=bool(cur)): selector.BooleanSelector(),
            vol.Optional("cooling_climate", description={"suggested_value": cur.get("climate")}): _single_selector(self.hass, "climate"),
            vol.Optional("cooling_setpoint", description={"suggested_value": cur.get("setpoint")}): _single_selector(self.hass, "number"),
            vol.Optional("cooling_t_indoor", description={"suggested_value": cur.get("t_indoor")}): _single_selector(self.hass, "sensor"),
            vol.Optional("cooling_rh_indoor", description={"suggested_value": cur.get("rh_indoor")}): _single_selector(self.hass, "sensor"),
            vol.Optional("cooling_work_mode", description={"suggested_value": cur.get("work_mode")}): _single_selector(self.hass, "select"),
        })
        return self.async_show_form(step_id="cooling", data_schema=schema)

    async def async_step_room(self, user_input=None):
        if user_input is not None:
            room = dict(user_input)
            room[ROOM_FLOOR] = int(room.get(ROOM_FLOOR) or 0)
            room[ROOM_CONTROLLED] = bool(room.get(ROOM_CONTROLLED, True))
            for k in (ROOM_ENVELOPE, ROOM_SOLAR, ROOM_INTERNAL, ROOM_EMITTER):
                if room.get(k) is not None:
                    room[k] = float(room[k])
            room[ROOM_NEIGHBOURS] = list(room.get(ROOM_NEIGHBOURS) or [])
            self._rooms = [r for r in self._rooms if slug(r.get(ROOM_NAME)) != slug(room[ROOM_NAME])]
            self._rooms.append(room)
            return await self.async_step_rooms_menu()
        others = [r[ROOM_NAME] for r in self._rooms]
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
                selector.SelectSelectorConfig(
                    options=[selector.SelectOptionDict(value=n, label=n) for n in others], multiple=True)
            ),
        })
        return self.async_show_form(step_id="room", data_schema=schema)

    async def async_step_remove_room(self, user_input=None):
        if user_input is not None:
            rid = slug(user_input["room"])
            self._rooms = [r for r in self._rooms if slug(r.get(ROOM_NAME)) != rid]
            return await self.async_step_rooms_menu()
        options = [selector.SelectOptionDict(value=r[ROOM_NAME], label=r[ROOM_NAME]) for r in self._rooms]
        schema = vol.Schema({vol.Required("room"): selector.SelectSelector(
            selector.SelectSelectorConfig(options=options, multiple=False))})
        return self.async_show_form(step_id="remove_room", data_schema=schema)

    async def async_step_house(self, user_input=None):
        if user_input is not None:
            self._house = {CONF_FLOOR_ENVELOPE: float(user_input.get(CONF_FLOOR_ENVELOPE) or 3.0),
                           CONF_CALIBRATION: float(user_input.get(CONF_CALIBRATION) or 1.0),
                           CONF_ATTIC: list(user_input.get(CONF_ATTIC) or [])}
            return await self.async_step_sensors()
        options = [selector.SelectOptionDict(value=e, label=e) for e in _entities(self.hass, "sensor")]
        schema = vol.Schema({
            vol.Required(CONF_FLOOR_ENVELOPE, default=self._house.get(CONF_FLOOR_ENVELOPE, 3.0)): vol.Coerce(float),
            vol.Required(CONF_CALIBRATION, default=self._house.get(CONF_CALIBRATION, 1.0)): vol.Coerce(float),
            vol.Optional(CONF_ATTIC, default=self._house.get(CONF_ATTIC, [])): selector.SelectSelector(
                selector.SelectSelectorConfig(options=options, multiple=True, custom_value=True)),
        })
        return self.async_show_form(step_id="house", data_schema=schema)

    async def async_step_sensors(self, user_input=None):
        if user_input is not None:
            for key in (CONF_T_OUT, CONF_HP_POWER, CONF_PRICE):
                if user_input.get(key):
                    self._sensors[key] = user_input[key]
                else:
                    self._sensors.pop(key, None)
            return await self.async_step_advanced()
        schema = vol.Schema({
            vol.Optional(CONF_T_OUT, description={"suggested_value": self._sensors.get(CONF_T_OUT)}): _single_selector(self.hass, "sensor"),
            vol.Optional(CONF_HP_POWER, description={"suggested_value": self._sensors.get(CONF_HP_POWER)}): _single_selector(self.hass, "sensor"),
            vol.Optional(CONF_PRICE, description={"suggested_value": self._sensors.get(CONF_PRICE)}): _single_selector(self.hass, "sensor"),
        })
        return self.async_show_form(step_id="sensors", data_schema=schema)

    _EXTRAS_EXAMPLE = (
        '{\n  "fan": {"entity": "fan.ventilation", "co2": "sensor.co2", "co2_guard": ["sensor.co2"],\n'
        '           "demand": "sensor.fan_demand", "rh_guard": "sensor.rh_delta"},\n'
        '  "blinds": {"entity": "cover.blinds", "zone": "living"},\n'
        '  "cooling": {"climate": "climate.heat_pump", "setpoint": "number.hp_cooling_setpoint",\n'
        '              "t_indoor": "sensor.avg_air", "rh_indoor": "sensor.avg_humidity"},\n'
        '  "boiler": {"entity": "number.hp_dhw_setpoint", "tank": "sensor.hp_tank",\n'
        '             "toggle": "input_boolean.mpc_boiler_actief"},\n'
        '  "ev": {"plan": "sensor.ev_charger_power", "soc": "sensor.ev_battery_level"}\n}'
    )

    def _extras_schema(self):
        import json
        cur = {**self._entry.data, **self._entry.options}.get("extras")
        suggested = json.dumps(cur, indent=2) if cur else self._EXTRAS_EXAMPLE
        return vol.Schema({
            vol.Optional("extras", description={"suggested_value": suggested}):
                selector.TextSelector(selector.TextSelectorConfig(
                    type=selector.TextSelectorType.TEXT, multiline=True)),
        })

    async def async_step_extras(self, user_input=None):
        """Optional actuator blocks (fan/blinds/cooling/boiler/ev) as one JSON dict."""
        import json
        if user_input is not None:
            data = {**self._entry.data, **self._entry.options,
                    CONF_ROOMS: self._rooms, CONF_HOUSE: self._house}
            for key, val in self._sensors.items():
                data[key] = val
            for key in (*ADVANCED_ENTITIES, *ADVANCED_MULTI, *ADVANCED_NUMBERS, *ADVANCED_BOOLS):
                if key in self._advanced:
                    data[key] = self._advanced[key]
                else:
                    data.pop(key, None)
            for key in (*OUTLOOK_NUMBERS, *OUTLOOK_BOOLS):
                if key in self._outlook:
                    data[key] = self._outlook[key]
                else:
                    data.pop(key, None)
            raw = (user_input.get("extras") or "").strip()
            extras = dict(self._extras)
            if raw:
                try:
                    parsed = json.loads(raw)
                except ValueError:
                    return self.async_show_form(step_id="extras", data_schema=self._extras_schema(),
                                                errors={"extras": "invalid_json"})
                if not isinstance(parsed, dict):
                    return self.async_show_form(step_id="extras", data_schema=self._extras_schema(),
                                                errors={"extras": "invalid_json"})
                extras = parsed
            if self._cooling:
                extras["cooling"] = self._cooling
            else:
                extras.pop("cooling", None)
            if extras:
                data["extras"] = extras
            else:
                data.pop("extras", None)
            return self.async_create_entry(title="", data=data)
        return self.async_show_form(step_id="extras", data_schema=self._extras_schema())
