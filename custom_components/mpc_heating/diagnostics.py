"""Diagnostics download (Settings → Devices & services → HeatMind → ⋮ → Download diagnostics).

Contains the configuration (with people and locations redacted), the house layout, the model and
fit summary, health, trust and the last cycle's write result: what is needed to answer an issue,
without the 48 h history or the dashboard payload.
"""
from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from .coordinator import HeatMindConfigEntry

TO_REDACT = {"presence", "persons", "person", "latitude", "longitude", "location", "token", "api_key",
             "password", "username", "email", "presence_entity", "presence_override"}


def _pick(d, keys):
    d = d or {}
    return {k: d.get(k) for k in keys if k in d}


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: HeatMindConfigEntry) -> dict[str, Any]:
    """Also works for an entry that is not loaded: then only its configuration is in the file."""
    coord = getattr(entry, "runtime_data", None)
    eng = getattr(coord, "engine", None)
    data = getattr(coord, "data", None) or {}
    plan = data.get("plan") or {}
    house = getattr(eng, "house", None) or {}
    out = {
        "entry": {"title": entry.title, "version": entry.version,
                  "data": async_redact_data(dict(entry.data), TO_REDACT),
                  "options": async_redact_data(dict(entry.options), TO_REDACT)},
        "house": {"rooms": [_pick(r, ("id", "name", "floor", "climate", "sensor")) for r in house.get("rooms", [])],
                  "zones": len(house.get("zones", [])), "uncontrolled": len(house.get("uncontrolled", []))},
        "cycle": {"wrote": data.get("wrote"), "waiting_for_entities": data.get("waiting_for_entities"),
                  "error": plan.get("error")},
        "health": _pick(plan.get("health") or {}, ("level", "checks", "entities", "next")),
        "model": _pick(plan.get("model") or {}, ("fit_time", "reason", "last_attempt", "val", "plant_info")),
        "trust": plan.get("trust"),
        "learning": _pick(plan.get("learning") or {}, ("solar_g", "master_margin", "info")),
        "outlook": _pick((getattr(eng, "_act", None) or {}).get("outlook") or {},
                         ("cold_snap", "heatwave", "price_stress", "mild", "seconds", "error")),
    }
    return async_redact_data(out, TO_REDACT)
