"""Shared pieces of the config flow and the options flow.

- entity pickers: Home Assistant's own entity selector, filtered by domain (and device class where it
  is unambiguous), so the lists show friendly names, are searchable and only offer what fits;
- the room form, pre-filled when a room is edited, with every other room offered as neighbour;
- one form per subject (house, heating, energy, weather, presence, power failure) that only asks what fits the heat
  source, shared by both flows;
- the "control" settings (master thermostat, gate veto, fit, tap-water detection);
- small forms per device (fan, blinds, cooling, boiler, EV, price model) instead of one JSON block;
- validation: what a picked entity has to report before it is stored (``CheckedFlow``).

Everything here builds voluptuous schemas and converts the submitted values; the flows own the
navigation.
"""
import logging
import math

import voluptuous as vol

from homeassistant.data_entry_flow import section
from homeassistant.helpers import selector

from .const import (ADVANCED_DOMAINS, CONF_ATTIC, CONF_CALIBRATION, CONF_FLOOR_ENVELOPE, CONF_FUEL_PRICE, CONF_GAS_KWH_M3, CONF_HOUSE,
                    CONF_PRICE_GAS, CONF_SOURCE_LEVEL, CONF_SOURCE_MAX_KW, CONF_SOURCE_METER, CONF_SOURCE_ON, CONF_CV_FLOW, CONF_BATTERY_CAPACITY_KWH, CONF_BATTERY_SOC, CONF_DHW, CONF_HP_CAPACITY_KW,
                    CONF_HP_COMPRESSOR, CONF_HP_OUTLET, CONF_WATER_METER, CONF_DHW_TANK, CONF_WATER_TANK_L, CONF_WATER_COLD_C, CONF_INTERNAL_GAINS, CONF_INTERNAL_GAINS_MAX, CONF_MASTER,
                    CONF_PRESENCE, CONF_PRESENCE_AWAY_HOURS, CONF_PRESENCE_AWAY_K, CONF_PRESENCE_OVERRIDE,
                    CONF_PRESENCE_PREDICT, CONF_PRICE_FALLBACK, CONF_SOLAR_GAIN, CONF_SOLCAST_DAYS,
                    CONF_SOLCAST_NOW, CONF_SUPPLY_BASELINE, CONF_SUPPLY_SETPOINT, CONF_T_OUT, CONF_T_OUT_FALLBACK, CONF_HP_POWER, CONF_PRICE,
                    CONF_VENTILATION, CONF_WAKE_ENTITY, CONF_WAKE_IN_SHADOW, CONF_WEATHER, ROOM_CLIMATE,
                    ROOM_CONTROLLED, ROOM_EMITTER, ROOM_EMITTER_TYPES, EMITTER_TYPE_OPTIONS, ROOM_ENVELOPE, ROOM_FLOOR, ROOM_INTERNAL, ROOM_NAME,
                    ROOM_NEIGHBOURS, ROOM_SENSOR, ROOM_SOLAR)
from moprecont import sources as src
from moprecont.companions import suggest
from moprecont.house import slug

_LOGGER = logging.getLogger(__name__)
MAX_FLOOR = 6

# device classes that make the pickers short and unambiguous (domain sensor)
DEVICE_CLASS = {
    CONF_HP_OUTLET: "temperature", CONF_SUPPLY_BASELINE: "temperature", CONF_T_OUT_FALLBACK: "temperature",
    CONF_HP_POWER: "power", CONF_ATTIC: "temperature", "storage_sensor": "temperature",
    CONF_SOLAR_GAIN: "power", CONF_INTERNAL_GAINS: "power", CONF_BATTERY_SOC: "battery",
}


def entity_selector(domains, multiple=False, device_class=None):
    """HA entity picker for one or more domains (optionally one device class)."""
    domains = list(domains) if not isinstance(domains, str) else [domains]
    cfg = {"domain": domains, "multiple": multiple}
    if device_class:
        cfg["device_class"] = device_class
    return selector.EntitySelector(selector.EntitySelectorConfig(**cfg))


def number_box(minimum=0.0, maximum=100000.0, step="any", unit=None):
    cfg = {"min": minimum, "max": maximum, "step": step, "mode": selector.NumberSelectorMode.BOX}
    if unit:
        cfg["unit_of_measurement"] = unit
    return selector.NumberSelector(selector.NumberSelectorConfig(**cfg))


def _opt(key, current, default=None):
    v = current.get(key, default) if current else default
    return vol.Optional(key, description={"suggested_value": v} if v is not None else None)


# ------------------------------------------------------------------ rooms
ROOM_PASSIVE = "passive"     # uncontrolled room whose radiator follows the heating water (no thermostat)
ROOM_SHOWER = "shower"       # the shower is in this room: hot water drawn warms it
ROOM_HUMIDITY = "humidity"   # humidity sensor of the room (confirms a shower)
ROOM_SPLIT_CAP = "split_cap_w"   # cooling capacity of this room's split unit (W)
ROOM_SPLIT_EER = "split_eer"     # its EER
ROOM_BLINDS = "blinds"       # cover entities of this room (MPC shades it in sunny warm hours)
ROOM_SECTIONS = ("room_devices", "room_cooling", "room_layout")


