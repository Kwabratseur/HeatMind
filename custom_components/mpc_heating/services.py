"""The actions of the integration (``mpc_heating.refresh``, ``fit_now``, ...).

They are registered once in ``async_setup``, so an automation that uses one stays valid while the
integration is not loaded; the action then answers with a clear error. ``entry_id`` picks one config
entry; without it an action works on every loaded one. Wrong input raises ``ServiceValidationError``,
an action that could not do its work raises ``HomeAssistantError``; the texts are in strings.json.
"""
import json
import logging
import time
from typing import Any

import voluptuous as vol
import yaml

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv

from moprecont import debuglog
from moprecont.core import mpc_core as mc
from moprecont.house import ad_to_options, effective_config

from . import discovery as disc
from .const import CONF_ROOMS, DOMAIN, ENT_AWAY_HOURS, ENT_AWAY_K
from .coordinator import MPCCoordinator
from .diagnostics import async_facts

_LOGGER = logging.getLogger(__name__)

ATTR_ENTRY_ID = "entry_id"
DEFAULT_APPS_YAML = "appdaemon/apps/apps.yaml"
_ENTRY = {vol.Optional(ATTR_ENTRY_ID): cv.string}
_PATH = vol.All(cv.string, vol.Length(min=1))


def _number(low: float, high: float) -> vol.All:
    return vol.All(vol.Coerce(float), vol.Range(min=low, max=high))


SCHEMA = vol.Schema(_ENTRY)
SCHEMA_LEARN_ON = vol.Schema({**_ENTRY, vol.Optional("days", default=3.0): _number(0.5, 14)})
SCHEMA_USUAL_DAYS = vol.Schema({**_ENTRY, vol.Required("days"): vol.All(cv.ensure_list, [cv.date])})
SCHEMA_IMPORT_STATE = vol.Schema({**_ENTRY, vol.Required("path"): _PATH})
SCHEMA_IMPORT_CONFIG = vol.Schema({**_ENTRY, vol.Optional("path", default=DEFAULT_APPS_YAML): _PATH})
SCHEMA_DEBUG_REPORT = vol.Schema({**_ENTRY, vol.Optional("anonymise", default=True): cv.boolean})
SCHEMA_PRESENCE = vol.Schema({
    **_ENTRY,
    vol.Optional("away"): cv.boolean,
    vol.Optional("away_hours"): _number(0.5, 720),
    vol.Optional("away_k"): _number(0, 10),
    vol.Optional("predict"): cv.boolean,
})


def _invalid(key: str, **placeholders: str) -> ServiceValidationError:
    return ServiceValidationError(translation_domain=DOMAIN, translation_key=key, translation_placeholders=placeholders)


def _failed(key: str, **placeholders: str) -> HomeAssistantError:
    return HomeAssistantError(translation_domain=DOMAIN, translation_key=key, translation_placeholders=placeholders)


@callback
def loaded_coordinators(hass: HomeAssistant) -> list[MPCCoordinator]:
    """The coordinators of the config entries that are running now."""
    return [e.runtime_data for e in hass.config_entries.async_entries(DOMAIN) if e.state is ConfigEntryState.LOADED]


@callback
def _targets(call: ServiceCall) -> list[MPCCoordinator]:
    """The coordinators an action works on; raises when there is none."""
    if (entry_id := call.data.get(ATTR_ENTRY_ID)) is not None:
        entry = call.hass.config_entries.async_get_entry(entry_id)
        if entry is None or entry.domain != DOMAIN:
            raise _invalid("entry_not_found", entry_id=entry_id)
        if entry.state is not ConfigEntryState.LOADED:
            raise _invalid("entry_not_loaded", title=entry.title)
        return [entry.runtime_data]
    if not (found := loaded_coordinators(call.hass)):
        raise _invalid("no_entry_loaded")
    return found


async def _read_file(hass: HomeAssistant, path: str, parse: Any) -> dict[str, Any]:
    """A file under the configuration folder (an absolute path also works) as a mapping."""
    full = hass.config.path(path)

    def _read() -> Any:
        with open(full, encoding="utf-8") as fh:
            return parse(fh)

    try:
        doc = await hass.async_add_executor_job(_read)
    except FileNotFoundError as err:
        raise _invalid("file_not_found", path=full) from err
    except (OSError, ValueError, yaml.YAMLError) as err:
        raise _invalid("file_invalid", path=full, error=str(err)) from err
    if not isinstance(doc, dict):
        raise _invalid("file_invalid", path=full, error=f"no mapping but {type(doc).__name__}")
    return doc


