"""Goals (multi-criteria weights), ventilation and blinds for the MPC engine.

Mixed into MPCEngine. Three layers:
  guards       fast rules outside the optimiser that always win: CO2 above co2_guard_ppm in any guard room,
               bathroom humidity above rh_guard_delta, and anything a person or automation changes by hand
  limits       comfort band per zone (ATG / EN 16798-1 + band width + night window), CO2 target and maximum,
               blinds at least min_day open in daylight unless overheating threatens
  preferences  one cost in euro; the profile (input_select) sets the weights, "Eigen" takes them from sliders
"""
import math
import time
from datetime import datetime, timedelta

import numpy as np

import mpc_core as mc

DT = int(mc.DT)
WEEK = 7 * 86400

CRITERIA_DEFAULTS = {
    "profile": "input_select.mpc_profiel",
    "air": "input_select.mpc_luchtkwaliteit",
    "comfort_class": "input_select.mpc_comfortklasse",
    "night": "input_boolean.mpc_nachtverlaging",
    "night_start": "input_datetime.mpc_nacht_start",
    "night_end": "input_datetime.mpc_nacht_eind",
    "night_min": "input_number.mpc_nacht_min",
    "w_comfort": "input_number.mpc_w_comfort",          # EUR per K²h below the band (Eigen)
    "w_air": "input_number.mpc_w_lucht",                # EUR per 100 ppm·h above the target (Eigen)
    "w_price": "input_number.mpc_w_prijs",              # 0 = kWh, 1 = EUR (Eigen)
    "w_calm": "input_number.mpc_w_rust",                # EUR per heat-pump start (Eigen)
    "w_sun": "input_number.mpc_w_zon",                  # 0..1 value PV surplus at the export price (Eigen)
    "band": "input_number.mpc_bandbreedte",             # K below the preferred temperature (Eigen)
    "pref_offset": "input_number.mpc_voorkeur_offset",  # K warmer/cooler for the whole house (all preferences)
    "pref_zone": "input_number.mpc_voorkeur_{id}",      # fixed preference per zone; 0 = follow the week pattern
    "default_profile": "Balans",
}
FAN_DEFAULTS = {
    "entity": None,                     # fan entity with set_percentage
    "toggle": "input_boolean.mpc_ventilatie_actief",
    "levels": [20, 35, 50, 75, 100],
    "power_w": 40.0,                    # fan power at 100 % (CVE)
    "qv_per_pct": None,                 # m³/h per %, fitted from history when null
    "qv_offset": 0.0,
    "co2": None,                        # CO2 sensor that sees the house air (extract), for the planning model
    "co2_guard": [],                    # room sensors: above co2_guard_ppm the fan goes to 100 % at once
    "co2_guard_ppm": 1200,
    "rh_guard": None,                   # bathroom humidity minus indoor humidity (%)
    "rh_guard_delta": 10.0,
    "demand": None,                     # your own fan-demand sensor (%); at or above demand_guard MPC follows with 100 %
    "demand_guard": 99,
    "override_minutes": 60,             # a change by someone else: MPC leaves the fan alone this long
    "volume": 268.0,                    # m³ house volume
    "infiltration": 45.0,               # m³/h
    "co2_out": 420.0,
    "sp_sensor": "sensor.ventilation_sp",   # the plan as a sensor, for the UI and your own automations
    "floor_debounce_s": 20,             # hard ventilation needs react within seconds, not at the next cycle
}
BLIND_DEFAULTS = {
    "entity": None,                     # cover with set_cover_position (100 = open)
    "toggle": "input_boolean.mpc_zonwering_actief",
    "zone": None,                       # zone id behind the blinds
    "levels": [0, 25, 50, 75, 100],     # positions MPC may choose on a warm day (winter: only open/closed)
    "fc_closed": 0.65,                  # share of the solar heat that still enters when closed (inside blinds)
    "dH_closed": 0.0,                   # W/K less loss when closed: inside blinds hardly insulate
    "min_day": 100,                     # in daylight open, unless it is a warm day (shade_tout)
    "shade_tout": 15.0,                 # daytime shading (any position) only when the day's max outdoor temp exceeds this
    "min_move_minutes": 60,             # at least this long between two moves MPC makes in daylight
    "night_closed": True,               # closed after sunset for privacy, open after sunrise
    "override_hours": 4,
}


def _merge(defaults, user):
    """Merge a user configuration block over its defaults.

    Args:
        defaults: Default settings.
        user: User settings; None means the block is switched off.

    Returns:
        The merged dict, or None when ``user`` is None.
    """
    if user is None:
        return None
    out = dict(defaults)
    out.update({k: v for k, v in (user or {}).items()})
    return out