def room_schema(rooms, current=None):
    """Room form. ``current`` pre-fills an edit; neighbours offer every other room.

    Basics on top; devices (blinds, humidity), the airco split unit, layout (neighbours, passive,
    shower) and the model's starting values are collapsible sections."""
    cur = current or {}
    others = [r[ROOM_NAME] for r in rooms if slug(r.get(ROOM_NAME)) != slug(cur.get(ROOM_NAME))]
    starting = {
        vol.Required(ROOM_ENVELOPE, default=float(cur.get(ROOM_ENVELOPE, 8.0))): number_box(0, 2000, "any", "W/K"),
        vol.Required(ROOM_SOLAR, default=float(cur.get(ROOM_SOLAR, 0.1))): number_box(0, 1, 0.01),
        vol.Required(ROOM_INTERNAL, default=float(cur.get(ROOM_INTERNAL, 0.1))): number_box(0, 1, 0.01),
        vol.Required(ROOM_EMITTER, default=float(cur.get(ROOM_EMITTER, 40.0))): number_box(0, 5000, "any", "W/K"),
    }
    blinds = cur.get(ROOM_BLINDS) or cur.get("zonwering") or []
    blinds = [blinds] if isinstance(blinds, str) else list(blinds)
    devices = {
        vol.Optional(ROOM_BLINDS, description={"suggested_value": blinds} if blinds else None):
            entity_selector("cover", multiple=True),
        _opt(ROOM_HUMIDITY, cur): entity_selector("sensor"),   # absolute (g/m³) humidity has no device class
    }
    cooling = {
        # airco split unit of this room (only used when "Hvac split" is ticked); empty = the
        # control-settings defaults
        _opt(ROOM_SPLIT_CAP, cur): number_box(0, 20000, "any", "W"),
        _opt(ROOM_SPLIT_EER, cur): number_box(1, 10, 0.1),
    }
    layout = {
        vol.Optional(ROOM_NEIGHBOURS, default=[n for n in cur.get(ROOM_NEIGHBOURS, []) if n in others]):
            selector.SelectSelector(selector.SelectSelectorConfig(
                options=[selector.SelectOptionDict(value=n, label=n) for n in others], multiple=True)),
        vol.Optional(ROOM_PASSIVE, default=bool(cur.get(ROOM_PASSIVE, False))): selector.BooleanSelector(),
        vol.Optional(ROOM_SHOWER, default=bool(cur.get(ROOM_SHOWER, False))): selector.BooleanSelector(),
    }
    schema = {
        vol.Required(ROOM_NAME, default=cur.get(ROOM_NAME, "")): str,
        vol.Required(ROOM_FLOOR, default=str(cur.get(ROOM_FLOOR, 0))): selector.SelectSelector(
            selector.SelectSelectorConfig(options=[selector.SelectOptionDict(value=str(i), label=str(i))
                                                   for i in range(MAX_FLOOR + 1)])),
        vol.Required(ROOM_CONTROLLED, default=bool(cur.get(ROOM_CONTROLLED, True))): selector.BooleanSelector(),
        _opt(ROOM_CLIMATE, cur): entity_selector("climate"),
        _opt(ROOM_SENSOR, cur): entity_selector("sensor", device_class="temperature"),
        vol.Optional(ROOM_EMITTER_TYPES,
                     default=[t for t in cur.get(ROOM_EMITTER_TYPES, ["radiator"]) if t in EMITTER_TYPE_OPTIONS] or ["radiator"]):
            selector.SelectSelector(selector.SelectSelectorConfig(
                options=list(EMITTER_TYPE_OPTIONS), translation_key="emitter_types", multiple=True)),
    }
    has_split = "hvac_split" in (cur.get(ROOM_EMITTER_TYPES) or [])
    groups = (("room_devices", devices, not (blinds or cur.get(ROOM_HUMIDITY))),
              ("room_cooling", cooling, not has_split),
              ("room_layout", layout, bool(cur)),
              ("starting_values", starting, True))
    for key, fields, collapsed in groups:
        schema[vol.Required(key)] = section(vol.Schema(fields), {"collapsed": collapsed})
    return vol.Schema(schema)


def sync_room_blinds(data, rooms):
    """Blinds are picked per room; the engine's single blinds block (extras.blinds) follows:
    the covers of the first room that has some, that room as the shaded zone. Tuning keys of an
    existing block (toggle, shade_tout, ...) are kept. A block without room blinds is left alone
    (older configs), and rooms without blinds take over an old block's cover once (migration)."""
    ex = dict(data.get("extras") or {}) if isinstance(data.get("extras"), dict) else {}
    old = dict(ex.get("blinds") or {})
    for r in rooms:                    # the area scan writes 'zonwering'
        z = r.pop("zonwering", None)
        if z and not r.get(ROOM_BLINDS):
            r[ROOM_BLINDS] = [z] if isinstance(z, str) else list(z)
    withb = [r for r in rooms if r.get(ROOM_BLINDS)]
    if not withb:
        if old.get("entity"):
            z = old.get("zone")
            for r in rooms:
                if z and slug(r.get(ROOM_NAME)) == z:
                    r[ROOM_BLINDS] = covers_of(old)
        return data
    r0 = withb[0]
    ex["blinds"] = blinds_block(old, r0[ROOM_BLINDS], zone=slug(r0.get(ROOM_NAME)))
    return {**data, "extras": ex}


def covers_of(block):
    """Every cover entity of a blinds block."""
    return _as_list((block or {}).get("covers") or (block or {}).get("entity"))


def blinds_block(old, covers, **more):
    """The blinds block for one or more covers. The engine reads one position, so ``entity`` is the first
    cover; ``covers`` has them all when there are more, and they all get the planned position."""
    block = {k: v for k, v in (old or {}).items() if k != "covers"}
    return {**block, "entity": covers[0], **({"covers": list(covers)} if len(covers) > 1 else {}), **more}


def repair_blinds(stored):
    """Up to 1.47 several covers were stored as a list in ``entity``. The engine cannot read that and
    every cycle failed: the corrected entry data (or options), or None when nothing is wrong."""
    extras = stored.get("extras")
    block = extras.get("blinds") if isinstance(extras, dict) else None
    if not isinstance((block or {}).get("entity"), list):
        return None
    covers = covers_of(block)
    fixed = {**extras, "blinds": blinds_block(block, covers)} if covers else \
        {k: v for k, v in extras.items() if k != "blinds"}
    return {**stored, "extras": fixed}


