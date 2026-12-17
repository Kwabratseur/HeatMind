"""Home Heating MPC - HACS integration skeleton (transition phase, v0.2).

Runs strictly in shadow mode next to the AppDaemon MPC: a DataUpdateCoordinator gathers
a diagnostic snapshot of the configured rooms/sensors every 15 min, a status sensor
exposes it to Lovelace, and the marker switch ``switch.mpc_heating_active`` (default off)
tells the AppDaemon engine (``hacs_marker`` in apps.yaml) to stay in shadow mode while
this integration is in control. See docs/HACS.md.

Upgrades: the config entry has a VERSION with ``async_migrate_entry`` below; the options
flow edits rooms/house/sensors without re-running the wizard, so a HACS code update never
requires filling in the wizard again (unless the schema version changes).
"""
import datetime as dt
import json
import logging
import time as _time   # not "time": the time platform (time.py) is set on this package as .time

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers.event import async_track_point_in_utc_time, async_track_state_change_event
from homeassistant.util import dt as dt_util

from .const import DOMAIN, LIVE_INTERVAL
from .coordinator import MPCCoordinator
from moprecont.house import ad_to_options, build_house, effective_config, is_setpoint_change

try:  # removed from homeassistant.helpers.event in HA 2026.x
    from homeassistant.helpers.event import async_track_time as _track_time
except ImportError:
    _track_time = None

PLATFORMS = ["switch", "sensor", "select", "number", "time"]
DEFAULT_FIT_TIME = "03:20:00"


_LOGGER = logging.getLogger(__name__)