async def _refresh(call: ServiceCall) -> None:
    """A full planning cycle now."""
    for coordinator in _targets(call):
        before = coordinator.last_cycle
        await coordinator.async_request_refresh()
        if not coordinator.last_update_success:
            raise _failed("cycle_failed", error=str(coordinator.last_exception))
        # a second call within 10 s is only queued: then there is no new result to judge
        if coordinator.last_cycle != before and (error := ((coordinator.data or {}).get("plan") or {}).get("error")):
            raise _failed("cycle_failed", error=str(error))


async def _fit_now(call: ServiceCall) -> None:
    """Fit the house model on the recorder history now."""
    for coordinator in _targets(call):
        result = await coordinator.engine.run_fit(reason="handmatig")
        coordinator.async_set_updated_data({**(coordinator.data or {}), "fit_result": result})
        if not result.get("ok"):
            reason = str(result.get("reason"))
            key = {"fit loopt al": "fit_running", "onvoldoende historie": "fit_no_history"}.get(reason)
            raise _failed(key) if key else _failed("fit_failed", error=reason)


async def _restore_model(call: ServiceCall) -> None:
    """Back to the model before the last accepted fit."""
    for coordinator in _targets(call):
        if not (await coordinator.engine.restore_model()).get("ok"):
            raise _failed("no_previous_model")
        await coordinator.async_request_refresh()


async def _learn_on(call: ServiceCall) -> None:
    """Start a learning session (persistent excitation) for N days."""
    for coordinator in _targets(call):
        await coordinator.engine.learn_command("learn_on", call.data["days"])
        await coordinator.async_request_refresh()


async def _learn_off(call: ServiceCall) -> None:
    """Stop a running learning session (a refit follows); without one there is nothing to do."""
    for coordinator in _targets(call):
        await coordinator.engine.learn_command("learn_off")
        await coordinator.async_request_refresh()


async def _usual_days(call: ServiceCall) -> None:
    """The days on which the house is heated as without the optimiser (moprecont usual.py)."""
    for coordinator in _targets(call):
        coordinator.engine.set_usual_days(call.data["days"])
        await coordinator.engine.async_save_if_dirty()
        await coordinator.async_request_refresh()


async def _outlook_now(call: ServiceCall) -> None:
    """Recompute the 7-day outlook (cold snap, EV windows, battery, island, comfort alerts)."""
    for coordinator in _targets(call):
        engine = coordinator.engine
        result = await call.hass.async_add_executor_job(engine.run_outlook, effective_config(coordinator.entry))
        engine._act["outlook"] = result
        engine._act["outlook_t"] = time.time()
        await engine.async_save_if_dirty()
        plan = dict((coordinator.data or {}).get("plan") or {})
        plan["outlook"] = result
        coordinator.async_set_updated_data({**(coordinator.data or {}), "plan": plan})
        if result.get("error"):
            raise _failed("outlook_failed", error=str(result["error"]))


async def _discover_house(call: ServiceCall) -> ServiceResponse:
    """Scan floors/areas/entities and return the rooms that are not configured yet (with their
    temperature/humidity sensor and blinds), skipped areas and review notes. Nothing is stored:
    adding rooms happens in the options flow (Rooms -> Scan the house). The status sensor's
    house_scan attribute shows the last result."""
    hass = call.hass
    lang = hass.config.language or "en"
    out: dict[str, Any] = {}
    for coordinator in _targets(call):
        cfg = effective_config(coordinator.entry)
        try:
            desc = await disc.async_scan(hass, cfg)
        except Exception as err:
            raise _failed("scan_failed", error=repr(err)) from err
        new = disc.rooms_from_scan(desc, cfg.get(CONF_ROOMS) or [], lang)
        out[coordinator.entry.entry_id] = {
            "new_rooms": new,
            "skipped": [{"area": r.get("area"), "name": r.get("naam"), "reason": disc.translate(r.get("reden"), lang)}
                        for r in desc.get("overgeslagen") or []],
            "notes": [disc.translate(n, lang) for n in desc.get("opmerkingen") or []],
            "scanned": desc.get("gescand")}
        # data + listeners only: async_set_updated_data would re-arm the 15-min cycle timer
        coordinator.data = {**(coordinator.data or {}),
                            "house_scan": {"new": [r["name"] for r in new], "scanned": desc.get("gescand")}}
        coordinator.async_update_listeners()
    return out