def room_from_input(user_input):
    room = flatten(user_input)
    room[ROOM_FLOOR] = int(room.get(ROOM_FLOOR) or 0)
    room[ROOM_CONTROLLED] = bool(room.get(ROOM_CONTROLLED, True))
    room[ROOM_EMITTER_TYPES] = [str(t) for t in (room.get(ROOM_EMITTER_TYPES) or ["radiator"]) if t in EMITTER_TYPE_OPTIONS] or ["radiator"]
    room[ROOM_PASSIVE] = bool(room.get(ROOM_PASSIVE)) and not room[ROOM_CONTROLLED]
    room[ROOM_SHOWER] = bool(room.get(ROOM_SHOWER))
    for k in (ROOM_ENVELOPE, ROOM_SOLAR, ROOM_INTERNAL, ROOM_EMITTER, ROOM_SPLIT_CAP, ROOM_SPLIT_EER):
        if room.get(k) is not None:
            room[k] = float(room[k])
    if "hvac_split" not in room[ROOM_EMITTER_TYPES]:
        room.pop(ROOM_SPLIT_CAP, None)
        room.pop(ROOM_SPLIT_EER, None)
    room[ROOM_NEIGHBOURS] = list(room.get(ROOM_NEIGHBOURS) or [])
    room.pop("zonwering", None)
    b = room.get(ROOM_BLINDS)
    room[ROOM_BLINDS] = [b] if isinstance(b, str) else list(b or [])
    if not room[ROOM_BLINDS]:
        room.pop(ROOM_BLINDS)
    if not room.get(ROOM_HUMIDITY):
        room.pop(ROOM_HUMIDITY, None)
    for k in (ROOM_CLIMATE, ROOM_SENSOR):
        if not room.get(k):
            room.pop(k, None)
    room[ROOM_NAME] = str(room.get(ROOM_NAME, "")).strip()
    return room


# ------------------------------------------------------------------ is a picked entity usable?
# °C, with the lowest and highest value that can be true; the engine reads the state as it is
TEMPERATURE_RANGE = {CONF_T_OUT: (-50, 60), CONF_T_OUT_FALLBACK: (-50, 60), ROOM_SENSOR: (-10, 50),
                     CONF_HP_OUTLET: (-30, 110), CONF_SUPPLY_BASELINE: (-30, 110), CONF_DHW_TANK: (-30, 110),
                     "storage_sensor": (-30, 110), CONF_ATTIC: (-50, 80)}
# a number is needed; other fields (a weather or presence entity, a tap-water signal) can hold any state
NUMERIC = {CONF_HP_POWER, CONF_PRICE, CONF_PRICE_FALLBACK, CONF_HP_COMPRESSOR, CONF_SUPPLY_SETPOINT, CONF_SOLCAST_NOW,
           CONF_SOLCAST_DAYS, CONF_SOLAR_GAIN, CONF_VENTILATION, CONF_INTERNAL_GAINS, CONF_BATTERY_SOC, CONF_HP_CAPACITY_KW,
           CONF_WATER_METER, CONF_SOURCE_METER, CONF_SOURCE_LEVEL, CONF_PRICE_GAS, "feed_in_entity", "grid_power", "grid_export", "compare_battery_soc",
           "compare_load", "compare_cost"}
CHECKED = (ROOM_CLIMATE, *TEMPERATURE_RANGE, *sorted(NUMERIC), CONF_WEATHER, CONF_DHW, CONF_CV_FLOW, CONF_WAKE_ENTITY, CONF_MASTER, CONF_SOURCE_ON,
           CONF_PRESENCE, CONF_PRESENCE_OVERRIDE, "grid_status")
MISSING, NO_VALUE = "entity_missing", "entity_no_value"
TEMPORARY = (MISSING, NO_VALUE)       # can pass by itself (a device that is off): a warning, not a refusal


def entity_problem(hass, field, entity_id):
    """Why this entity cannot be used for this field (an error key), or None."""
    state = hass.states.get(entity_id)
    if state is None:
        return MISSING
    if state.state in ("unavailable", "unknown", ""):
        return NO_VALUE
    if field not in NUMERIC and field not in TEMPERATURE_RANGE or entity_id.startswith("climate."):
        return None
    try:
        value = float(state.state)
    except ValueError:
        return "not_a_number"
    if not math.isfinite(value):
        return "not_a_number"
    if field in TEMPERATURE_RANGE:
        if state.attributes.get("unit_of_measurement") == "°F":
            return "needs_celsius"
        low, high = TEMPERATURE_RANGE[field]
        if not low <= value <= high:
            return "not_a_temperature"
    return None


class CheckedFlow:
    """Both flows look at what a picked entity reports before it is stored. An entity that can never
    work (a text, °F, an impossible temperature) is refused. One that has no value at the moment gives
    a warning: submitting the same choice again accepts it."""

    _warned = frozenset()

    def _entity_problems(self, values, stored=None):
        """[(field, entity, error key)] of the fields that differ from what is stored already, without
        the warnings that were shown before."""
        found = []
        for field in CHECKED:
            if (stored or {}).get(field) == values.get(field):
                continue
            for entity_id in _as_list(values.get(field)):
                problem = entity_problem(self.hass, field, entity_id)
                if problem and (field, entity_id, problem) not in self._warned:
                    found.append((field, entity_id, problem))
        return found

    def _shown(self, problems):
        self._warned |= {p for p in problems if p[2] in TEMPORARY}

    def _entity_errors(self, values, stored=None):
        """{field: error key} for a plain form."""
        found = self._entity_problems(values, stored)
        self._shown(found)
        return {field: problem for field, _entity, problem in reversed(found)}

    def _section_errors(self, values, stored=None):
        """(errors, placeholders) for a form with sections. Home Assistant shows no error at a field
        inside a section, so these go to the top of the form with the entities in the text."""
        found = self._entity_problems(values, stored)
        if not found:
            return {}, {}
        kind = next((p for _f, _e, p in found if p not in TEMPORARY), found[0][2])
        found = [f for f in found if f[2] == kind]
        self._shown(found)
        return {"base": f"section_{kind}"}, {"entities": ", ".join(dict.fromkeys(e for _f, e, _p in found))}


