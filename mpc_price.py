"""Electricity price predictor for the hours beyond the published day-ahead prices.

Day-ahead prices are known until the end of today, or tomorrow after about 13:00. Beyond that the engine used
to repeat yesterday. This mixin learns how the all-in price relates to things that are forecast further ahead:

    price ≈ hour-of-day profile (weekday and weekend) + a·wind + b·wind² + c·sun + d·T_out

- wind: local wind speed (km/h); with more wind in the Netherlands there is more wind power and the price drops;
- sun: Solcast PV of our own panels (kW), a proxy for solar power in the country (midday price dip);
- T_out: colder means more demand;
- weekday/weekend: a separate hour profile, because demand is lower at weekends.

It is a ridge regression on the last ``train_days`` of hourly data (refitted with the nightly fit). The spread
comes from the residuals and grows with the lead time. Where a forecast input is missing (wind beyond the weather
forecast), its training mean is used, so that day falls back on the hour profile.

The prediction is in the all-in price of ``actual``. The engine plans on the marginal (shadow) price. So beyond the
known part the prediction is shifted by the mean difference between the two over the last known 24 hours.
"""
import math
import time
from datetime import datetime

import numpy as np

import mpc_core as mc
from mpc_actuators import mc_float, _merge

DT = mc.DT
H = 3600.0

PRICE_DEFAULTS = {
    "actual": "sensor.mpc_energy_prices",   # all-in price per hour (EUR/kWh), history; created by configuration_mpc.yaml
    "prices_entity": "sensor.mpc_energy_prices",   # published day-ahead prices (attribute 'prices'), see configuration_mpc.yaml
    "wind": "sensor.wind_speed",                                         # local wind speed (km/h), history
    "train_days": 21,                   # days of history (limited by what the recorder keeps)
    "ridge": 2.0,                       # regularisation
    "flat_tail_h": 6,                   # a forecast that stays exactly flat this long is a fill, not a price
}


