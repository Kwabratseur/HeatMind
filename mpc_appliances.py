"""Appliance-to-room correlation learning mode (mpc_appliances).

Automatically watches the electrical appliances in the house and learns which room each one warms.
Why: the MPC engine currently splits the measured internal gains over the zones with fixed shares
(mpc_core INT_SHARE). Apollo, the desktop in Jeroen's office, is a few hundred watts that land in
ONE room, not spread over the house. Once a correlation is accepted, heat_flows-style per-zone
electric gains (sensor.hf_gain_electric_<zone>) become measurable, which is the input the engine
needs to credit the right room with the right internal gain.

How it works, per appliance and per zone, on its own 5-minute log (appliances.jsonl, ~30 days):
  excess(zone)    = T_zone − mean(T of all zones)     (how warm the room runs vs the house)
  contrast        = mean(excess | appliance ON) − mean(excess | appliance OFF), Welch t-statistic,
                    separately for night (23:00-07:00, the clean window: no sun, little heating)
                    and day; the night value wins when both exist.
  r_dt            = corr(appliance power, excess change over the next 30 min)
A pair becomes a PROPOSAL when the room runs at least 0.25 K warmer OR COOLER with the appliance
on (|contrast| in K, both directions: a fan, an extraction hood or an open window COOLS a room),
|t| >= 3, and there are enough on- and off-samples. Correlation is not attribution: a desk lamp
"correlates" with the bedroom because both follow the sun. That is why proposals are only applied
after the user accepts them.

Controls (HA event "mpc_corr", so the engine's own "mpc_command" stays untouched):
  {"cmd": "scan"}                                        re-run the analysis now
  {"cmd": "accept", "appliance": "apollo", "zone": "attic"}
  {"cmd": "reject", "appliance": "apollo", "zone": "attic"}
  {"cmd": "reset",  "appliance": "apollo", "zone": "attic"}   (back to proposed after a re-scan)
Fire them from Developer tools > Events, or from an automation/script (see apps_mpc.yaml).

Published:
  sensor.mpc_appliance_correlations   state "N proposals · M accepted", attributes with the full table
  sensor.hf_gain_electric_<zone>      accepted appliances' live power per zone (EMA, τ = 1 h)
  persistent notification             new proposals (created once per change, dismissed when none)

Auto-discovery: at startup every sensor with device_class power and unit W is a candidate, plus
every binary_sensor with device_class opening (window/door switches) and every switch.* entity,
minus the exclude patterns (PV, grid, meters, heat pump, forecasts, planner templates, radiators =
the heating itself). Extra or renamed appliances go in apps.yaml; discovery never removes config.
Power sensors have kind "power" (a real wattage); switches and opening sensors have kind "switch"
(recorded as 1.0 when on/open, 0.0 when closed): a state switch that cools a room, exactly the
device class the direction analysis is looking for. Accepted switch links are metadata for the
engine integration (phase 3): the published per-zone gains stay electric watts.
"""
import json
import math
import os
import re
import time
from datetime import datetime

try:
    import numpy as np
except ImportError:  # tests without numpy: the module imports, analysis is skipped
    np = None

try:
    import appdaemon.plugins.hass.hassapi as hass
except ImportError:  # outside AppDaemon (tests): minimal stand-in
    class hass:
        class Hass:
            pass

INTERVAL_S = 300
TAU_GAIN_S = 3600
KEEP_DAYS = 30
NIGHT = (23, 7)

# rooms and their reference temperature sensors (the physical source of the air-temperature templates)
DEFAULT_ZONES = {
    "living": "sensor.sonoff_snzb_02d_temperature",
    "kitchen": "sensor.kitchen_kitchen_thermostat_temperature_temperature",
    "bedroom": "sensor.bedroom_thermostat_temperature_temperature",
    "moira": "sensor.sonoff_snzb_02d_temperature_2",
    "bath": "sensor.guest_room_bathroom_temperature",
    "guest": "sensor.office_laima_thermostat_temperature_temperature",
    "attic": "sensor.sonoff_snzb_02d_temperature_3",      # Jeroen's office (second floor)
}