def validate_room(hass, room, rooms, editing=None):
    """{field: error key} for a room before it is stored."""
    errors = {}
    name = room.get(ROOM_NAME)
    if not name:
        errors[ROOM_NAME] = "name_required"
    elif any(slug(r.get(ROOM_NAME)) == slug(name) for r in rooms) and slug(name) != slug(editing or ""):
        errors[ROOM_NAME] = "name_taken"
    if room.get(ROOM_CONTROLLED) and not room.get(ROOM_CLIMATE):
        errors[ROOM_CLIMATE] = "climate_required"
    if not room.get(ROOM_CONTROLLED) and not room.get(ROOM_SENSOR) and not room.get(ROOM_NEIGHBOURS):
        # a room without a sensor is estimated from its neighbours: it needs at least one. That field is
        # inside a section, where Home Assistant shows no error, so it goes to the top of the form
        errors["base"] = "neighbours_required_unmeasured"
    clim = room.get(ROOM_CLIMATE)
    st = hass.states.get(clim) if clim and hass is not None else None
    if st is not None and st.state != "unavailable" and st.attributes.get("current_temperature") is None \
            and not room.get(ROOM_SENSOR):
        errors[ROOM_SENSOR] = "climate_no_temperature"
    return errors


def symmetric_neighbours(rooms):
    """A neighbour relation counts both ways: add the missing back-references."""
    by = {r[ROOM_NAME]: r for r in rooms}
    for r in rooms:
        for n in r.get(ROOM_NEIGHBOURS) or []:
            o = by.get(n)
            if o is not None and r[ROOM_NAME] not in (o.get(ROOM_NEIGHBOURS) or []):
                o.setdefault(ROOM_NEIGHBOURS, []).append(r[ROOM_NAME])
    return rooms


# ------------------------------------------------------------------ one form per subject
# Everything about one subject is on one form, and the form only asks what fits this house: ``layout`` gives the
# fields of a form for the chosen heat source as [(section or None, [keys])]. A key is stored where the engine reads
# it: the ones in HOUSE_KEYS in the house description, the others at the top. The names never changed, so a
# configuration of an older version opens in these forms as it is.
HEAT_SOURCES = tuple(src.MODELS)
OUTDOOR_CAPABLE = src.OUTDOOR
TYPOLOGIES = ("tussenwoning", "hoekwoning", "twee_onder_een", "vrijstaand", "appartement")
FORMS = ("house", "heating", "heating_details", "energy", "weather", "presence", "backup")
HOUSE_KEYS = (CONF_FLOOR_ENVELOPE, CONF_CALIBRATION, CONF_ATTIC, "roof", "heat_source", "construction_year", "typology",
              "dhw_source", "boiler_eta", "plant_room", "outdoor_unit", "storage_volume_l", "storage_kind",
              "storage_sensor", "collector_m2")
_INSULATION = ["floor_area", "h_reference", "wall_rc", "roof_rc", "floor_rc", "window_u"]
# what tells how much heat the source gives, by its type
_SOURCE = {
    "heat_pump": [CONF_HP_POWER, CONF_HP_CAPACITY_KW, CONF_HP_COMPRESSOR, "hp_running_w"],
    "gas_boiler": [CONF_SOURCE_METER, "boiler_eta", CONF_SOURCE_MAX_KW, CONF_SOURCE_LEVEL, CONF_SOURCE_ON, CONF_GAS_KWH_M3,
                   CONF_HP_CAPACITY_KW, CONF_HP_POWER],
    "district": [CONF_SOURCE_METER, CONF_SOURCE_MAX_KW, CONF_SOURCE_LEVEL, CONF_SOURCE_ON, CONF_HP_CAPACITY_KW],
    "electric": [CONF_HP_POWER, CONF_SOURCE_METER, CONF_SOURCE_MAX_KW, CONF_SOURCE_LEVEL, CONF_HP_CAPACITY_KW],
}


def heat_model(data):
    """What the heat source form shows for this configuration; a gas boiler set up the old way is recognised."""
    model = (data.get(CONF_HOUSE) or {}).get("heat_source")
    if model in HEAT_SOURCES:
        return model
    return next(m for m, t in src.MODELS.items() if t == src.space(data)["type"])


def layout(form, data):
    """The fields of one form for this house: [(section or None, [keys])]."""
    data = data or {}
    sources = src.resolve(data)
    kind, tap, model = sources["space"]["type"], sources["dhw"]["type"], heat_model(data)
    pump = kind == "heat_pump"
    fuels = {s["carrier"] for s in sources.values()} - {"electricity"}
    if form == "house":
        return [(None, ["typology", "construction_year", "roof", CONF_ATTIC, "plant_room"]), ("insulation", _INSULATION),
                ("starting_values", [CONF_FLOOR_ENVELOPE, CONF_CALIBRATION])]
    if form == "heating":
        return [(None, ["heat_source", "dhw_source"])]
    if form == "heating_details":
        return [
            ("source", _SOURCE[kind] + (["outdoor_unit"] if model in OUTDOOR_CAPABLE else [])),
            ("supply", [CONF_HP_OUTLET, CONF_SUPPLY_SETPOINT, CONF_SUPPLY_BASELINE, CONF_MASTER, CONF_CV_FLOW,
                        *([CONF_WAKE_ENTITY, CONF_WAKE_IN_SHADOW] if pump else [])]),
            ("water", [CONF_DHW, CONF_DHW_TANK, CONF_WATER_TANK_L, CONF_WATER_COLD_C, CONF_WATER_METER,
                       *(["boiler_eta", CONF_GAS_KWH_M3] if tap == "gas_boiler" != kind else [])]),
            ("storage", ["storage_volume_l", "storage_kind", "storage_sensor", "collector_m2"])]
    if form == "energy":
        return [
            (None, [CONF_PRICE, CONF_PRICE_FALLBACK]),
            *([("fuel", [CONF_PRICE_GAS, CONF_FUEL_PRICE, "price_gas_ratio"])] if fuels else []),
            ("feed_in", ["feed_in_entity", "feed_in_price", "pv_policy"]),
            ("solar", [CONF_SOLCAST_NOW, CONF_SOLCAST_DAYS]),
            ("grid", ["grid_power", "grid_export", "main_fuse_a", "main_phases"]),
            ("battery", [CONF_BATTERY_SOC, CONF_BATTERY_CAPACITY_KWH]),
            ("gains", [CONF_INTERNAL_GAINS, CONF_INTERNAL_GAINS_MAX]),
            # read-only comparison with other energy tools running next to HeatMind (HAEO, HAFO)
            ("compare", ["compare_battery_soc", "compare_load", "compare_cost"])]
    if form == "weather":
        return [(None, [CONF_T_OUT, CONF_T_OUT_FALLBACK, CONF_WEATHER, CONF_SOLAR_GAIN, CONF_VENTILATION])]
    if form == "presence":
        return [(None, [CONF_PRESENCE, CONF_PRESENCE_OVERRIDE, "holiday_calendar", CONF_PRESENCE_AWAY_K,
                        CONF_PRESENCE_AWAY_HOURS, CONF_PRESENCE_PREDICT])]
    # power failure: an entity that shows the grid is down, its down state, the room temperature then
    return [(None, ["grid_status", "grid_down_state", "grid_doubt_w", "backup_setpoint", "backup_shed", "storm_warning",
                    "storm_wind_kmh", "notify_entity"])]


