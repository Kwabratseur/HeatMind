"""Diagnostics download (Settings → Devices & services → HeatMind → ⋮ → Download diagnostics).

What is needed to answer an issue, and nothing that says whose house it is: the configuration, what stands in the house,
how the heat is known, how much of every sensor arrived in the last week, the last fit, health and the last cycle.
Entity ids and room names are numbered (``sensor.e3``, ``Room 2``), the same way everywhere in the file, with the unit and
the kind of every entity next to its number. People, places and secrets are left out.
"""
from __future__ import annotations

import json
import re
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from moprecont import sources
from moprecont.house import slug

from .coordinator import HeatMindConfigEntry

TO_REDACT = {"presence", "persons", "person", "latitude", "longitude", "location", "address", "token", "api_key", "access_token",
             "password", "username", "email", "url", "host", "presence_entity", "presence_override", "holiday_calendar",
             "notify_entity"}
ENTITY = re.compile(r"(?<![\w.])([a-z][a-z_]*)\.([a-z0-9_]+)(?![\w.])")
DOMAINS = {"alarm_control_panel", "automation", "binary_sensor", "button", "calendar", "camera", "climate", "cover", "date", "datetime",
           "device_tracker", "event", "fan", "group", "humidifier", "input_boolean", "input_button", "input_datetime", "input_number",
           "input_select", "input_text", "light", "lock", "media_player", "notify", "number", "person", "remote", "scene", "schedule",
           "script", "select", "sensor", "siren", "sun", "switch", "text", "time", "timer", "todo", "update", "valve", "vacuum",
           "water_heater", "weather", "zone"}
PLAIN = {"on", "off", "unavailable", "unknown", "heat", "cool", "auto", "idle", "heating", "cooling"}      # states that say nothing about people


def _pick(d, keys):
    d = d or {}
    return {k: d.get(k) for k in keys if k in d}


def _number(text):
    try:
        return round(float(text), 3)
    except (TypeError, ValueError):
        return None


class Numbered:
    """Entity ids and room names as numbers, the same number for the same thing."""

    def __init__(self, rooms):
        self.entities, names = {}, {}
        for i, room in enumerate(rooms, 1):
            for text in (str(room.get("name") or ""), slug(room.get("name"))):
                if text.strip():
                    names.setdefault(text, f"Room {i}" if text == str(room.get("name")) else f"room_{i}")
        words = sorted(names, key=len, reverse=True)
        self.words = re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, words)) + r")(?!\w)", re.I) if words else None
        self.lower = {}
        for text, number in names.items():
            self.lower.setdefault(text.lower(), number)

    def _entity(self, m):
        # HeatMind's own entities have fixed names; everything else can hold a name or an address
        if m.group(1) not in DOMAINS or m.group(2).startswith("mpc_heating_") and not (self.words and self.words.search(m.group(2).replace("_", " "))):
            return m.group(0)
        return self.entities.setdefault(m.group(0), f"{m.group(1)}.e{len(self.entities) + 1}")

    def text(self, value):
        value = ENTITY.sub(self._entity, value)
        return self.words.sub(lambda m: self.lower[m.group(0).lower()], value) if self.words else value

    def __call__(self, x):
        if isinstance(x, str):
            return self.text(x)
        if isinstance(x, dict):
            return {self.text(str(k)): self(v) for k, v in x.items()}
        return [self(v) for v in x] if isinstance(x, (list, tuple, set)) else x


def _series(week):
    """{series: how much of it arrived, and its range} of the week the fit learns from."""
    import numpy as np
    out = {}
    for key, values in (week or {}).items():
        try:
            v = np.asarray(values, float)
        except (TypeError, ValueError):
            continue
        if key == "grid" or v.ndim != 1 or not len(v):
            continue
        ok = v[np.isfinite(v)]
        out[key] = {"arrived": round(len(ok) / len(v), 3)}
        if len(ok):
            out[key] |= {"low": round(float(ok.min()), 2), "middle": round(float(np.median(ok)), 2), "high": round(float(ok.max()), 2)}
    return out


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: HeatMindConfigEntry) -> dict[str, Any]:
    """Also works for an entry that is not loaded: then only its configuration is in the file."""
    coord = getattr(entry, "runtime_data", None)
    eng = getattr(coord, "engine", None)
    data = getattr(coord, "data", None) or {}
    plan = data.get("plan") or {}
    house = getattr(eng, "house", None) or {}
    stored = {**entry.data, **entry.options}
    cfg = eng._with_units(eng._effective_cfg()) if eng is not None else stored
    out = {
        "entry": {"version": entry.version, "data": dict(entry.data), "options": dict(entry.options)},
        "installation": sources.system(cfg),
        "heat": {"ways": sources.methods(cfg), "now": getattr(eng, "_source_now", None),
                 "fuel_price": getattr(eng, "_fuel_price", None)},
        "house": {"rooms": [_pick(r, ("id", "name", "floor", "climate", "sensor")) for r in house.get("rooms", [])],
                  "zones": len(house.get("zones", [])), "uncontrolled": len(house.get("uncontrolled", []))},
        "cycle": {"wrote": data.get("wrote"), "waiting_for_entities": data.get("waiting_for_entities"),
                  "error": plan.get("error")},
        "health": _pick(plan.get("health") or {}, ("level", "checks", "entities", "next")),
        "model": _pick(plan.get("model") or {}, ("fit_time", "reason", "last_attempt", "val", "plant_info")),
        "week": _series(getattr(eng, "_week", None)),
        "trust": plan.get("trust"),
        "learning": _pick(plan.get("learning") or {}, ("solar_g", "master_margin", "info")),
        "outlook": _pick((getattr(eng, "_act", None) or {}).get("outlook") or {},
                         ("cold_snap", "heatwave", "price_stress", "mild", "seconds", "error")),
    }
    numbered = Numbered(house.get("rooms") or stored.get("rooms") or [])
    out = numbered(async_redact_data(json.loads(json.dumps(out, default=str)), TO_REDACT | {"title"}))
    out["entry"]["data"].pop("name", None)
    out["entry"]["options"].pop("name", None)
    entities = {}
    for entity_id, number in numbered.entities.items():
        state = hass.states.get(entity_id)
        if state is None:
            entities[number] = {"state": "missing"}
            continue
        value = _number(state.state)
        entities[number] = {"state": value if value is not None else state.state if state.state in PLAIN else "text",
                            **_pick(state.attributes, ("unit_of_measurement", "device_class", "state_class", "hvac_action"))}
    return {**out, "entities": entities}