# sensors that are NOT an appliance in a room (the heating itself, energy flows, PV, planner
# templates, meters and the EV); matched as substrings of the entity id
EXCLUDE = ["radiator", "solis", "pv", "solar", "grid", "electricity_meter", "meter_rest",
           "meter_remainder", "heat_pump", "hf_", "forecast", "solcast", "_plan", "polestar",
           "ev_", "standby", "base_load", "load_power", "balance", "thermal", "internal_heat",
           "ventilation_loss", "infiltration_loss", "compress", "active_power_l1", "active_power_l2",
           "active_power_l3", "255_active", "apollo_desktop_power", "lamps_corner_power",
           "ventilation_fans_power", "tv_corner_power", "charging_power", "gain_", "loss_",
           "co2", "humidity", "battery"]

DELTA_K = 0.25          # K contrast threshold
T_STAT = 3.0            # Welch t threshold
MIN_ON = 40             # minimum 5-min samples with the appliance on (and off) before judging
MIN_W = 15.0            # appliances below this peak power (p95) are too small to warm a room


class ApplianceLearning(hass.Hass):

    """AppDaemon app: the separate appliance learning mode. See the module docstring."""

    def initialize(self):
        self.state_dir = self.args.get("state_dir", "/homeassistant/mpc")
        os.makedirs(self.state_dir, exist_ok=True)
        self.log_path = os.path.join(self.state_dir, "appliances.jsonl")
        self.dec_path = os.path.join(self.state_dir, "appliances_state.json")
        self.zones = self.args.get("zones") or DEFAULT_ZONES
        self.cfg_appliances = self.args.get("appliances") or {}
        self.appliances = dict(self.cfg_appliances)
        self.kinds = {name: ("switch" if str(eid).split(".")[0] in
                             ("switch", "binary_sensor", "input_boolean") else "power")
                      for name, eid in self.appliances.items()}
        self.decisions = self._load_decisions()          # {"appliance:zone": "accepted"/"rejected"}
        self._ema = {}
        self._notified = None
        if self.args.get("discover", True):
            self._discover()
        self.log(f"mpc_appliances: {len(self.appliances)} apparaten, zones: {list(self.zones)}")
        self.run_in(self.record, 10)
        self.run_every(self.record, f"now+{INTERVAL_S}", INTERVAL_S)
        hour = int(self.args.get("analyze_hour", 4))
        self.run_daily(self.scan, f"{hour:02d}:00")
        self.run_in(self.scan, 120)
        self.listen_event(self.on_corr, "mpc_corr")

    # ------------------------------------------------------------------ discovery
    def _discover(self):
        """Add every plausible appliance to the list (config entries win, never removed).

        Power sensors (device_class power, unit W), opening sensors (binary_sensor with
        device_class opening: a window or door) and plain switch.* entities are candidates,
        minus the exclude patterns."""
        try:
            all_states = self.get_state() or {}
        except Exception as err:
            self.log(f"discovery skipped, get_state failed: {err!r}", level="WARNING")
            return
        for eid in sorted(all_states):
            if eid in self.appliances.values():
                continue
            if any(p in eid for p in EXCLUDE) or any(e in self.zones.values() for e in (eid,)):
                continue
            try:
                attrs = self.get_state(eid, attribute="all") or {}
            except Exception:
                continue
            unit = (attrs or {}).get("unit_of_measurement")
            device_class = (attrs or {}).get("device_class")
            if eid.startswith("sensor.") and device_class == "power" and unit in ("W", "w"):
                kind = "power"
            elif eid.startswith("binary_sensor.") and device_class == "opening":
                kind = "switch"
            elif eid.startswith("switch."):
                kind = "switch"
            else:
                continue
            name = re.sub(r"[^a-z0-9]+", "_",
                          ((attrs or {}).get("friendly_name") or eid.split(".", 1)[1]).lower()) \
                .strip("_").replace("sensor_", "")
            self.appliances[name] = eid
            self.kinds[name] = kind

    # ------------------------------------------------------------------ recording
    def record(self, kwargs):
        """Sample every appliance power and zone temperature and append one line to the log.

        Power appliances record their wattage; switches and opening sensors record 1.0 when
        on/open and 0.0 when closed (an unavailable switch records nothing at all)."""
        try:
            powers, temps = {}, {}
            for name, eid in self.appliances.items():
                if self.kinds.get(name, "power") == "switch":
                    st = self.get_state(eid)
                    if st in (None, "", "unavailable", "unknown"):
                        continue
                    powers[name] = 1.0 if st in ("on", "open") else 0.0
                else:
                    v = self.num(eid)
                    if v is not None:
                        powers[name] = v
            for zone, eid in self.zones.items():
                v = self.num(eid)
                if v is not None:
                    temps[zone] = v
            if not temps:
                return
            with open(self.log_path, "a") as f:
                f.write(json.dumps({"t": time.time(), "p": powers, "tz": temps}) + "\n")
            self._prune()
            self._publish_gains(powers)
            self._publish_count()
        except Exception as err:  # keep the app alive whatever happens
            self.log(f"record failed: {err!r}", level="ERROR")

    def _prune(self):
        """Keep the log to KEEP_DAYS days (rewritten at most once an hour)."""
        now = time.time()
        if now - getattr(self, "_pruned", 0) < 3600:
            return
        self._pruned = now
        try:
            cutoff = now - KEEP_DAYS * 86400
            with open(self.log_path) as f:
                lines = [ln for ln in f if json.loads(ln).get("t", 0) >= cutoff]
            tmp = self.log_path + ".tmp"
            with open(tmp, "w") as f:
                f.writelines(lines)
            os.replace(tmp, self.log_path)
        except Exception as err:
            self.log(f"prune failed: {err!r}", level="WARNING")

    def _publish_count(self):
        """Houd de 'verzamelt (N metingen)'-teller in de sensor live tussen scans door.

        record() draait elke 5 minuten, maar de sensor-state werd alleen bij scan()
        (init en dagelijks 04:00) herschreven, waardoor de teller een dag stil leek te
        staan. Zolang er nog geen analyse is (minder dan 4*MIN_ON metingen of nog geen
        resultaten) publiceert dit dezelfde 'verzamelt'-info als scan()."""
        try:
            if getattr(self, "_results", None):
                return  # er is al een analyse: scan() bepaalt de state
            days = float(self.args.get("analysis_days", 14))
            _, zones = self._load_log(time.time() - days * 86400)
            n = len({t for vals in zones.values() for t, _ in vals})
            if n >= 4 * MIN_ON:
                return
            self._publish(proposals={},
                          info=f"verzamelt ({n} metingen, analyse vanaf "
                               f"{4 * MIN_ON} metingen)")
        except Exception as err:
            self.log(f"count publiceren mislukt: {err!r}", level="WARNING")

        # ------------------------------------------------------------------ analysis
    def _load_log(self, since):
        """Read the log into {name: [(t, v), ...]} for appliances and zones, from `since` on."""
        apps = {name: [] for name in self.appliances}
        zones = {z: [] for z in self.zones}
        try:
            with open(self.log_path) as f:
                for ln in f:
                    try:
                        row = json.loads(ln)
                    except ValueError:
                        continue
                    if row.get("t", 0) < since:
                        continue
                    for name, v in (row.get("p") or {}).items():
                        apps.setdefault(name, []).append((row["t"], v))
                    for z, v in (row.get("tz") or {}).items():
                        zones.setdefault(z, []).append((row["t"], v))
        except OSError:
            pass
        return apps, zones

    @staticmethod
    def _welch(a, b):
        """Welch contrast: (delta, t-statistic) of two samples; flat samples with a gap are
        certain (t = 999), flat and equal is no difference at all."""
        a, b = np.asarray(a, float), np.asarray(b, float)
        if len(a) < MIN_ON or len(b) < MIN_ON:
            return float("nan"), float("nan")
        va, vb = a.var(ddof=1) / len(a), b.var(ddof=1) / len(b)
        delta = float(a.mean() - b.mean())
        if va + vb <= 0:
            return (delta, 999.0) if abs(delta) > 1e-9 else (float("nan"), float("nan"))
        return delta, float(delta / math.sqrt(va + vb))

    def scan(self, kwargs):
        """Full analysis: per appliance and zone, the on/off contrast of the room-temperature
        excess, night window first (no sun, little heating), day as fallback. Existing
        accept/reject decisions survive; new pairs become proposals."""
        if np is None:
            self.log("numpy unavailable, scan skipped", level="WARNING")
            return
        try:
            days = float(self.args.get("analysis_days", 14))
            since = time.time() - days * 86400
            apps, zones = self._load_log(since)
            t_keys = sorted({t for vals in zones.values() for t, _ in vals})
            if len(t_keys) < 4 * MIN_ON:
                self._publish(proposals={},
                              info=f"verzamelt ({len(t_keys)} metingen, analyse vanaf "
                                   f"{4 * MIN_ON} metingen)")
                self.log(f"scan: pas {len(t_keys)}/{4 * MIN_ON} metingen, nog geen analyse")
                return
            grid = np.array(t_keys)
            temp = {}
            for z, vals in zones.items():
                s = dict(vals)
                temp[z] = np.array([s.get(t, np.nan) for t in grid])
            mean_t = np.nanmean(np.vstack(list(temp.values())), axis=0)
            hours = np.array([datetime.fromtimestamp(t).hour for t in grid])
            night = (hours >= NIGHT[0]) | (hours < NIGHT[1])
            results = {}
            for name, vals in apps.items():
                series = dict(vals)
                power = np.array([series.get(t, np.nan) for t in grid])
                ok = np.isfinite(power)
                if ok.sum() < 4 * MIN_ON:
                    continue
                kind = self.kinds.get(name, "power")
                if kind == "power":
                    p95 = float(np.nanpercentile(power, 95))
                    if p95 < MIN_W:
                        continue
                    on_all = ok & (power >= max(0.4 * p95, MIN_W))
                    off_all = ok & (power <= max(0.15 * p95, 5.0))
                else:       # a switch: 1.0 = on/open, 0.0 = closed, no minimum power to check
                    p95 = None
                    on_all = ok & (power >= 0.5)
                    off_all = ok & (power <= 0.5)
                if on_all.sum() < MIN_ON or off_all.sum() < MIN_ON:
                    continue  # always-on or never-on: no contrast to measure
                for z in temp:
                    ex = temp[z] - mean_t
                    pair_ok = ok & np.isfinite(ex)
                    res = {"appliance": name, "zone": z, "kind": kind,
                           "p95_w": None if p95 is None else round(p95, 1),
                           "mean_w": round(float(np.nanmean(power)), 1),
                           "delta_k": None, "dir": None, "t": None, "window": None, "n_on": 0, "n_off": 0}
                    for label, mask in (("nacht", night), ("dag", ~night)):
                        on_m, off_m = pair_ok & on_all & mask, pair_ok & off_all & mask
                        if on_m.sum() < MIN_ON or off_m.sum() < MIN_ON:
                            continue
                        delta, t_stat = self._welch(ex[on_m], ex[off_m])
                        if math.isfinite(delta):
                            res.update(delta_k=round(delta, 2), dir="warm" if delta >= 0 else "koel",
                                       t=round(t_stat, 1), window=label,
                                       n_on=int(on_m.sum()), n_off=int(off_m.sum()))
                            break
                    results[f"{name}:{z}"] = res
            self._publish(proposals=results, info=None)
            self.log(f"scan klaar: {len(results)} apparaat-zone combinaties beoordeeld")
        except Exception as err:
            self.log(f"scan failed: {err!r}", level="ERROR")

    # ------------------------------------------------------------------ decisions
    def on_corr(self, event_name, data, kwargs):
        """Handle an ``mpc_corr`` event: scan, accept, reject, reset or list."""
        cmd = (data or {}).get("cmd")
        name = (data or {}).get("appliance")
        zone = (data or {}).get("zone")
        key = f"{name}:{zone}"
        if cmd == "scan":
            self.run_in(self.scan, 1)
        elif cmd == "accept" and name in self.appliances and zone in self.zones:
            self.decisions[key] = "accepted"
            self._save_decisions()
            res = (getattr(self, "_results", {}) or {}).get(key) or {}
            richt = "koelt" if res.get("dir") == "koel" else "verwarmt"
            self.event_log(f"Apparaat-koppeling geaccepteerd: {name} {richt} '{zone}'")
            self._publish(proposals=getattr(self, "_results", {}), info=None)
            self._publish_gains(self._live_powers())
        elif cmd == "reject" and name in self.appliances and zone in self.zones:
            self.decisions[key] = "rejected"
            self._save_decisions()
            self.event_log(f"Apparaat-koppeling verworpen: {name} -> '{zone}'")
            self._publish(proposals=getattr(self, "_results", {}), info=None)
        elif cmd == "reset" and key in self.decisions:
            del self.decisions[key]
            self._save_decisions()
            self._publish(proposals=getattr(self, "_results", {}), info=None)
            self._publish_gains(self._live_powers())
        elif cmd == "list":
            self.log(f"correlaties: {json.dumps(getattr(self, '_results', {}), default=str)[:2000]}")
        else:
            self.log(f"onbekend of incompleet mpc_corr-commando: {data}", level="WARNING")

    def event_log(self, text):
        """Log a message that also reaches the HA logbook sidebar."""
        self.log(text)
        try:
            self.call_service("logbook/log", name="mpc_appliances", message=text)
        except Exception:
            pass

    def _load_decisions(self):
        """Read the accepted/rejected pairs from disk (empty dict when missing or damaged)."""
        try:
            with open(self.dec_path) as f:
                data = json.load(f)
            return {k: v for k, v in data.items() if v in ("accepted", "rejected")}
        except Exception:
            return {}

    def _save_decisions(self):
        """Write the accepted/rejected pairs atomically."""
        tmp = self.dec_path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self.decisions, f, indent=1)
        os.replace(tmp, self.dec_path)

    # ------------------------------------------------------------------ publishing
    def num(self, entity_id, default=None):
        """Numeric state of an entity, or ``default``."""
        try:
            v = float(self.get_state(entity_id))
        except (TypeError, ValueError):
            return default
        return v if math.isfinite(v) else default

    def _publish(self, proposals, info):
        """Publish sensor.mpc_appliance_correlations and the persistent notification.

        Args:
            proposals: {key: result dict} from scan().
            info: Override text for the state while there is not enough data yet.
        """
        self._results = proposals
        accepted = {k.split(":")[0]: k.split(":")[1] for k, v in self.decisions.items()
                    if v == "accepted"}
        proposed = []
        qualifying = {}
        for key, res in proposals.items():
            if res.get("delta_k") is None:
                continue
            if abs(res["delta_k"]) >= DELTA_K and abs(res["t"] or 0) >= T_STAT:
                qualifying.setdefault(res["appliance"], []).append(res)
        for name, rs in qualifying.items():
            # the excess over the house mean is zero-sum: one zone warming shows up as the others
            # "cooling". Per appliance only the direction of the STRONGEST zone is proposed
            # (also when that pair is already accepted or rejected); opposite-direction mirrors
            # are an artefact of the mean, not a real effect.
            lead = max(rs, key=lambda r: (abs(r["delta_k"]), abs(r["t"] or 0)))
            warm = lead["delta_k"] >= 0
            for res in rs:
                key = f"{res['appliance']}:{res['zone']}"
                if self.decisions.get(key) in ("rejected", "accepted"):
                    continue
                if (res["delta_k"] >= 0) == warm:
                    proposed.append(res)
        proposed.sort(key=lambda r: -abs((r["delta_k"] or 0) * (r["t"] or 0)))
        state = info or f"{len(proposed)} voorstellen · {len(accepted)} geaccepteerd"
        attrs = {
            "friendly_name": "Apparaat-kamer correlaties", "icon": "mdi:lightning-bolt-circle",
            "proposals": proposed[:10], "accepted": accepted,
            "checked": len(proposals),
            "how_to": "event mpc_corr: {cmd: accept|reject|scan|list|reset, appliance, zone}"}
        for key, res in proposals.items():
            if res.get("delta_k") is not None:
                richt = "verwarmt" if res["delta_k"] >= 0 else "koelt"
                attrs[f"{res['appliance']}->{res['zone']}"] = (
                    f"{self.decisions.get(key, 'voorgesteld')}: {richt} {res['delta_k']:+.2f} K, "
                    f"t={res['t']}")
        self.set_state("sensor.mpc_appliance_correlations", state=state, attributes=attrs)
        if bool(proposed) != bool(getattr(self, "_notified", False)):
            self._notify(bool(proposed), proposed)

    def _notify(self, active, proposed):
        """One persistent notification while unhandled proposals exist."""
        self._notified = active
        try:
            if active:
                lines = [f"• {r['appliance']} -> {r['zone']}: "
                         f"{'verwarmt' if r['delta_k'] >= 0 else 'koelt'} {r['delta_k']:+.2f} K "
                         f"(t={r['t']}, {r.get('window', '')}, gem. {r['mean_w']:.0f} W)"
                         for r in proposed[:5]]
                self.call_service("persistent_notification/create",
                                  title="MPC apparaten-leermodus: nieuwe correlatie-voorstellen",
                                  message="Koppel een apparaat aan een kamer met een "
                                          "mpc_corr-event (accept/reject):\n" + "\n".join(lines) +
                                          "\nDetails: sensor.mpc_appliance_correlations.",
                                  notification_id="mpc_appliance_proposals")
            else:
                self.call_service("persistent_notification/dismiss",
                                  notification_id="mpc_appliance_proposals")
        except Exception as err:
            self.log(f"persistent_notification failed: {err!r}", level="WARNING")

    def _live_powers(self):
        """Current power per appliance, so gains update immediately after accept/reset."""
        powers = {}
        for name, eid in self.appliances.items():
            v = self.num(eid)
            if v is not None:
                powers[name] = v
        return powers

    def _publish_gains(self, powers):
        """Per-zone live electric gains from the accepted appliances (EMA τ = 1 h), in W."""
        accepted = {}
        for key, verdict in self.decisions.items():
            if verdict == "accepted":
                name, zone = key.split(":")
                accepted[name] = zone
        if not accepted:
            for zone in getattr(self, "_gain_zones", set()):
                self.set_state(f"sensor.hf_gain_electric_{zone}", state="0.0",
                               attributes={"unit_of_measurement": "W", "device_class": "power",
                                          "state_class": "measurement",
                                          "friendly_name": f"Electricity gains {zone}",
                                          "icon": "mdi:home-import-outline", "appliances": {}})
            self._gain_zones = set()
            return
        self._gain_zones = set()
        per_zone = {}
        for name, zone in accepted.items():
            if self.kinds.get(name, "power") != "power":
                continue        # a switch or window is not an electric heat gain; fase 3 picks it up
            v = powers.get(name)
            if v is None:
                continue
            a = INTERVAL_S / TAU_GAIN_S
            ema_key = f"gain_{zone}_{name}"
            prev = self._ema.get(ema_key)
            self._ema[ema_key] = v if prev is None else prev + a * (v - prev)
            per_zone.setdefault(zone, {}).setdefault(name, self._ema[ema_key])
        for zone, parts in per_zone.items():
            total = sum(parts.values())
            self._gain_zones.add(zone)
            self.set_state(f"sensor.hf_gain_electric_{zone}", state=str(round(total, 1)),
                           attributes={"unit_of_measurement": "W", "device_class": "power",
                                      "state_class": "measurement",
                                      "friendly_name": f"Electricity gains {zone}",
                                      "icon": "mdi:home-import-outline",
                                      "appliances": {k: round(v, 1) for k, v in parts.items()}})