def form_keys(form, data):
    return [k for _section, keys in layout(form, data) for k in keys]


def _every_key(form):
    """The keys of a form for any heat source. Saving clears them all: a field that no longer fits must not keep working
    unseen (the power sensor of a heat pump that made place for a boiler)."""
    return {k for m in HEAT_SOURCES for t in src.DHW_SOURCES
            for k in form_keys(form, {CONF_HOUSE: {"heat_source": m, "dhw_source": t}})}


def core_sensors(data):
    """The sensors HeatMind cannot do much without, for this heat source (the reconfigure form)."""
    return (CONF_T_OUT, CONF_SOURCE_METER if src.burns(data) else CONF_HP_POWER, CONF_PRICE)


MULTI = {"backup_shed", "grid_power", "grid_export", "compare_load", CONF_INTERNAL_GAINS, CONF_SOLCAST_DAYS, CONF_PRESENCE,
         CONF_T_OUT_FALLBACK, CONF_PRICE_FALLBACK, CONF_ATTIC}
NUMBERS = {CONF_WATER_TANK_L: ("L", 0, 2000), CONF_WATER_COLD_C: ("°C", 0, 30),
           CONF_INTERNAL_GAINS_MAX: ("W", 0, 50000), CONF_BATTERY_CAPACITY_KWH: ("kWh", 0, 200),
           CONF_PRESENCE_AWAY_K: ("K", 0, 10), CONF_PRESENCE_AWAY_HOURS: ("h", 0, 72),
           "feed_in_price": ("€/kWh", -1, 2), "backup_setpoint": ("°C", 10, 22), "storm_wind_kmh": ("km/h", 30, 200),
           "hp_running_w": ("W", 0, 5000), "grid_doubt_w": ("W", 0, 5000),
           "main_fuse_a": ("A", 0, 200), "main_phases": (None, 1, 3),
           CONF_SOURCE_MAX_KW: ("kW", 0, 200), CONF_GAS_KWH_M3: ("kWh/m³", 5, 15), CONF_FUEL_PRICE: ("€", 0, 500), "price_gas_ratio": (None, 0, 5),
           "boiler_eta": (None, 0.5, 1.1), "construction_year": (None, 1500, 2100), "storage_volume_l": ("L", 0, 5000),
           "collector_m2": ("m²", 0, 100), CONF_FLOOR_ENVELOPE: ("W/K", 0, 2000), CONF_CALIBRATION: (None, 0.1, 10),
           "h_reference": ("W/K", 0, 2000), "floor_area": ("m²", 0, 2000), "wall_rc": ("m²K/W", 0, 15),
           "roof_rc": ("m²K/W", 0, 15), "floor_rc": ("m²K/W", 0, 15), "window_u": ("W/m²K", 0, 7)}
START = {CONF_FLOOR_ENVELOPE: 3.0, CONF_CALIBRATION: 1.0}       # the numbers that always have a value
# solar surplus policy (moprecont 0.17): auto = use own PV when exporting earns less than buying
SELECTS = {"pv_policy": ["auto", "self_consume", "export_first"], "roof": ["pitched", "flat"], "heat_source": list(HEAT_SOURCES),
           "dhw_source": list(src.DHW_SOURCES), "storage_kind": ["system", "buffer", "combi"]}
TEXTS = {"grid_down_state": "off"}
EXTRA_DOMAINS = {CONF_T_OUT: ["sensor"], CONF_HP_POWER: ["sensor"], CONF_PRICE: ["sensor", "number", "input_number"], CONF_ATTIC: ["sensor"],
                 "storage_sensor": ["sensor"],
                 "backup_shed": ["switch", "input_boolean", "light"], "storm_warning": ["binary_sensor", "sensor", "input_boolean"],
                 "grid_power": ["sensor"], "grid_export": ["sensor"], "compare_battery_soc": ["sensor"],
                 "compare_load": ["sensor"], "compare_cost": ["sensor"], "grid_status": ["binary_sensor", "sensor", "switch", "input_boolean"],
                 "holiday_calendar": "calendar", "notify_entity": ["notify"], "feed_in_entity": ["sensor", "number", "input_number"]}
BOOLS = {CONF_PRESENCE_PREDICT: True, CONF_WAKE_IN_SHADOW: False, "outdoor_unit": True}


def _dropdown(options, key):
    return selector.SelectSelector(selector.SelectSelectorConfig(
        options=list(options), translation_key=key, mode=selector.SelectSelectorMode.DROPDOWN))


