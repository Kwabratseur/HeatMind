"""Summer cooling for the MPC engine: robust season switch and non-condensing floor cooling.

Mixed into MPCEngine as CoolingMixin. Three layers:

  season    a robust summer/winter switch: the EN 16798-1 running mean of the daily mean outdoor
            temperature with hysteresis (on at ``summer_trm_on`` = 18 °C, off at ``summer_trm_off``
            = 15 °C), a ``persist_h`` confirmation window before either flip, and a calendar window
            (``months``, default May-September). December therefore never cools: a warm day moves a
            7-day mean by a degree at most, and outside the window cooling stays off whatever happens.
  cooling   non-condensing only: the cooling supply temperature follows the indoor dew point plus
            ``dew_margin_k`` (3 K). No dew-point reading, or a dew point that would push the supply
            above ``supply_max``, blocks cooling completely (and stops it at once while running).
  valves    per zone, a Tado zone valve opens by writing the zone setpoint ``valve_sp_k`` above the
            room temperature (ceiling 25 °C: Tado never accepts more, so cooling is preventive and
            keeps rooms under the band rather than rescuing an overheated house). Hysteresis per zone
            around the upper comfort band, compressor protection (min run / min idle / swaps per day).

In summer (and with the hand CV mode on Koelen or Uit) the heating plan is vetoed: MPC writes no
heating setpoints and no supply setpoint. Hand Verwarmen does the opposite: the heating plan runs
and the work mode stays on heating, also in summer.
Night cooling in summer runs through the fan: the optimiser already weighs ventilation heat
removal against the upper comfort band, price and CO2, so it vents cool night air when the model
says it pays. The tracking rows of a summer cycle are flagged "bad": the heating plan is not
applied, so its predictions must not count against the model.
"""
import math
import time
from datetime import datetime

import numpy as np

import mpc_core as mc
from mpc_actuators import mc_float

COOL_DEFAULTS = {
    "enabled": True,
    "climate": "climate.heating_tuya_heat_pump_local_d0xizu",       # hvac_mode heat/cool/off
    "setpoint": "number.heating_tuya_heat_pump_local_d0xizu_cooling_setpoint",
    "t_indoor": "sensor.average_air_temperature",                    # house mean for the dew point
    "rh_indoor": "sensor.average_house_humidity",
    "dew_margin_k": 3.0,       # cooling supply at least this above the indoor dew point
    "supply_min": 12.0,         # never below the machine's own cooling floor
    "supply_max": 20.0,         # above this floor cooling barely cools; higher dew point = block
    "valve_sp_k": 1.5,         # zone setpoint this far above the room temperature opens the valve
    "on_k": 0.7,                # a zone this far below its upper comfort band opens its valve
    "off_k": 0.2,               # a zone this far below the band closes it again (hysteresis)
    "min_run_min": 30,          # compressor protection: stay on at least this long
    "min_idle_min": 30,          # and off at least this long before the next start
    "max_swaps_per_day": 6,
    "summer_trm_on": 18.0,      # running-mean outdoor temperature that starts summer
    "summer_trm_off": 15.0,     # and ends it (hysteresis, both need persist_h confirmation)
    "persist_h": 12.0,          # a flip must still hold after this many hours
    "months": [5, 6, 7, 8, 9],   # calendar window; cooling outside these months never runs
    "sensor": "sensor.mpc_cooling",
    # how the heat pump is actually switched: the Tuya work-mode select is the primary route (the climate
    # entity alongside it keeps hvac_mode heat/cool/off as a best-effort fallback)
    "work_mode": "select.tuya_heat_pump_local_d0xizu_work_mode",
    "work_heat": "Hot Water + Heating",
    "work_cool": "Hot Water + Cooling",
    "work_off": "Hot Water",          # handmatig Uit: de warmtepomp doet dan alleen nog tapwater
    # sub-dew-point cooling (convector fans): the dew point no longer blocks, the supply follows the cooling
    # demand down to this floor; it never goes below the machine's own supply_min unless set here explicitly
    "sub_dew_floor": 12.0,
    "fans": None,                     # optional: entity of the convector fans (switch.* or a power sensor);
                                      # sub-dew cooling then requires it to actually run
    "fans_min_w": 5.0,
    "capacity": "sensor.tuya_heat_pump_local_d0xizu_heating_cooling_capacity",
                                      # measured heating/cooling capacity of the heat pump; while
                                      # cool_running this becomes attribute cool_w (W, abs) so the
                                      # sankey can draw a "Cooling" lane next to the other heat flows
    "cv_modus": "input_select.mpc_cv_modus",                      # Auto / Verwarmen / Koelen / Uit (optional)
    "sub_dew_helper": "input_boolean.mpc_koelen_onder_dauwpunt",  # optional helper, default off
}