def _schedule_daily(hass, entry, action, fit_time):
    """Run ``action`` daily at local ``fit_time``; version-proof (async_track_time was
    removed in HA 2026.x, so fall back to a chained async_track_point_in_utc_time)."""
    if _track_time is not None:
        return _track_time(hass, action, fit_time)

    def _next_occurrence():
        now = dt_util.utcnow()
        nxt = now.replace(hour=fit_time.hour, minute=fit_time.minute, second=0, microsecond=0)
        if nxt <= now:
            nxt += dt.timedelta(days=1)
        return nxt

    async def _fire(now):
        # coroutine callback: async_track_point_in_utc_time schedules it on the event loop,
        # so no hass.async_create_task from a foreign thread (frame.py warning)
        await action(now)
        entry.async_on_unload(async_track_point_in_utc_time(hass, _fire, _next_occurrence()))

    return async_track_point_in_utc_time(hass, _fire, _next_occurrence())


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Domain-level services (work across all entries)."""

    async def _refresh(call: ServiceCall) -> None:
        for coordinator in hass.data.get(DOMAIN, {}).values():
            await coordinator.async_request_refresh()

    async def _fit_now(call: ServiceCall) -> None:
        for coordinator in hass.data.get(DOMAIN, {}).values():
            result = await coordinator.engine.run_fit(reason="handmatig")
            coordinator.async_set_updated_data({**(coordinator.data or {}), "fit_result": result})

    async def _restore_model(call: ServiceCall) -> None:
        """Back to the model before the last accepted fit."""
        for coordinator in hass.data.get(DOMAIN, {}).values():
            await coordinator.engine.restore_model()
            await coordinator.async_request_refresh()

    async def _learn_on(call: ServiceCall) -> None:
        """Start a learning session (persistent excitation) for N days."""
        for coordinator in hass.data.get(DOMAIN, {}).values():
            await coordinator.engine.learn_command("learn_on", call.data.get("days", 3))
            await coordinator.async_request_refresh()

    async def _learn_off(call: ServiceCall) -> None:
        """Stop a running learning session (a refit follows)."""
        for coordinator in hass.data.get(DOMAIN, {}).values():
            await coordinator.engine.learn_command("learn_off")
            await coordinator.async_request_refresh()

    async def _outlook_now(call: ServiceCall) -> None:
        """Force a 7-day outlook recompute (cold snap, EV windows, battery, island, comfort alerts)."""
        for coordinator in hass.data.get(DOMAIN, {}).values():
            cfg = effective_config(coordinator.entry)
            result = await hass.async_add_executor_job(coordinator.engine.run_outlook, cfg)
            coordinator.engine._act["outlook"] = result
            coordinator.engine._act["outlook_t"] = _time.time()
            await coordinator.engine.async_save_if_dirty()
            plan = dict((coordinator.data or {}).get("plan") or {})
            plan["outlook"] = result
            coordinator.async_set_updated_data({**(coordinator.data or {}), "plan": plan})

    async def _discover_house(call: ServiceCall):
        """Scan floors/areas/entities and return the rooms that are not configured yet (with their
        temperature/humidity sensor and blinds), skipped areas and review notes. Nothing is stored:
        adding rooms happens in the options flow (Rooms -> Scan the house). The status sensor's
        house_scan attribute shows the last result."""
        from . import discovery as disc
        from .const import CONF_ROOMS
        entry_id = call.data.get("entry_id")
        coordinators = [hass.data[DOMAIN][entry_id]] if entry_id and entry_id in hass.data.get(DOMAIN, {}) \
            else list(hass.data.get(DOMAIN, {}).values())
        lang = getattr(hass.config, "language", "en") or "en"
        out = {}
        for coordinator in coordinators:
            entry = coordinator.entry
            cfg = effective_config(entry)
            desc = await disc.async_scan(hass, cfg)
            new = disc.rooms_from_scan(desc, cfg.get(CONF_ROOMS) or [], lang)
            res = {"new_rooms": new,
                   "skipped": [{"area": r.get("area"), "name": r.get("naam"), "reason": disc.translate(r.get("reden"), lang)}
                               for r in desc.get("overgeslagen") or []],
                   "notes": [disc.translate(n, lang) for n in desc.get("opmerkingen") or []],
                   "scanned": desc.get("gescand")}
            out[entry.entry_id] = res
            # data + listeners only: async_set_updated_data would re-arm the 15-min cycle timer
            coordinator.data = {**(coordinator.data or {}),
                                "house_scan": {"new": [r["name"] for r in new], "scanned": desc.get("gescand")}}
            coordinator.async_update_listeners()
        return out

    async def _import_state(call: ServiceCall) -> None:
        """Import the AppDaemon app's state.json (fit/trust) so the HACS version continues where it stopped."""
        path = call.data.get("path")
        if not path:
            raise ValueError("path naar state.json ontbreekt")
        entry_id = call.data.get("entry_id")
        coordinators = [hass.data[DOMAIN][entry_id]] if entry_id and entry_id in hass.data.get(DOMAIN, {}) \
            else list(hass.data.get(DOMAIN, {}).values())
        for coordinator in coordinators:
            def _read():
                with open(path) as fh:
                    return json.load(fh)
            st = await hass.async_add_executor_job(_read)
            from moprecont.core import mpc_core as mc
            if st.get("fit") and st.get("params"):
                coordinator.engine._p = mc.params_from_json(st["params"])
                coordinator.engine._est = None
                coordinator.engine.last_fit = st["fit"]
                coordinator.engine._track["fitted"] = True
                coordinator.engine._track["fit_val"] = st["fit"]
            for key in ("rmse_1h", "rmse_1h_n", "rmse_1h_mean", "holds", "probes"):
                if st.get(key) is not None:
                    coordinator.engine._track[key] = st[key]
            # 7-day outlook calibration (band factor per lead day + the forecast log it learns from)
            ost = coordinator.engine._track.setdefault("outlook_state", {})
            for key in ("outlook_cal", "outlook_log", "outlook_made"):
                if st.get(key) is not None:
                    ost[key] = st[key]
            if st.get("param_history"):
                coordinator.engine._track["param_history"] = list(st["param_history"])[-60:]
            await coordinator.engine.async_save_if_dirty()
            coordinator.engine._dirty = True
            await coordinator.engine.async_save_if_dirty()

    async def _import_appdaemon_config(call: ServiceCall) -> dict:
        """Scan de AppDaemon apps.yaml (mpc_engine-blok) en vul de entry-options ermee in, zodat de
        config flow/opties automatisch gevuld zijn vanuit de bestaande AppDaemon-setup. Na het updaten
        van de options draait de update-listener automatisch een reload + directe cyclus."""
        import yaml
        path = call.data.get("path") or "appdaemon/apps/apps.yaml"
        entry_id = call.data.get("entry_id")
        entries = [hass.data[DOMAIN][entry_id].entry] if entry_id and entry_id in hass.data.get(DOMAIN, {}) \
            else [c.entry for c in hass.data.get(DOMAIN, {}).values()]

        def _read():
            with open(hass.config.path(path)) as fh:
                return yaml.safe_load(fh) or {}

        doc = await hass.async_add_executor_job(_read)
        engine_cfg = doc.get("mpc_engine") or {}
        extras = {}
        for e in entries:
            extras.update(e.options.get("extras") or {})
        mapped = ad_to_options(engine_cfg, extras)
        out = []
        for e in entries:
            hass.config_entries.async_update_entry(e, options={**e.options, **mapped})
            out.append({"entry_id": e.entry_id, "imported": sorted(mapped)})
        return {"entries": out}

    async def _presence_control(call: ServiceCall) -> dict:
        """Presence-actions vanuit de dashboard-pagina's: "ik ben weg" (met timer), away_k en
        predict aan/uit. away_k goes to its number entity (what the engine reads), predict into
        the engine state; neither touches the config entry any more: an options update reloads the
        whole integration on every click. away zet een timer op de engine (presence_away_until)."""
        from .const import ENT_AWAY_HOURS, ENT_AWAY_K
        entry_id = call.data.get("entry_id")
        coordinators = [hass.data[DOMAIN][entry_id]] if entry_id and entry_id in hass.data.get(DOMAIN, {}) \
            else list(hass.data.get(DOMAIN, {}).values())
        away = call.data.get("away")
        hours = call.data.get("away_hours")
        away_k = call.data.get("away_k")
        predict = call.data.get("predict")
        out = []
        for coordinator in coordinators:
            entry = coordinator.entry
            eng = coordinator.engine
            if away is not None:
                if away:
                    st_h = hass.states.get(ENT_AWAY_HOURS)
                    try:
                        h_ent = float(st_h.state) if st_h is not None else None
                    except (TypeError, ValueError):
                        h_ent = None
                    h = float(hours if hours is not None else (h_ent or entry.options.get("presence_away_hours") or 8))
                    eng._act["presence_away_until"] = _time.time() + h * 3600
                else:
                    eng._act.pop("presence_away_until", None)
                eng._dirty = True
                await eng.async_save_if_dirty()
            if away_k is not None and hass.states.get(ENT_AWAY_K) is not None:
                await hass.services.async_call("number", "set_value",
                                               {"entity_id": ENT_AWAY_K, "value": float(away_k)}, blocking=True)
            if predict is not None:
                eng._act["presence_predict"] = bool(predict)
                eng._dirty = True
                await eng.async_save_if_dirty()
            await coordinator.async_request_refresh()
            out.append({"entry_id": entry.entry_id,
                        "away_until": eng._act.get("presence_away_until")})
        return {"entries": out}

    async def _on_mpc_command(event) -> None:
        """Dashboard-commando's (event mpc_command): clear_override (zone of alles), refit."""
        data = event.data or {}
        cmd = data.get("cmd")
        if cmd not in ("clear_override", "refit", "restore", "learn_on", "learn_off"):
            return
        for coordinator in hass.data.get(DOMAIN, {}).values():
            eng = coordinator.engine
            if cmd == "clear_override":
                zone = data.get("zone")
                if zone:
                    eng._act.setdefault("overrides", {}).pop(zone, None)
                else:
                    eng._act["overrides"] = {}
                eng._dirty = True
                await eng.async_save_if_dirty()
            elif cmd == "restore":
                await eng.restore_model()
                eng._track["last_command"] = {"cmd": cmd, "t": int(_time.time())}
            elif cmd in ("learn_on", "learn_off"):
                await eng.learn_command(cmd, data.get("days"))
            else:
                result = await eng.run_fit(reason="dashboard")
                coordinator.async_set_updated_data({**(coordinator.data or {}), "fit_result": result})
            await coordinator.async_request_refresh()

    hass.bus.async_listen("mpc_command", _on_mpc_command)

    async def _on_mpc_corr(event) -> None:
        """Appliance learning commands from the dashboard (AppDaemon mpc_corr)."""
        for coordinator in hass.data.get(DOMAIN, {}).values():
            try:
                await coordinator.engine.appliance_command(event.data or {})
            except Exception as err:
                _LOGGER.warning("mpc_corr %s mislukt: %r", (event.data or {}).get("cmd"), err)
            coordinator.async_update_listeners()

    hass.bus.async_listen("mpc_corr", _on_mpc_corr)

    hass.services.async_register(DOMAIN, "refresh", _refresh)
    hass.services.async_register(DOMAIN, "fit_now", _fit_now)
    hass.services.async_register(DOMAIN, "restore_model", _restore_model)
    hass.services.async_register(DOMAIN, "learn_on", _learn_on)
    hass.services.async_register(DOMAIN, "learn_off", _learn_off)
    hass.services.async_register(DOMAIN, "outlook_now", _outlook_now)
    try:
        from homeassistant.core import SupportsResponse
        hass.services.async_register(DOMAIN, "discover_house", _discover_house,
                                     supports_response=SupportsResponse.OPTIONAL)
    except ImportError:          # very old HA: no service responses
        hass.services.async_register(DOMAIN, "discover_house", _discover_house)
    hass.services.async_register(DOMAIN, "import_state", _import_state)
    hass.services.async_register(DOMAIN, "import_appdaemon_config", _import_appdaemon_config)
    hass.services.async_register(DOMAIN, "presence_control", _presence_control)
    return True


