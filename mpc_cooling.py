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

In summer the heating plan is vetoed: MPC writes no heating setpoints and no supply setpoint.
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
            self.log("cooling: non-condensing floor cooling armed (only in a robust summer)")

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
        """Non-condensing cooling supply temperature (°C), or None when the dew point blocks cooling."""
        f = self.cool_cfg
        if dp is None or dp + f["dew_margin_k"] > f["supply_max"] + 0.05:
            return None
        return round(min(max(dp + f["dew_margin_k"], f["supply_min"]), f["supply_max"]), 1)

    def summer_control(self, opt, ctx, m, sp_base, overridden):
        """Summer branch of an active cycle: no heating writes, cooling valves and hvac instead.

        Args:
            opt: Optimiser result (unused here, kept for symmetry with ``apply``).
            ctx: Planning context; ``upper`` (N, NZ) comfort limits.
            m: Last-interval measurements (``Tz`` per zone).
            sp_base: Normal setpoints (N, NZ); non-valve zones follow them in summer.
            overridden: Zones MPC must not write (manual override).
        """
        f = self.cool_cfg
        now = time.time()
        if not f or not self.summer:
            return
        upper = np.asarray(ctx["upper"], float)[0]
        Tz = np.asarray(m["Tz"], float)[:mc.NC]
        dp = self.indoor_dew_point()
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
        """Switch the heat pump climate mode when the entity is available."""
        f = self.cool_cfg
        if not f or not f.get("climate"):
            return False
        cur = self.get_state(f["climate"])
        if cur in (None, "unavailable", "unknown"):
            return False
        if cur != hvac:
            self.written[f["climate"]] = (hvac, time.time())
            self.call_service("climate/set_hvac_mode", entity_id=f["climate"], hvac_mode=hvac)
        return True

    # ------------------------------------------------------------------ publish
    def publish_cooling(self):
        """sensor.mpc_cooling: what the summer module is doing and why."""
        f = self.cool_cfg
        if not f:
            return
        s = f.get("sensor") or "sensor.mpc_cooling"
        st = self.st
        if not self.summer:
            state = "winter"
        elif st.get("cool_running"):
            state = "koelt"
        elif st.get("cool_need"):
            state = "dauwpunt-blokkade"
        elif any((st.get("cool_valves") or {}).values()):
            state = "wacht op compressor"
        else:
            state = "zomer (geen vraag)"
        trm = getattr(self, "cool_trm", None)
        attrs = {
            "friendly_name": "MPC koelmodus", "icon": "mdi:snowflake-thermometer",
            "season": "zomer" if self.summer else "winter",
            "trm": None if trm is None else round(float(trm), 1),
            "dauwpunt": st.get("cool_dp"),
            "supply_target": st.get("cool_supply"),
            "kleppen": st.get("cool_valves") or {},
            "wissels_vandaag": (st.get("cool_swaps") or {}).get("n"),
            "zomer_sinds": None if not st.get("cool_flip_t") else int(st["cool_flip_t"]),
            "uitleg": "zomer = verwarming gepauzeerd; koelt alleen niet-condenserend, "
                      "vloerwater minimaal 3 K boven het dauwpunt",
        }
        self.set_state(s, state=state, attributes=attrs)