def fan_need_base(levels, a, b, E, target, qinf, cout):
    """Planning base for the fan: the smallest level whose flow keeps last week's CO2 source under the target.

    The base used to be last week's fan level at the same time, which made the plan copy whatever the guards
    did a week earlier: a 100 % night under the old regime came back every week, now that the plan (not the
    guards) rules the fan. The need-based base starts from the air instead: the CO2 production E of the same
    hours last week needs Qv = E / (target - cout) - qinf to stay under the target, so the base is the
    smallest configured level that delivers that.

    Args:
        levels: Allowed fan percentages, ascending.
        a, b: Ventilation curve Qv = a + b·pct.
        E: CO2 source per step (ppm·m³/h), from the week loop (gap-filled by the co2 model).
        target: CO2 target (ppm).
        qinf: Infiltration (m³/h).
        cout: Outdoor CO2 (ppm).

    Returns:
        Array with a level per step (float), the minimum level where nothing is needed.
    """
    levels = sorted(float(x) for x in levels)          # searchsorted needs ascending qv
    qv = [max(float(a), 0.0) + float(b) * float(x) for x in levels]
    need = np.asarray(E, float) / max(float(target) - float(cout), 100.0) - float(qinf)
    idx = np.clip(np.searchsorted(qv, need, side="left"), 0, len(levels) - 1)
    return np.asarray(levels, float)[idx]