class PriceMixin:
    """Price prediction from wind, sun, temperature, hour and weekday (see the module docstring)."""

    def price_cfg(self):
        """Settings: PRICE_DEFAULTS merged with ``price_model`` from apps.yaml."""
        if not hasattr(self, "_price_cfg"):
            user = (self.args.get("price_model") if hasattr(self, "args") else None) or {}
            self._price_cfg = _merge(PRICE_DEFAULTS, user)
        return self._price_cfg

    @staticmethod
    def _price_features(ts, wind, sun_kw, temp):
        """Design matrix: 24 hour columns per day type (weekday / weekend) + wind, wind², sun, temperature."""
        lt = [datetime.fromtimestamp(t) for t in ts]
        hour = np.array([x.hour for x in lt])
        wkend = np.array([x.weekday() >= 5 for x in lt])
        n = len(ts)
        X = np.zeros((n, 48 + 4))
        X[np.arange(n), hour + 24 * wkend] = 1.0
        X[:, 48] = wind / 10.0
        X[:, 49] = (wind / 10.0) ** 2
        X[:, 50] = sun_kw
        X[:, 51] = temp / 10.0
        return X

    def fit_price_model(self):
        """Fit the ridge regression on hourly history. Stores the result in ``st['price_model']``."""
        pc = self.price_cfg()
        c = self.cfg
        end = math.floor(time.time() / H) * H
        g = np.arange(end - pc["train_days"] * 86400, end, H)
        y = self.series(pc["actual"], g, dt=H)
        wind = self.series(pc["wind"], g, dt=H) if pc.get("wind") else np.full(len(g), np.nan)
        sun = self.series(c["solcast_now"], g, dt=H) / 1000.0 if c.get("solcast_now") else np.zeros(len(g))
        temp = self.series(c["t_out"], g, dt=H)
        means = {"wind": float(np.nanmean(wind)) if np.isfinite(wind).any() else 10.0,
                 "sun": float(np.nanmean(sun)) if np.isfinite(sun).any() else 0.0,
                 "temp": float(np.nanmean(temp)) if np.isfinite(temp).any() else 8.0}
        wind = np.where(np.isfinite(wind), wind, means["wind"])
        sun = np.where(np.isfinite(sun), sun, 0.0)
        temp = np.where(np.isfinite(temp), temp, means["temp"])
        ok = np.isfinite(y)
        if ok.sum() < 72:
            self.st["price_model"] = {"t": int(time.time()), "error": f"te weinig prijshistorie ({int(ok.sum())} uur)"}
            return None
        X = self._price_features(g[ok], wind[ok], sun[ok], temp[ok])
        yy = y[ok]
        lam = pc["ridge"] * np.eye(X.shape[1])
        lam[:48, :48] *= 0.1                               # hour profile: little shrinkage
        coef = np.linalg.solve(X.T @ X + lam, X.T @ yy)
        res = yy - X @ coef
        r2 = 1 - float(np.var(res)) / max(float(np.var(yy)), 1e-9)
        # the same hour profile without the weather terms, to see what wind/sun/temperature add
        X0 = X[:, :48]
        c0 = np.linalg.solve(X0.T @ X0 + 0.1 * pc["ridge"] * np.eye(48), X0.T @ yy)
        r2_hour = 1 - float(np.var(yy - X0 @ c0)) / max(float(np.var(yy)), 1e-9)
        m = {"t": int(time.time()), "coef": [round(float(v), 5) for v in coef], "means": means,
             "sigma": round(float(np.std(res)), 4), "n": int(ok.sum()), "r2": round(r2, 3), "r2_hour_only": round(r2_hour, 3),
             "wind_eur_per_10kmh": round(float(coef[48] + 2 * coef[49] * means["wind"] / 10.0), 4),
             "sun_eur_per_kw": round(float(coef[50]), 4), "temp_eur_per_10k": round(float(coef[51]), 4),
             "y_mean": round(float(np.mean(yy)), 4)}
        self.st["price_model"] = m
        return m

    def wind_forecast(self, grid):
        """Wind speed (km/h) per step from the hourly weather forecast, then the daily forecast; NaN beyond."""
        c = self.cfg
        pts = []
        for f in (self.get_state(c["weather_forecast"], attribute="forecast") or []):
            t = mc_float(_ts(f.get("datetime")), None)
            v = mc_float(f.get("wind_speed"), None)
            if t is not None and v is not None:
                pts.append((t, v))
        last = max((p[0] for p in pts), default=None)
        for f in (self.get_state(c["weather_forecast"], attribute="daily") or []):
            t = _ts(f.get("datetime"))
            v = mc_float(f.get("wind_speed"), None)
            if t is None or v is None:
                continue
            day0 = datetime.fromtimestamp(t).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
            for h in range(24):
                th = day0 + h * H
                if last is None or th > last:
                    pts.append((th, v))
        if not pts:
            return np.full(len(grid), np.nan)
        pts.sort()
        T = mc.interp_forecast(pts, grid)
        T = np.where(grid > pts[-1][0] + H, np.nan, T)
        return T

    def market_points(self):
        """Published day-ahead prices [(epoch_s, EUR/kWh)] from ``prices_entity`` (EnergyZero, today and, after
        about 15:00, tomorrow), or [] when that sensor is missing."""
        ent = self.price_cfg().get("prices_entity")
        rows = (self.get_state(ent, attribute="prices") or []) if ent else []
        out = []
        for r in rows:
            try:
                t, v = (r[0], r[1]) if isinstance(r, (list, tuple)) else (r.get("start") or r.get("timestamp"), r.get("price"))
                t, v = _ts(t), float(v)
            except (TypeError, ValueError, AttributeError, IndexError):
                continue
            if t is not None:
                out.append((t, v))
        self.market_until = (max(t for t, _ in out) + H) if out else None
        return sorted(out)

    def price_known_until(self, base_pts):
        """End of the published prices: the end of the EnergyZero list when there is one; otherwise, in the
        planner's forecast, a tail that stays exactly flat for ``flat_tail_h`` hours or more is a fill."""
        if getattr(self, "market_until", None) and base_pts and abs(base_pts[-1][0] + H - self.market_until) < 1:
            return self.market_until
        if not base_pts:
            return time.time()
        ts = [p[0] for p in base_pts]
        vs = [p[1] for p in base_pts]
        last_change = ts[0]
        for i in range(1, len(vs)):
            if abs(vs[i] - vs[i - 1]) > 1e-9:
                last_change = ts[i]
        if ts[-1] - last_change >= self.price_cfg()["flat_tail_h"] * H:
            return last_change + H
        return ts[-1] + H

    def price_predict(self, grid):
        """(p50, sigma) per step from the fitted model, or (None, None) without a model."""
        m = self.st.get("price_model") or {}
        if not m.get("coef"):
            return None, None
        means = m["means"]
        wind = self.wind_forecast(grid)
        wind = np.where(np.isfinite(wind), wind, means["wind"])
        try:
            S50 = self.solar_long(grid)[0] / 1000.0
        except Exception:
            S50 = np.zeros(len(grid))
        try:
            T_o = self.outdoor_long(grid)[0]
        except Exception:
            T_o = np.full(len(grid), means["temp"])
        X = self._price_features(grid + DT / 2, wind, S50, T_o)
        p50 = X @ np.asarray(m["coef"], float)
        lead_d = (grid - grid[0]) / 86400.0
        sigma = m["sigma"] * (1.0 + 0.08 * lead_d)
        return p50, sigma

    def price_fill(self, grid, price, base_pts=None):
        """Replace the price beyond the published day-ahead prices by the prediction.

        Args:
            grid: Interval starts (epoch s).
            price: Price per step as the planner has it (known part + its own fill).
            base_pts: The planner's raw forecast points [(t, value)], to find where the published prices end.

        Returns:
            (price, p10, p90, known mask). Without a model the input comes back unchanged with an empty band.
        """
        price = np.asarray(price, float).copy()
        known_until = self.price_known_until(base_pts or [])
        known = grid < known_until
        p50, sigma = self.price_predict(grid)
        if p50 is None:
            return price, price.copy(), price.copy(), known
        # level: the planner's price (marginal) versus the all-in prediction over the last known 24 h
        k_last = np.where(known)[0]
        off = 0.0
        if len(k_last):
            sel = k_last[-96:]
            off = float(np.clip(np.mean(price[sel] - p50[sel]), -0.15, 0.15))
        pred = p50 + off
        out = np.where(known, price, pred)
        p10 = np.where(known, price, pred - 1.28 * sigma)
        p90 = np.where(known, price, pred + 1.28 * sigma)
        self.price_info = {"known_until": int(known_until), "offset": round(off, 4)}
        return out, p10, p90, known


