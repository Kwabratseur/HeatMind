"""Diagnostics download (Settings → Devices & services → HeatMind → ⋮ → Download diagnostics) and the debug report.

What is needed to answer an issue, and nothing that says whose house it is: the configuration, what stands in the house,
how the heat is known, how much of every sensor arrived in the last week, the last fit, health, the last cycle and the
debug log of the last 24 hours. Entity ids and room names are numbered (``sensor.e3``, ``Room 2``), the same way
everywhere, with the unit and the kind of every entity next to its number. People, places and secrets are left out.
The Health page can also copy it as text, with the names kept when the owner wants that (action ``debug_report``).
"""
from __future__ import annotations

from typing import Any

from homeassistant.const import __version__ as HA_VERSION
from homeassistant.core import HomeAssistant
from homeassistant.loader import async_get_integration

import moprecont
from moprecont import debuglog

from .const import DOMAIN
from .coordinator import HeatMindConfigEntry


async def async_facts(hass: HomeAssistant, entry: HeatMindConfigEntry, anonymise: bool = True) -> dict[str, Any]:
    """Everything the file and the report hold. Also for an entry that is not loaded: then only its configuration."""
    coordinator = getattr(entry, "runtime_data", None)

    def state_of(entity_id: str) -> tuple[str, Any] | None:
        state = hass.states.get(entity_id)
        return None if state is None else (state.state, state.attributes)

    versions = {"heatmind": str((await async_get_integration(hass, DOMAIN)).version), "moprecont": moprecont.__version__,
                "home_assistant": HA_VERSION}
    people = [state.name for state in hass.states.async_all("person")]
    return debuglog.facts(getattr(coordinator, "engine", None), getattr(coordinator, "data", None),
                          {"version": entry.version, "data": dict(entry.data), "options": dict(entry.options)},
                          state_of, versions, anonymise, people)


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: HeatMindConfigEntry) -> dict[str, Any]:
    """The file: always without names."""
    return await async_facts(hass, entry)