async def _import_state(call: ServiceCall) -> None:
    """Take over the AppDaemon app's state.json (fit/trust), so HeatMind continues where it stopped."""
    targets = _targets(call)
    st = await _read_file(call.hass, call.data["path"], json.load)
    for coordinator in targets:
        engine = coordinator.engine
        if st.get("fit") and st.get("params"):
            engine._p = mc.params_from_json(st["params"])
            engine._est = None
            engine.last_fit = st["fit"]
            engine._track["fitted"] = True
            engine._track["fit_val"] = st["fit"]
        for key in ("rmse_1h", "rmse_1h_n", "rmse_1h_mean", "holds", "probes"):
            if st.get(key) is not None:
                engine._track[key] = st[key]
        # 7-day outlook calibration (band factor per lead day + the forecast log it learns from)
        ost = engine._track.setdefault("outlook_state", {})
        for key in ("outlook_cal", "outlook_log", "outlook_made"):
            if st.get(key) is not None:
                ost[key] = st[key]
        if st.get("param_history"):
            engine._track["param_history"] = list(st["param_history"])[-60:]
        engine._dirty = True
        await engine.async_save_if_dirty()


async def _import_appdaemon_config(call: ServiceCall) -> ServiceResponse:
    """Fill the options from the mpc_engine block of AppDaemon's apps.yaml. The options listener then
    reloads the entry and runs a cycle."""
    entries = [c.entry for c in _targets(call)]
    doc = await _read_file(call.hass, call.data["path"], yaml.safe_load)
    if not isinstance(doc.get("mpc_engine"), dict):
        raise _invalid("no_engine_block", path=call.hass.config.path(call.data["path"]))
    out: list[Any] = []
    for entry in entries:
        mapped = ad_to_options(doc["mpc_engine"], entry.options.get("extras") or {})
        call.hass.config_entries.async_update_entry(entry, options={**entry.options, **mapped})
        out.append({"entry_id": entry.entry_id, "imported": sorted(mapped)})
    return {"entries": out}


async def _debug_report(call: ServiceCall) -> ServiceResponse:
    """The facts and the debug log of the last 24 hours as one text to paste. Changes nothing."""
    return {coordinator.entry.entry_id: {"text": debuglog.report(await async_facts(call.hass, coordinator.entry, call.data["anonymise"]))}
            for coordinator in _targets(call)}


def _away_hours(hass: HomeAssistant, coordinator: MPCCoordinator, hours: float | None) -> float:
    """How long 'I am away' lasts: the action's own value, else the number entity, else the option."""
    if hours is not None:
        return hours
    state = hass.states.get(ENT_AWAY_HOURS)
    try:
        chosen = float(state.state) if state is not None else 0.0
    except ValueError:
        chosen = 0.0
    return chosen or float(effective_config(coordinator.entry).get("presence_away_hours") or 8)


async def _presence_control(call: ServiceCall) -> ServiceResponse:
    """Presence from the dashboard: "I am away" (with a timer), the setback and the learned prediction.
    away_k goes to its number entity (what the engine reads), predict and the timer into the engine
    state; an options update would reload the whole integration on every click."""
    away, away_k, predict = (call.data.get(k) for k in ("away", "away_k", "predict"))
    out: list[Any] = []
    for coordinator in _targets(call):
        engine = coordinator.engine
        if away:
            hours = _away_hours(call.hass, coordinator, call.data.get("away_hours"))
            engine._act["presence_away_until"] = time.time() + hours * 3600
        elif away is not None:
            engine._act.pop("presence_away_until", None)
        if predict is not None:
            engine._act["presence_predict"] = predict
        if away is not None or predict is not None:
            engine._dirty = True
            await engine.async_save_if_dirty()
        if away_k is not None:
            await call.hass.services.async_call("number", "set_value", {"entity_id": ENT_AWAY_K, "value": away_k},
                                                blocking=True)
        await coordinator.async_request_refresh()
        out.append({"entry_id": coordinator.entry.entry_id, "away_until": engine._act.get("presence_away_until")})
    return {"entries": out}


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the actions."""
    optional, none = SupportsResponse.OPTIONAL, SupportsResponse.NONE
    for name, handler, schema, response in (
            ("refresh", _refresh, SCHEMA, none),
            ("fit_now", _fit_now, SCHEMA, none),
            ("restore_model", _restore_model, SCHEMA, none),
            ("learn_on", _learn_on, SCHEMA_LEARN_ON, none),
            ("learn_off", _learn_off, SCHEMA, none),
            ("usual_days", _usual_days, SCHEMA_USUAL_DAYS, none),
            ("outlook_now", _outlook_now, SCHEMA, none),
            ("discover_house", _discover_house, SCHEMA, optional),
            ("debug_report", _debug_report, SCHEMA_DEBUG_REPORT, SupportsResponse.ONLY),
            ("import_state", _import_state, SCHEMA_IMPORT_STATE, none),
            ("import_appdaemon_config", _import_appdaemon_config, SCHEMA_IMPORT_CONFIG, optional),
            ("presence_control", _presence_control, SCHEMA_PRESENCE, optional)):
        hass.services.async_register(DOMAIN, name, handler, schema=schema, supports_response=response)