DOMAINS = ("sensor", "binary_sensor", "input_boolean", "input_number", "input_select", "switch",
           "number", "climate", "weather", "device_tracker", "person", "fan", "cover")


def _mpc_entity_ids(cfg: dict) -> list:
    """All entity ids the integration is configured with (sensors, rooms, extras)."""
    ids = []
    for val in cfg.values():
        if isinstance(val, str) and "." in val and val.split(".")[0] in DOMAINS:
            ids.append(val)
        elif isinstance(val, list):
            ids.extend(v for v in val if isinstance(v, str) and "." in v and v.split(".")[0] in DOMAINS)
    house = build_house(cfg)
    for z in house.get("zones", []):
        ids.extend(e for e in (z.get("climate"), z.get("sensor")) if e)
    for u in house.get("uncontrolled", []):
        if u.get("sensor"):
            ids.append(u["sensor"])
    for block in (cfg.get("extras") or {}).values():
        if isinstance(block, dict):
            ids.extend(v for v in block.values() if isinstance(v, str) and "." in v and v.split(".")[0] in DOMAINS)
    return sorted(set(ids))


FIXED_IDS = {"appliance_links": "sensor.mpc_appliance_links",
             "appliance_correlations": "sensor.mpc_appliance_correlations",
             "hf_data_quality": "sensor.hf_data_quality"}


