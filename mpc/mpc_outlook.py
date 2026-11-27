"""7-day outlook with an uncertainty band, mixed into MPCEngine.

The optimiser plans 36 h. Beyond that the decisions matter little, but the energy does: battery, EV and
grid planning (HAEO) want to know what the heat pump will use this week. So once an hour the model runs
7 days ahead: the MPC plan for the first 36 h, the normal schedule (last week) after that.

The band comes from an ensemble (default 40 members), each with
  outdoor temperature   forecast + correlated error whose spread grows with the lead time
                        (≈ 0.4 K + 0.0125 K/h: ~0.7 K at 1 day, ~2.5 K at 7 days; larger without a forecast)
  sun                   Solcast p10–p90 per day where available, else ±35 % around the mean profile
  internal gains        ±15 % per day
  model                 Kalman disturbance at its posterior spread + a slow bias per zone with the spread
                        of last week's daily mean disturbance
and the band is calibrated on what really happened: every day the forecast daily kWh for each lead (1–7 days)
is stored, compared with the measured space-heating kWh once the day is over, and the band per lead is
widened or narrowed so that the stated p10–p90 matches the real errors (after at least 3 days per lead).
Tap water is added as last week's profile (it is not in the RC model), shifted to the cheapest hours of the
day when dhw_shift is on.

Beyond the energy band the outlook also prices the week for everything around the heat pump:
  load         total household load (heat + tap water + EV plan + base load) and net load after PV, hourly
  ev_windows   recommended EV charge windows per day (cheapest hours, penalised for heat-pump load)
  battery      greedy 7-day charge/discharge plan (only when a battery is configured) with expected saving
  profiles     one 7-day simulation per optimiser profile, using the hourly comparison's 36 h decisions
  island       autonomy if the grid fails at the start of each of the next 7 days (p10 and p50 weather)
  alerts       zones whose p10 temperature drops more than comfort_alert_margin below their setpoint
  sources      which uncertainty source (weather, sun, internal, model) widens the band most
The engine reads the outlook back for the 36 h plan: cold_snap() raises the terminal value and the horizon
when the p10 says a cold snap is coming (see MPCEngine._cycle)."""
import math
import time
from datetime import datetime, timedelta, timezone

import numpy as np

import mpc_core as mc
from mpc_actuators import mc_float

DT = int(mc.DT)
WEEK = 7 * 86400
DAYS = 7


def parse_t(s):
    """Epoch seconds of a number, datetime or ISO-8601 string; None when it cannot be parsed."""
    if isinstance(s, (int, float)):
        return float(s)
    if isinstance(s, datetime):
        return s.timestamp()
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