class ActuatorMixin:

    # ------------------------------------------------------------------ configuration
    """Goals, ventilation and blinds for MPCEngine.

    Builds the optimisation context (comfort band, effective price, CO2 / fan / blind models), applies the
    guards, writes the fan and blinds, and compares the profiles with each other. See the module docstring.
    """
    def setup_actuators(self):
        """Read the criteria, fan and blinds configuration and register the state listeners.

        Called from ``initialize``. A fan or blinds block without an entity is treated as switched off.
        """
        a = self.args
        self.crit_cfg = _merge(CRITERIA_DEFAULTS, a.get("criteria") or self.cfg.get("criteria") or {})
        fan_user = a["fan"] if "fan" in a else self.cfg.get("fan")
        self.fan_cfg = _merge(FAN_DEFAULTS, fan_user) if fan_user is not None else None
        bl_user = a["blinds"] if "blinds" in a else self.cfg.get("blinds")
        self.blind_cfg = _merge(BLIND_DEFAULTS, bl_user) if bl_user is not None else None
        if self.fan_cfg and not self.fan_cfg.get("entity"):
            self.fan_cfg = None
        if self.blind_cfg and not self.blind_cfg.get("entity"):
            self.blind_cfg = None
        if self.fan_cfg:
            g = self.fan_cfg.get("co2_guard") or []
            self.fan_cfg["co2_guard"] = [g] if isinstance(g, str) else list(g)
            self.listen_state(self.on_fan, self.fan_cfg["entity"], attribute="percentage")
            # the floor: hard ventilation needs (shower, CO2, RH) react within seconds while MPC rules
            for e in [self.fan_cfg.get("demand")] + list(self.fan_cfg.get("rh_guard") or []) \
                    + list(self.fan_cfg["co2_guard"]):
                if isinstance(e, str) and "." in e:
                    self.listen_state(self.on_fan_floor, e)
        if self.blind_cfg:
            ids = [z["id"] for z in self.zones]
            zid = self.blind_cfg.get("zone") or ids[0]
            self.blind_zone = ids.index(zid) if zid in ids else 0
            self.listen_state(self.on_blind, self.blind_cfg["entity"], attribute="current_position")
        for k, e in self.crit_cfg.items():
            ents = [e.format(id=z["id"]) for z in self.zones] if isinstance(e, str) and "{id}" in e else [e]
            for e in ents:
                if isinstance(e, str) and "." in e and e.split(".")[0] in ("input_select", "input_number", "input_boolean", "input_datetime"):
                    self.listen_state(self.on_criteria, e)
        self._crit_timer = None
        for e in (self.fan_cfg or {}).get("toggle"), (self.blind_cfg or {}).get("toggle"):
            if e:
                self.listen_state(self.on_criteria, e)
        self.st.setdefault("fan_override", 0)
        self.st.setdefault("blind_override", 0)
        self.pareto = None

    def on_criteria(self, entity, attribute, old, new, kwargs):
        """A changed goal or switch: plan again right away instead of waiting up to 15 minutes."""
        if old != new:
            self.st["pareto_t"] = 0
            # debounced: a few quick clicks on + / − give one new plan, 4 s after the last one
            try:
                if self._crit_timer is not None and self.timer_running(self._crit_timer):
                    self.cancel_timer(self._crit_timer)
            except Exception:
                pass
            self._crit_timer = self.run_in(self.cycle, 4)

    # ------------------------------------------------------------------ goals
    def criteria(self):
        """Weights, comfort settings and night window from the helpers (missing helpers: Balans defaults)."""
        c = self.crit_cfg
        sel = lambda k, d=None: (self.get_state(c[k]) if c.get(k) else None) or d
        num = lambda k, d: mc_float(self.get_state(c[k]) if c.get(k) else None, d)
        prof = sel("profile", c.get("default_profile", "Balans"))
        if prof in mc.PROFILES:
            w = dict(mc.DEFAULT_WEIGHTS, **mc.PROFILES[prof])
        else:                                   # "Eigen": sliders, Balans for whatever is missing
            base = mc.PROFILES["Balans"]
            w = dict(mc.DEFAULT_WEIGHTS, **base)
            w.update({"w_under": num("w_comfort", base["w_under"]), "w_iaq": num("w_air", base["w_iaq"]),
                      "alpha": num("w_price", base["alpha"]), "w_cycle": num("w_calm", base["w_cycle"]),
                      "w_pv": num("w_sun", base["w_pv"]), "band": num("band", base["band"])})
            w["w_track"] = 0.05 * max(0.0, 1.0 - w["band"]) ** 2 + 0.002
            prof = "Eigen"
        w.update({k: v for k, v in (self.cfg.get("weights") or {}).items() if k in w})
        air = sel("air", "Normaal")
        target, cmax = mc.AIR_TARGETS.get(air, mc.AIR_TARGETS["Normaal"])
        night = self.get_state(c["night"]) == "on" if c.get("night") else False
        return {"profile": prof, "w": w, "air": air if air in mc.AIR_TARGETS else "Normaal",
                "co2_target": target, "co2_max": cmax, "cls": sel("comfort_class", "II"),
                "night": night, "night_start": sel("night_start", "23:00:00"), "night_end": sel("night_end", "06:30:00"),
                "night_min": num("night_min", 17.0)}

    def running_mean(self, grid):
        """Running mean outdoor temperature per step (EN 16798-1), from measured and forecast daily means."""
        w = self.week
        days = {}
        if w is not None:
            for t, v in zip(w["grid"], w["T_o"]):
                if np.isfinite(v):
                    days.setdefault(datetime.fromtimestamp(t).date(), []).append(v)
        fc = self.last_plan_inp_To if getattr(self, "last_plan_inp_To", None) is not None else None
        if fc is not None:
            for t, v in zip(grid, fc):
                d = datetime.fromtimestamp(t).date()
                if d not in days or len(days[d]) < 48:
                    days.setdefault(d, []).append(float(v))
        means = {d: float(np.mean(v)) for d, v in days.items()}
        out = np.zeros(len(grid))
        cache = {}
        for k, t in enumerate(grid):
            d = datetime.fromtimestamp(t).date()
            if d not in cache:
                prev = [means.get(d - timedelta(days=i)) for i in range(7, 0, -1)]
                r = mc.running_mean_outdoor(prev)
                cache[d] = r if r is not None else 10.0
            out[k] = cache[d]
        return out

    def night_mask(self, grid, cr):
        """Steps that fall inside the night setback window.

        Args:
            grid: Interval start times (epoch s).
            cr: Criteria from :meth:`criteria`.

        Returns:
            Boolean array per step, or None when night setback is off or the window is empty.
        """
        if not cr["night"]:
            return None
        def tod(s):
            """Minutes after midnight of an ``HH:MM[:SS]`` string, or None when it cannot be parsed."""
            try:
                hh, mm = str(s).split(":")[:2]
                return int(hh) * 60 + int(mm)
            except (ValueError, AttributeError):
                return None
        a, b = tod(cr["night_start"]), tod(cr["night_end"])
        if a is None or b is None or a == b:
            return None
        m = np.array([(lambda x: x.hour * 60 + x.minute)(datetime.fromtimestamp(t)) for t in grid])
        return (m >= a) | (m < b) if a > b else (m >= a) & (m < b)

    def build_ctx(self, grid, sp_base, inp, price, pv, cr, now):
        """Assemble everything the optimiser needs besides the RC model.

        Args:
            grid: Interval start times of the horizon (epoch s).
            sp_base: Normal setpoints, shape (N, NZ).
            inp: Forecast inputs (T_o, T_att, S, I, Qv).
            price: Electricity price per step (EUR/kWh).
            pv: PV forecast per step (W).
            cr: Criteria from :meth:`criteria`.
            now: Current time (epoch s).

        Returns:
            dict with pref / lower / upper (N, NZ) comfort temperatures, price_eff, co2_target, co2_max,
            trm (running mean outdoor temperature), night mask and the co2 / fan / blind models (or None).
        """
        w = cr["w"]
        self.last_plan_inp_To = inp["T_o"]
        trm = self.running_mean(grid)
        lims = np.array([mc.atg_limits(r, cr["cls"]) for r in trm])
        night = self.night_mask(grid, cr)
        nmin = np.array([float(z.get("night_min", cr["night_min"])) for z in self.zones])
        pref, lower, upper = mc.comfort_band(sp_base, w["band"], lims[:, 0], lims[:, 1], night, nmin)
        export = mc_float(self.get_state(self.cfg["export_price"]) if isinstance(self.cfg.get("export_price"), str)
                          else self.cfg.get("export_price"), 0.05)
        # how far MPC may set a thermostat above its normal setpoint: raise_max, and nothing in steps where the
        # windows are expected to get a lot of sun (pre-heating then only adds to the overshoot)
        sun = np.asarray(inp["S"], float)[:len(grid)]
        raise_k = np.where(sun >= w.get("sun_w", 1000.0), 0.0, w.get("raise_max", 0.5))
        sp_cap = np.asarray(sp_base, float) + raise_k[:, None]
        warm = np.asarray(sp_base, float) - mc.THERMOSTAT_OFFSET + w.get("warm_k", 1.0)
        ctx = {"pref": pref, "lower": lower, "upper": upper, "sp_cap": sp_cap, "warm": warm,
               "sunny": sun >= w.get("sun_w", 1000.0),
               "price_eff": mc.effective_price(price, w, pv, self.cfg.get("base_load_w", 400.0), export),
               "co2_target": cr["co2_target"], "co2_max": cr["co2_max"], "trm": trm, "night": night}
        ctx["co2"] = self.co2_model(grid, inp, now)
        ctx["fan"] = self.fan_model(grid, inp, now, ctx["co2"], cr["co2_target"])
        ctx["blind"] = self.blind_model(grid, inp, now, upper)
        return ctx

    # ------------------------------------------------------------------ ventilation
    def fan_curve(self):
        """Mechanical ventilation as a function of the fan percentage: Qv = a + b·pct.

        Returns:
            (a, b) from the configuration, else from the fitted curve, else the CVE default (0, 1.89).
        """
        f = self.fan_cfg
        if f.get("qv_per_pct"):
            return float(f.get("qv_offset") or 0.0), float(f["qv_per_pct"])
        fit = self.st.get("fan_fit")
        # a stored fit is only used when it is trustworthy: a bad fit (low r2 or a negative offset,
        # which would mean flow with the fan off) distorts both the Qv per level and the back-calculated
        # CO2 source, and has pushed the night plan to 100 % without any floor reason
        if fit and float(fit.get("r2", 0.0)) >= 0.3 and float(fit.get("a", 0.0)) >= 0.0:
            return float(fit["a"]), float(fit["b"])
        return 0.0, 1.89

    def fit_fan_curve(self, data):
        """Mechanical ventilation (m³/h) against the fan percentage: Qv = a + b·pct (least squares)."""
        if not self.fan_cfg or "fan" not in data:
            return None
        x, y = data["fan"], data["Qv_raw"]
        ok = np.isfinite(x) & np.isfinite(y) & (x > 0)
        if ok.sum() < 50 or np.ptp(x[ok]) < 15:
            return {"skipped": f"te weinig spreiding in de ventilatorstand ({int(ok.sum())} kwartieren)"}
        A = np.column_stack([np.ones(ok.sum()), x[ok]])
        a, b = np.linalg.lstsq(A, y[ok], rcond=None)[0]
        r2 = 1 - np.sum((A @ [a, b] - y[ok]) ** 2) / max(np.sum((y[ok] - y[ok].mean()) ** 2), 1e-9)
        if b <= 0.2:
            return {"skipped": f"onaannemelijke helling {b:.2f} m³/h per %"}
        if a < 0.0:
            return {"skipped": f"negatieve kant {a:.1f} m³/h (fan uit zou zuigen)"}
        if r2 < 0.3:
            return {"skipped": f"curve verklaart bijna niks (r² {r2:.2f}), standaardcurve gehouden"}
        self.st["fan_fit"] = {"a": round(float(a), 1), "b": round(float(b), 3), "r2": round(float(r2), 3), "n": int(ok.sum())}
        return self.st["fan_fit"]

    def co2_model(self, grid, inp, now):
        """CO2 model of the house for the horizon.

        The source term E (ppm·m³/h) is the back-calculated emission at the same time last week (or yesterday),
        the start value is the current reading of the planning sensor.

        Args:
            grid: Interval start times (epoch s).
            inp: Forecast inputs (unused, kept for symmetry with the other models).
            now: Current time (epoch s).

        Returns:
            dict with C0, E, qinf, V, cout, or None without a usable CO2 sensor.
        """
        f = self.fan_cfg
        if not f or not f.get("co2"):
            return None
        C0 = mc_float(self.get_state(f["co2"]), None)
        if C0 is None or not (300 < C0 < 5000):
            return None
        E = None
        w = self.week
        if w is not None and "E" in w:
            E = np.array([self.week_at("E", t - WEEK) for t in grid], dtype=float)
            if np.isnan(E).mean() > 0.5:
                E2 = np.array([self.week_at("E", t - 86400 * math.ceil((t - now + DT) / 86400)) for t in grid], dtype=float)
                E = np.where(np.isnan(E), E2, E)
            med = np.nanmedian(w["E"]) if np.isfinite(w["E"]).any() else 15000.0
            # steps without last-week data get the median of the SAME HOUR in the past week, not of the
            # whole week: a whole-week median carries daytime occupancy (or a guest) into the night and
            # drove the night fan to 100 % while the room itself needed nothing
            gh = np.array([datetime.fromtimestamp(t).hour for t in grid], int)
            med_h = np.full(24, med)
            if len(w["grid"]):
                wh = np.array([datetime.fromtimestamp(t).hour for t in w["grid"]], int)
                for h in range(24):
                    v = np.asarray(w["E"])[(wh == h) & np.isfinite(np.asarray(w["E"]))]
                    if len(v):
                        med_h[h] = float(np.median(v))
            E = np.where(np.isnan(E), med_h[gh], E)
        if E is None:
            E = np.full(len(grid), 15000.0)
        return {"C0": C0, "E": E, "qinf": f["infiltration"], "V": f["volume"], "cout": f["co2_out"]}

    def fan_floor(self):
        """(100.0, reason) while a hard ventilation need is active (demand / RH / CO2), else (None, None).

        The thresholds are exactly the guards of :meth:`fan_guard`; this is the realtime side that used
        to rule the fan directly, now reduced to a floor under the MPC plan.
        """
        f = self.fan_cfg
        if f.get("demand"):
            dm = mc_float(self.get_state(f["demand"]), None)
            if dm is not None and dm >= f["demand_guard"]:
                return 100.0, f"eigen ventilatielogica vraagt {dm:.0f} %"
        if f.get("rh_guard"):
            rh = mc_float(self.get_state(f["rh_guard"]), None)
            if rh is not None and rh > f["rh_guard_delta"]:
                return 100.0, f"badkamer vochtig (+{rh:.0f} %)"
        hi = [mc_float(self.get_state(e), None) for e in f["co2_guard"]]
        hi = [v for v in hi if v is not None and v < 4900]
        if hi and max(hi) > f["co2_guard_ppm"]:
            return 100.0, f"CO2 {max(hi):.0f} ppm"
        return None, None

    def fan_guard(self, now):
        """Returns (fixed value for now or None, reason)."""
        f = self.fan_cfg
        if now < self.st.get("fan_override", 0):
            cur = mc_float(self.get_state(f["entity"], attribute="percentage"), None)
            return cur, "handmatig gewijzigd"
        val, why = self.fan_floor()
        if val is not None:
            self.st["fan_guard_until"] = now + 1800
            return val, why
        if now < min(float(self.st.get("fan_guard_until", 0) or 0.0), now + 1800):
            return 100.0, "nadraaien na bewaking"
        return None, None

    def on_fan_floor(self, entity, attribute, old, new, kwargs):
        """A demand/RH/CO2 sensor changed: check the floor soon (debounced), not at the next cycle."""
        if self.mode() != "active" or not self.fan_active():
            return
        try:
            if getattr(self, "_floor_timer", None) is not None and self.timer_running(self._floor_timer):
                self.cancel_timer(self._floor_timer)
        except Exception:
            pass
        self._floor_timer = self.run_in(self._fan_floor_now, int(self.fan_cfg.get("floor_debounce_s", 20)))

    def _fan_floor_now(self, kwargs):
        """Write the floor when a hard need is active. Only ever up, never down, and never during a
        manual override: the MPC plan takes the fan back down once the need has passed."""
        f = self.fan_cfg
        now = time.time()
        if now < self.st.get("fan_override", 0):
            return
        val, why = self.fan_floor()
        if val is None:
            return
        cur = mc_float(self.get_state(f["entity"], attribute="percentage"), None)
        if self.get_state(f["entity"]) == "off":
            cur = 0.0
        if cur is not None and cur >= val - 2:
            return
        self.st["fan_guard_until"] = now + 1800
        self.written[f["entity"]] = (val, now)
        self.call_service("fan/set_percentage", entity_id=f["entity"], percentage=int(val))
        self.event(f"Ventilatie-vloer actief ({why}): fan naar {val:.0f} %; het MPC-plan neemt het weer "
                   "over zodra de nood voorbij is")

    def publish_fan_sp(self, opt, mode):
        """sensor.ventilation_sp: the fan level MPC wants right now, including an active floor.

        Args:
            opt: Optimiser result with the ``fan`` plan (or None).
            mode: Current mode ("active" / "shadow" / "fallback").
        """
        f = self.fan_cfg
        if not f:
            return
        now = time.time()
        plan = None if not opt or opt.get("fan") is None else [int(round(float(v))) for v in opt["fan"][:12]]
        floor = None
        if now < self.st.get("fan_override", 0):
            floor = "handmatig gewijzigd"
        else:
            val, why = self.fan_floor()
            if val is not None:
                floor = why
            elif time.time() < min(float(self.st.get("fan_guard_until", 0) or 0.0), time.time() + 1800):
                floor = "nadraaien na bewaking"
        want = None if plan is None else plan[0]
        if floor is not None and floor != "handmatig gewijzigd":
            want = 100
        cur = mc_float(self.get_state(f["entity"], attribute="percentage"), None)
        if self.get_state(f["entity"]) == "off":
            cur = 0.0
        if want is None:
            want = int(cur) if cur is not None else 0
        attrs = {
            "friendly_name": "Ventilatie-setpoint (MPC)", "icon": "mdi:fan-chevron-up",
            "unit_of_measurement": "%", "state_class": "measurement",
            "plan_3h": plan, "vloer": floor,
            "mpc_stuurt": bool(mode == "active" and self.fan_active()),
            "uitleg": "MPC plant de ventilator; harde behoeften (douche, CO2, vocht) mogen hem alleen "
                      "omhoog zetten en gelden 30 minuten",
        }
        self.set_state(f.get("sp_sensor") or "sensor.ventilation_sp", state=str(want), attributes=attrs)

    def fan_model(self, grid, inp, now, co2, target=1000.0):
        """Fan model for the optimiser.

        The planning base is the smallest level that keeps last week's CO2 production under the target
        (see :meth:`fan_need_base`): the plan starts from what the air needs, not from a copy of last
        week's fan level. Steps covered by a guard or a manual change are fixed; in shadow mode (or with
        the fan switch off) the first hour is fixed at the current level.

        Args:
            grid: Interval start times (epoch s).
            inp: Forecast inputs (unused).
            now: Current time (epoch s).
            co2: CO2 model or None (its E drives the base).
            target: CO2 target (ppm) of the active air-quality setting.

        Returns:
            dict with levels, base, fixed (NaN = free), qv_a, qv_b, power_w and current, or None without a fan.
        """
        f = self.fan_cfg
        if not f:
            return None
        a, b = self.fan_curve()
        cur = mc_float(self.get_state(f["entity"], attribute="percentage"), None)
        if self.get_state(f["entity"]) == "off":
            cur = 0.0
        if co2 is not None:
            E = np.where(np.isfinite(co2["E"]), co2["E"], 15000.0)
            base = fan_need_base(f["levels"], a, b, E, target, co2["qinf"], co2["cout"])
        else:
            base = np.full(len(grid), float(min(f["levels"])))
        fixed = np.full(len(grid), np.nan)
        val, why = self.fan_guard(now)
        self.fan_guard_reason = why
        if val is not None:
            until = max(self.st.get("fan_override", 0), self.st.get("fan_guard_until", 0), now + DT)
            fixed[grid < until] = val
        elif self.mode() != "active" or not self.fan_active():
            # nothing is written: the first hour stays what it is, like the setpoints in shadow mode
            if cur is not None:
                fixed[:4] = cur
        # the fan follows the CO2 need (the smallest level that covers it), the guards/floor may only push
        # it UP. Left free, the optimiser used it as a cooling knob against its own predicted over-temperature
        # (kh_warm), which blew heated air outside all night at 100 % without any floor reason.
        fixed = np.where(np.isnan(fixed), base, fixed)
        return {"levels": [float(x) for x in f["levels"]], "base": base, "fixed": fixed, "qv_a": a, "qv_b": b,
                "power_w": float(f["power_w"]), "current": cur}

    def fan_active(self):
        """True when a fan is configured and its MPC switch is on (or it has no switch)."""
        f = self.fan_cfg
        return bool(f) and (not f.get("toggle") or self.get_state(f["toggle"]) == "on")

    def on_fan(self, entity, attribute, old, new, kwargs):
        """State listener: a fan change MPC did not make starts a fan override of override_minutes."""
        v = mc_float(new, None)
        if v is None or self.mode() != "active" or not self.fan_active():
            return
        mine = self.written.get(entity)
        if mine and abs(mine[0] - v) < 3 and time.time() - mine[1] < 300:
            return
        self.st["fan_override"] = time.time() + self.fan_cfg["override_minutes"] * 60
        self.event(f"Ventilator met de hand of door een automation op {v:.0f} % gezet: "
                   f"MPC laat hem {self.fan_cfg['override_minutes']} min met rust")

    # ------------------------------------------------------------------ blinds
    def daylight(self, grid):
        """Sun above the horizon (simple solar position from the HA location)."""
        lat = math.radians(float(self.blind_cfg.get("latitude") or getattr(self, "_lat", None) or 52.2))
        lon = float(self.blind_cfg.get("longitude") or getattr(self, "_lon", None) or 6.9)
        out = np.zeros(len(grid), bool)
        for k, t in enumerate(grid + DT / 2):
            d = datetime.utcfromtimestamp(t)
            n = d.timetuple().tm_yday
            decl = math.radians(23.44) * math.sin(2 * math.pi * (284 + n) / 365)
            hour = d.hour + d.minute / 60 + lon / 15
            ha = math.radians(15 * (hour - 12))
            el = math.asin(math.sin(lat) * math.sin(decl) + math.cos(lat) * math.cos(decl) * math.cos(ha))
            out[k] = el > math.radians(-2)
        return out

    def blind_model(self, grid, inp, now, upper):
        """Blinds model for the optimiser.

        At night they are closed (privacy, ``night_closed``). On a cold day they are open all daylight, because
        then the sun on the windows is always a gain with good planning and inside blinds hardly insulate. Only on
        a warm day (forecast maximum above ``shade_tout``, 15 °C: late spring, summer, early autumn) may the
        optimiser choose a position in daylight, from ``levels`` (also halfway). Moves cost ``w_move_blind`` in
        the plan and are written at most once per ``min_move_minutes``, so the blinds don't keep moving.

        Args:
            grid: Interval start times (epoch s).
            inp: Forecast inputs (T_o is used for the daily maximum).
            now: Current time (epoch s).
            upper: Upper comfort limits (N, NZ) (reserved for a future overheating criterion).

        Returns:
            dict with zone, levels, base, fixed, fc, dH, day, close_ok, min_day and current, or None.
        """
        bc = self.blind_cfg
        if not bc:
            return None
        day = self.daylight(grid)
        cur = mc_float(self.get_state(bc["entity"], attribute="current_position"), None)
        night_pos = 0.0 if bc.get("night_closed", True) else 100.0
        base = np.where(day, 100.0, night_pos)
        # shading in daylight only on a warm day: forecast outdoor max above shade_tout
        dates = [datetime.fromtimestamp(t).date() for t in grid]
        tmax = {}
        for d, v in zip(dates, inp["T_o"]):
            tmax[d] = max(tmax.get(d, -99), float(v))
        close_ok = np.array([tmax[d] > bc.get("shade_tout", bc.get("close_hot_tout", 15.0)) for d in dates])
        # fixed unless it is daytime on a hot day: night = closed, a normal day = open
        fixed = np.where(day & close_ok, np.nan, base)
        if now < self.st.get("blind_override", 0) and cur is not None:
            fixed[grid < self.st["blind_override"]] = cur
            self.blind_guard_reason = "handmatig bediend"
        else:
            self.blind_guard_reason = None
            if (self.mode() != "active" or not self.blind_active()) and cur is not None:
                fixed[:2] = cur
        self.blind_fixed_now = not np.isnan(fixed[0])
        return {"zone": self.blind_zone, "levels": [float(x) for x in bc["levels"]], "base": base, "fixed": fixed,
                "fc": float(bc["fc_closed"]), "dH": float(bc["dH_closed"]), "day": day, "close_ok": close_ok,
                "min_day": float(bc["min_day"]), "current": cur}

    def blind_active(self):
        """True when blinds are configured and their MPC switch is on (or it has no switch)."""
        b = self.blind_cfg
        return bool(b) and (not b.get("toggle") or self.get_state(b["toggle"]) == "on")

    def on_blind(self, entity, attribute, old, new, kwargs):
        """State listener: a blind movement MPC did not make starts a blinds override of override_hours."""
        v = mc_float(new, None)
        if v is None or self.mode() != "active" or not self.blind_active():
            return
        mine = self.written.get(entity)
        if mine and abs(mine[0] - v) < 6 and time.time() - mine[1] < 600:
            return
        if old is not None and mc_float(old, None) is not None and abs(mc_float(old, 0) - v) < 2:
            return
        self.st["blind_override"] = time.time() + self.blind_cfg["override_hours"] * 3600
        self.event(f"Zonwering met de hand op {v:.0f} % gezet: MPC laat hem {self.blind_cfg['override_hours']} u met rust")

    # ------------------------------------------------------------------ writing
    def write_actuators(self, opt):
        """Write the first step of the fan and blinds plan when MPC controls them.

        Small differences (fan < 3 %, blinds < 5 %) are not written, and the blinds are left alone during an
        override.

        Args:
            opt: Optimiser result with ``fan`` and ``blind`` arrays (or None).
        """
        now = time.time()
        if self.fan_cfg and self.fan_active() and opt.get("fan") is not None and self.get_state(self.fan_cfg["entity"]) is not None:
            v = int(round(float(opt["fan"][0])))
            cur = mc_float(self.get_state(self.fan_cfg["entity"], attribute="percentage"), None)
            if self.get_state(self.fan_cfg["entity"]) == "off":
                cur = 0.0
            if cur is None or abs(cur - v) >= 3:
                self.written[self.fan_cfg["entity"]] = (v, now)
                self.call_service("fan/set_percentage", entity_id=self.fan_cfg["entity"], percentage=v)
        if self.blind_cfg and self.blind_active() and opt.get("blind") is not None and self.get_state(self.blind_cfg["entity"]) is not None:
            v = int(round(float(opt["blind"][0])))
            cur = mc_float(self.get_state(self.blind_cfg["entity"], attribute="current_position"), None)
            # a free (warm-day) position is written at most once per min_move_minutes; the fixed night/day
            # positions (closing at dusk, opening at dawn) go through at once
            last = self.st.get("blind_last_move", 0)
            calm = getattr(self, "blind_fixed_now", True) or now - last >= self.blind_cfg.get("min_move_minutes", 60) * 60
            if now >= self.st.get("blind_override", 0) and calm and (cur is None or abs(cur - v) >= 5):
                self.st["blind_last_move"] = now
                self.written[self.blind_cfg["entity"]] = (v, now)
                self.call_service("cover/set_cover_position", entity_id=self.blind_cfg["entity"], position=v)

    # ------------------------------------------------------------------ trade-off between profiles
    def compute_pareto(self, kwargs=None):
        """Plan once per profile (warm start from the active plan, one pass) and keep the measures, so the
        dashboard can show what each choice would cost and deliver. Runs at most once an hour, in the background."""
        if self.last_plan:
            self.run_background("pareto", self._pareto_job)

    def _pareto_job(self):
        """Background part of :meth:`compute_pareto`."""
        lp = self.last_plan
        t0 = time.time()
        try:
            rows = []
            decs = {}
            cr = lp["criteria"]
            for name in list(mc.PROFILES) + (["Eigen"] if cr["profile"] == "Eigen" else []):
                if name == cr["profile"]:
                    terms = lp["opt"]["terms"]
                    decs[name] = lp["opt"]["decisions"]
                else:
                    w = dict(mc.DEFAULT_WEIGHTS, **mc.PROFILES[name])
                    w.update({k: v for k, v in (self.cfg.get("weights") or {}).items() if k in w})
                    cr2 = dict(cr, w=w)
                    ctx = self.build_ctx(lp["grid"], lp["sp_base"], lp["inp"], lp["price"], lp["pv"], cr2, lp["t0"])
                    ctx["term_scale"] = (lp.get("ctx") or {}).get("term_scale", 1.0)
                    o = mc.optimise((self.est.Ad, self.est.Bd), lp.get("p", self.p), self.plant, lp["x0"], lp["d0"], lp["inp"],
                                    lp["sp_base"], lp["sup_base"], ctx, sup_limits=tuple(self.cfg["supply_limits"]),
                                    fixed_zones=lp["fixed"], weights=w, passes=1, init=lp["opt"]["decisions"],
                                    **({} if self.level["caps"]["supply_control"] else {"sup_delta": (0,)}))
                    terms = o["terms"]
                    decs[name] = o["decisions"]
                rows.append({"profile": name, "active": name == cr["profile"],
                             **{k: (None if terms.get(k) is None else round(float(terms[k]), 2))
                                for k in ("kwh", "energie", "kh_onder", "kh_voorkeur", "kh_boven", "ppmh", "co2_max", "starts")}})
            with self._model_lock:
                # dec keeps each profile's block decisions, so the 7-day outlook can price a whole week per profile
                self.pareto = {"t": int(time.time()), "rows": rows, "seconds": round(time.time() - t0, 1), "dec": decs}
                self.st["pareto_t"] = time.time()
                self.write_json(self.mode(), time.time())
        except Exception as err:
            self.log(f"profile comparison failed: {err!r}", level="WARNING")


def mc_float(v, default):
    """Float value of ``v``, or ``default`` when it is missing, not numeric or not finite."""
    try:
        f = float(v)
        return f if math.isfinite(f) else default
    except (TypeError, ValueError):
        return default