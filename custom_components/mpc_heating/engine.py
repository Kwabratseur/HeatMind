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
from . import plan as plan_mod
from .const import DOMAIN
from .house import build_house, effective_config


def _num(state) -> float | None:
    if state is None:
        return None
    try:
        v = float(state.state)
        return v if np.isfinite(v) else None
    except (TypeError, ValueError):
        return None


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
        self._est = None
        self._p = None
        self._plant = None
        self.store = Store(hass, 1, f"{DOMAIN}_{entry.entry_id}")
        self.last_fit = None

    async def async_load(self):
        """Load fitted params from storage (once per setup)."""
        d = await self.store.async_load()
        if d and d.get("params"):
            from .core import mpc_core as mc
            self._p = mc.params_from_json(d["params"])
            self._est = None          # rebuild the estimator on the fitted params
            self.last_fit = d.get("fit")

    def _zone_readings(self):
        temps, names = [], []
        for room in self.house["rooms"]:
            names.append(room["name"])
            ent = room.get("climate") if room.get("controlled") else None
            st = self.hass.states.get(ent) if ent else None
            if st is None and not room.get("controlled"):
                sensor = next((u["sensor"] for u in self.house["uncontrolled"] if u["id"] == room["id"]), None)
                st = self.hass.states.get(sensor) if sensor else None
            temps.append(_num(st) if st is not None else 20.0)
        sps = []
        for z in self.house["zones"]:
            st = self.hass.states.get(z.get("climate")) if z.get("climate") else None
            sp = st.attributes.get("temperature") if st is not None else None
            sps.append(float(sp) if sp is not None else 21.0)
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
                            "measured": {nm: round(t, 2) for nm, t in zip(names, temps)},
                            "setpoints": {z["name"]: round(s, 2) for z, s in zip(self.house["zones"], sps)},
                            "fit": self.last_fit})
            return summary
        except Exception as err:
            return {"optimised": False, "error": repr(err), "t_out": t_out, "price": price}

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
        await self.store.async_save({"params": mc.params_to_json(p_new), "fit": self.last_fit})
        return {"ok": True, "score": sc}