def _field(key, current, rooms=()):
    if key in SELECTS:
        v = current.get(key)
        return vol.Optional(key, default=v if v in SELECTS[key] else SELECTS[key][0]), _dropdown(SELECTS[key], key)
    if key == "typology":
        return _opt(key, current), _dropdown(TYPOLOGIES, key)
    if key == "plant_room":
        names = [r[ROOM_NAME] for r in rooms if r.get(ROOM_NAME)]
        v = current.get(key)
        return vol.Optional(key, description={"suggested_value": v} if v in names else None), selector.SelectSelector(
            selector.SelectSelectorConfig(options=[selector.SelectOptionDict(value=n, label=n) for n in names],
                                          mode=selector.SelectSelectorMode.DROPDOWN))
    if key in NUMBERS:
        unit, lo, hi = NUMBERS[key]
        if key in START:
            return vol.Required(key, default=float(current.get(key) or START[key])), number_box(lo, hi, "any", unit)
        return _opt(key, current), number_box(lo, hi, "any", unit)
    if key in TEXTS:
        return vol.Optional(key, description={"suggested_value": current.get(key) or TEXTS[key]}), selector.TextSelector()
    if key in BOOLS:
        v = current.get(key, BOOLS[key])
        return vol.Optional(key, default=bool(v)), selector.BooleanSelector()
    v = current.get(key)
    if key in MULTI and isinstance(v, str):
        v = [v]
    k = vol.Optional(key, description={"suggested_value": v} if v else None)
    dom = EXTRA_DOMAINS.get(key) or ADVANCED_DOMAINS[key]
    return k, entity_selector(dom, multiple=key in MULTI, device_class=DEVICE_CLASS.get(key))


def flat_view(data):
    """The stored configuration with the house description in between, as a form reads it."""
    data = data or {}
    extras = data["extras"] if isinstance(data.get("extras"), dict) else {}
    out = {**{k: extras[k] for k in NUMBERS if k in extras}, **data, **{k: v for k, v in (data.get(CONF_HOUSE) or {}).items() if v is not None}}
    out["heat_source"] = heat_model(data)
    if out.get("feed_in_price") is None and data.get("export_price") is not None:
        out["feed_in_price"] = data["export_price"]       # until 1.54 there were two fields for this
    return out


def form_schema(form, data, values=None, rooms=()):
    """The form for this house, filled with ``values`` (default: what is stored)."""
    current = flat_view(data) if values is None else values
    schema = {}
    for name, keys in layout(form, data):
        fields = dict(_field(k, current, rooms) for k in keys if k != "plant_room" or rooms)
        if name is None:
            schema.update(fields)
            continue
        filled = any(current.get(k) not in (None, "", []) for k in keys if k not in BOOLS and k not in SELECTS and k not in START)
        first = form == "heating_details" and name == "source"      # the one thing HeatMind needs here
        schema[vol.Required(name)] = section(vol.Schema(fields), {"collapsed": not (filled or first)})
    return vol.Schema(schema)


def form_input(form, data, user_input):
    """Submitted values of a form -> {key: value} (empty fields left out)."""
    flat = flatten(user_input)
    out = {}
    for k in form_keys(form, data):
        v = flat.get(k)
        if k in MULTI:
            v = [e for e in ([v] if isinstance(v, str) else (v or [])) if e]
        if v in (None, "", []):
            continue
        out[k] = int(float(v)) if k == "construction_year" else float(v) if k in NUMBERS else bool(v) if k in BOOLS else v
    return out


def form_store(form, data, values):
    """The configuration with this form's answers. Everything the form is about is replaced: an emptied field, and one
    that does not fit this heat source, are gone."""
    house = dict(data.get(CONF_HOUSE) or {})
    out = dict(data)
    for k in _every_key(form):
        (house if k in HOUSE_KEYS else out).pop(k, None)
    if form == "energy":
        out.pop("export_price", None)
    for k, v in values.items():
        (house if k in HOUSE_KEYS else out)[k] = v
    if form == "house":
        for k, v in START.items():
            house.setdefault(k, v)
        out["plant_room"] = house.get("plant_room")       # read by the model (moprecont)
    if form == "heating_details":
        house["outdoor_unit"] = bool(house.get("outdoor_unit")) and heat_model(data) in OUTDOOR_CAPABLE
    out[CONF_HOUSE] = house
    return out


def flatten(user_input):
    """Section values ({"source": {...}}) -> one flat dict."""
    flat = {}
    for k, v in (user_input or {}).items():
        if isinstance(v, dict):
            flat.update(v)
        else:
            flat[k] = v
    return flat


class Forms(CheckedFlow):
    """The subject forms, the same in the first setup and in the options. The flow keeps ``_data`` (the configuration so
    far) and ``_rooms``, and says in ``_after`` what comes after a form."""

    async def _after(self, form):
        raise NotImplementedError

    async def _form(self, form, user_input):
        errors, where = {}, {}
        stored = flat_view(self._data)
        cur, sug = with_suggestions(self.hass, stored)
        if user_input is not None:
            values = form_input(form, self._data, user_input)
            errors, where = self._form_errors(form, values, stored)
            if not errors:
                self._data = form_store(form, self._data, values)
                return await self._after(form)
            cur, sug = values, {}
        keys = form_keys(form, self._data)
        return self.async_show_form(step_id=form, data_schema=form_schema(form, self._data, cur, self._rooms), errors=errors,
                                    description_placeholders={**where, "suggested": suggestion_text(
                                        {k: v for k, v in sug.items() if k in keys})})

    def _form_errors(self, form, values, stored):
        """Errors at their field. Home Assistant shows none at a field inside a section, so those go to the top."""
        top = {k for name, keys in layout(form, self._data) if name is None for k in keys}
        found = self._entity_problems(values, stored)
        meter = values.get(CONF_SOURCE_METER)
        state = self.hass.states.get(meter) if meter else None
        unit = state.attributes.get("unit_of_measurement") if state is not None else None
        if unit and src.meter_kind({**self._data, **{k: v for k, v in values.items() if k == CONF_GAS_KWH_M3}}, unit)[0] is None:
            return {"base": "section_not_an_energy_meter"}, {"entities": f"{meter} ({unit})"}
        gains = {e: (self.hass.states.get(e).attributes.get("unit_of_measurement") if self.hass.states.get(e) else None)
                 for e in _as_list(values.get(CONF_INTERNAL_GAINS))}
        wrong = [f"{e} ({u})" for e, u in gains.items() if src.appliance_w(1.0, u) is None]
        if wrong:
            return {"base": "section_not_appliance_power"}, {"entities": ", ".join(wrong)}
        plain = [p for p in found if p[0] in top]
        if plain:
            self._shown(plain)
            return {field: problem for field, _entity, problem in reversed(plain)}, {}
        return self._section_errors(values, stored)

    async def async_step_house(self, user_input=None):
        return await self._form("house", user_input)

    async def async_step_heating(self, user_input=None):
        """What heats the rooms and the water; the next form asks what fits that."""
        return await self._form("heating", user_input)

    async def async_step_heating_details(self, user_input=None):
        return await self._form("heating_details", user_input)

    async def async_step_energy(self, user_input=None):
        return await self._form("energy", user_input)

    async def async_step_weather(self, user_input=None):
        return await self._form("weather", user_input)

    async def async_step_presence(self, user_input=None):
        return await self._form("presence", user_input)