def _ts(s):
    """Epoch seconds from an ISO string (or a datetime), or None."""
    if s is None:
        return None
    if hasattr(s, "timestamp"):
        return s.timestamp()
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


# ----------------------------------------------------------------------------- boiler (tap water) setpoint
DHW_DEFAULTS = {
    "entity": "number.heat_pump_hot_water_temperature",   # boiler setpoint of the heat pump (placeholder; null = advice only)
    "toggle": "input_boolean.mpc_boiler_actief",   # on (and MPC active) = MPC writes the setpoint; off = advice only
    "min": 45.0, "max": 60.0,
    "tank": "sensor.heat_pump_water_tank_temperature",   # tank temperature: a shower makes it drop
    # comfort floor after a big tap-water draw: the setpoint stays at least comfort_floor_c until
    # comfort_after_h hours after the draw, whatever the prices do (higher is always allowed)
    "comfort_floor_c": 50.0,
    "comfort_after_h": 2.0,
    "comfort_drop_k": 10.0,              # tank drop (K) within comfort_watch_h that counts as a big draw
    "comfort_watch_h": 1.0,              # look back this many hours for the drop
    # share of the coming hours that is cheaper than now -> setpoint (cheapest hours: load the boiler hot)
    "bands": [[0.15, 60.0], [0.35, 55.0], [0.65, 50.0], [0.85, 47.0], [1.01, 45.0]],
    "very_cheap": 0.05,                 # €/kWh (all-in): at or below this always the maximum
    "window_h": 24,                     # compare with the coming 24 hours (at least 12 known or predicted)
    "min_move_minutes": 60,             # write at most once per this many minutes
    "fixed_costs": "input_number.fixed_costs_energy",   # for the old formula, shown for comparison
}


