"""The data coordinator: a full planning cycle every 15 minutes, a live tick every minute.

A cycle reads the house, runs the engine and keeps the result in ``coordinator.data`` (what the
entities show). Only while the marker switch is on does ``async_apply_plan`` write the plan to the
thermostats, the heat pump and the other devices (docs/HACS.md, coexistence protocol).
"""
import asyncio
import logging
import time

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import __version__ as HA_VERSION
from homeassistant.core import HomeAssistant
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from . import publish as pub
from .actuators import MARKER, async_apply_plan, note_battery, resend_lost
from .const import CONF_HP_POWER, CONF_PRICE, CONF_T_OUT, DOMAIN, ENT_USUAL, SCAN_INTERVAL
from .devices import configured_entities
from .engine import ShadowEngine
from .repairs import RepairTracker
import moprecont
from moprecont import debuglog
from moprecont.house import build_house, effective_config, entities_ready, set_snapshot

_LOGGER = logging.getLogger(__name__)

LOGGERS = (__package__, "moprecont")      # their warnings go into the debug log too
SENSOR_KEYS = (CONF_T_OUT, CONF_HP_POWER, CONF_PRICE)
STARTUP_GRACE_S = 600    # zo lang na het laden wachten op ontbrekende entiteiten; daarna toch plannen
RETRY_S = 60
CYCLE_TIMEOUT_S = 600          # a full cycle normally takes seconds; run_cycle itself is capped at 180 s
WATCHDOG_S = 2 * 15 * 60 + 300  # no completed cycle for this long -> force one
FOLLOWUP_S = 20 * 60     # after a restart: keep refreshing every RETRY_S while configured entities are missing

type HeatMindConfigEntry = ConfigEntry[MPCCoordinator]