def _fix_entity_ids(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Entities the dashboard reads by a fixed id got a device-name prefix
    (sensor.heatmind_mpc_appliance_links): rename them back once.

    Only ever touches entities this integration created (platform mpc_heating, unique_id
    exactly ``{entry_id}_{uid}``, belonging to this config entry): a user-configured input
    sensor (price, outdoor temperature, ...) must never be renamed or re-created."""
    from homeassistant.helpers import device_registry as dr, entity_registry as er
    reg = er.async_get(hass)
    own_device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={(DOMAIN, entry.entry_id)}).id
    for uid, want in FIXED_IDS.items():
        eid = reg.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_{uid}")
        if not eid or eid == want or reg.async_get(want) is not None:
            continue
        reg_ent = reg.async_get(eid)
        ceids = getattr(reg_ent, "config_entry_ids", None) or \
            ({reg_ent.config_entry_id} if getattr(reg_ent, "config_entry_id", None) else set())
        if reg_ent is None or reg_ent.device_id != own_device or entry.entry_id not in ceids:
            _LOGGER.warning("entity id %s (unique_id %s) niet van deze entry: niet hernoemd", eid, uid)
            continue
        try:
            reg.async_update_entity(eid, new_entity_id=want)
            _LOGGER.info("entity id %s -> %s hersteld", eid, want)
        except Exception as err:
            _LOGGER.warning("entity id %s -> %s niet gelukt: %r", eid, want, err)


def _link_entities_to_device(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Koppel de geconfigureerde input-entities aan het mpc_heating-device, zodat ze onder
    Instellingen -> Apparaten & services -> mpc_heating te zien zijn. Entities die al aan een
    ander device hangen (bijv. climate.* van de thermostaat-integratie) blijven staan waar ze zijn."""
    from homeassistant.helpers import device_registry as dr, entity_registry as er
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={(DOMAIN, entry.entry_id)},
        name=entry.title or "HeatMind MPC", manufacturer="Kwabratseur", model="Home Heating MPC")
    ent_reg = er.async_get(hass)
    for eid in _mpc_entity_ids(effective_config(entry)):
        reg_ent = ent_reg.async_get(eid)
        if reg_ent and reg_ent.device_id is None and hass.states.get(eid) is not None:
            ent_reg.async_update_entity(eid, device_id=device.id)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up the Home Heating MPC integration from a config entry."""
    coordinator = MPCCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    entry.async_on_unload(entry.add_update_listener(_update_listener))

    async def _nightly_fit(now):
        result = await coordinator.engine.run_fit()
        coordinator.async_set_updated_data({**(coordinator.data or {}), "fit_result": result})

    async def _appliance_scan(now=None):
        try:
            await coordinator.engine.async_scan_appliances()
        except Exception as err:
            _LOGGER.warning("apparatenscan mislukt: %r", err)
        coordinator.async_update_listeners()

    entry.async_on_unload(_schedule_daily(hass, entry, _appliance_scan, dt.time(4, 0)))
    from homeassistant.helpers.event import async_call_later
    entry.async_on_unload(async_call_later(hass, 600, _appliance_scan))   # first scan 10 min after start

    fit_time = dt.time.fromisoformat(str(effective_config(entry).get("fit_time") or DEFAULT_FIT_TIME))
    entry.async_on_unload(_schedule_daily(hass, entry, _nightly_fit, fit_time))

    # near-realtime live updates (live.json equivalent): every LIVE_INTERVAL refresh only the
    # measured fields on the coordinator, without running a full 15-min engine cycle.
    # Coroutine callback on purpose: it must run on the event loop (frame.py thread-safety check).
    # One cancel handle that is replaced every tick (registering a new unload callback per tick
    # grew the unload list by ~1440 entries per day).
    live_cancel = {"fn": None, "unloaded": False}

    async def _live_tick(now):
        try:
            await coordinator.async_update_live()
        finally:
            # an unload during the await must not leave a stray 60-s loop on the old coordinator
            if not live_cancel["unloaded"]:
                live_cancel["fn"] = async_track_point_in_utc_time(
                    hass, _live_tick, dt_util.utcnow() + LIVE_INTERVAL)

    def _stop_live():
        live_cancel["unloaded"] = True
        if live_cancel["fn"]:
            live_cancel["fn"]()

    live_cancel["fn"] = async_track_point_in_utc_time(hass, _live_tick, dt_util.utcnow() + LIVE_INTERVAL)
    entry.async_on_unload(_stop_live)

    # manual setpoint changes (a person in HA, not our own writes) -> zone/master override
    cfg = effective_config(entry)
    watched = [z.get("climate") for z in build_house(cfg).get("zones", []) if z.get("climate")]
    if cfg.get("master"):
        watched.append(cfg["master"])

    def _on_state_change(event):
        new = event.data.get("new_state")
        old = event.data.get("old_state")
        if not is_setpoint_change(old, new):
            return
        ctx = getattr(new, "context", None)
        coordinator.engine.note_external_change(new.entity_id, float(new.attributes["temperature"]),
                                                context_id=getattr(ctx, "id", None))

    if watched:
        entry.async_on_unload(async_track_state_change_event(hass, watched, _on_state_change))

    # prijspiek -> direct herplannen (bounded: max 1x per 5 min), i.p.v. wachten op de 15-min cyclus
    price_ent = cfg.get("price") or (cfg.get("extras") or {}).get("price", {}).get("entity")
    if price_ent:
        def _on_price_change(event):
            new, old = event.data.get("new_state"), event.data.get("old_state")
            if new is None or old is None:
                return
            try:
                d = abs(float(new.state) - float(old.state))
            except (TypeError, ValueError):
                return
            act = coordinator.engine._act
            now = _time.time()
            if d > 0.05 and now - float(act.get("replan_t") or 0.0) > 300:
                act["replan_t"] = now
                coordinator.engine.event(f"prijspiek {float(old.state):.3f}->{float(new.state):.3f} EUR/kWh -> herplan nu")
                hass.async_create_task(coordinator.async_refresh())
        entry.async_on_unload(async_track_state_change_event(hass, [price_ent], _on_price_change))

    # EV 'nu laden' (one-off) -> direct het laatste plan toepassen, niet wachten op de volgende cyclus
    def _on_ev_mode(event):
        new = event.data.get("new_state")
        if new is None or str(new.state).lower() != "now":
            return
        hass.async_create_task(coordinator.async_apply_last())
    entry.async_on_unload(async_track_state_change_event(hass, ["select.mpc_heating_ev_mode"], _on_ev_mode))

    _fix_entity_ids(hass, entry)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    _link_entities_to_device(hass, entry)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        hass.data[DOMAIN].pop(entry.entry_id, None)
    return unload_ok


async def _update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload the entry when its options change (options flow), then run a cycle immediately
    so the new rooms/entities/layout are published (sensor attrs, mpc.json/live.json) at once
    instead of waiting for the next 15-minute timer."""
    await hass.config_entries.async_reload(entry.entry_id)
    coordinator = hass.data.get(DOMAIN, {}).get(entry.entry_id)
    if coordinator is not None:
        await coordinator.async_request_refresh()


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Migrate old config entries on upgrade.

    v1 is the current schema; when the schema changes, bump VERSION in config_flow and
    convert entry.data here — never drop user data, so the wizard is not re-run on a
    plain HACS code update.
    """
    if entry.version == 1:
        return True
    return False