class BoilerMixin:
    """Price-aware boiler setpoint: load the boiler hot in the cheapest hours of the coming day, keep it lower
    in the expensive ones.

    The heat pump loads the boiler as soon as it is about ``start_deficit`` (learned, ±1 K) below its setpoint, and
    stops space heating meanwhile. So raising the setpoint in a cheap hour starts a run right then, and lowering it in
    an expensive hour postpones the next run. The rank of the current price among the coming ``window_h`` hours
    (known day-ahead prices, then the price predictor) picks the setpoint from ``bands``. MPC's own plan already
    accounts for the lost heating time (:meth:`dhw_availability`).

    On top of the price bands sits a comfort floor (:meth:`dhw_comfort`): a shower drains the tank within minutes,
    so a tank drop of ``comfort_drop_k`` or more is a big tap-water draw, and for ``comfort_after_h`` hours after it
    the setpoint stays at least ``comfort_floor_c``. Cheap hours may still load hotter, but the next shower (almost)
    always finds the boiler warm enough, without a fixed evening window.

    The result is always published as ``sensor.mpc_dhw_setpoint`` (with the plan for the coming 24 h). MPC only
    writes it to the heat pump when ``input_boolean.mpc_boiler_actief`` is on and MPC is active; otherwise your own
    automation or template can use the sensor, with your formula as a fallback.
    """

    def dhw_cfg(self):
        """Settings: DHW_DEFAULTS merged with ``boiler`` from apps.yaml (``boiler: null`` switches it off)."""
        if not hasattr(self, "_dhw_cfg"):
            user = self.args.get("boiler", {}) if hasattr(self, "args") else {}
            self._dhw_cfg = None if user is None else _merge(DHW_DEFAULTS, user or {})
        return self._dhw_cfg

    def dhw_comfort(self, now=None):
        """Comfort floor after a big tap-water draw (shower): at least ``comfort_floor_c`` for ``comfort_after_h``.

        A shower drains the tank, so the tank temperature drops many degrees within minutes (normal noise and
        boiler loading stay far below ``comfort_drop_k``). When the tank drops that much within the last
        ``comfort_watch_h`` hours, the setpoint stays at least ``comfort_floor_c`` until ``comfort_after_h``
        hours after the draw, whatever the prices do: cheap hours may still load hotter, but the next shower
        (almost) always finds the boiler warm enough. The deadline survives a restart (self.st is persistent).

        Returns (until, drop): until = epoch s the floor applies until (0 when it does not), drop = K of the
        detected draw (0 when none). The result is cached for 10 minutes.
        """
        cfg = self.dhw_cfg()
        if not cfg or not cfg.get("tank"):
            return 0.0, 0.0
        now = time.time() if now is None else float(now)
        cache = getattr(self, "_dhw_comfort", None)
        if cache and abs(now - cache[0]) < 600:
            return cache[1], cache[2]
        until = float(self.st.get("dhw_comfort_until", 0) or 0)
        drop = 0.0
        try:
            watch = int(float(cfg["comfort_watch_h"]) * H)
            for step in (300, DT):        # 5-minute grid when the recorder has it, else 15-minute
                grid = np.arange(now - watch, now + step, step, dtype=float)
                tank = self.series(cfg["tank"], grid, dt=step)
                tank = np.where((tank >= 5.0) & (tank <= 95.0), tank, np.nan)   # sensor glitches out
                good = np.isfinite(tank)
                if good.sum() >= 6:
                    g, v = grid[good], tank[good]
                    # biggest peak-to-trough fall in the window, also when the tank later recovers above the peak
                    drops = np.maximum.accumulate(v) - v
                    j = int(np.argmax(drops))
                    drop = float(drops[j])
                    if drop >= float(cfg["comfort_drop_k"]):
                        until = max(until, float(g[j]) + step + float(cfg["comfort_after_h"]) * H)
                    break
        except Exception as err:
            self.log(f"dhw comfort check failed: {err!r}", level="WARNING")
        if until > float(self.st.get("dhw_comfort_until", 0) or 0):
            self.st["dhw_comfort_until"] = until
        if drop >= float(cfg["comfort_drop_k"]) and until > float(self.st.get("dhw_comfort_evt", 0) or 0) + 900:
            self.st["dhw_comfort_evt"] = until
            self.event(f"Tapwater: boiler houdt minimaal {float(cfg['comfort_floor_c']):.0f} °C aan tot "
                       f"{datetime.fromtimestamp(until).strftime('%H:%M')} "
                       f"(tank {drop:.0f} K onderuit door een groot verbruik)")
        self._dhw_comfort = (now, until, drop)
        return until, drop

    def dhw_plan(self, grid, price):
        """Boiler setpoint per hour for the coming 24 h from the price per 15-minute step.

        Returns:
            list of (epoch_s, setpoint, rank) per hour; rank = share of the following hours that is cheaper.
        """
        cfg = self.dhw_cfg()
        price = np.asarray(price, float)
        n_win = int(cfg["window_h"] * 4)
        out = []
        for k in range(0, min(len(grid), 96), 4):
            win = price[k:k + n_win]
            if len(win) < 48:
                break
            p = float(np.mean(price[k:k + 4]))
            rank = float(np.mean(win < p - 1e-6))
            sp = cfg["min"]
            for lim, v in cfg["bands"]:
                if rank < lim:
                    sp = v
                    break
            if p <= cfg["very_cheap"]:
                sp = cfg["max"]
            out.append((int(grid[k]), float(np.clip(sp, cfg["min"], cfg["max"])), round(rank, 2)))
        until, _ = self.dhw_comfort(grid[0] if len(grid) else None)
        if out and until > float(out[0][0]):
            floor_c = float(cfg["comfort_floor_c"])
            out = [(t, max(s, floor_c) if t < until else s, r) for t, s, r in out]
        return out

    def publish_dhw(self, grid, price, mode):
        """Publish ``sensor.mpc_dhw_setpoint`` and, when allowed, write the boiler setpoint."""
        cfg = self.dhw_cfg()
        if not cfg or price is None:
            return
        plan = self.dhw_plan(grid, price)
        if not plan:
            return
        t, sp, rank = plan[0]
        fixed = to_f(self.get_state(cfg["fixed_costs"])) if cfg.get("fixed_costs") else None
        p_now = float(np.mean(np.asarray(price, float)[:4]))
        old = None
        if fixed is not None:
            old = round(min(max(50 + 10 * fixed / max(p_now, 0.05), 45), 60), 1)
        cur = to_f(self.get_state(cfg["entity"]))
        writes = bool(cfg.get("toggle") and self.get_state(cfg["toggle"]) == "on" and mode == "active")
        now = time.time()
        until, drop = self.dhw_comfort(now)
        price_why = (f"nu goedkoper dan {round((1 - rank) * 100)} % van de komende {cfg['window_h']} uur" if rank < 0.5 else
                     f"nu duurder dan {round(rank * 100)} % van de komende {cfg['window_h']} uur")
        if until > now:
            why = (f"comfortvloer {float(cfg['comfort_floor_c']):.0f} °C tot "
                   f"{datetime.fromtimestamp(until).strftime('%H:%M')} na tapwater ({price_why})")
        else:
            why = price_why
        self.set_state("sensor.mpc_dhw_setpoint", state=sp, attributes={
            "friendly_name": "MPC boilersetpoint", "unit_of_measurement": "°C", "icon": "mdi:water-boiler",
            "reason": why, "rank": rank, "price_now": round(p_now, 4), "formula_old": old,
            "writes": writes, "current": cur,
            "comfort_until": datetime.fromtimestamp(until).isoformat(timespec="minutes") if until > now else None,
            "plan": [{"t": datetime.fromtimestamp(a).isoformat(timespec="minutes"), "sp": b, "rank": r} for a, b, r in plan]})
        self.dhw_info = {"sp": sp, "why": why, "writes": writes, "current": cur, "old": old}
        if not writes or cur is None or abs(cur - sp) < 0.5:
            return
        # the comfort floor is comfort-critical: it may write even within min_move_minutes
        if until <= now and now - self.st.get("dhw_last_write", 0) < cfg["min_move_minutes"] * 60:
            return
        self.st["dhw_last_write"] = now
        self.written[cfg["entity"]] = (sp, now)
        self.call_service("number/set_value", entity_id=cfg["entity"], value=sp)
        self.event(f"Boilersetpoint {cur:.0f} → {sp:.0f} °C ({why})")


def to_f(v):
    """Float or None."""
    try:
        return float(v)
    except (TypeError, ValueError):
        return None