class MPCCoordinator(DataUpdateCoordinator[dict]):
    """Runs the engine and holds what it found: plan, live values, what was written."""

    def __init__(self, hass: HomeAssistant, entry: HeatMindConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} ({entry.data.get('name', DOMAIN)})",
            update_interval=SCAN_INTERVAL,
        )
        self.entry = entry
        self.engine = ShadowEngine(hass, entry)
        self._loaded = False
        self._last_cycle = None
        self._cycle_started = None
        self._started = time.time()
        self._retry_cancel = None
        self._followups = 0
        self._repairs = RepairTracker(hass, entry.entry_id)
        self._catch = debuglog.Catch(lambda: self.engine._act)
        for name in LOGGERS:
            logging.getLogger(name).addHandler(self._catch)
        entry.async_on_unload(self._stop_catching)

    def _stop_catching(self) -> None:
        for name in LOGGERS:
            logging.getLogger(name).removeHandler(self._catch)

    @property
    def last_cycle(self) -> float | None:
        """When the last full cycle finished (epoch seconds); None before the first one."""
        return self._last_cycle

    def _startup_followup(self, plan):
        """After a restart integrations (Tuya, tado) come up one by one: the first cycles plan and
        report health with entities still missing. Refresh again (like the mpc_heating.refresh
        service) every RETRY_S while any configured entity is still missing, for FOLLOWUP_S, and
        always once more after the first full cycle."""
        if time.time() - self._started > FOLLOWUP_S:
            return
        ents = (((plan or {}).get("health") or {}).get("entities")) or []
        missing = [e for e in ents if e.get("entity") and e.get("status") not in ("ok", "niet ingesteld")]
        if missing or self._followups == 0:
            self._followups += 1
            self._schedule_retry()

    async def async_shutdown(self) -> None:
        """Cancel the pending startup retry before the coordinator goes away."""
        if self._retry_cancel is not None:
            self._retry_cancel()
            self._retry_cancel = None
        await super().async_shutdown()

    def _schedule_retry(self):
        """Eén extra cyclus over RETRY_S (niet stapelen)."""
        if self._retry_cancel is not None:
            return

        async def _retry(_now):
            self._retry_cancel = None
            await self.async_request_refresh()

        self._retry_cancel = async_call_later(self.hass, RETRY_S, _retry)

    async def _async_update_data(self) -> dict:
        """One full cycle, bounded: a hanging await (recorder, store, a device) must never stop
        the control loop for hours. On timeout the previous data stays and the next cycle runs."""
        self._cycle_started = time.time()
        try:
            return await asyncio.wait_for(self._cycle(), timeout=CYCLE_TIMEOUT_S)
        except asyncio.TimeoutError:
            _LOGGER.error("mpc_heating: full cycle took longer than %s s and was cancelled", CYCLE_TIMEOUT_S)
            try:
                self.engine.event(f"cyclus afgebroken na {CYCLE_TIMEOUT_S} s (hing)")
            except Exception:
                pass
            if not self.data:            # nothing to show yet: Home Assistant tries the setup again later
                raise UpdateFailed(translation_domain=DOMAIN, translation_key="cycle_timeout") from None
            prev = dict(self.data)
            prev["wrote"] = {"wrote": False, "reason": "cycle timeout"}
            return prev
        finally:
            self._cycle_started = None

    async def _cycle(self) -> dict:
        if not self._loaded:
            await self.engine.async_load()
            self._loaded = True
            self.engine.debug(f"started: moprecont {moprecont.__version__}, Home Assistant {HA_VERSION}")
        data = {"shadow": True, "zones": {}, "sensors": {}, "plan": None}
        try:
            await self.engine.async_refresh_weather()
        except Exception:
            pass
        # states-snapshot op de event loop: de engine leest in een executor-thread en
        # hass.states is daar niet thread-safe (None na restart) — via StatesView wel
        snap = {s.entity_id: s for s in self.hass.states.async_all()}
        self.engine.set_states(snap)
        set_snapshot(snap)
        ready, missing = entities_ready(effective_config(self.entry),
                                        build_house(effective_config(self.entry)), snap)
        if not ready and time.time() - self._started < STARTUP_GRACE_S:
            # na een herstart publiceren tado/Tuya hun states pas later: niet plannen of schrijven
            # op standaardwaarden (20 °C binnen, 10 °C buiten). Vorig plan blijft staan, retry over 60 s.
            self.engine.event(f"wacht op entiteiten na herstart: {', '.join(missing[:4])}")
            self._schedule_retry()
            prev = dict(self.data or {})
            prev["waiting_for_entities"] = missing
            prev.setdefault("plan", None)
            prev["wrote"] = {"wrote": False, "reason": "wacht op entiteiten na herstart"}
            return prev
        try:
            data["plan"] = await asyncio.wait_for(
                self.hass.async_add_executor_job(self.engine.run_cycle), timeout=180)
        except Exception as err:
            data["plan"] = {"error": f"run_cycle timeout/fout: {err!r}"}
            self.engine.debug("the round failed at " + debuglog.trace(err), "error")
        # 1.41.3: keep the last 3 battery schedules (ring) so the dashboard can draw the slot
        # plans over each other on the 24 h power axis (current + 2 previous, lower opacity)
        try:
            from .publish import battery_sched_hist
            battery_sched_hist(self.engine._act, ((data.get("plan") or {}).get("battery") or {}))
        except Exception:
            pass
        # who was home the past week, when that is not known yet (the recorder was not ready at the start):
        # try again, at most once per 5 minutes
        act = self.engine._act
        if not self.engine.presence_known and time.time() - float(act.get("rebuild_t") or 0.0) > 300:
            act["rebuild_t"] = time.time()
            await self.engine._rebuild_presence_hist()
        await self.engine.async_save_if_dirty()  # engine ran in a worker thread; save on the loop
        # actuator writes ONLY when the marker switch is on (AppDaemon then sits in shadow)
        data["wrote"] = await async_apply_plan(
            self.hass, self.entry, self.engine.house.get("zones", []), data["plan"],
            effective_config(self.entry), act=self.engine._act)
        self.engine._last_wrote = data["wrote"]
        for line in debuglog.wrote_lines(data["wrote"]):
            self.engine.debug(line)
        await self._incident_followup(data)
        # usual control: a drawn day begins or ends, or a limit was reached: the switch shows what the house does
        turn = ((data.get("plan") or {}).get("usual") or {}).get("turn")
        if turn is not None:
            await self.hass.services.async_call("switch", "turn_on" if turn else "turn_off",
                                                {"entity_id": ENT_USUAL}, blocking=False)
        try:   # repairs: only lasting critical problems (see repairs.py)
            pl = data.get("plan") or {}
            missing = [e for e in configured_entities(effective_config(self.entry))
                       if self.hass.states.get(e) is None]
            self._repairs.update(((pl.get("health") or {}).get("entities")) or [], pl.get("error"),
                                checks=((pl.get("health") or {}).get("checks")) or [], missing=missing)
        except Exception as err:
            _LOGGER.debug("repairs update failed: %r", err)
        try:
            # 48 u 'past'-ring: metingen + afgeleide waarden van deze cyclus (plan, normaal, toegepast)
            wrote = data.get("wrote") or {}
            extra = dict(getattr(self.engine, "_cycle_ring", None) or {})
            extra["applied"] = 1 if wrote.get("wrote") else 0
            extra["mode"] = "active" if wrote.get("wrote") else "shadow"
            if wrote.get("master_sp") is not None:
                extra["master_plan"] = wrote["master_sp"]
            self.engine.append_ring(extra=extra)
        except Exception as err:
            _LOGGER.debug("append_ring mislukt: %r", err)
        from moprecont import cycles as _cyc
        _cyc.count_mode(self.engine._act.setdefault("mode_days", {}), bool((data.get("wrote") or {}).get("wrote")),
                        time.time())
        data["cycles"] = self.engine._act.get("cycles")
        self.hass.async_create_background_task(self.engine.async_compute_cycles(), "mpc_heating cycles")
        # 8-day dataset + ring backfill: background, after the plan was written (never delays control)
        self.hass.async_create_background_task(self.engine.async_refresh_week(), "mpc_heating week dataset")
        # a learning session ended (time up / stopped): the refit that follows it, in the background
        reason = getattr(self.engine, "_refit_pending", None)
        if reason:
            self.engine._refit_pending = None
            self.hass.async_create_background_task(self.engine.run_fit(reason=reason), "mpc_heating refit")
        try:
            from .actuators import wake_heat_pump
            marker_on = self.hass.states.get(MARKER)
            await wake_heat_pump(self.hass, effective_config(self.entry), self.engine._act,
                                 force=bool(marker_on and marker_on.state == "on"))
        except Exception:
            pass
        self._last_cycle = time.time()
        data["live"] = self._live_snapshot()
        data = self._with_hf(data)
        house = build_house(effective_config(self.entry))
        measured = (data["plan"] or {}).get("measured") or {}
        sensor_of = {u["id"]: u.get("sensor") for u in house.get("uncontrolled", [])}
        data["layout"] = [{"id": r["id"], "name": r["name"], "floor": r["floor"], "controlled": r["controlled"],
                           "temp": measured.get(r["name"]),
                           "entity": r.get("climate") or sensor_of.get(r["id"])}
                          for r in house.get("rooms", [])]
        await self._publish(data, full=True)
        self._startup_followup(data.get("plan"))
        zone_entities = [z["climate"] for z in build_house(effective_config(self.entry)).get("zones", [])
                         if z.get("climate")]
        for entity_id in zone_entities:
            state = self.hass.states.get(entity_id)
            if state is None:
                data["zones"][entity_id] = None
            else:
                data["zones"][entity_id] = {
                    "state": state.state,
                    "temperature": state.attributes.get("temperature"),
                    "hvac_mode": state.state,
                }
        cfg = effective_config(self.entry)
        for key in SENSOR_KEYS:
            entity_id = cfg.get(key)
            if not entity_id:
                continue
            state = self.hass.states.get(entity_id)
            data["sensors"][entity_id] = None if state is None else state.state
        return data


    async def _incident_followup(self, data):
        from .incident_notify import async_followup
        await async_followup(self.hass, self.engine, effective_config(self.entry), data)

    def _with_hf(self, data):
        """Voeg natief berekende warmtestromen (hf) toe aan de live snapshot (voor house_gen/Sankey)."""
        try:
            live = dict(data.get("live") or {})
            hf = self.engine.live_heatflows(self.hass)
            if hf is None:
                return data
            live["hf"] = hf
            data["live"] = live
            # warmtestromen per edge in de past-ring (voor flow_hist op het RC-netwerk tabblad)
            ring = self.engine._act.setdefault("past_ring", {})
            t = int(time.time())
            for k, v in (live["hf"].get("flows") or {}).items():
                pts = ring.setdefault(f"hf|{k}", [])
                if pts and pts[-1][0] == t:
                    pts[-1][1] = v
                else:
                    pts.append([t, v])
                if len(pts) > 200:
                    del pts[:len(pts) - 200]
            for k, v in (live["hf"].get("per_zone") or {}).items():   # zoneverlies naar buiten (RC-netwerk buitenranden)
                pts = ring.setdefault(f"loss|{k}", [])
                if pts and pts[-1][0] == t:
                    pts[-1][1] = v
                else:
                    pts.append([t, v])
                if len(pts) > 200:
                    del pts[:len(pts) - 200]
            self.engine._dirty = True
        except Exception:
            pass
        return data

    def _live_snapshot(self):
        """Near-realtime snapshot (live.json equivalent) on the status sensor's live attribute."""
        marker = self.hass.states.get(MARKER)
        next_in = None
        if getattr(self, "_last_cycle", None):
            next_in = max(0, int(self.update_interval.total_seconds() - (time.time() - self._last_cycle)))
        try:
            return self.engine.build_live(marker is not None and marker.state == "on",
                                          next_cycle_in_s=next_in)
        except Exception:
            return None

    async def async_update_live(self):
        """60-s live refresh (LIVE_INTERVAL): only the near-realtime fields, no engine cycle."""
        if not self._loaded:
            return
        data = dict(self.data or {})
        # verse snapshot: de live-waarden lezen via de engine, anders tot 15 min oud
        snap = {s.entity_id: s for s in self.hass.states.async_all()}
        self.engine.set_states(snap)
        set_snapshot(snap)
        try:   # shower detection needs ~1 min samples (tank, bathroom humidity, water meter)
            self.engine.sample_hot_water()
        except Exception as err:
            _LOGGER.debug("shower sample failed: %r", err)
        note_battery(self.hass, (effective_config(self.entry).get("extras") or {}).get("battery") or {}, self.engine._act)
        data["live"] = self._live_snapshot()
        # 60-s fuse guard: bij een te krappe hoofdzekering direct de laad-clamp schrijven,
        # zonder op de 15-min cyclus te wachten (engine.fuse_guard_now)
        try:
            g = self.engine.fuse_guard_now(effective_config(self.entry))
            if isinstance(data.get("live"), dict):
                data["live"]["fuse_guard"] = g
            if g and g.get("clamp_w") is not None:
                from .actuators import apply_fuse_clamp
                await apply_fuse_clamp(self.hass, effective_config(self.entry), float(g["clamp_w"]),
                                       act=self.engine._act)
            await resend_lost(self.hass, self.engine._act, headroom_w=(g or {}).get("headroom_w"))
        except Exception as err:      # noqa: BLE001 - guard mag nooit de live tick breken
            _LOGGER.debug("fuse guard failed: %r", err)
        data = self._with_hf(data)
        marker = self.hass.states.get(MARKER)
        data["shadow"] = not (marker is not None and marker.state == "on")
        # NOT async_set_updated_data(): that cancels and re-arms the 15-min cycle timer, so a
        # 60-s live tick could keep pushing the full cycle away. Only update data + listeners.
        self.data = data
        self.async_update_listeners()
        await self._publish(data, full=False)
        self._watchdog()

    async def async_apply_last(self):
        """Re-apply the last plan's actuator commands immediately (no engine cycle): used when a
        one-off command must not wait for the next 15-min cycle (e.g. EV 'charge now')."""
        plan = (self.data or {}).get("plan")
        if not plan or plan.get("error"):
            await self.async_refresh()
            return
        snap = {s.entity_id: s for s in self.hass.states.async_all()}
        self.engine.set_states(snap)
        set_snapshot(snap)
        data = dict(self.data or {})
        data["wrote"] = await async_apply_plan(
            self.hass, self.entry, self.engine.house.get("zones", []), plan,
            effective_config(self.entry), act=self.engine._act)
        self.data = data
        self.async_update_listeners()

    def _watchdog(self):
        """Force a full cycle when none completed for WATCHDOG_S and none is running."""
        last = self._last_cycle
        if last is None or self._cycle_started is not None:
            return
        if time.time() - last > WATCHDOG_S:
            _LOGGER.warning("mpc_heating: no full cycle for %d min, forcing one", int((time.time() - last) / 60))
            self._last_cycle = time.time()          # one forced attempt per WATCHDOG_S
            self.hass.async_create_task(self.async_refresh())

    async def _publish(self, data, full):
        """Write www/house/mpc.json (per cycle) and live.json (per live tick) — the dashboard
        contract the AppDaemon app used, now fed by this integration. Best effort, never fatal."""
        try:
            marker = self.hass.states.get(MARKER)
            marker_on = marker is not None and marker.state == "on"
            cfg = effective_config(self.entry)
            base = self.hass.config.path("www", "house")

            def _write():
                import json as _json
                import os

                from homeassistant.util.file import write_utf8_file

                def _put(name, text):
                    """Whole file or nothing: a dashboard that reads during the write never gets half a file."""
                    write_utf8_file(os.path.join(base, name), text)

                def _safe(o):
                    """NaN/Inf -> None: json.dump schrijft anders het ongeldige literal NaN en
                    breekt daarmee JSON.parse in het dashboard."""
                    if isinstance(o, float) and (o != o or o in (float("inf"), float("-inf"))):
                        return None
                    if isinstance(o, dict):
                        return {k: _safe(v) for k, v in o.items()}
                    if isinstance(o, (list, tuple)):
                        return [_safe(v) for v in o]
                    return o

                os.makedirs(base, exist_ok=True)
                if full:
                    _put("mpc.json", _json.dumps(_safe(pub.mpc_json_payload(
                        data, cfg, marker_on, params=self.engine._p, track=self.engine._track,
                        ring=self.engine._act.get("past_ring"), events=self.engine._act.get("events")))))
                    try:                          # the whole learned model: HeatMind Lab goes on from this house with it
                        from moprecont.publish import model_json_payload
                        model = model_json_payload(self.engine)
                        if model is not None:
                            _put("model.json", _json.dumps(model, allow_nan=False))
                    except Exception as err:
                        _LOGGER.warning("model.json not written: %r", err)
                    try:
                        from .house_page import render_house_page
                        html = render_house_page(self.hass, self.entry, data,
                                                 states=self.engine._states)
                        _put("house_gen.html", html)
                        _put("house_gen.js", "window.__HEATMIND_HOUSE_GEN = " + _json.dumps(html) + ";\n")
                    except Exception as err:
                        _LOGGER.warning("house_gen renderen mislukt: %r", err)
                    else:
                        _LOGGER.info("house_gen.html/.js geschreven (%d bytes)", len(html))
                _put("live.json", _json.dumps(_safe(pub.live_json_payload(data, marker_on))))

            await self.hass.async_add_executor_job(_write)
        except Exception as err:
            _LOGGER.debug("publish json mislukt: %r", err)
