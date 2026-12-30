"""Options flow: change any part of the setup later, one section at a time.

A menu instead of a fixed chain: pick a subject (rooms, house, heating, energy, weather, presence, power failure,
devices, control, 7-day outlook), change it, and come back to the menu; "Save" stores everything at once.
Rooms can be added, edited (the form is filled in with the current values) and removed. The devices
(fan, blinds, cooling, boiler, EV, price model) each have their own small form; the raw extras JSON
stays available for settings without a field.

Options are merged over entry.data by house.effective_config(), so old entries keep working.
"""
import json

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.helpers import selector

from . import flow_common as fc
from .const import CONF_HP_POWER, CONF_ROOMS, OUTLOOK_BOOLS, OUTLOOK_NUMBERS, ROOM_NAME
from . import discovery as disc
from moprecont import companions as cp
from moprecont.house import slug

COMPANION_KEYS = ("internal_gains", "price", "price_fallback", "presence", "weather",
                  "solcast_days")


def outlook_schema(current: dict) -> vol.Schema:
    """7-day outlook and week-planning settings (all optional, defaults shown)."""
    schema = {}
    for key, default in OUTLOOK_NUMBERS.items():
        v = current.get(key)
        schema[vol.Optional(key, description={"suggested_value": default if v is None else v})] = \
            fc.number_box(0, 1000000, "any")
    for key, default in OUTLOOK_BOOLS.items():
        v = current.get(key)
        schema[vol.Optional(key, default=default if v is None else bool(v))] = selector.BooleanSelector()
    return vol.Schema(schema)



