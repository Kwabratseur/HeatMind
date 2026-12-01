"""HA-native shadow engine (fase 3): live states -> forecast inputs -> vendored MPC core.

Keeps the Kalman estimator and the fitted building params (HA Store) alive between cycles.
Shadow by default: it never writes to climate/number entities — actuator writes happen only
when the marker switch is on (actuators.async_apply_plan, called from the coordinator).
The AppDaemon app remains the fallback: its hacs_marker puts it in shadow exactly when this
integration takes over (docs/HACS.md §1).
"""
import time

import numpy as np
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from . import forecast as fc
from . import history as hist
from . import learn as learn_mod
from . import plan as plan_mod
from . import trust as trust_mod
from .const import DOMAIN
from .house import build_house, effective_config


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

    async def _save(self, extra=None):
        from .core import mpc_core as mc
        d = {"track": self._track}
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
            return summary
        except Exception as err:
            return {"optimised": False, "error": repr(err), "t_out": t_out, "price": price}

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
            return {"ok": False, "reason": "onvoldoende buitendata"}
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