def dew_point(t, rh):
    """Indoor dew point (°C) from air temperature (°C) and relative humidity (%), Magnus formula."""
    if t is None or rh is None:
        return None
    rh = min(max(float(rh), 1.0), 100.0)
    t = float(t)
    g = math.log(rh / 100.0) + 17.62 * t / (243.12 + t)
    return 243.12 * g / (17.62 - g)


class CoolingMixin:

    # ------------------------------------------------------------------ setup
    def setup_cooling(self):
        """Read the cooling configuration; called from ``initialize``."""
        user = self.cfg.get("cooling")
        self.cool_cfg = dict(COOL_DEFAULTS, **(user or {})) if user is not None else None
        if self.cool_cfg is None or not self.cool_cfg.get("climate"):
            self.cool_cfg = None
        if self.cool_cfg and not self.cool_cfg.get("enabled"):
            self.cool_cfg = None
        self.summer = bool(self.st.get("cool_summer")) if self.cool_cfg else False
        if self.cool_cfg:
            self._cool_helper_init()
            self.log("cooling: non-condensing floor cooling armed (only in a robust summer)")

    # ------------------------------------------- helpers, hand mode and sub-dew cooling
    def _cool_helper_init(self):
        """Lees de koelmodus-helpers eenmalig en houd ze daarna bij via events.

        AppDaemon vult zijn state-cache alleen bij de start van het proces: helpers die later worden
        aangemaakt geeft get_state() voor altijd None, terwijl listen_state gewoon werkt (hetzelfde
        patroon als de leermodus-helpers in mpc_learn.py)."""
        f = self.cool_cfg
        self._cool_vals = {}
        for eid in (f.get("cv_modus"), f.get("sub_dew_helper")):
            if not eid:
                continue
            try:
                v = self.get_state(eid)
            except Exception:
                v = None
            if v not in (None, "", "unavailable", "unknown"):
                self._cool_vals[eid] = v
            try:
                self.listen_state(self._cool_helper_cb, eid)
            except Exception:
                pass

    def _cool_helper_cb(self, entity, attribute, old, new, kwargs):
        """Live update van een koelmodus-helper (zie _cool_helper_init)."""
        vals = getattr(self, "_cool_vals", None)
        if vals is None:
            return
        if new in (None, "", "unavailable", "unknown"):
            vals.pop(entity, None)
        else:
            vals[entity] = new

    def cool_override(self):
        """The hand CV mode: (modus, bron) with modus in auto/heat/cool/off; without the helper "auto".

        Returns:
            ("auto"|"heat"|"cool"|"off", "auto"|"hand"); an unknown option falls back to auto.
        """
        f = self.cool_cfg
        if not f:
            return "auto", "auto"
        v = getattr(self, "_cool_vals", {}).get(f.get("cv_modus"))
        if v is None:
            return "auto", "auto"
        ov = {"auto": "auto", "verwarmen": "heat", "koelen": "cool", "uit": "off"}.get(str(v).lower(), "auto")
        return ov, ("hand" if ov != "auto" else "auto")

    def cool_heat_veto(self):
        """True when the heating plan must NOT be applied this cycle (robust summer, or hand cool/off)."""
        ov = self.cool_override()[0]
        if ov in ("cool", "off"):
            return True
        if ov == "heat":
            return False
        return bool(self.summer)

    def sub_dew_allowed(self):
        """(allowed, fans_ok) for cooling below the indoor dew point.

        The helper must be on; when apps.yaml names a convector-fans entity, it must also actually run
        (a switch that is on, or a power above ``fans_min_w``), otherwise the control falls back to
        non-condensing cooling."""
        f = self.cool_cfg
        if not f:
            return False, None
        on = str(getattr(self, "_cool_vals", {}).get(f.get("sub_dew_helper")) or "off") == "on"
        fans_ok = None
        ent = f.get("fans")
        if ent:
            cur = self.get_state(ent)
            if cur in (None, "", "unavailable", "unknown"):
                fans_ok = False
            elif cur == "on":
                fans_ok = True
            else:
                try:
                    fans_ok = float(cur) >= float(f.get("fans_min_w", 5.0))
                except (TypeError, ValueError):
                    fans_ok = cur == "on"
        return on and fans_ok is not False, fans_ok

    def cool_hand_heat_write(self):
        """Hand heat mode: the work mode sits on heating, also in the middle of summer."""
        if self.cool_cfg and self.cool_override()[0] == "heat":
            self._write_hvac("heat")

    def _hand_note(self, key, text, hours=6.0):
        """One event + notification per hand-mode period (debounced like the dew-point note)."""
        now = time.time()
        tkey = "cool_hand_note_" + key
        if now - self.st.get(tkey, 0) > hours * 3600:
            self.st[tkey] = now
            self.event(text)
            try:
                self.call_service("persistent_notification/create", notification_id="mpc_cooling_" + key,
                                  title="MPC: CV-modus", message=text)
            except Exception:
                pass

    # ------------------------------------------------------------------ season
    def season(self, t_out, now):
        """Update the daily-mean outdoor log and the summer/winter state.

        Args:
            t_out: Measured outdoor temperature (°C, one reading per cycle).
            now: Current time (epoch s).

        Returns:
            True in robust summer (heating vetoed, cooling allowed).
        """
        f = self.cool_cfg
        if not f:
            return False
        if t_out is not None and np.isfinite(t_out):
            key = datetime.fromtimestamp(now).strftime("%Y-%m-%d")
            daily = self.st.setdefault("cool_daily", {})
            day = daily.setdefault(key, [0.0, 0])
            day[0] += float(t_out)
            day[1] += 1
            keys = sorted(daily)
            for k in keys[:-10]:
                daily.pop(k, None)
            means = [daily[k][0] / daily[k][1] for k in sorted(daily)]
            self.cool_trm = mc.running_mean_outdoor(means)
        trm = getattr(self, "cool_trm", None)
        month = datetime.fromtimestamp(now).month
        in_window = not f.get("months") or month in f["months"]
        cur = bool(self.st.get("cool_summer"))
        want = cur
        if trm is not None:
            if not cur and trm >= f["summer_trm_on"] and in_window:
                want = True
            if cur and (trm <= f["summer_trm_off"] or not in_window):
                want = False
        if want != cur:
            pend = self.st.get("cool_pending") or {}
            if pend.get("to") == want and now - pend.get("t", 0) >= f["persist_h"] * 3600:
                self.st.pop("cool_pending", None)
                self.st["cool_summer"] = want
                self.summer = want
                self._season_flipped(want)
            else:
                self.st["cool_pending"] = {"to": want, "t": now}
        else:
            self.st.pop("cool_pending", None)
        return bool(self.st.get("cool_summer"))

    def _season_flipped(self, summer):
        """Bookkeeping, event and notification when the season actually flips."""
        self.st["cool_flip_t"] = time.time()
        self.st.pop("cool_valves", None)
        if summer:
            self.event("Zomermodus actief: verwarming gepauzeerd; er wordt alleen niet-condenserend "
                       "gekoppeld boven het dauwpunt")
            try:
                self.call_service("persistent_notification/create", notification_id="mpc_summer",
                                  title="MPC: zomermodus",
                                  message="De verwarming staat deze zomer gepauzeerd. MPC koelt alleen met "
                                          "vloerwater boven het dauwpunt en ventileert 's nachts tegen het "
                                          "oververhitten. Details: sensor.mpc_cooling.")
            except Exception:
                pass
        else:
            self.event("Zomer voorbij: MPC schakelt terug op verwarming")
            self._write_hvac("heat")

    # ------------------------------------------------------------------ control
    def indoor_dew_point(self):
        """Dew point of the house air (°C), or None without usable sensors."""
        f = self.cool_cfg
        if not f:
            return None
        t = mc_float(self.get_state(f["t_indoor"]), None)
        rh = mc_float(self.get_state(f["rh_indoor"]), None)
        return dew_point(t, rh)

    def cool_supply(self, dp):
        """Cooling supply temperature (°C), or None when cooling is blocked.

        Without sub-dew permission the supply stays at least ``dew_margin_k`` above the indoor dew
        point; a missing dew point, or one that would push the supply above ``supply_max``, blocks
        cooling completely. With the sub-dew helper on (and the convector fans, when configured,
        actually running) the dew point no longer blocks and the supply follows the cooling demand
        down to ``sub_dew_floor``."""
        f = self.cool_cfg
        if not f:
            return None
        if self.sub_dew_allowed()[0]:
            return round(min(max(f["sub_dew_floor"], f["supply_min"]), f["supply_max"]), 1)
        if dp is None or dp + f["dew_margin_k"] > f["supply_max"] + 0.05:
            return None
        return round(min(max(dp + f["dew_margin_k"], f["supply_min"]), f["supply_max"]), 1)

    def summer_control(self, opt, ctx, m, sp_base, overridden):
        """Cooling branch of an active cycle: no heating writes, cooling valves and hvac instead.

        Runs in robust summer (hand mode auto), but also on request with the hand CV mode on
        Koelen; hand Uit turns everything down here and returns. Hand Verwarmen never reaches this
        branch (the engine then applies the normal heating plan).

        Args:
            opt: Optimiser result (unused here, kept for symmetry with ``apply``).
            ctx: Planning context; ``upper`` (N, NZ) comfort limits.
            m: Last-interval measurements (``Tz`` per zone).
            sp_base: Normal setpoints (N, NZ); non-valve zones follow them in summer.
            overridden: Zones MPC must not write (manual override).
        """
        f = self.cool_cfg
        now = time.time()
        if not f:
            return
        ov = self.cool_override()[0]
        if ov == "off":
            # handmatig Uit: geen kleppen, geen koelmodus, de warmtepomp doet alleen nog tapwater
            dp = self.indoor_dew_point()
            self.st["cool_valves"] = {z["id"]: False for z in self.zones}
            self.st["cool_running"] = False
            self.st["cool_need"] = False
            self.st["cool_sub"] = False
            self.st["cool_fans_ok"] = None
            self.st["cool_dp"] = None if dp is None else round(dp, 1)
            self.st["cool_supply"] = None
            self._write_hvac("off")
            self._hand_note("uit", "CV-modus staat handmatig op Uit: de warmtepomp doet alleen nog tapwater")
            return
        if not self.summer and ov != "cool":
            return
        if ov == "cool" and not self.summer:
            self._hand_note("koelenwinter",
                            "CV-modus staat handmatig op Koelen, buiten het zomerseizoen: op eigen verzoek")
        upper = np.asarray(ctx["upper"], float)[0]
        Tz = np.asarray(m["Tz"], float)[:mc.NC]
        dp = self.indoor_dew_point()
        sub, fans_ok = self.sub_dew_allowed()
        supply = self.cool_supply(dp)
        blocked = supply is None

        # per-zone valve hysteresis around the upper comfort band
        valves = self.st.get("cool_valves") or {}
        for z, zone in enumerate(self.zones):
            zid = zone["id"]
            if not np.isfinite(Tz[z]) or not np.isfinite(upper[z]):
                valves[zid] = False
                continue
            if Tz[z] > upper[z] - f["on_k"]:
                valves[zid] = True
            elif Tz[z] < upper[z] - f["off_k"]:
                valves[zid] = False
        self.st["cool_valves"] = valves
        need = any(valves.values()) and not blocked

        # compressor with min run / min idle / a daily swap cap; the dew point beats the protection
        key = datetime.fromtimestamp(now).strftime("%Y-%m-%d")
        swaps = self.st.get("cool_swaps") or {}
        if swaps.get("d") != key:
            swaps = {"d": key, "n": 0}
        running = bool(self.st.get("cool_running"))
        if running and (blocked or (not need and now - self.st.get("cool_on_t", 0) >= f["min_run_min"] * 60)):
            running = False
            self.st["cool_off_t"] = now
            swaps["n"] += 1
            if blocked and now - self.st.get("cool_dew_note", 0) > 6 * 3600:
                self.st["cool_dew_note"] = now
                self.event("Koelen gestopt: dauwpunt te hoog voor niet-condenserend koelen "
                           f"(dauwpunt {dp:.1f} °C)" if dp is not None else
                           "Koelen geblokkeerd: geen bruikbaar dauwpunt")
                try:
                    self.call_service("persistent_notification/create", notification_id="mpc_dewpoint",
                                      title="MPC: koelen gestopt (dauwpunt)",
                                      message="Het dauwpunt in huis is te hoog voor niet-condenserend koelen; "
                                              "MPC stopt de warmtepomp-koelmodus en ventileert alleen.")
                except Exception:
                    pass
        if (not running) and need and not blocked \
                and now - self.st.get("cool_off_t", 0) >= f["min_idle_min"] * 60 \
                and swaps["n"] < f["max_swaps_per_day"]:
            running = True
            self.st["cool_on_t"] = now
            swaps["n"] += 1
        self.st["cool_swaps"] = swaps
        self.st["cool_running"] = running
        self.st["cool_need"] = bool(need)
        self.st["cool_dp"] = None if dp is None else round(dp, 1)
        self.st["cool_supply"] = supply
        self.st["cool_sub"] = bool(sub)
        self.st["cool_fans_ok"] = fans_ok
        if running and sub:
            self._hand_note("subdew",
                            f"Koelt onder het dauwpunt (aanvoer tot {supply:.1f} °C): "
                            "veronderstelt draaiende ventilatoren op de convectoren")

        # zone setpoints: a valve opens above the room temperature (ceiling 25), other zones follow
        # the normal plan; heating never comes from the heat pump in summer (hvac cool or off)
        for z, zone in enumerate(self.zones):
            if overridden[z]:
                continue
            if valves.get(zone["id"]):
                v = round(float(np.clip(Tz[z] + f["valve_sp_k"], 15.0, 25.0)), 1)
            else:
                v = round(float(np.clip(sp_base[0][z], 15.0, 25.0)), 1)
            cur = mc_float(self.get_state(zone["climate"], attribute="temperature"), None)
            if cur is None or abs(cur - v) >= 0.1:
                self.written[zone["climate"]] = (v, now)
                self.call_service("climate/set_temperature", entity_id=zone["climate"], temperature=v)
        if not self._write_hvac("cool" if running else "off"):
            return
        if running and f.get("setpoint"):
            cur = mc_float(self.get_state(f["setpoint"]), None)
            if cur is None or abs(cur - supply) >= 0.5:
                self.written[f["setpoint"]] = (supply, now)
                self.call_service("number/set_value", entity_id=f["setpoint"], value=supply)

    def _write_hvac(self, hvac):
        """Switch the heat pump to heating, cooling or off.

        The Tuya work-mode select is the primary route: the climate entity beside it is often
        unavailable, while the select keeps working. The climate entity stays in as a best-effort
        second route; True is returned as soon as one route could write (False: both unavailable)."""
        f = self.cool_cfg
        if not f:
            return False
        target = {"heat": f.get("work_heat"), "cool": f.get("work_cool"), "off": f.get("work_off")}.get(hvac)
        ok = False
        sel = f.get("work_mode")
        if sel and target:
            cur = self.get_state(sel)
            if cur not in (None, "", "unavailable", "unknown"):
                ok = True
                if cur != target:
                    self.written[sel] = (target, time.time())
                    self.call_service("select/select_option", entity_id=sel, option=target)
                    self.event(f"Warmtepomp work mode: {cur} -> {target}")
        clim = f.get("climate")
        if clim:
            cur = self.get_state(clim)
            if cur not in (None, "", "unavailable", "unknown"):
                ok = True
                if cur != hvac:
                    self.written[clim] = (hvac, time.time())
                    self.call_service("climate/set_hvac_mode", entity_id=clim, hvac_mode=hvac)
        return ok

    # ------------------------------------------------------------------ publish
    def publish_cooling(self):
        """sensor.mpc_cooling: what the summer module is doing and why (dew point also in winter)."""
        f = self.cool_cfg
        if not f:
            return
        s = f.get("sensor") or "sensor.mpc_cooling"
        st = self.st
        ov, bron = self.cool_override()
        dp = st.get("cool_dp")
        if dp is None:
            dp = self.indoor_dew_point()
            dp = None if dp is None else round(dp, 1)
        if ov == "off":
            state = "uit (hand)"
        elif ov == "heat" or (ov == "auto" and not self.summer):
            state = "verwarmen (hand)" if ov == "heat" else "winter"
        elif st.get("cool_running"):
            state = "koelt (onder dauwpunt)" if st.get("cool_sub") else "koelt"
        elif st.get("cool_need"):
            state = "dauwpunt-blokkade"
        elif any((st.get("cool_valves") or {}).values()):
            state = "wacht op compressor"
        elif self.summer:
            state = "zomer (geen vraag)"
        else:
            state = "koelen (hand, geen vraag)"
        trm = getattr(self, "cool_trm", None)
        # fase 3: measured cooling power (W) while the compressor cools; the sankey draws this
        # as its own "Cooling" lane, taken out of the thermal-mass residual so the balance closes
        cool_w = None
        if st.get("cool_running") and f.get("capacity"):
            try:
                cw = float(self.get_state(f["capacity"]))
            except (TypeError, ValueError):
                cw = None
            if cw is not None and math.isfinite(cw) and abs(cw) >= 50.0:
                cool_w = round(abs(cw))
        attrs = {
            "friendly_name": "MPC koelmodus", "icon": "mdi:snowflake-thermometer",
            "season": "zomer" if self.summer else "winter",
            "trm": None if trm is None else round(float(trm), 1),
            "dauwpunt": dp,
            "cool_w": cool_w,
            "supply_target": st.get("cool_supply"),
            "kleppen": st.get("cool_valves") or {},
            "wissels_vandaag": (st.get("cool_swaps") or {}).get("n"),
            "zomer_sinds": None if not st.get("cool_flip_t") else int(st["cool_flip_t"]),
            "modus": {"auto": "auto", "heat": "verwarmen", "cool": "koelen", "off": "uit"}[ov],
            "modus_bron": bron,
            "sub_dew": bool(st.get("cool_sub")),
            "fans_ok": st.get("cool_fans_ok"),
            "uitleg": "handmodus via input_select.mpc_cv_modus (verwarmen/koelen/uit); "
                      "koelen onder het dauwpunt alleen met input_boolean.mpc_koelen_onder_dauwpunt "
                      "aan (en draaiende convector-ventilatoren); zonder die toestemming koelt MPC "
                      "niet-condenserend, vloerwater minimaal 3 K boven het dauwpunt",
        }
        self.set_state(s, state=state, attributes=attrs)