class MPCOptionsFlow(fc.Forms, config_entries.OptionsFlow):
    """Menu-driven options."""

    def __init__(self, entry: config_entries.ConfigEntry) -> None:
        self._entry = entry
        self._data = {**entry.data, **entry.options}
        self._rooms: list[dict] = [dict(r) for r in self._data.get(CONF_ROOMS, [])]
        fc.sync_room_blinds(self._data, self._rooms)      # an old house-level cover moves into its room
        self._editing = None
        self._scan = None

    # ------------------------------------------------------------ menu
    async def async_step_init(self, user_input=None):
        menu = ["rooms_menu", "house", "heating", "energy", "weather", "presence", "backup", "devices", "control", "outlook",
                "companions"]
        if self._rooms:                 # like the wizard: without a room there is nothing to save
            menu.append("save")
        return self.async_show_menu(step_id="init", menu_options=menu)

    async def async_step_save(self, user_input=None):
        data = dict(self._data)
        data[CONF_ROOMS] = fc.symmetric_neighbours(self._rooms)
        data = fc.sync_room_blinds(data, data[CONF_ROOMS])
        return self.async_create_entry(title="", data=data)

    # ------------------------------------------------------------ rooms
    async def async_step_rooms_menu(self, user_input=None):
        menu = ["add_room", "scan_house"]
        if self._rooms:
            menu += ["edit_room", "remove_room"]
        menu.append("init")
        return self.async_show_menu(step_id="rooms_menu", menu_options=menu,
                                    description_placeholders={"rooms": ", ".join(r[ROOM_NAME] for r in self._rooms) or "-"})

    async def async_step_add_room(self, user_input=None):
        self._editing = None
        return await self.async_step_room()

    async def async_step_edit_room(self, user_input=None):
        if user_input is not None:
            self._editing = user_input["room"]
            return await self.async_step_room()
        options = [selector.SelectOptionDict(value=r[ROOM_NAME], label=r[ROOM_NAME]) for r in self._rooms]
        return self.async_show_form(step_id="edit_room", data_schema=vol.Schema({vol.Required("room"):
            selector.SelectSelector(selector.SelectSelectorConfig(options=options))}))

    async def async_step_room(self, user_input=None):
        current = next((r for r in self._rooms if r[ROOM_NAME] == self._editing), None)
        if user_input is not None:
            room = fc.room_from_input(user_input)
            errors = {**self._entity_errors(room, current), **fc.validate_room(self.hass, room, self._rooms, self._editing)}
            if errors:
                return self.async_show_form(step_id="room", data_schema=fc.room_schema(self._rooms, room), errors=errors)
            old = slug(self._editing or room[ROOM_NAME])
            self._rooms = [r for r in self._rooms if slug(r.get(ROOM_NAME)) != old]
            if self._editing and self._editing != room[ROOM_NAME]:      # renamed: keep the neighbour links
                for r in self._rooms:
                    r["neighbours"] = [room[ROOM_NAME] if n == self._editing else n for n in r.get("neighbours") or []]
            self._rooms.append(room)
            self._editing = None
            return await self.async_step_rooms_menu()
        return self.async_show_form(step_id="room", data_schema=fc.room_schema(self._rooms, current))

    async def async_step_remove_room(self, user_input=None):
        if user_input is not None:
            name = user_input["room"]
            self._rooms = [r for r in self._rooms if r[ROOM_NAME] != name]
            for r in self._rooms:
                r["neighbours"] = [n for n in r.get("neighbours") or [] if n != name]
            return await self.async_step_rooms_menu()
        options = [selector.SelectOptionDict(value=r[ROOM_NAME], label=r[ROOM_NAME]) for r in self._rooms]
        return self.async_show_form(step_id="remove_room", data_schema=vol.Schema({vol.Required("room"):
            selector.SelectSelector(selector.SelectSelectorConfig(options=options))}))

    # ------------------------------------------------------------ the subject forms (flow_common.Forms)
    async def _after(self, form):
        return await (self.async_step_heating_details() if form == "heating" else self.async_step_init())

    async def async_step_backup(self, user_input=None):
        return await self._form("backup", user_input)

    # ------------------------------------------------------------ control / outlook
    async def async_step_control(self, user_input=None):
        if user_input is not None:
            for k in (*fc.CONTROL, "fit_time"):
                self._data.pop(k, None)
            self._data.update(fc.control_from_input(user_input))
            return await self.async_step_init()
        ex = self._data.get("extras") if isinstance(self._data.get("extras"), dict) else {}
        cur = {k: self._data.get(k, ex.get(k)) for k in (*fc.CONTROL, "fit_time")}
        return self.async_show_form(step_id="control", data_schema=fc.control_schema(
            {k: v for k, v in cur.items() if v is not None}))

    async def async_step_outlook(self, user_input=None):
        if user_input is not None:
            for key, default in OUTLOOK_NUMBERS.items():
                v = user_input.get(key)
                if v is None or float(v) == float(default):
                    self._data.pop(key, None)
                else:
                    self._data[key] = float(v)
            for key, default in OUTLOOK_BOOLS.items():
                v = user_input.get(key)
                if v is None or bool(v) == default:
                    self._data.pop(key, None)
                else:
                    self._data[key] = bool(v)
            return await self.async_step_init()
        return self.async_show_form(step_id="outlook", data_schema=outlook_schema(self._data))

    # ------------------------------------------------------------ devices
    def _extras(self):
        ex = self._data.get("extras")
        return dict(ex) if isinstance(ex, dict) else {}

    async def async_step_devices(self, user_input=None):
        return self.async_show_menu(step_id="devices", menu_options=[
            "dev_fan", "dev_blinds", "dev_cooling", "dev_boiler", "dev_ev", "dev_battery", "dev_price_model", "extras", "init"])

    async def _device(self, dev, user_input):
        if dev == "blinds":             # covers just picked in a room: without them the settings have no block
            self._data = fc.sync_room_blinds(self._data, self._rooms)
        ex = self._extras()
        cur = (self._data.get("price_model") or ex.get("price_model")) if dev == "price_model" else ex.get(dev)
        if user_input is not None:
            block = fc.device_from_input(dev, user_input, cur)
            if dev == "blinds" and cur and cur.get("entity"):
                block = fc.blinds_block(block, fc.covers_of(cur), zone=cur.get("zone"))   # covers live in the rooms
            if dev == "price_model":
                self._data.pop("price_model", None)
            if block:
                ex[dev] = block
            else:
                ex.pop(dev, None)
            self._data["extras"] = ex
            return await self.async_step_devices()
        return self.async_show_form(step_id=f"dev_{dev}", data_schema=fc.device_schema(dev, cur))

    async def async_step_dev_fan(self, user_input=None):
        return await self._device("fan", user_input)

    async def async_step_dev_blinds(self, user_input=None):
        return await self._device("blinds", user_input)

    async def async_step_dev_cooling(self, user_input=None):
        return await self._device("cooling", user_input)

    async def async_step_dev_boiler(self, user_input=None):
        return await self._device("boiler", user_input)

    async def async_step_dev_ev(self, user_input=None):
        return await self._device("ev", user_input)

    async def async_step_dev_battery(self, user_input=None):
        return await self._device("battery", user_input)

    async def async_step_dev_price_model(self, user_input=None):
        return await self._device("price_model", user_input)

    def _extras_schema(self):
        cur = self._extras()
        return vol.Schema({
            vol.Optional("extras", description={"suggested_value": json.dumps(cur, indent=2) if cur else "{}"}):
                selector.TextSelector(selector.TextSelectorConfig(type=selector.TextSelectorType.TEXT, multiline=True)),
        })

    async def async_step_extras(self, user_input=None):
        """All device blocks and settings without a field, as one JSON object."""
        errors = {}
        if user_input is not None:
            raw = (user_input.get("extras") or "").strip()
            try:
                parsed = json.loads(raw) if raw else {}
            except ValueError:
                parsed = None
            if isinstance(parsed, dict):
                self._data.pop("extras", None)
                if parsed:
                    self._data["extras"] = parsed
                return await self.async_step_devices()
            errors["extras"] = "invalid_json"
        return self.async_show_form(step_id="extras", data_schema=self._extras_schema(), errors=errors,
                                    description_placeholders={"example": '{"fan": {"entity": "fan.ventilation"}}'})

    # ------------------------------------------------------------ scan the house (areas & floors)
    async def async_step_scan_house(self, user_input=None):
        """Scan HA floors/areas/entities and offer the rooms that are not configured yet."""
        if user_input is not None:
            pick = set(user_input.get("add") or [])
            for r in self._scan or []:
                if r["name"] in pick:
                    room = {k: v for k, v in r.items() if k not in ("area", "note")}
                    self._rooms.append(room)
            self._scan = None
            return await self.async_step_rooms_menu()
        try:
            desc = await disc.async_scan(self.hass, {**self._data, CONF_ROOMS: self._rooms})
        except Exception as err:          # template engine / registry problem: say so, do not crash
            self._scan = []
            return self.async_show_form(step_id="scan_house", data_schema=vol.Schema({}),
                                        errors={"base": "scan_failed"},
                                        description_placeholders={"found": "-", "notes": repr(err)[:200]})
        lang = self.hass.config.language or "en"
        self._scan = disc.rooms_from_scan(desc, self._rooms, lang)
        nl = str(lang).lower().startswith("nl")
        lines = []
        for r in self._scan:
            what = ", ".join(x for x in (r.get("climate") or r.get("sensor"), r.get("humidity"),
                                         *(r.get("blinds") or [])) if x) or "-"
            kind = ("gestuurd" if r["controlled"] else "ongestuurd") if nl else \
                ("controlled" if r["controlled"] else "uncontrolled")
            lines.append(f"- {r['name']} ({'verdieping' if nl else 'floor'} {r['floor']}, {kind}, {what})"
                         + (f" — {r['note']}" if r.get("note") else ""))
        notes = "\n".join(f"- {disc.translate(n, lang)}" for n in (desc.get("opmerkingen") or []))
        options = [selector.SelectOptionDict(value=r["name"], label=r["name"]) for r in self._scan]
        schema = vol.Schema({vol.Optional("add", default=[r["name"] for r in self._scan]):
                             selector.SelectSelector(selector.SelectSelectorConfig(options=options, multiple=True))}) \
            if options else vol.Schema({})
        return self.async_show_form(step_id="scan_house", data_schema=schema, description_placeholders={
            "found": "\n".join(lines) or "-", "notes": notes or "-"})

    # ------------------------------------------------------------ suggestions from HAEO / HAFO
    async def async_step_companions(self, user_input=None):
        """Review what HAEO / HAFO / price / PV integrations can fill in: measured appliance sensors
        (the fit) whose HAFO forecasts drive the plan, HAEO's marginal price, fallbacks, presence."""
        keys = COMPANION_KEYS
        if user_input is not None:
            for k in keys:
                v = user_input.get(k)
                if v in (None, "", []):
                    self._data.pop(k, None)
                else:
                    self._data[k] = v
            return await self.async_step_init()
        states = self.hass.states.async_all()
        pairs = cp.hafo_pairs(states, self._data.get(CONF_HP_POWER))
        sug = cp.suggest(states)
        cur = {k: self._data.get(k) for k in keys}
        merged = {k: (cur[k] if cur[k] not in (None, "", []) else sug.get(k)) for k in keys}
        ig = list(dict.fromkeys(fc._as_list(cur["internal_gains"]) +
                                [p["source"] for p in pairs if p["kind"] == "appliance"]))
        merged["internal_gains"] = ig or merged["internal_gains"]
        lines = [f"- {p['name']}: {p['source']} (measured) → {p['forecast']} (HAFO)"
                 + ("" if p["kind"] == "appliance" else f" — not internal heat ({p['kind'].replace('_', ' ')})")
                 for p in pairs]

        def sv(k):
            v = merged.get(k)
            return {"suggested_value": v} if v not in (None, "", []) else None
        schema = vol.Schema({
            vol.Optional("internal_gains", description=sv("internal_gains")): fc.entity_selector("sensor", multiple=True),
            vol.Optional("price", description=sv("price")): fc.entity_selector(["sensor", "number"]),
            vol.Optional("price_fallback", description=sv("price_fallback")): fc.entity_selector(["sensor", "number"], multiple=True),
            vol.Optional("presence", description=sv("presence")): fc.entity_selector(["person", "device_tracker", "binary_sensor"], multiple=True),
            vol.Optional("weather", description=sv("weather")): fc.entity_selector("weather"),
            vol.Optional("solcast_days", description=sv("solcast_days")): fc.entity_selector("sensor", multiple=True),
        })
        return self.async_show_form(step_id="companions", data_schema=schema, description_placeholders={
            "pairs": "\n".join(lines) or "-",
            "price": sug.get("price") or "-"})