class OutlookMixin:

    # ------------------------------------------------------------------ inputs for 7 days
    """7-day outlook with a calibrated uncertainty band for MPCEngine. See the module docstring."""

    def cold_snap(self):
        """Cold-snap lookahead from the last 7-day outlook, read back by the 36 h plan (MPCEngine._cycle).

        Returns:
            dict with strength 0–1 (how far the p10 outdoor temperature drops below the current temperature
            within snap_window_h, relative to snap_delta_k), the minimum p10 and the hour it occurs at.
        """
        c = self.cfg
        o = self.outlook or {}
        cur = mc_float(self.get_state(c["t_out"]), None)
        if cur is None:
            cur = mc_float(self.get_state(c.get("t_out_fallback")), None)
        p10 = (o.get("T_o") or {}).get("p10") or []
        w0, w1 = c.get("snap_window_h", [24, 120])
        w1 = min(int(w1), len(p10))
        if cur is None or w1 <= w0:
            return {"strength": 0.0}
        seg = np.asarray(p10[w0:w1], float)
        j = int(np.argmin(seg))
        mn = float(seg[j])
        delta = float(c.get("snap_delta_k", 4.0))
        drop = cur - mn
        if drop <= delta:
            return {"strength": 0.0, "min_p10": round(mn, 1), "at_h": w0 + j, "now": round(cur, 1)}
        return {"strength": round(min(1.0, (drop - delta) / delta), 2), "min_p10": round(mn, 1),
                "at_h": w0 + j, "drop_k": round(drop, 1), "now": round(cur, 1)}

    def outdoor_long(self, grid):
        """Outdoor temperature for 7 days: hourly forecast, then the long hourly list, then daily max/min,
        then persistence. Returns (T_o, beyond) where beyond marks steps without any forecast (they get a wider band)."""
        c = self.cfg
        pts = {}
        for f in (self.get_state(c["weather_forecast"], attribute="forecast") or []):
            t, v = parse_t(f.get("datetime")), mc_float(f.get("temperature"), None)
            if t is not None and v is not None:
                pts[t] = v
        for f in (self.get_state(c["weather_forecast"], attribute="t_long") or []):
            try:
                t, v = parse_t(f[0]), mc_float(f[1], None)
            except (TypeError, IndexError):
                continue
            if t is not None and v is not None and t not in pts:
                pts[t] = v
        last_h = max(pts) if pts else None
        # daily max/min: a cosine with the maximum at 15 h
        for f in (self.get_state(c["weather_forecast"], attribute="daily") or []):
            t, tx, tn = parse_t(f.get("datetime")), mc_float(f.get("temperature"), None), mc_float(f.get("templow"), None)
            if t is None or tx is None:
                continue
            tn = tn if tn is not None else tx - 6
            day0 = datetime.fromtimestamp(t).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
            for h in range(24):
                th = day0 + h * 3600
                if last_h is not None and th <= last_h:
                    continue
                pts.setdefault(th, (tx + tn) / 2 + (tx - tn) / 2 * math.cos(2 * math.pi * (h - 15) / 24))
        known_until = max(pts) if pts else grid[0]
        T = mc.interp_forecast(sorted(pts.items()), grid) if pts else None
        if T is None:
            T = np.full(len(grid), mc_float(self.get_state(c["t_out"]), 5.0))
        # beyond the last forecast: hold the mean of the last known day, flagged for a wider band
        beyond = grid > known_until
        if beyond.any() and (~beyond).sum() >= 96:
            T = np.where(beyond, float(np.mean(T[~beyond][-96:])), T)
        t_now = mc_float(self.get_state(c["t_out"]), None)
        if t_now is not None:
            T = T + (t_now - T[0]) * np.exp(-(grid - grid[0]) / (6 * 3600))
        return T, beyond

    def solar_long(self, grid):
        """Solcast p50 / p10 / p90 for as many days as there are sensors; mean daily profile beyond."""
        rows = []
        for e in self.cfg["solcast_days"]:
            for f in (self.get_state(e, attribute="detailedForecast") or []):
                t, v = parse_t(f.get("period_start")), mc_float(f.get("pv_estimate"), None)
                if t is None or v is None:
                    continue
                rows.append((t, v * 1000, mc_float(f.get("pv_estimate10"), 0.5 * v) * 1000, mc_float(f.get("pv_estimate90"), 1.4 * v) * 1000))
        rows.sort()
        N = len(grid)
        if not rows:
            z = np.zeros(N)
            return z, z, z, np.ones(N, bool)
        r = lambda k: mc.resample_steps([(a[0], a[k]) for a in rows], grid, DT)
        p50, p10, p90 = r(1), r(2), r(3)
        missing = np.isnan(p50)
        if missing.any() and (~missing).sum() >= 96:
            # mean profile of the known days, by time of day
            tod = ((grid - grid[0]) // DT).astype(int) % 96
            prof = np.zeros(96)
            for k in range(96):
                v = p50[(tod == k) & ~missing]
                prof[k] = np.mean(v) if len(v) else 0.0
            p50 = np.where(missing, prof[tod], p50)
            p10 = np.where(missing, 0.4 * prof[tod], p10)
            p90 = np.where(missing, 1.5 * prof[tod], p90)
        return np.nan_to_num(p50), np.nan_to_num(p10), np.nan_to_num(p90), missing

    def week_profile(self, key, grid, default):
        """Last week's value at the same time for every step, the week median where unknown.

        Args:
            key: Dataset series name.
            grid: Interval start times (epoch s).
            default: Value when the series is missing altogether.

        Returns:
            Array on the grid.
        """
        if self.week is None or key not in self.week:
            return np.full(len(grid), default)
        v = np.array([self.week_at(key, t - WEEK) for t in grid], dtype=float)
        if np.isnan(v).all():
            return np.full(len(grid), default)
        med = np.nanmedian(self.week[key]) if np.isfinite(self.week[key]).any() else default
        return np.where(np.isnan(v), med, v)

    # ------------------------------------------------------------------ the ensemble
    def compute_outlook(self, kwargs=None):
        """Scheduled callback: compute the outlook in the background (see :meth:`run_background`)."""
        if self.last_plan:
            self.run_background("outlook", self._outlook_job)

    def _outlook_job(self):
        """Compute the outlook, publish its sensor and rewrite the dashboard JSON."""
        lp = self.last_plan
        t_start = time.time()
        try:
            out = self._outlook(lp)
            out["seconds"] = round(time.time() - t_start, 1)
            with self._model_lock:
                self.outlook = out
                self.st["outlook_t"] = time.time()
                self.publish_outlook()
                self.write_json(self.mode(), time.time())
        except Exception:
            import traceback
            self.log("outlook failed:\n" + traceback.format_exc(), level="WARNING")

    def _outlook(self, lp, members=40, seed=None):
        """Run the ensemble over 7 days and summarise it.

        Args:
            lp: Last plan (decisions, state, forecasts).
            members: Number of ensemble members.
            seed: Random seed (None = new each time).

        Returns:
            dict with hourly P / T_o / PV bands, zone temperature bands, daily kWh with p10/p50/p90 and cost,
            calibration state and the spread of the model-error sources.
        """
        t0 = lp["t0"]
        N = DAYS * 96
        grid = np.arange(t0, t0 + N * DT, DT, dtype=float)
        n_plan = len(lp["grid"])
        opt = lp["opt"]
        # decisions: the MPC plan first, then the normal schedule
        sp_b, sup_b = self.baseline(grid, time.time(), self.mode())
        sp = sp_b.copy()
        sup = sup_b.copy()
        sp[:n_plan] = opt["sp"]
        sup[:n_plan] = opt["sup"]
        T_o, no_fc = self.outdoor_long(grid)
        S50, S10, S90, no_sun = self.solar_long(grid)
        ratio = mc.solar_gain_forecast(self.plant, grid, np.ones(len(grid)))   # window gain per PV watt, per step
        I = self.week_profile("I", grid, 400.0)
        Qv = self.week_profile("Qv", grid, 60.0)
        fan = lp["ctx"].get("fan")
        if fan is not None and opt.get("fan") is not None:
            Qv[:n_plan] = mc.fan_flow(fan, opt["fan"])[0]
        att_off = np.asarray(lp["inp"]["T_att"]) - np.asarray(lp["inp"]["T_o"])
        att_off = np.resize(att_off[:96], N)                 # yesterday's attic offset, repeated
        Fsol = dH = None
        bl = lp["ctx"].get("blind")
        if bl is not None and opt.get("blind") is not None:
            pos = np.resize(np.asarray(bl["base"], float), N)
            pos[:n_plan] = opt["blind"]
            Fsol, dH = mc.blind_effect(bl, pos, N)
        # tap water: last week's electricity while producing hot water (not in the RC model)
        dhw_P = np.zeros(N)
        if self.week is not None and "dhw" in self.week:
            prof = np.nan_to_num(self.week["Pel"]) * np.nan_to_num(self.week["dhw"])
            g = self.week["grid"]
            idx = np.clip(np.round((grid - WEEK - g[0]) / DT).astype(int), 0, len(g) - 1)
            dhw_P = prof[idx]
        rng = np.random.default_rng(seed)
        lead_h = (grid - grid[0]) / 3600.0
        sig_T = np.minimum(0.4 + 0.0125 * lead_h, 4.0) * np.where(no_fc, 1.6, 1.0)
        rho = math.exp(-DT / (12 * 3600.0))
        sysd = (self.est.Ad, self.est.Bd)
        d0 = np.asarray(lp["d0"], float)
        Pdd = np.diag(self.est.P)[mc.NX:] if self.est.P is not None else np.full(mc.NZ, 100.0 ** 2)
        sd_d = np.sqrt(np.clip(Pdd, 0, 400.0 ** 2))
        sd_b = self.disturbance_spread()
        day_idx = ((grid - grid[0]) // 86400).astype(int)
        # local calendar days for the daily totals
        dates = [datetime.fromtimestamp(t).date() for t in grid]
        uniq = sorted(set(dates))
        dmask = {d: np.array([x == d for x in dates]) for d in uniq}
        price = np.resize(np.asarray(lp["price"], float), N)
        price[:n_plan] = lp["price"]
        if N > n_plan:   # beyond the planning horizon: the same hour one day earlier (replaced below if predicted)
            for k in range(n_plan, N):
                price[k] = price[k - 96]
        pr_lo = pr_hi = price.copy()
        known = np.ones(N, bool)
        try:
            price, pr_lo, pr_hi, known = self.price_fill(grid, price, getattr(self, "price_pts", None))
        except Exception as err:
            self.log(f"price prediction (outlook) failed: {err!r}", level="WARNING")

        # tap water: shift last week's profile to the cheapest hours of each day (the 24 h boiler control
        # does the same for tomorrow; here it shows what the week would save)
        dhw_shift = None
        if self.cfg.get("dhw_shift", True) and dhw_P.sum() > 0:
            try:
                dhw_P, dhw_saving, dhw_days = self._dhw_shift(dhw_P, price, grid)
                dhw_shift = {"saving_eur": round(dhw_saving, 2), "days": dhw_days}
            except Exception as err:
                self.log(f"dhw shift failed: {err!r}", level="WARNING")
                dhw_shift = None
        # EV plan (HAEO forecast attribute, W; NaN = no plan) and the base household load
        ev = self.ev_plan(grid)
        ev = np.where(np.isnan(ev), 0.0, ev)
        extra_w = ev + float(self.cfg.get("base_load_w", 400.0))

        def run(To, S, Ii, dz, bias):
            """One deterministic 7-day simulation for a set of perturbed inputs and disturbances."""
            inp = {"T_o": To, "T_att": To + att_off, "S": S, "I": Ii, "Qv": Qv}
            if Fsol is not None:
                inp["Fsol"], inp["dH"] = Fsol, dH
            pp = lp.get("p", self.p)
            p = dict(pp, b=pp["b"] + bias)
            return mc.simulate(sysd, p, self.plant, lp["x0"], dz, inp, sp, sup)

        def make_e():
            """One correlated outdoor-temperature error trajectory (AR(1), spread grows with lead)."""
            e = np.empty(N)
            x = 0.0
            for k in range(N):
                x = rho * x + math.sqrt(1 - rho * rho) * rng.standard_normal()
                e[k] = x
            return e

        def make_sun(e):
            """Sun: one quantile per day, slightly correlated with the temperature error (sunny = warmer)."""
            q = np.clip(rng.normal(0, 1, DAYS + 1)[day_idx] * 0.85 + 0.15 * e, -2.5, 2.5)
            S = np.where(q >= 0, S50 + q / 1.28 * (S90 - S50), S50 + q / 1.28 * (S50 - S10))
            return np.maximum(S, 0) * ratio

        central = run(T_o, ratio * S50, I, d0, np.zeros(mc.NZ))
        P_m = np.empty((members, N))
        T_m = np.empty((members, N, mc.NZ))
        To_m = np.empty((members, N))
        S_m = np.empty((members, N))
        for m in range(members):
            e = make_e()
            To = T_o + sig_T * e
            S = make_sun(e)
            Ii = I * (1 + 0.15 * rng.normal(0, 1, DAYS + 1)[day_idx])
            dz = d0 + sd_d * rng.standard_normal(mc.NZ)
            bias = sd_b * rng.standard_normal(mc.NZ)
            r = run(To, S, Ii, dz, bias)
            P_m[m] = r["P"]
            T_m[m] = r["T"][1:, :mc.NZ]
            To_m[m] = To
            S_m[m] = S
        # per-source attribution: which perturbation widens the weekly heating band most (one source at a time)
        src_sd = {}
        am = max(2, int(self.cfg.get("attr_members", 6)))
        for tag, which in (("T_o", "T"), ("zon", "S"), ("internal", "I"), ("model", "M")):
            wk = []
            for _ in range(am):
                e = make_e()
                To, S, Ii, dz, bias = T_o, ratio * S50, I, d0, np.zeros(mc.NZ)
                if which == "T":
                    To = T_o + sig_T * e
                elif which == "S":
                    S = make_sun(e)
                elif which == "I":
                    Ii = I * (1 + 0.15 * rng.normal(0, 1, DAYS + 1)[day_idx])
                else:
                    dz = d0 + sd_d * rng.standard_normal(mc.NZ)
                    bias = sd_b * rng.standard_normal(mc.NZ)
                wk.append(float(run(To, S, Ii, dz, bias)["P"].sum() * DT / 3.6e6))
            src_sd[tag] = round(float(np.std(wk)), 2)

        # calibration of the band per lead day (from earlier days)
        cal = self.st.get("outlook_cal", {}).get("factor", {})
        # daily electricity (heating) per member, then the band
        daily = []
        for i, d in enumerate(uniq):
            msk = dmask[d]
            if msk.sum() < 8:
                continue
            e_m = P_m[:, msk].sum(axis=1) * DT / 3.6e6
            e_c = float(central["P"][msk].sum() * DT / 3.6e6)
            dhw = float(dhw_P[msk].sum() * DT / 3.6e6)
            lead = (d - uniq[0]).days
            f = float(cal.get(str(lead), 1.0))
            p10, p50, p90 = np.percentile(e_m, [10, 50, 90])
            p10, p90 = p50 - f * (p50 - p10), p50 + f * (p90 - p50)
            cost = float(np.sum((central["P"][msk] + dhw_P[msk]) * price[msk]) * DT / 3.6e6)
            p10, p50, p90 = float(p10), float(p50), float(p90)
            daily.append({"date": d.isoformat(), "lead": lead, "partial": bool(msk.sum() < 96),
                          "p10": round(max(0.0, p10) + dhw, 1), "p50": round(p50 + dhw, 1), "p90": round(p90 + dhw, 1),
                          "central": round(e_c + dhw, 1), "dhw": round(dhw, 1), "cost": round(cost, 2),
                          "heat_p10": round(max(0.0, p10), 2), "heat_p50": round(float(p50), 2), "heat_p90": round(float(p90), 2),
                          "factor": round(f, 2)})
        # hourly aggregation for the charts and HAEO
        H = N // 4
        hr = lambda a: a[..., :H * 4].reshape(a.shape[:-1] + (H, 4)).mean(axis=-1)
        Ph = hr(P_m) + hr(dhw_P)[None, :]                     # heat pump + tap water (the HAEO contract)
        Lh = Ph + hr(extra_w)[None, :]                         # total household load (heat + dhw + EV + base)
        pv_h = hr(S50)                                         # PV forecast per hour (p50)
        Lq10, Lq50, Lq90 = np.percentile(Lh, [10, 50, 90], axis=0)
        lead_day = np.minimum((np.arange(H) * 3600) // 86400, DAYS - 1)
        fac = np.array([float(cal.get(str(int(L)), 1.0)) for L in lead_day])
        q10, q50, q90 = np.percentile(Ph, [10, 50, 90], axis=0)
        q10, q90 = q50 - fac * (q50 - q10), q50 + fac * (q90 - q50)
        Tz = T_m[:, :H * 4:4, :]                              # on the hour
        tq = np.percentile(Tz, [10, 50, 90], axis=0)
        toq = np.percentile(To_m[:, :H * 4:4], [10, 50, 90], axis=0)
        sq = np.percentile(hr(S_m / np.maximum(ratio, 1e-6)[None, :]), [10, 50, 90], axis=0)
        r1 = lambda a, n=1: [round(float(v), n) for v in a]
        price_h = hr(price)
        load_out = {"p10": r1(np.maximum(Lq10, 0), 0), "p50": r1(np.maximum(Lq50, 0), 0),
                    "p90": r1(np.maximum(Lq90, 0), 0), "net50": r1(np.maximum(Lq50, 0) - pv_h, 0),
                    "ev50": r1(hr(ev), 0), "pv50": r1(pv_h, 0), "base_w": round(float(np.mean(extra_w - ev)), 0)}
        # the week priced for everything around the heat pump
        ev_days = self._ev_windows(price_h, q90, hr(ev), grid)
        bat = self._battery_plan(price_h, np.maximum(Lq50, 0), pv_h)
        prof_rows = self._profile_week(lp, grid, sp_b, sup_b, n_plan, T_o, ratio * S50, I, Qv, att_off,
                                       Fsol, dH, price, dhw_P, uniq, dmask, sysd)
        island_rows = self._island_matrix(lp, grid, T_o, np.repeat(toq[0], mc.STEPS_PER_H),
                                          np.repeat(sq[0], mc.STEPS_PER_H), I, Qv, att_off, sysd)
        hdates = [datetime.fromtimestamp(grid[0] + 3600 * h).date() for h in range(H)]
        huniq = sorted(set(hdates))
        hmask = {d: np.array([x == d for x in hdates]) for d in huniq}
        alerts = self._comfort_alerts(tq, sp, huniq, hmask)
        out = {"t0": int(grid[0]), "step_s": 3600, "n": H, "members": members, "plan_h": n_plan // 4,
               "P": {"p10": r1(np.maximum(q10, 0), 0), "p50": r1(q50, 0), "p90": r1(q90, 0),
                     "central": r1(hr(central["P"]) + hr(dhw_P), 0)},
               "load": load_out,
               "T_o": {"p10": r1(toq[0]), "p50": r1(toq[1]), "p90": r1(toq[2]), "no_forecast_h": int(no_fc.sum() // 4)},
               "pv": {"p10": r1(sq[0], 0), "p50": r1(sq[1], 0), "p90": r1(sq[2], 0), "no_solcast_h": int(no_sun.sum() // 4)},
               "zones": [{"id": z["id"], "name": z["name"], "p10": r1(tq[0][:, i]), "p50": r1(tq[1][:, i]), "p90": r1(tq[2][:, i]),
                          "sp": r1(sp[:H * 4:4, i])} for i, z in enumerate(self.zones)],
               "price": {"p10": r1(hr(pr_lo), 3), "p50": r1(price_h, 3), "p90": r1(hr(pr_hi), 3),
                         "known_h": int(known[:H * 4].sum() // 4),
                         "model": {k: v for k, v in (self.st.get("price_model") or {}).items() if k != "coef"}},
               "daily": daily, "cal": self.st.get("outlook_cal"),
               "ev_windows": ev_days, "battery": bat, "island": island_rows, "profiles": prof_rows,
               "alerts": alerts, "dhw_shift": dhw_shift,
               "sources": {"sd_bias_w": r1(sd_b, 0), "sd_d_w": r1(sd_d, 0),
                           "week_kwh_sd": {"T_o": src_sd.get("T_o"), "zon": src_sd.get("zon"),
                                          "internal": src_sd.get("internal"), "model": src_sd.get("model")}}}
        self.log_outlook(daily)
        out["cal"] = self.st.get("outlook_cal")
        return out

    # ------------------------------------------------------------------ week planning helpers
    def _dhw_shift(self, dhw_P, price, grid):
        """Redistribute each day's tap-water electricity (last week's profile) over the cheapest steps of that
        day, capped at ``dhw_max_w`` per step. Energy per day is preserved.

        Returns:
            (shifted dhw_P, total saving in EUR, per-day list with kWh and saving).
        """
        cap_w = float(self.cfg.get("dhw_max_w", 3000.0))
        out_P = np.array(dhw_P, float)
        saving, per_day = 0.0, []
        dates = [datetime.fromtimestamp(t).date() for t in grid]
        for d in sorted(set(dates)):
            idx = np.array([k for k, x in enumerate(dates) if x == d])
            if len(idx) < 8 or dhw_P[idx].sum() <= 0:
                continue
            E = dhw_P[idx] * DT                                   # J per step
            order = np.argsort(price[idx])                        # positions, cheapest steps first
            alloc = np.zeros(len(idx))                            # W per step
            left = float(E.sum())                                 # J remaining
            for p in order:
                take = min(left, cap_w * DT)                      # J this step
                alloc[p] = take / DT                              # W
                left -= take
                if left <= 1e-9:
                    break
            out_P[idx] = alloc
            save = float((dhw_P[idx] - alloc) @ price[idx]) * DT / 3.6e6
            saving += save
            per_day.append({"date": d.isoformat(), "kwh": round(float(E.sum() / 3.6e6), 1),
                            "saving_eur": round(save, 3)})
        return out_P, saving, per_day

    def _ev_windows(self, price_h, p90_h, ev_h, grid):
        """Recommended EV charge windows per day: the day's EV energy (HAEO plan, else ``ev_daily_kwh``) is
        filled into the hours with the lowest score (price + ev_heat_penalty per kW of heat-pump p90),
        at most ``ev_max_w`` per hour. Contiguous hours are merged into windows.

        Returns:
            List per day: {date, kwh, windows: [{start, hours, kwh, avg_price}]}.
        """
        c = self.cfg
        max_w = float(c.get("ev_max_w", 7400.0))
        pen = float(c.get("ev_heat_penalty", 0.02))
        H = len(price_h)
        score = np.asarray(price_h, float) + pen * np.asarray(p90_h, float) / 1000.0
        ev_kwh = np.asarray(ev_h, float) / 1000.0                 # kWh per hour
        dates = [datetime.fromtimestamp(grid[0] + 3600 * h).date() for h in range(H)]
        out_days = []
        for d in sorted(set(dates)):
            hs = [h for h in range(H) if dates[h] == d]
            if not hs:
                continue
            target = float(np.sum(ev_kwh[hs]))
            if target <= 0.05:
                target = float(c.get("ev_daily_kwh", 0.0))
            if target <= 0.05:
                continue
            alloc = {h: 0.0 for h in hs}
            left = target
            for h in sorted(hs, key=lambda x: score[x]):
                e = min(left, max_w / 1000.0)                      # one hour at max power
                alloc[h] = e
                left -= e
                if left <= 1e-6:
                    break
            wins, cur = [], None
            for h in hs:
                if alloc[h] > 1e-6:
                    if cur is not None and cur["end"] == h - 1:
                        cur["end"] = h
                        cur["kwh"] += alloc[h]
                    else:
                        if cur is not None:
                            wins.append(cur)
                        cur = {"start": h, "end": h, "kwh": alloc[h]}
                elif cur is not None:
                    wins.append(cur)
                    cur = None
            if cur is not None:
                wins.append(cur)
            out_days.append({"date": d.isoformat(), "kwh": round(target, 1), "windows": [
                {"start": datetime.fromtimestamp(grid[0] + 3600 * w["start"]).isoformat(),
                 "hours": w["end"] - w["start"] + 1, "kwh": round(w["kwh"], 1),
                 "avg_price": round(float(np.mean(price_h[w["start"]:w["end"] + 1])), 4)} for w in wins]})
        return out_days

    def _battery_plan(self, price_h, load_h, pv_h):
        """Greedy 7-day battery schedule on the p50 profiles: charge at the cheapest quartile of the week
        (grid + PV surplus), discharge at the most expensive quartile up to the load, PV surplus always
        charges first. Only runs when a battery is configured (battery_capacity_kwh > 0).

        Returns:
            None without a battery, else {plan_w (hourly, + = charge), week_saving_eur, daily: [...]}.
        """
        c = self.cfg
        cap = float(c["battery_capacity_kwh"] or 0)
        if cap <= 0:
            return None
        max_w = float(c.get("battery_max_w", 5000.0))
        usable = cap * (1 - float(c.get("battery_reserve", 0.10)))
        soc0 = mc_float(self.get_state(c["battery_soc"]), None)
        soc = (soc0 / 100.0 * cap) if soc0 is not None else 0.5 * cap
        H = len(price_h)
        price_h = np.asarray(price_h, float)
        q_lo, q_hi = np.quantile(price_h, [0.25, 0.75])
        plan = np.zeros(H)
        for h in range(H):
            load = max(0.0, float(load_h[h]))
            surplus = max(0.0, float(pv_h[h]) - load)
            if price_h[h] <= q_lo:
                ch = min(max_w, (usable - soc) * 1000.0)           # W for one hour
                plan[h] = ch
                soc = min(usable, soc + ch / 1000.0)
            elif price_h[h] >= q_hi:
                dis = min(max_w, load, soc * 1000.0)
                plan[h] = -dis
                soc = max(0.0, soc - dis / 1000.0)
            else:
                ch = min(surplus, (usable - soc) * 1000.0)
                plan[h] = ch
                soc = min(usable, soc + ch / 1000.0)
        cost_wo = float(np.sum(load_h * price_h) / 1000.0)
        cost_w = float(np.sum((np.asarray(load_h, float) + plan) * price_h) / 1000.0)
        return {"plan_w": [round(float(v), 0) for v in plan],
                "week_saving_eur": round(cost_wo - cost_w, 2), "cost_without_eur": round(cost_wo, 2),
                "cost_with_eur": round(cost_w, 2), "end_soc_kwh": round(soc, 1),
                "cap_kwh": cap, "max_w": max_w}

    def _profile_week(self, lp, grid, sp_b, sup_b, n_plan, T_o, S, I, Qv, att_off, Fsol, dH,
                      price, dhw_P, uniq, dmask, sysd):
        """One 7-day simulation per optimiser profile: the hourly profile comparison's block decisions for
        the first n_plan steps, the normal schedule beyond. Returns weekly kWh and cost per profile."""
        par = getattr(self, "pareto", None) or {}
        decs = par.get("dec") or {}
        if not decs:
            return None
        ctx = lp.get("ctx") or {}
        lo, hi = self.cfg["supply_limits"]
        bl = 2 * mc.STEPS_PER_H                                   # 2 h blocks, as in optimise()
        nb = int(math.ceil(n_plan / bl))
        fixed = lp.get("fixed")
        have_ctx = all(ctx.get(k) is not None and len(ctx[k]) >= n_plan for k in ("lower", "upper"))
        sp_lo = (np.asarray(ctx["lower"][:n_plan], float) + mc.THERMOSTAT_OFFSET) if have_ctx else np.full(n_plan, 5.0)
        sp_hi = np.asarray(ctx["upper"][:n_plan], float) + mc.THERMOSTAT_OFFSET if have_ctx else np.full(n_plan, 25.0)
        if have_ctx and ctx.get("sp_cap") is not None and len(ctx["sp_cap"]) >= n_plan:
            sp_hi = np.minimum(sp_hi, np.asarray(ctx["sp_cap"][:n_plan], float))
        sp_hi = np.maximum(sp_hi, sp_b[:n_plan])
        rows = []
        for name, dec in decs.items():
            sh = np.asarray(dec.get("shift", []), float)
            zoff = np.asarray(dec.get("zoff", np.zeros(mc.NC)), float)
            supd = np.asarray(dec.get("sup", []), float)
            if len(sh) == 0 or len(supd) == 0:
                continue
            pad = lambda a: np.pad(a, (0, nb - len(a)), mode="edge") if len(a) < nb else a[:nb]
            sh, supd = pad(sh), pad(supd)
            sp = sp_b.copy()
            sup = sup_b.copy()
            s = np.repeat(sh, bl)[:n_plan]
            spx = np.clip(sp_b[:n_plan] + s[:, None] + zoff[None, :], sp_lo, sp_hi)
            if fixed is not None:
                spx = np.where(np.asarray(fixed, bool)[None, :], sp_b[:n_plan], spx)
            sp[:n_plan] = spx
            sup[:n_plan] = np.clip(np.repeat(supd, bl)[:n_plan], lo, hi)
            inp = {"T_o": T_o, "T_att": T_o + att_off, "S": S, "I": I, "Qv": Qv}
            if Fsol is not None:
                inp["Fsol"], inp["dH"] = Fsol, dH
            r = mc.simulate(sysd, lp.get("p", self.p), self.plant, lp["x0"], np.asarray(lp["d0"], float),
                            inp, sp, sup)
            daily = []
            for d in uniq:
                msk = dmask[d]
                if msk.sum() < 8:
                    continue
                e = float(r["P"][msk].sum() * DT / 3.6e6)
                cost = float(np.sum((r["P"][msk] + dhw_P[msk]) * price[msk]) * DT / 3.6e6)
                daily.append({"date": d.isoformat(), "kwh": round(e + float(dhw_P[msk].sum() * DT / 3.6e6), 1),
                              "cost": round(cost, 2)})
            rows.append({"profile": name, "active": name == lp["criteria"]["profile"],
                         "week_kwh": round(sum(x["kwh"] for x in daily), 1),
                         "week_cost": round(sum(x["cost"] for x in daily), 2), "daily": daily})
        return rows or None

    def _island_matrix(self, lp, grid, T_o50, T_o10, pv10, I, Qv, att_off, sysd):
        """Autonomy if the grid fails at the start of each of the next 7 days, with p50 and p10 weather
        (see mpc_core.autonomy). Without a battery the hours fields stay None but the coast time and the
        heating energy per day are still shown."""
        c = self.cfg
        cap = float(c["battery_capacity_kwh"] or 0)
        soc = mc_float(self.get_state(c["battery_soc"]), None) if cap else None
        avail = max(0.0, (soc or 0) / 100 - float(c["battery_reserve"])) * cap
        rows = []
        for d in range(DAYS):
            k0 = d * 24 * mc.STEPS_PER_H
            if k0 >= len(grid):
                break
            row = {"day": d, "date": datetime.fromtimestamp(grid[k0]).date().isoformat()}
            for tag, To, pv in (("p50", T_o50, None), ("p10", T_o10, pv10)):
                try:
                    inp = {"T_o": To[k0:], "T_att": (To + att_off)[k0:], "S": np.zeros(len(grid) - k0),
                           "I": I[k0:], "Qv": Qv[k0:]}
                    a = mc.autonomy(sysd, lp.get("p", self.p), self.plant, lp["x0"], np.asarray(lp["d0"], float),
                                    inp, t_min=float(c["survival_temp"]), sup=float(c["survival_supply"]),
                                    essential_w=float(c["essential_load_w"]), pv_w=None if pv is None else pv[k0:],
                                    battery_kwh=avail, battery_cap_kwh=cap * (1 - float(c["battery_reserve"])))
                    row[f"coast_h_{tag}"] = a["coast_h"]
                    row[f"heat_kwh_day_{tag}"] = a["heat_kwh_day"]
                    row[f"hours_{tag}"] = a["hours"] if cap else None
                except Exception as err:
                    self.log(f"island matrix day {d} ({tag}) failed: {err!r}", level="WARNING")
                    row[f"coast_h_{tag}"] = None
            rows.append(row)
        return rows

    def _comfort_alerts(self, tq, sp, uniq, dmask):
        """Zones whose p10 temperature drops more than ``comfort_alert_margin`` below their setpoint on a day
        of the coming week. New alerts are logged as events."""
        margin = float(self.cfg.get("comfort_alert_margin", 1.0))
        H = tq.shape[1]
        sp_h = sp[:H * 4:4, :]
        alerts = []
        for zi, z in enumerate(self.zones):
            p10_h = tq[0][:, zi]
            for d in uniq:
                msk = dmask[d]
                if msk.sum() < 8:
                    continue
                k = np.where(msk)[0]
                j = int(k[np.argmin(p10_h[k])])
                if p10_h[j] < sp_h[j, zi] - margin:
                    alerts.append({"zone": z["id"], "name": z["name"], "date": d.isoformat(),
                                   "min_p10": round(float(p10_h[j]), 1), "sp": round(float(sp_h[j, zi]), 1)})
        prev = set(self.st.get("outlook_alerts", []))
        for a in alerts:
            key = f'{a["zone"]}|{a["date"]}'
            if key not in prev:
                self.event(f"Vooruitblik 7 dagen: {a['name']} kan op {a['date']} zakken tot {a['min_p10']} °C "
                           f"(setpoint {a['sp']} °C, p10 van de band)")
        self.st["outlook_alerts"] = [f'{a["zone"]}|{a["date"]}' for a in alerts]
        return alerts

    def disturbance_spread(self):
        """Spread (W) of the daily mean Kalman disturbance per zone over the last week: how far off the model
        typically is for a whole day."""
        now = time.time()
        by_day = {}
        for t, r in self.st.get("ring", {}).items():
            if now - 7 * 86400 <= t <= now and r.get("d"):
                by_day.setdefault(datetime.fromtimestamp(t).date(), []).append(r["d"])
        means = []
        for v in by_day.values():
            if len(v) >= 48:
                means.append(mc.nanmean0(mc.pad_rows(v), axis=0))
        if len(means) >= 3:
            import warnings
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", category=RuntimeWarning)
                sd = np.nanstd(np.array(means), axis=0)
            # a room with too little history yet (just added to huis.yaml) gets the default spread
            return np.where(np.isfinite(sd), np.clip(sd + 30.0, 30.0, 400.0), 120.0)
        return np.full(mc.NZ, 120.0)

    # ------------------------------------------------------------------ learning the band from reality
    def log_outlook(self, daily):
        """Keep, per target day and lead, the forecast made at the first outlook of each day."""
        today = datetime.now().date().isoformat()
        log = self.st.setdefault("outlook_log", {})
        made = self.st.setdefault("outlook_made", {})
        if made.get("date") == today:
            return
        made["date"] = today
        for d in daily:
            if d["lead"] >= 1 and not d["partial"]:
                log.setdefault(d["date"], {})[str(d["lead"])] = [d["heat_p10"], d["heat_p50"], d["heat_p90"]]
        self.update_outlook_cal()

    def measured_heating_kwh(self, date_iso):
        """Space-heating electricity of a past local day from the log (tap water steps removed)."""
        d = datetime.fromisoformat(date_iso)
        a = d.timestamp()
        b = (d + timedelta(days=1)).timestamp()
        P, n = 0.0, 0
        for t, r in self.st.get("ring", {}).items():
            if a <= t < b and r.get("P") is not None:
                P += r["P"] * (1 - (r.get("dhw") or 0.0))
                n += 1
        if n < 88:
            return None
        return P * DT / 3.6e6 * 96 / n

    def update_outlook_cal(self):
        """Compare stored daily forecasts with the measured heating kWh and update the band factor per lead.

        The factor is the RMS of the normalised errors (error / sigma) over the last 14 comparisons per lead,
        limited to 0.7–3, used once there are at least 3.
        """
        log = self.st.get("outlook_log", {})
        today = datetime.now().date()
        errs = {}
        hist = []
        for date_iso, leads in sorted(log.items()):
            if datetime.fromisoformat(date_iso).date() >= today:
                continue
            meas = self.measured_heating_kwh(date_iso)
            if meas is None:
                continue
            for L, (p10, p50, p90) in leads.items():
                sd = max((p90 - p10) / 2.56, 0.05)
                errs.setdefault(L, []).append(((meas - p50) / sd, meas - p50))
            hist.append({"date": date_iso, "measured": round(meas, 1),
                         "fc": {L: v[1] for L, v in leads.items()}})
        factor = {}
        for L, v in errs.items():
            if len(v) >= 3:
                z = np.array([a for a, _ in v[-14:]])
                factor[L] = round(float(np.clip(np.sqrt(np.mean(z ** 2)), 0.7, 3.0)), 2)
        self.st["outlook_cal"] = {"factor": factor, "n": {L: len(v) for L, v in errs.items()},
                                  "bias": {L: round(float(np.mean([b for _, b in v[-14:]])), 2) for L, v in errs.items()},
                                  "history": hist[-10:]}
        # forget forecasts for days that have dropped out of the 8-day log
        cut = (today - timedelta(days=8)).isoformat()
        self.st["outlook_log"] = {k: v for k, v in log.items() if k >= cut}

    # ------------------------------------------------------------------ output
    def publish_outlook(self):
        """Publish the 7-day outlook: sensor.mpc_heat_pump_energy_7d (HAEO load forecast + total/net load),
        and sensors for the EV charge windows, the battery plan, the island matrix and comfort alerts."""
        o = self.outlook
        if not o:
            return
        times = [datetime.fromtimestamp(o["t0"] + 3600 * i, timezone.utc).isoformat() for i in range(o["n"])]
        nxt = sum(o["P"]["p50"][:24]) / 1000.0
        L = o.get("load") or {}
        attrs = {
            "friendly_name": "MPC warmtepomp verbruik komende 24 u (7-daagse vooruitblik)", "unit_of_measurement": "kWh",
            "icon": "mdi:chart-bell-curve", "daily": o["daily"],
            "forecast": [{"time": t, "value": round(v / 1000, 3)} for t, v in zip(times, o["P"]["p50"])],
            "forecast_p10": [round(v / 1000, 3) for v in o["P"]["p10"]],
            "forecast_p90": [round(v / 1000, 3) for v in o["P"]["p90"]],
            "note": "kW per uur; p50 in forecast, band in forecast_p10/p90; dag 1-2 = MPC-plan, daarna normaal schema. "
                    "forecast_total/net = hele huis incl. EV en basislast, resp. na PV",
            # total household load and net load after PV (for HAEO battery planning / self-consumption)
            "forecast_total": [{"time": t, "value": round(v / 1000, 3)} for t, v in zip(times, L.get("p50", o["P"]["p50"]))],
            "forecast_total_p90": [round(v / 1000, 3) for v in L.get("p90", o["P"]["p90"])],
            "forecast_net": [round(v / 1000, 3) for v in L.get("net50", [0] * o["n"])],
            "ev_windows": o.get("ev_windows"), "battery_plan": o.get("battery"),
            "island_matrix": o.get("island"), "profile_week": o.get("profiles"),
            "comfort_alerts": o.get("alerts"), "dhw_shift": o.get("dhw_shift"),
            # flat copies for InfluxDB / Grafana
            "p10_24h": round(sum(o["P"]["p10"][:24]) / 1000.0, 1), "p90_24h": round(sum(o["P"]["p90"][:24]) / 1000.0, 1),
            **{f"day{d['lead']}_{k}": d[k] for d in o["daily"] if 1 <= d["lead"] <= 7 for k in ("p10", "p50", "p90")},
            "week_kwh": round(sum(d["p50"] for d in o["daily"] if d["lead"] >= 1), 1),
            "week_cost": round(sum(d["cost"] for d in o["daily"] if d["lead"] >= 1), 2)}
        self.set_state("sensor.mpc_heat_pump_energy_7d", state=round(nxt, 1), attributes=attrs)
        # recommended EV charge windows for the coming week (HAEO or a simple automation can follow these)
        evd = o.get("ev_windows") or []
        today = datetime.now(timezone.utc).date().isoformat()
        today_w = next((d for d in evd if d["date"] == today), None)
        self.set_state("sensor.mpc_ev_windows_7d",
                       state=(len(today_w["windows"]) if today_w else ("geen EV-plan" if not evd else 0)),
                       attributes={"friendly_name": "MPC aanbevolen EV laadvensters (7 dagen)",
                                   "icon": "mdi:ev-station",
                                   "vandaag": None if not today_w else today_w["windows"],
                                   "dagen": evd})
        # 7-day battery charge/discharge plan (only when a battery is configured)
        bat = o.get("battery")
        if bat:
            self.set_state("sensor.mpc_battery_plan_7d", state=bat["week_saving_eur"], attributes={
                "friendly_name": "MPC batterijplan 7 dagen: verwachte besparing", "unit_of_measurement": "€",
                "icon": "mdi:battery-clock",
                "forecast": [{"time": t, "value": round(v / 1000, 3)} for t, v in zip(times, bat["plan_w"])],
                "cost_without_eur": bat["cost_without_eur"], "cost_with_eur": bat["cost_with_eur"],
                "end_soc_kwh": bat["end_soc_kwh"], "cap_kwh": bat["cap_kwh"], "max_w": bat["max_w"],
                "note": "kW per uur, + = laden; greedy plan op de p50-prijs: laden in het goedkoopste kwartiel, "
                        "ontladen in het duurste kwartiel tot de belasting"})
        # island operation per possible outage start day
        isl = o.get("island") or []
        if isl:
            self.set_state("sensor.mpc_island_week", state=isl[0].get("coast_h_p50"), attributes={
                "friendly_name": "Eilandbedrijf per uitvalsdag (7 dagen vooruit)", "unit_of_measurement": "h",
                "icon": "mdi:transmission-tower-off", "days": isl,
                "note": "coast_h = uren tot het koudste punt onder de overlevingstemperatuur valt zonder "
                        "verwarming; hours = autonomie met batterij + PV (p10/p50), alleen met batterij"})
        # comfort risk: zones whose p10 drops below their setpoint in the coming week
        al = o.get("alerts") or []
        self.set_state("sensor.mpc_comfort_risk_7d", state=len(al), attributes={
            "friendly_name": "MPC comfortrisico's komende 7 dagen", "icon": "mdi:thermometer-alert",
            "alerts": al,
            "note": "zone p10 (onderkant band) meer dan comfort_alert_margin onder het setpoint"})
