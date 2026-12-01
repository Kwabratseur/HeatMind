"""HA-native shadow engine (fase 3): live states -> forecast inputs -> vendored MPC core.

Keeps the Kalman estimator and the fitted building params (HA Store) alive between cycles.
Shadow by default: it never writes to climate/number entities — actuator writes happen only
when the marker switch is on (actuators.async_apply_plan, called from the coordinator).
The AppDaemon app remains the fallback: its hacs_marker puts it in shadow exactly when this
integration takes over (docs/HACS.md §1).
"""
import logging
import time

import numpy as np
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from . import blinds as blinds_mod
from . import cooling as cool_mod
from . import dhw as dhw_mod
from . import ev as ev_mod
from . import fan as fan_mod
from . import forecast as fc
from . import history as hist
from . import learn as learn_mod
from . import plan as plan_mod
from . import trust as trust_mod
from .const import DOMAIN
from .house import build_house, effective_config

_LOGGER = logging.getLogger(__name__)


def _numv(v):
    if v is None:
        return None
    try:
        f = float(v)
        return f if np.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _num(state):
    return None if state is None else _numv(state.state)


class ShadowEngine:
    """One MPC cycle per coordinator update; fit on demand / nightly via run_fit()."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        cfg = effective_config(entry)
        self.house = build_house(cfg)
        house = cfg.get("house") or {}
        self.floor_envelope = float(house.get("floor_envelope", 3.0))
        self.calibration = float(house.get("calibration", 1.0))
        self.cfg = cfg
        # configure the vendored core now: _forecast_inputs sizes Iz with mc.NZ, so the
        # topology must be set before the first run_cycle (not only inside run_shadow_plan)
        self._p, self._plant = plan_mod.build_model(self.house, self.floor_envelope, self.calibration)
        self._est = None
        self.store = Store(hass, 1, f"{DOMAIN}_{entry.entry_id}")
        self.last_fit = None
        self._track = {"rmse_1h": [], "rmse_1h_n": 0, "holds": {}, "probes": {}, "fitted": False}
        self._dirty = False  # set from the executor thread; saved on the event loop (see coordinator)
        # persisted actuator state for the extras (fan/blinds/cooling/DHW): overrides, hysteresis,
        # season bookkeeping, comfort floor, write throttles
        self._act = {"fan_override": 0.0, "fan_guard_until": 0.0, "fan_E": None,
                     "blind_override": 0.0, "blind_last_move": 0.0,
                     "cool_summer": False, "cool_pending": None, "cool_daily": {},
                     "cool_valves": {}, "cool_running": False, "cool_on_t": 0.0,
                     "cool_off_t": 0.0, "cool_swaps": {},
                     "dhw_comfort_until": 0.0, "dhw_last_write": 0.0, "tank_hist": []}

    async def async_load(self):
        """Load fitted params + trust track from storage (once per setup)."""
        d = await self.store.async_load()
        if d and d.get("params"):
            from .core import mpc_core as mc
            self._p = mc.params_from_json(d["params"])
            self._est = None          # rebuild the estimator on the fitted params
            self.last_fit = d.get("fit")
        if d and d.get("track"):
            self._track.update(d["track"])
        if d and d.get("act"):
            self._act.update(d["act"])

    async def _save(self, extra=None):
        from .core import mpc_core as mc
        d = {"track": self._track, "act": self._act}
        if self._p is not None:
            d["params"] = mc.params_to_json(self._p)
        if self.last_fit:
            d["fit"] = self.last_fit
        if extra:
            d.update(extra)
        await self.store.async_save(d)

    def _zone_readings(self):
        temps, names = [], []
        for room in self.house["rooms"]:
            names.append(room["name"])
            t = None
            ent = room.get("climate") if room.get("controlled") else None
            st = self.hass.states.get(ent) if ent else None
            if st is not None:
                t = _numv(st.attributes.get("current_temperature"))
            if t is None:
                sensor = room.get("sensor") or next(
                    (u["sensor"] for u in self.house["uncontrolled"] if u["id"] == room["id"]), None)
                st = self.hass.states.get(sensor) if sensor else None
                t = _num(st) if st is not None else None
            temps.append(t if t is not None else 20.0)
        sps = []
        for z in self.house["zones"]:
            st = self.hass.states.get(z.get("climate")) if z.get("climate") else None
            sp = st.attributes.get("temperature") if st is not None else None
            v = _numv(sp)
            sps.append(v if v is not None else 21.0)
        return temps, sps, names

    def _forecast_inputs(self, n):
        """Per-step inputs from weather/price/solcast entity attributes (constants on failure)."""
        cfg = self.cfg
        now = time.time()
        grid = np.arange(now, now + n * plan_mod.mc.DT, plan_mod.mc.DT, dtype=float)
        t_out_ent = cfg.get("t_out")
        wst = self.hass.states.get(t_out_ent) if t_out_ent else None
        weather_ent = cfg.get("weather") or (t_out_ent if (t_out_ent or "").startswith("weather.") else None)
        wst_fc = self.hass.states.get(weather_ent) if weather_ent else None
        t_out_series = fc.weather_to_t_out(wst_fc.attributes if wst_fc else (wst.attributes if wst else {}), grid)
        pst = self.hass.states.get(cfg.get("price")) if cfg.get("price") else None
        price_series = fc.price_to_series(pst.attributes if pst else {}, grid, default=0.30)
        sst = self.hass.states.get(cfg.get("solcast_now")) if cfg.get("solcast_now") else None
        solar_series = fc.solcast_to_solar(sst.attributes if sst else {}, grid, default=0.0)
        return fc.make_forecast_inputs(grid, t_out_series, price_series, solar_series), grid

    def run_cycle(self) -> dict:
        """One shadow cycle. Never raises — a failed plan degrades to diagnostics only."""
        cfg = effective_config(self.entry)
        t_out = _num(self.hass.states.get(cfg.get("t_out"))) or 10.0
        price = _num(self.hass.states.get(cfg.get("price"))) or 0.30
        temps, sps, names = self._zone_readings()
        try:
            n = int(24 * plan_mod.STEPS_PER_H)
            inp, grid = self._forecast_inputs(n)
            out = plan_mod.run_shadow_plan(self.house, self.floor_envelope, self.calibration,
                                           temps, sps, t_out, t_out + 5.0, price=price,
                                           horizon_h=24, est=self._est, p=self._p,
                                           plant=self._plant, inp=inp, grid=grid)
            self._est, self._p, self._plant = out["est"], out["p"], out["plant"]
            summary = plan_mod.plan_summary(out, names)
            summary.update({"t_out": t_out, "price": price,
                            "measured": {nm: (round(t, 2) if t is not None else None) for nm, t in zip(names, temps)},
                            "setpoints": {z["name"]: (round(s, 2) if s is not None else None) for z, s in zip(self.house["zones"], sps)},
                            "fit": self.last_fit})
            self._update_trust(out, temps, sps, names, cfg, summary)
            summary["extras"] = self._extras(cfg, inp, grid, temps, sps)
            self._dirty = True
            return summary
        except Exception as err:
            return {"optimised": False, "error": repr(err), "t_out": t_out, "price": price}

    def _snum(self, entity, attr=None):
        st = self.hass.states.get(entity) if entity else None
        if st is None:
            return None
        return _numv(st.attributes.get(attr)) if attr else _num(st)

    def _sstate(self, entity):
        st = self.hass.states.get(entity) if entity else None
        return None if st is None else st.state

    def _extras(self, cfg, inp, grid, temps, sps):
        """Fan/blinds/cooling/DHW/EV decisions for this cycle (parity with the AppDaemon app).

        Pure decision cores live in fan.py / blinds.py / cooling.py / dhw.py / ev.py; this
        method only feeds live HA readings in and keeps the actuator state in self._act.
        Writes happen in actuators.py, gated by the marker switch.
        """
        import datetime as _dt
        ex = cfg.get("extras") or {}
        out = {}
        now = time.time()
        act = self._act
        zone_ids = [z["id"] for z in self.house["zones"]]

        fcfg = fan_mod.merge_fan(ex.get("fan"))
        if fcfg:
            cur = self._snum(fcfg["entity"], "percentage")
            if self._sstate(fcfg["entity"]) == "off":
                cur = 0.0
            toggle_on = not fcfg.get("toggle") or self._sstate(fcfg["toggle"]) == "on"
            lvl, why = fan_mod.fan_decision(
                fcfg, now=now, cur=cur, demand=self._snum(fcfg.get("demand")),
                rh=self._snum(fcfg.get("rh_guard")),
                co2_vals=[self._snum(e) for e in fcfg.get("co2_guard") or []],
                E=act.get("fan_E"), override_until=act.get("fan_override", 0.0),
                active=toggle_on)
            if lvl == 100.0 and why and why != "handmatig gewijzigd":
                act["fan_guard_until"] = now + 1800
            out["fan"] = {"level": lvl, "reason": why, "current": cur, "toggle_on": toggle_on}

        bcfg = blinds_mod.merge_blinds(ex.get("blinds"))
        if bcfg:
            day = bool(blinds_mod.daylight([now], lat=float(ex.get("latitude") or 52.2),
                                           lon=float(ex.get("longitude") or 6.9))[0])
            t_o_raw = (inp or {}).get("T_o")
            t_o = np.asarray(t_o_raw if t_o_raw is not None else [10.0], float)
            today = _dt.date.fromtimestamp(now)
            dates = [_dt.date.fromtimestamp(float(t)) for t in np.asarray(grid, float)]
            tmax = max([float(v) for d, v in zip(dates, t_o) if d == today] or [None])
            cur = self._snum(bcfg["entity"], "current_position")
            toggle_on = not bcfg.get("toggle") or self._sstate(bcfg["toggle"]) == "on"
            pos, fixed, why = blinds_mod.blind_decision(
                bcfg, now=now, day=day, tmax_today=tmax, cur=cur,
                override_until=act.get("blind_override", 0.0),
                last_move=act.get("blind_last_move", 0.0), active=toggle_on)
            if pos is not None and not fixed:
                act["blind_last_move"] = now
            out["blinds"] = {"position": pos, "fixed": fixed, "reason": why, "current": cur,
                             "day": day, "tmax_today": tmax}

        ccfg = cool_mod.merge_cooling(ex.get("cooling"))
        if ccfg:
            t_out = self._snum(cfg.get("t_out"))
            if t_out is not None:
                key = _dt.date.fromtimestamp(now).isoformat()
                daily = act.setdefault("cool_daily", {})
                day = daily.setdefault(key, [0.0, 0])
                day[0] += float(t_out)
                day[1] += 1
                for k in sorted(daily)[:-10]:
                    daily.pop(k, None)
            summer, pending, trm = cool_mod.season_update(
                act.get("cool_daily") or {}, now, ccfg,
                summer=bool(act.get("cool_summer")), pending=act.get("cool_pending"))
            act["cool_summer"], act["cool_pending"] = summer, pending
            dp = cool_mod.dew_point(self._snum(ccfg.get("t_indoor")), self._snum(ccfg.get("rh_indoor")))
            ccfg["_summer"] = summer
            ccfg["_zone_ids"] = zone_ids
            dec = cool_mod.cooling_decision(
                ccfg, now=now, Tz=list(temps[:len(zone_ids)]),
                upper=[float(s) + 1.0 for s in sps], dp=dp,
                sub_dew=self._sstate(ccfg.get("sub_dew_helper")) == "on",
                valves=act.get("cool_valves"), running=bool(act.get("cool_running")),
                on_t=act.get("cool_on_t", 0.0), off_t=act.get("cool_off_t", 0.0),
                swaps=act.get("cool_swaps"), sp_base=list(sps),
                cv_mode=self._sstate(ccfg.get("cv_modus")) or "auto")
            act["cool_valves"] = dec["valves"]
            act["cool_running"] = dec["running"]
            act["cool_swaps"] = dec["swaps"]
            act["cool_on_t"] = dec.get("on_t", 0.0)
            act["cool_off_t"] = dec.get("off_t", 0.0)
            out["cooling"] = {k: dec[k] for k in ("active", "hvac", "running", "supply", "blocked",
                                                  "valves", "setpoints", "reason")}
            out["cooling"].update({"summer": summer, "trm": trm, "dp": None if dp is None else round(dp, 1)})

        bcfg2 = dhw_mod.merge_dhw(ex.get("boiler"))
        if bcfg2:
            tank = self._snum(bcfg2.get("tank"))
            hist = act.setdefault("tank_hist", [])
            hist.append((now, tank))
            cutoff = now - float(bcfg2["comfort_watch_h"]) * 3600 - 900
            act["tank_hist"] = [h for h in hist if h[0] >= cutoff and h[1] is not None]
            until, drop = dhw_mod.comfort_until(
                [h[0] for h in act["tank_hist"]], [h[1] for h in act["tank_hist"]],
                bcfg2, now, act.get("dhw_comfort_until", 0.0))
            act["dhw_comfort_until"] = until
            price_series = (inp or {}).get("price")
            if price_series is None:
                price_series = np.full(len(grid), self._snum(cfg.get("price")) or 0.30)
            plan = dhw_mod.boiler_plan(grid, price_series, bcfg2, until)
            cur = self._snum(bcfg2["entity"])
            sp, why, allowed = dhw_mod.boiler_write(
                plan, bcfg2, now=now, last_write=act.get("dhw_last_write", 0.0),
                comfort_until_ts=until, cur=cur)
            if allowed and sp is not None:
                act["dhw_last_write"] = now
            out["boiler"] = {"sp": sp, "reason": why, "allowed": allowed, "current": cur,
                             "tank": tank, "comfort_until": until, "drop": drop,
                             "plan": [{"t": int(t), "sp": s, "rank": r} for t, s, r in plan[:8]]}

        evcfg = ex.get("ev") or {}
        ev_ent = evcfg.get("plan") or evcfg.get("entity")
        if ev_ent:
            st = self.hass.states.get(ev_ent)
            arr = ev_mod.ev_plan(st.attributes.get("forecast") if st else None, grid)
            now_w = None if not len(arr) or not np.isfinite(arr[0]) else round(float(arr[0]), 0)
            out["ev"] = {"now_w": now_w,
                         "plan": [{"t": int(grid[i]), "w": None if not np.isfinite(arr[i]) else round(float(arr[i]), 0)}
                                  for i in range(0, min(len(arr), 96), 4)]}
        return out

    def _update_trust(self, out, temps, sps, names, cfg, summary):
        """Prediction-error tracking, authority (trust gating), fallback safety-net, learn probe."""
        now = time.time()
        track = self._track
        zone_ids = [z["id"] for z in self.house["zones"]]
        # 1 h prediction error: compare last cycle's +1 h prediction with the measurement now
        lp = track.get("last_pred")
        if lp and now - lp["t"] >= 3600:
            err = [m - p for m, p in zip(temps[:len(lp["pred"])], lp["pred"])]
            have = [e for e, r in zip(err, lp["rmse"]) if r is not None]
            r1 = list(track.get("rmse_1h") or [None] * len(zone_ids))
            for z, e in enumerate(err[:len(r1)]):
                r1[z] = abs(e)
            track["rmse_1h"] = r1
            track["rmse_1h_n"] = track.get("rmse_1h_n", 0) + 1
            vals = [v for v in r1 if v is not None]
            track["rmse_1h_mean"] = float(np.mean(vals)) if vals else None
            track["cold"] = [max(0.0, (sps[i] if i < len(sps) else 21.0) - temps[i]) for i in range(len(zone_ids))]
        res = out["plan"].get("res", {})
        if res.get("T") is not None and len(res["T"]) > 4:
            track["last_pred"] = {"t": now, "pred": [float(v) for v in res["T"][4][:len(zone_ids)]],
                                  "rmse": track.get("rmse_1h")}
        auth = trust_mod.authority(track, zone_ids, now, cfg)
        track["alpha"] = [float(a) for a in auth["alpha"]]
        track["alpha_mean"] = float(np.mean(auth["alpha"]))
        bad = track.get("rmse_1h_mean") is not None and track.get("rmse_1h_n", 0) >= 8 and \
            track["rmse_1h_mean"] > float(cfg.get("fallback_rmse", 1.5))
        track["bad_cycles"] = (track.get("bad_cycles", 0) + 1) if bad else 0
        reason = trust_mod.safety_hard(track, cfg, track.get("bad_cycles", 0))
        summary["fallback"] = reason
        summary["trust"] = {"alpha": [round(float(a), 2) for a in auth["alpha"]], "g": round(auth["g"], 2),
                            "rmse_1h_mean": track.get("rmse_1h_mean"), "quality": auth["quality"],
                            "held": [zone_ids[i] for i in np.where(auth["held"])[0]]}
        # blend the plan towards the current setpoints by g*alpha (trust gating)
        zones = summary.get("zones", {})
        if zones and not reason:
            for i, (nm, info) in enumerate(zones.items()):
                if i < len(sps) and info.get("sp_now") is not None:
                    a = auth["g"] * float(auth["alpha"][i])
                    info["sp_now"] = round(sps[i] + (info["sp_now"] - sps[i]) * a, 2)
        # learn_auto probe: excite one zone slightly when trust is high
        probe = learn_mod.decide_probe(now, track, zone_ids, cfg)
        if probe and not reason:
            z, delta = probe
            learn_mod.register_probe(track, now, cfg)
            if z < len(zones):
                nm = list(zones)[z]
                if zones[nm].get("sp_now") is not None:
                    zones[nm]["sp_now"] = round(zones[nm]["sp_now"] + delta, 2)
            summary["probe"] = {"zone": zone_ids[z], "delta_k": delta}
        # never call hass.async_create_task from here: run_cycle runs in an executor thread
        self._dirty = True

    async def async_save_if_dirty(self):
        """Persist track/params on the event loop after a run_cycle (thread-safe handoff)."""
        if self._dirty:
            self._dirty = False
            await self._save()

    async def run_fit(self, days=8) -> dict:
        """Fit the building model on recorder history (mc.fit_building) and persist it."""
        from .core import mpc_core as mc
        cfg = effective_config(self.entry)
        data = await hist.async_fetch_fit_data(self.hass, cfg, self.house, days=days)
        if data is None:
            _LOGGER.warning("fit: onvoldoende buitendata (t_out/tz leeg uit recorder)")
            return {"ok": False, "reason": "onvoldoende buitendata"}
        _LOGGER.info("fit: %d dagen grid, T_o %d/%d samples, Tz kolommen %d",
                     days, int(np.isfinite(data["T_o"]).sum()), len(data["T_o"]), data["Tz"].shape[1])
        try:
            p_new, sc = mc.fit_building(data, p_init=self._p)
        except ValueError as err:
            return {"ok": False, "reason": str(err)}
        self._p = p_new
        self._est = None
        self.last_fit = {"time": time.strftime("%Y-%m-%dT%H:%M"), "score": sc}
        self._track["fitted"] = True
        self._track["fit_val"] = sc
        await self._save({"fit": self.last_fit})
        return {"ok": True, "score": sc}