# ------------------------------------------------------------------ control settings (no form before)
CONTROL = {
    # key: (default, unit, min, max)
    "master_offset": (0.8, "K", 0, 5),
    "master_max_writes": (30, None, 1, 500),
    "gate_warm_k": (0.5, "K", 0, 5),
    "gate_hot_k": (0.5, "K", 0, 5),
    "gate_cold_k": (0.5, "K", 0, 5),
    "gate_sun_w": (1500.0, "W", 0, 20000),
    "heat_nominal_w": (6000.0, "W", 0, 50000),
    "dhw_threshold": (5.0, "K/h", 0, 50),
    "dhw_outlet_k": (8.0, "K", 0, 30),
    "split_cap_w": (3500.0, "W", 0, 20000),
    "split_eer": (4.0, None, 1, 10),
    # lowest supply temperature (moprecont 1.9): margin over the most demanding room, and the floor
    "supply_margin_k": (1.5, "K", 0, 10),
    "supply_lowest_c": (22.0, "°C", 15, 45),
    # moprecont 1.9.2: how far the supply may go above the heating curve when a room needs it (0 = never)
    "supply_above_curve_k": (0.0, "K", 0, 10),
}


def control_schema(current):
    current = current or {}
    schema = {}
    for k, (default, unit, lo, hi) in CONTROL.items():
        v = current.get(k, default)
        schema[vol.Optional(k, description={"suggested_value": v} if v is not None else None)] = \
            number_box(lo, hi, "any", unit)
    ft = current.get("fit_time") or "03:20:00"
    schema[vol.Optional("fit_time", description={"suggested_value": ft})] = selector.TimeSelector()
    return vol.Schema(schema)


def control_from_input(user_input):
    """Only values that differ from the default are stored, so a later default change applies."""
    out = {}
    for k, (default, _u, _lo, _hi) in CONTROL.items():
        v = (user_input or {}).get(k)
        if v is None or v == "":
            continue
        v = float(v)
        if default is None or abs(v - float(default)) > 1e-9:
            out[k] = int(v) if k == "master_max_writes" else v
    ft = (user_input or {}).get("fit_time")
    if ft and str(ft)[:5] != "03:20":
        out["fit_time"] = str(ft)[:5]
    return out


# ------------------------------------------------------------------ devices (fan, blinds, cooling, boiler, EV, price)
DEVICE_SECTIONS = ("guards", "tuning")
DEVICES = {
    "fan": {
        "entity": ("fan",), "toggle": ("input_boolean", "switch"), "co2": ("sensor",),
        "co2_guard": ("sensor", "multi"), "demand": ("sensor",), "rh_guard": ("sensor",),
        "co2_guard_ppm": (1200, "ppm"), "rh_guard_delta": (10.0, "%"), "volume": (268.0, "m³"),
        "infiltration": (45.0, "m³/h"),
    },
    "blinds": {
        "toggle": ("input_boolean", "switch"),
        "shade_tout": (15.0, "°C"), "min_move_minutes": (60, "min"), "night_closed": (True,),
    },
    "cooling": {
        "climate": ("climate",), "work_mode": ("select",), "setpoint": ("number",),
        "t_indoor": ("sensor",), "rh_indoor": ("sensor",), "fans": ("switch", "sensor"),
        "sub_dew_helper": ("input_boolean", "switch"),
        "work_heat": ("text", "Hot Water + Heating"), "work_cool": ("text", "Hot Water + Cooling"),
        "work_off": ("text", "Hot Water"), "supply_min": (12.0, "°C"), "supply_max": (22.0, "°C"),
    },
    "boiler": {
        "entity": ("number", "water_heater"), "tank": ("sensor",), "toggle": ("input_boolean", "switch"),
        "min": (45.0, "°C"), "max": (60.0, "°C"), "comfort_floor_c": (50.0, "°C"),
        "very_cheap": (0.05, "€/kWh"), "window_h": (24, "h"),
        "hp_max_c": (55.0, "°C"), "boost": ("switch", "input_boolean", "select"),
        "boost_on": ("text", "on"), "boost_off": ("text", "off"),
    },
    # EV: HeatMind steers the charger's current (A) when "current" is set (smart charging, 1.35);
    # without it only a charge plan (HAEO) is read. The car's charge level, plug state and own limit
    # come from the car or charger integration.
    "ev": {"current": ("number", "input_number"), "soc": ("sensor",), "connected": ("sensor", "binary_sensor"),
           "connected_states": ("text", ""), "power": ("sensor",), "car_target": ("sensor", "number"),
           "capacity_kwh": (75.0, "kWh"), "phases": (3, None), "volt": (230.0, "V"), "min_a": (6.0, "A"),
           "max_a": (16.0, "A"), "price_cap": (0.0, "€/kWh"),
           "plan": ("sensor",), "entity": ("sensor", "switch")},
    # home battery control: a power setpoint (W) and optionally a minimum-charge number and a
    # grid-charge switch; written only while 'Battery control' is on (else the plan is shadow)
    "battery": {"driver": ("choice", ["auto", "power", "slots", "reserve"]),
                "power": ("number", "input_number"), "charge_positive": (True,), "min_soc": ("number", "input_number"),
                "grid_charge": ("switch", "input_boolean"), "max_w": (5000.0, "W"), "max_discharge_w": (5000.0, "W"),
                "eta": (0.95, None), "wear_eur_kwh": (0.02, "€/kWh"), "grid_cap_w": (0.0, "W"),
                # safety rails and realism: the measured battery power (follow check), its
                # temperature (cold = slower), whether the EV may be charged from it, the taper
                "actual": ("sensor",), "temp": ("sensor",), "ev_from_battery": (True,), "taper_pct": (10.0, "%"),
                # forecast margin 0..1 (extra floor for the next 3 h of forecast uncertainty)
                "margin": (0.5, None),
                # EV-coincident cap: while the EV charges above ev_coincide_w, the 60-s fuse guard
                # caps the battery's grid charging at ev_cap_w (0 = off)
                "ev_cap_w": (0.0, "W"), "ev_coincide_w": (1000.0, "W"),
                # export cap at negative sell prices: an inverter export-limit number (or a zero-export
                # switch), its value while capping and its normal value
                "export_limit": ("number", "input_number", "switch", "input_boolean"),
                "export_limit_on": (0.0, None), "export_limit_off": (100.0, None),
                # time-of-use slot driver (Deye): one slot spanning the day, HeatMind sets its target
                # charge, its grid-charge option and the grid-charge current; 'power' is then the
                # slot's discharge limit (W)
                "tou_soc": ("number", "input_number"), "tou_charge": ("select", "input_select", "switch", "input_boolean"),
                "charge_current": ("number", "input_number"), "volt": ("sensor",),
                # 1.41.3: work mode for selling — while a sell slot runs the inverter must allow
                # export (e.g. Deye "Sell First"); otherwise "Zero Export To CT" clips it at the CT
                "work_mode": ("select", "input_select"), "work_sell": ("text", "Sell First"), "work_zero": ("text", "Zero Export To CT"),
                "peak_shaving": ("switch", "input_boolean"),
                # 1.38: with slot 1's start time HeatMind plans all slots of the day (times included);
                # slots 2..N are found by replacing the 1 in slot 1's entity ids
                "tou_time": ("time", "input_datetime"), "tou_count": (6, None),
                # reserve-style batteries (Powerwall, Enphase): the backup reserve %
                "reserve": ("number", "input_number")},
    "price_model": {"actual": ("sensor",), "market": ("sensor",), "wind": ("sensor",),
                    "train_days": (21, "d"), "ridge": (2.0, None), "flat_tail_h": (6, "h")},
}


