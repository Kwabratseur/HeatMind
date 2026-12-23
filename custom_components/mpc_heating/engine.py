"""HeatMind's Home Assistant host for the moprecont engine.

moprecont.engine.EngineCore does the cycle (measure, estimate, plan, decide), the outlook, fit and
bookkeeping. ShadowEngine adds what needs Home Assistant: the config entry, storage, recorder
history (week dataset, presence, appliance scan, cycles, price fit), weather service calls.
"""
import logging
import time

import numpy as np
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from moprecont import appliances as appl_mod
from . import history as hist
from moprecont import learn as learn_mod
from moprecont import plan as plan_mod
from moprecont import price as price_mod
from .const import DOMAIN
from moprecont.house import effective_config, entity_list
from moprecont import fitdata as fitdata_mod
from moprecont import fitpipe as fitpipe_mod
from moprecont import ring as ring_mod
from moprecont import week as week_mod

from moprecont.engine import EngineCore
from moprecont.engine import (  # noqa: F401  (re-exported: tests and other modules use engine.X)
    ACT_SCHEMA,
    WEEK_REFRESH_S,
    DT_S,
    PLAN_H,
    migrate_act,
    _numv,
    _f_or_none,
    _num)

_LOGGER = logging.getLogger(__name__)


class ShadowEngine(EngineCore):
    """One MPC cycle per coordinator update; fit on demand / nightly via run_fit()."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        super().__init__(effective_config(entry),
                         location=(getattr(getattr(hass, "config", None), "latitude", None) or 52.2,
                                   getattr(getattr(hass, "config", None), "longitude", None) or 6.9))
        self.store = Store(hass, 1, f"{DOMAIN}_{entry.entry_id}")

    # ------------------------------------------------------------------ host hooks
    def _effective_cfg(self):
        cfg = effective_config(self.entry)
        # label values from the control settings feed the performance bullets (elements dict, AppDaemon shape)
        if not cfg.get("elements"):
            el = {k: cfg.get(k) for k in ("wall_rc", "roof_rc", "floor_rc", "window_u") if cfg.get(k)}
            if el:
                cfg = {**cfg, "elements": el}
        # heat source per end-use (moprecont 0.18): from the House step unless configured directly
        if not cfg.get("sources") and cfg.get("house"):
            from .plant_sources import sources_from_house
            cfg = {**cfg, "sources": sources_from_house(cfg.get("house"))}
        # water storage (moprecont 1.2, #54): from the House step unless configured directly
        if not cfg.get("storage") and cfg.get("house"):
            from .plant_sources import storage_from_house
            st = storage_from_house(cfg.get("house"))
            if st:
                cfg = {**cfg, "storage": st}
        # home battery device form -> moprecont battery keys
        bat = (cfg.get("extras") or {}).get("battery") or {}
        for src_k, dst in (("max_w", "battery_max_w"), ("max_discharge_w", "battery_max_discharge_w"),
                           ("eta", "battery_eta"), ("wear_eur_kwh", "battery_wear_eur_kwh"),
                           ("grid_cap_w", "battery_grid_cap_w"), ("temp", "battery_temp"),
                           ("ev_from_battery", "battery_ev_from_battery"), ("taper_pct", "battery_taper_pct"),
                           ("actual", "battery_actual"), ("margin", "battery_margin"),
                           ("export_limit", "export_limit"), ("export_limit_on", "export_limit_on"),
                           ("export_limit_off", "export_limit_off")):
            if bat.get(src_k) is not None and cfg.get(dst) is None:
                cfg = {**cfg, dst: bat[src_k]}
        # split units: rooms ticked hvac_split, each cooled by its own climate entity
        from moprecont.house import slug
        cap = float(cfg.get("split_cap_w") or 3500.0)
        eer = float(cfg.get("split_eer") or 4.0)
        units = [{"zone": slug(r.get("name")), "climate": r.get("climate"),
                  "cap_w": float(r.get("split_cap_w") or cap), "eer": float(r.get("split_eer") or eer)}
                 for r in (cfg.get("rooms") or [])
                 if r.get("controlled") and "hvac_split" in (r.get("emitter_types") or []) and r.get("climate")]
        if units:
            ex = dict(cfg.get("extras") or {})
            ex["split"] = {"units": units}
            cfg = {**cfg, "extras": ex}
        return cfg

    def _live_states(self):
        return self.hass.states

    def run_cycle(self):
        out = super().run_cycle()
        self.price_forecasts = self._price_forecasts()
        return out

    def _price_forecasts(self):
        """The buying and selling price HeatMind plans with, per quarter for the coming 7 days, for the
        forecast sensors: {"t": [quarter starts, epoch s], "buy": [EUR/kWh], "sell": [EUR/kWh]}. Empty
        without a price sensor, and when that sensor belongs to HAEO: HAEO would get its own price back."""
        cfg = self.cfg
        ent = cfg.get("price")
        if not ent or self._st(ent) is None or self._platform(ent) == "haeo":
            return {}
        # these leave series behind that the rest of the cycle reads
        keep = {k: getattr(self, k, None) for k in ("_price_band", "_pv_raw", "_sell_info")}
        try:
            inp, grid = self._forecast_inputs(7 * 96)
            buy = np.asarray(inp["price"], float)
            sell = self._sell_series(cfg, grid, buy=buy)
        except Exception as err:   # noqa: BLE001 - a sensor must never stop the cycle
            _LOGGER.debug("price forecasts failed: %r", err)
            return {}
        finally:
            for k, v in keep.items():
                setattr(self, k, v)
        # the grid starts now; every point lies in its own clock quarter, for which the price holds
        return {"t": (np.floor(np.asarray(grid, float) / 900.0) * 900.0).tolist(), "buy": buy.tolist(),
                "sell": None if sell is None else np.asarray(sell, float).tolist()}

    def _platform(self, entity_id):
        """The integration an entity belongs to, or None."""
        try:
            from homeassistant.helpers import entity_registry as er
            entry = er.async_get(self.hass).async_get(entity_id)
        except Exception:   # noqa: BLE001 - no registry in the tests without Home Assistant
            return None
        return getattr(entry, "platform", None)

    async def async_load(self):
        """Load fitted params + trust track from storage (once per setup)."""
        d = await self.store.async_load()
        if d and d.get("params"):
            from moprecont.core import mpc_core as mc
            self._p = mc.params_from_json(d["params"])
            self._est = None          # rebuild the estimator on the fitted params
            self.last_fit = d.get("fit")
        if d and d.get("plant"):
            from moprecont.core import mpc_core as mc
            plant = fitpipe_mod.plant_from_json(d["plant"], mc.DEFAULT_PLANT, mc.NC)
            if plant is not None:
                self._plant = plant
        self._prev_model = (d or {}).get("prev_model")
        if d and d.get("track"):
            self._track.update(d["track"])
        if d and d.get("act"):
            self._act.update(d["act"])
        migrate_act(self._act, self.house)
        if not (self._act.get("presence_hist")):
            await self._rebuild_presence_hist()
    async def _rebuild_presence_hist(self):
        """Herbouw presence_hist uit de recorder-geschiedenis van person.* (bv. na een restart
        waarbij de historie nog niet persisted was): per kwartier van de afgelopen week."""
        try:
            from datetime import datetime, timedelta, timezone
            from homeassistant.components.recorder.history import get_significant_states
            persons = sorted(s.entity_id for s in self.hass.states.async_all("person"))
            if not persons:
                return
            now = time.time()
            start = datetime.fromtimestamp(now - 7 * 86400, timezone.utc)
            # entity_ids als keyword: in HA 2026+ zijn de params na end_time keyword-only,
            # een positionele aanroep zet de lijst in 'filters' en faalt stil
            try:
                res = await self.hass.async_add_executor_job(
                    get_significant_states, self.hass, start, None, entity_ids=persons, no_attributes=False)
            except TypeError:
                res = await self.hass.async_add_executor_job(
                    get_significant_states, self.hass, start, None, entity_ids=persons)
            now_dt = datetime.fromtimestamp(now, timezone.utc)
            hist = []
            t = now - 7 * 86400
            while t <= now:
                present = None
                for p in persons:
                    seg = None
                    for st in (res.get(p) or []):
                        if st.last_updated <= datetime.fromtimestamp(t, timezone.utc):
                            seg = st
                        else:
                            break
                    if seg is not None and seg.state == "home":
                        present = True
                        break
                    if seg is not None:
                        present = False
                if present is not None:
                    hist.append({"t": int(t), "present": present})
                t += 900
            if hist:
                self._act["presence_hist"] = hist[-24 * 7 * 4:]
                self._dirty = True
        except Exception as err:
            _LOGGER.warning("mpc_heating: presence_hist rebuild gefaald (retry volgt): %r", err)
    async def async_refresh_week(self, force=False):
        """(Re)build the 8-day measured dataset from the recorder, at most every WEEK_REFRESH_S.

        Never raises: without a dataset the outlook falls back to constant profiles. After a
        successful build the 48 h past ring is backfilled where it has gaps (restart, fresh install).
        """
        now = time.time()
        if self._week_busy or (not force and now - self._week_t < WEEK_REFRESH_S):
            return False
        cfg = effective_config(self.entry)
        spec = week_mod.week_spec(cfg, self.house)
        ents = sorted({e for _k, e, _m in spec})
        if not ents:
            return False
        # throttle on the attempt, not on success: a failing/slow recorder query must not re-run
        # every cycle; a failure retries after 15 min
        self._week_busy = True
        self._week_t = now - WEEK_REFRESH_S + 900
        try:
            import asyncio
            t0 = time.time()
            rows = await asyncio.wait_for(
                hist.async_fetch_week_rows(self.hass, ents, now - 8 * 86400, now), timeout=300)
            t1 = time.time()
            self._week = await self.hass.async_add_executor_job(
                week_mod.build_week, rows, cfg, self.house, now, 8)
            self._week_t = now
            _LOGGER.info("mpc_heating: weekdataset %d entiteiten, %d rijen in %.1f s (+%.1f s opbouw)",
                         len(ents), sum(len(v) for v in rows.values()), t1 - t0, time.time() - t1)
        except Exception as err:
            _LOGGER.warning("mpc_heating: weekdataset ophalen mislukt (retry over 15 min): %r", err)
            return False
        finally:
            self._week_busy = False
        ring = self._act.setdefault("past_ring", {})
        added = ring_mod.merge_backfill(ring, week_mod.backfill_series(self._week, now), now)
        if added:
            self._dirty = True
            self.event(f"historie aangevuld uit de recorder ({added} punten)", now)
        return True
    async def _rebuild_ring(self):
        """Na een restart / lege ring: historie uit het weekdataset (recorder) aanvullen."""
        await self.async_refresh_week(force=True)
    async def _save(self, extra=None):
        from moprecont.core import mpc_core as mc
        d = {"track": self._track, "act": self._act, "plant": fitpipe_mod.plant_to_json(self._plant)}
        if self._p is not None:
            d["params"] = mc.params_to_json(self._p)
        if getattr(self, "_prev_model", None):
            d["prev_model"] = self._prev_model
        if self.last_fit:
            d["fit"] = self.last_fit
        if extra:
            d.update(extra)
        await self.store.async_save(d)
    async def async_refresh_weather(self, cfg=None):
        """Haal de uurlijkse weersverwachting op via weather.get_forecasts (max 1x per 15 min)."""
        cfg = cfg or effective_config(self.entry)
        ent = self._weather_ent(cfg)
        if not ent:
            return
        now = time.time()
        cached = self._weather_fc.get(ent)
        if cached and now - cached[0] < 900:
            return
        import asyncio
        fc_list = []
        for ftype in ("hourly", "daily"):   # bv. Buienradar ondersteunt alleen daily
            try:
                resp = await asyncio.wait_for(self.hass.services.async_call(
                    "weather", "get_forecasts", {"entity_id": ent, "type": ftype},
                    blocking=True, return_response=True), timeout=15)
            except Exception:
                continue
            fc_list = ((resp or {}).get(ent) or {}).get("forecast") or []
            if fc_list:
                break
        if fc_list:
            self._weather_fc[ent] = (now, fc_list)
        # the daily forecast as well: the 7-day outlook fills days beyond the hourly list with it
        try:
            resp = await asyncio.wait_for(self.hass.services.async_call(
                "weather", "get_forecasts", {"entity_id": ent, "type": "daily"},
                blocking=True, return_response=True), timeout=15)
            daily = ((resp or {}).get(ent) or {}).get("forecast") or []
            if daily:
                self._weather_daily[ent] = (now, daily)
        except Exception:
            pass
    async def async_scan_appliances(self, days=7):
        """Appliance learning scan (AppDaemon mpc_appliances.scan) on the recorder's 5-minute history:
        candidate appliances, room temperatures and the fan stand over ``days`` days."""
        st = self._appl()
        cfg = effective_config(self.entry)
        snap = list(self.hass.states.async_all())
        ex = cfg.get("extras") or {}
        known = set(entity_list(cfg.get("internal_gains")))
        for k in ("hp_power", "ev", "battery_soc"):
            if cfg.get(k):
                known.add(cfg[k])
        cands = appl_mod.discover(snap, exclude=(cfg.get("appliance_exclude") or []), known=known)
        cands.update({k: tuple(v) for k, v in (cfg.get("appliances") or {}).items()} if isinstance(cfg.get("appliances"), dict) else {})
        st["appliances"] = {k: [v[0], v[1]] for k, v in cands.items()}
        rooms = self.house.get("rooms", [])
        room_ent = {}
        for r in rooms:
            e = r.get("climate") if r.get("controlled") else next(
                (u.get("sensor") for u in self.house.get("uncontrolled", []) if u["id"] == r["id"]), None)
            if e:
                room_ent[r["id"]] = e
        fan_e = (ex.get("fan") or {}).get("entity")
        ids = sorted({v[0] for v in cands.values()} | set(room_ent.values()) | ({fan_e} if fan_e else set()))
        now = time.time()
        rows = await hist.async_fetch_week_rows(self.hass, ids, now - days * 86400, now)

        def _build():
            grid = np.arange((now - days * 86400) // appl_mod.STEP * appl_mod.STEP, now, appl_mod.STEP)
            def cur_t(r):
                v = (r[2] or {}).get("current_temperature") if (r[2] or {}).get("current_temperature") is not None else r[1]
                try:
                    v = float(v)
                except (TypeError, ValueError):
                    return np.nan
                return v if 5.0 <= v <= 40.0 else np.nan
            temps = {z: hist.series_from_rows(rows.get(e), grid, mapper=cur_t, max_age=6 * 3600)
                     for z, e in room_ent.items()}
            powers, kinds = {}, {}
            for name, (eid, kind) in cands.items():
                if kind == "switch":
                    m = lambda r: 1.0 if r[1] in ("on", "open") else (0.0 if r[1] in ("off", "closed") else np.nan)
                    powers[name] = hist.series_from_rows(rows.get(eid), grid, mapper=m, max_age=days * 86400)
                else:
                    powers[name] = hist.series_from_rows(rows.get(eid), grid, max_age=1800)
                kinds[name] = kind
            res = appl_mod.scan(grid, powers, temps, kinds)
            fb = {}
            if fan_e:
                fm = lambda r: 0.0 if r[1] == "off" else ((r[2] or {}).get("percentage") if (r[2] or {}).get("percentage") is not None else np.nan)
                fan = hist.series_from_rows(rows.get(fan_e), grid, mapper=fm, max_age=6 * 3600)
                fb = appl_mod.fan_bands(grid, temps, fan, (ex.get("fan") or {}).get("bands") or appl_mod.FAN_BANDS)
            n = int(np.sum(np.isfinite(np.vstack(list(temps.values()))).any(axis=0))) if temps else 0
            return res, fb, n

        res, fb, n = await self.hass.async_add_executor_job(_build)
        # keep what matters for proposals / accepted links (the full table is large)
        keep = {k: v for k, v in res.items()
                if v.get("delta_k") is not None and (abs(v.get("t") or 0) >= 2.0 or k in st["decisions"])}
        st.update({"results": keep, "fan_bands": fb, "n": n, "t": int(now), "checked": len(res),
                   "info": None if n >= 4 * appl_mod.MIN_ON else f"verzamelt ({n} metingen, analyse vanaf {4 * appl_mod.MIN_ON})"})
        st["n_hist"] = (st.get("n_hist") or [])[-191:] + [[int(now), n]]
        appl_mod.refresh_meta(st)
        prop = appl_mod.proposals(keep, st["decisions"])
        self.event(f"Apparatenscan: {len(cands)} apparaten, {len(res)} apparaat-kamer combinaties, "
                   f"{len(prop)} voorstellen, {len(fb)} kamers met ventilatorbanden")
        self._dirty = True
        await self.async_save_if_dirty()
        return {"appliances": len(cands), "checked": len(res), "proposals": len(prop)}
    async def async_compute_cycles(self, force=False):
        """Compressor cycles per day over the last week (cycles.py), at most every 6 h."""
        from moprecont import cycles as cyc_mod
        cfg = effective_config(self.entry)
        ent = cfg.get("hp_compressor")
        now = time.time()
        if not ent or (not force and now - float((self._act.get("cycles") or {}).get("t") or 0) < 6 * 3600):
            return None
        rows = await hist.async_fetch_rows(self.hass, [ent], now - 8 * 86400, now)
        st = self.hass.states.get(ent)
        unit = st.attributes.get("unit_of_measurement") if st is not None else None
        vals = []
        for t, v, _a in rows.get(ent) or []:
            try:
                vals.append((t, float(v)))
            except (TypeError, ValueError):
                vals.append((t, None))
        self._act["cycles"] = await self.hass.async_add_executor_job(
            cyc_mod.compute, vals, unit, self._act.get("mode_days") or {}, now)
        self._dirty = True
        return self._act["cycles"]
    async def appliance_command(self, data):
        """mpc_corr event: scan / accept / reject / reset."""
        cmd = (data or {}).get("cmd")
        if cmd == "scan":
            return await self.async_scan_appliances()
        txt = appl_mod.decide(self._appl(), cmd, data.get("appliance"), data.get("zone"))
        if txt:
            self.event(txt)
            self._dirty = True
            await self.async_save_if_dirty()
        return txt
    async def learn_command(self, cmd, days=None):
        """mpc_command learn_on / learn_off (AppDaemon on_command)."""
        now = time.time()
        if cmd == "learn_on":
            self._track["learn"] = learn_mod.start_session(days, now)
            d = self._track["learn"]["days"]
            self.event(f"Leermodus gestart voor {d:g} dagen" + ("" if self._mpc_active() else
                       " (werkt pas als MPC stuurt; in schaduwmodus wordt niets gevarieerd)"))
        elif cmd == "learn_off":
            rec = learn_mod.finish_session(self._track, "handmatig gestopt", now)
            if rec is None:
                return False
            self.event(f"Leermodus klaar (handmatig gestopt): {rec.get('steps') or 0} kwartieren gevarieerd, "
                       f"leerkosten € {rec.get('cost_eur') or 0:.2f}. Er volgt een fit.")
            self._refit_pending = "na leermodus"
        self._track["last_command"] = {"cmd": cmd, "t": int(now)}
        await self._save()
        return True
    async def async_save_if_dirty(self):
        """Persist track/params on the event loop after a run_cycle (thread-safe handoff)."""
        if self._dirty:
            self._dirty = False
            await self._save()
    async def _fit_dataset(self, cfg):
        """The AppDaemon fit dataset from a fresh 8-day week dataset (fitdata.build), or None."""
        import asyncio
        for _ in range(60):                  # a background week refresh is running: wait for it
            if not self._week_busy:
                break
            await asyncio.sleep(5)
        if time.time() - self._week_t > 900:
            await self.async_refresh_week(force=True)
        if self._week is None or time.time() - self._week_t > 2 * 3600:
            return None
        return await self.hass.async_add_executor_job(
            fitdata_mod.build, self._week, cfg, self.house, plan_mod.mc, dict(self._plant))
    async def run_fit(self, days=8, reason="nacht") -> dict:
        """Nightly fit (AppDaemon fit_model): heat pump, thermostat offsets, sun, building and
        emitters on the 8-day history; the new model replaces the current one only when it
        validates clearly better on the last 2 days. Persisted with the previous model (restore)."""
        mc = plan_mod.mc
        cfg = effective_config(self.entry)
        stamp = time.strftime("%Y-%m-%dT%H:%M")
        if getattr(self, "_fit_busy", False):
            return {"ok": False, "reason": "fit loopt al"}
        self._fit_busy = True
        try:
            data = await self._fit_dataset(cfg)
            if data is None:
                _LOGGER.warning("fit: geen bruikbaar weekdataset (recorder / buitentemperatuur)")
                self._track["fit_last"] = {"time": stamp, "reason": reason, "accepted": False,
                                           "error": "onvoldoende historie"}
                self.event(f"Refit ({reason}) mislukt: onvoldoende historie")
                await self._save()
                return {"ok": False, "reason": "onvoldoende historie"}
            _LOGGER.info("fit: %d kwartieren, beschikbaarheid %s, warmtebron %s", len(data["T_o"]),
                         {k: round(v, 2) for k, v in data["avail"].items()}, data.get("heat_source"))
            state = {"fitted": bool(self._track.get("fitted")), "mismatch": self._track.get("mismatch", 0)}
            res = await self.hass.async_add_executor_job(
                fitpipe_mod.run, mc, data, self._p, dict(self._plant), fitdata_mod.caps(cfg), cfg, state, reason)
            self._fit_apply(res, stamp)
            try:
                self.fit_wall_models()
            except Exception as err:
                _LOGGER.debug("wall-box fit: %r", err)
        finally:
            self._fit_busy = False
        if not res.get("ok"):
            await self._save()
            return {"ok": False, "reason": res.get("error")}
        price_model = await self._fit_price_model(cfg)
        if price_model:
            self._track["price_model"] = price_model
        await self._save({"fit": self.last_fit})
        return {"ok": True, "accepted": res["accepted"], "score": res["sc_new"], "price_model": bool(price_model)}
    async def restore_model(self) -> dict:
        """Go back to the model before the last accepted fit (AppDaemon command 'restore')."""
        mc = plan_mod.mc
        prev = getattr(self, "_prev_model", None)
        if not prev or not prev.get("params"):
            self.event("Herstel: geen vorig model bewaard")
            return {"ok": False, "reason": "geen vorig model"}
        cur = {"params": mc.params_to_json(self._p), "plant": fitpipe_mod.plant_to_json(self._plant),
               "fit": self.last_fit}
        self._p = mc.params_from_json(prev["params"])
        plant = fitpipe_mod.plant_from_json(prev.get("plant"), mc.DEFAULT_PLANT, mc.NC)
        if plant is not None:
            self._plant = plant
        self.last_fit = prev.get("fit")
        self._prev_model = cur                   # a second restore undoes the first
        self._est = None
        self.event("Vorig model hersteld")
        await self._save({"fit": self.last_fit} if self.last_fit else None)
        return {"ok": True}
    async def _fit_price_model(self, cfg, days=None):
        """Fit the ridge price model on hourly recorder history (price, wind, solcast, t_out).

        Returns the model dict, or None when there is too little history. Persisted in the track,
        used by _forecast_inputs to fill the price beyond the published day-ahead prices.
        """
        days = int(days or price_mod.PRICE_DEFAULTS["train_days"])
        pc = dict(price_mod.PRICE_DEFAULTS)
        pm = cfg.get("price_model") or {}
        pc.update({k: v for k, v in pm.items() if k in pc})
        end = int(time.time() // 3600 * 3600)
        grid = np.arange(end - days * 86400, end, 3600.0)
        ents = {"price": (cfg.get("price_model") or {}).get("actual") or cfg.get("price"),
                "wind": pm.get("wind"), "sun": cfg.get("solcast_now"), "temp": cfg.get("t_out")}
        rows = await hist.async_fetch_rows(self.hass, [e for e in ents.values() if e],
                                           grid[0], grid[-1] + 3600)
        if not rows:
            return None
        def series(key, default):
            ent = ents.get(key)
            if not ent or ent not in rows:
                return np.full(len(grid), default)
            return hist.series_from_rows(rows[ent], grid, max_age=7200.0)
        y = series("price", np.nan)
        wind = series("wind", np.nan)
        sun = series("sun", 0.0) / 1000.0
        temp = series("temp", np.nan)
        return price_mod.fit_price_model(grid, y, wind, sun, temp,
                                         ridge=float(pc["ridge"]), min_hours=int(pc["min_train_hours"]))