def device_schema(dev, current):
    current = current or {}
    schema = {}
    for k, spec in DEVICES[dev].items():
        v = current.get(k)
        if spec[0] == "text":
            schema[vol.Optional(k, description={"suggested_value": v or spec[1]})] = selector.TextSelector()
        elif spec[0] == "choice":
            schema[vol.Optional(k, default=v or spec[1][0])] = selector.SelectSelector(
                selector.SelectSelectorConfig(options=list(spec[1]), translation_key=f"{dev}_{k}",
                                              mode=selector.SelectSelectorMode.DROPDOWN))
        elif isinstance(spec[0], bool):
            schema[vol.Optional(k, default=bool(spec[0] if v is None else v))] = selector.BooleanSelector()
        elif isinstance(spec[0], (int, float)):
            schema[vol.Optional(k, description={"suggested_value": spec[0] if v is None else v})] = \
                number_box(-100000, 100000, "any", spec[1])
        else:
            multi = "multi" in spec
            doms = [d for d in spec if d != "multi"]
            if multi and isinstance(v, str):
                v = [v]
            schema[vol.Optional(k, description={"suggested_value": v} if v else None)] = \
                entity_selector(doms, multiple=multi)
    return vol.Schema(schema)


def device_from_input(dev, user_input, current=None):
    """Form values merged over the current block (keys without a field are kept); None when the
    block has no entity left (the device is switched off)."""
    out = dict(current or {})
    for k, spec in DEVICES[dev].items():
        v = (user_input or {}).get(k)
        if v in (None, "", []):
            out.pop(k, None)
            continue
        if spec[0] == "choice":
            if v == spec[1][0]:
                out.pop(k, None)          # the default ('auto') is not stored
            else:
                out[k] = v
            continue
        if isinstance(spec[0], bool):
            out[k] = bool(v)
        elif isinstance(spec[0], (int, float)) and not isinstance(spec[0], bool):
            out[k] = float(v)
            if float(v) == float(spec[0]):
                out.pop(k)                 # default: not stored
        else:
            out[k] = v
    main = {"fan": "entity", "blinds": "entity", "cooling": ("climate", "work_mode"), "boiler": "entity",
            # ev: 'power' counts too (issue B) — a measured power sensor alone keeps the block: the
            # engine reads it for the live snapshot, the week dataset and the house-load split, and
            # the outlook falls back to last week's pattern when there is no charge plan
            "ev": ("current", "plan", "entity", "power"), "price_model": ("actual", "market"),
            "battery": ("power", "max_w", "eta", "tou_soc", "reserve")}[dev]
    main = (main,) if isinstance(main, str) else main
    return out if any(out.get(m) for m in main) else None


# ------------------------------------------------------------------ suggestions from companion integrations
def with_suggestions(hass, current):
    """(current merged with suggestions for the empty fields, {key: suggestion}). Suggestions come from
    HAEO / HAFO / price / PV / person entities (companions.suggest); a filled field is never touched.
    The form shows them pre-filled: keep, change or clear them before submitting."""
    current = dict(current or {})
    try:                    # reads the attributes of every entity in the house: never let one break the form
        sug = suggest(hass.states.async_all()) if hass is not None else {}
    except Exception:
        _LOGGER.warning("no suggestions for the form", exc_info=True)
        sug = {}
    sug = {k: v for k, v in sug.items() if current.get(k) in (None, "", [])}
    return {**current, **sug}, sug


def suggestion_text(sug):
    """Placeholder text listing what was pre-filled from companion integrations."""
    if not sug:
        return "-"
    return "; ".join(f"{k}: {', '.join(v) if isinstance(v, list) else v}" for k, v in sug.items())


def _as_list(v):
    if not v:
        return []
    return [v] if isinstance(v, str) else [x for x in v if x]
