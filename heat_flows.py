"""Heat flows through the house — a steady-state component model, updated every minute.

Publishes sensor.hf_* (W, positive = heat leaving the zone / flowing upward) and writes
/homeassistant/www/house/heatflows.json for the Sankey page.

Model per element:  Q = k · U · A · b · (T_in − T_out)
  k  calibration factor: scales transmission so that the whole model matches the measured
     heat-loss coefficient H_REFERENCE (14-day fit, 4–17 Nov 2026: ≈ 180–200 W/K).
  b  reduction factor for elements that do not face outdoor air (floor over crawl space).
Ventilation  Q = ρc·Qv·ΔT  (fan model)       Infiltration  Q = ρc·Qinf·ΔT  (CO2 balance or default)
Between floors  Q = U_slab · A_slab · (T_lower − T_upper)   (positive = upward)
Gains are smoothed with an exponential moving average (τ = 1 h) because the compressor cycles.
Tap water: heat that goes into the boiler is not a gain for the house. The heat pump gives the boiler priority,
and the "producing hot water" binary sensor is unreliable, so tap-water production is detected from the boiler
temperature rising (over the last DHW_WINDOW_S) or the outlet running far above the space-heating setpoint.
That heat is published separately (sensor.hf_to_dhw) and left out of the house balance.

Zone temperatures use a per-zone fallback chain, so one dead sensor (or a dead template
platform) no longer stops the whole model:
  1. the room-air template sensor (the normal source; itself reference-or-wall-model),
  2. the room's reference sensor (SNZB / thermostat),
  3. the wall-box model  T_room = a + b·T_box + c·T_out,  fitted against the reference
     (21–28 Nov 2026; test RMSE 0.5–0.8 K per room — see the report).
The first tier with a value wins; the mean is taken within a tier. The source actually used
is published per zone (attribute temperature_source on sensor.hf_loss_<zone>), included in the
JSON as t_sources, and logged whenever it changes. One level up, sensor.hf_data_quality reports
the overall state ("ok" / "fallback" / "wall model") with the estimated extra measurement error
in W, and while any zone is not on its primary sensor a persistent notification sits in the
Home Assistant sidebar (created on degradation, dismissed on recovery). Override both chains
per zone in apps.yaml:
  heat_flows:
    temps:                      # zone -> ordered tiers, tier = list of entity ids
      living:
        - [sensor.livingroom_air_temperature]
        - [sensor.room_temperature]
    wall_model:                 # zone -> [box_entity, a, b, c]; omit a zone to disable its wall model
      kitchen: [sensor.kitchen_aht_temperature, 19.457, 0.0902, -0.0604]
Areas and U-values come from the energy-label sheet; edit them below.
"""
import json
import math
import os
from datetime import datetime, timezone

try:
    import appdaemon.plugins.hass.hassapi as hass
except ImportError:  # outside AppDaemon (tests): minimal stand-in
    class hass:
        class Hass:
            pass

UPDATE_S = 60
DHW_TANK = "sensor.heat_pump_water_tank_temperature"

# Entity ids the update loop reads. Override any of them via `entities:` in apps.yaml (and `t_out`
# separately: a single entity or a list, first one with a value wins). The defaults are generic
# placeholders — fill in your own in apps.yaml.
ENTITIES = {
    "t_out": "sensor.outdoor_temperature",                  # outdoor temperature
    "t_out_fallback": "sensor.heat_pump_ambient_temperature",  # used when t_out has no value (minus 1.7 K)
    "dhw_tank": DHW_TANK,
    "hp_outlet": "sensor.heat_pump_water_outlet_temperature",
    "hp_setpoint": "number.heat_pump_heating_temperature",
    "hp_compressor": "sensor.heat_pump_compressor_frequency",
    "hp_capacity": "sensor.heat_pump_heating_cooling_capacity",
    "hp_power": "sensor.heat_pump_machine_power",
    "ventilation": "sensor.ventilation_rate",
    "infiltration": "sensor.infiltration_rate",
    "solar_gain": "input_number.ga_house",
    "visitors": "input_number.visitors",
    "persons": ["person.resident_1", "person.resident_2"],
    "meter_in": "sensor.electricity_meter_power_consumption",
    "meter_out": "sensor.electricity_meter_power_production",
    "pv": "sensor.pv_inverter_inverter_ac_power",
    "ev": "sensor.ev_charger_power",
}
DHW_WINDOW_S = 600             # tank rise measured over the last 10 minutes
DHW_RISE_K_H = 3.0             # °C/h: faster than this = the heat pump is loading the boiler
DHW_OUTLET_K = 8.0             # outlet more than this above the space-heating setpoint = loading the boiler
DHW_HOLD_S = 300               # keep counting it as tap water for 5 min after (hot water in the pipes)
TAU_GAINS_S = 3600
RHO_C = 1204 / 3600            # W per (m³/h · K)
H_REFERENCE = 190.0            # W/K, measured total heat-loss coefficient
INFILTRATION_DEFAULT = 45.0    # m³/h, night CO2 balance 17–18 Nov, used when the CO2 estimate is unavailable
JSON_PATH = "/homeassistant/www/house/heatflows.json"

U_WALL = 1 / (6.34 + 0.17)     # Rc 6.34 (done)
U_GLASS = 2.9                  # assumed original double glazing: replace with the real Uw when known
U_ROOF = 1 / (3.0 + 0.17)      # Rc 3 now; 9.2 after insulating → 1 / 9.37
U_ROOFWIN = 2.8
U_FLOOR = 1 / (1.64 + 0.17)    # Rc 1.64 now; 8.6 after insulating
B_FLOOR = 0.6                  # crawl space sits between indoor and outdoor temperature
U_SLAB = 1.5                   # uninsulated intermediate floor, W/m²K
A_SLAB = 40.0
GLASS_FRAME = 14.9 / 11.68     # sheet glass area incl. frames / window areas in the solar app

T = {  # temperature per zone: ordered tiers, first tier with a value wins (mean within a tier)
    "living": [["sensor.livingroom_air_temperature"],
               ["sensor.room_temperature"]],
    "kitchen": [["sensor.kitchen_air_temperature"],
                ["sensor.kitchen_kitchen_thermostat_temperature_temperature"]],
    "bedroom": [["sensor.bedroom_air_temperature"],
                ["sensor.bedroom_thermostat_temperature_temperature"]],
    "office":   [["sensor.office_air_temperature"],
                ["sensor.room_temperature_2"]],
    "bath":    [["sensor.guest_room_bathroom_temperature"]],
    "guest":   [["sensor.guestroom_air_temperature"],
                ["sensor.office_thermostat_temperature_temperature"]],
    "attic":   [["sensor.attic_temperature", "sensor.corridor_temperature"]],
}

# Last resort per zone: wall-box model  T_room = a + b·T_box + c·T_out,
# least-squares fitted against the reference sensor, 21–28 Nov 2026 (5-min stats, cleaned).
# Test RMSE: kitchen 1.14, bedroom 0.79, office 0.78, guest 1.01 K. Refit when the residual drifts.
WALL = {
    "living":  ["sensor.living_room_aht_temperature",         -8.0, 0.939,  0.060],  # template coefficients, not re-fitted (ESP offline)
    "kitchen": ["sensor.kitchen_aht_temperature",             19.457, 0.0902, -0.0604],
    "bedroom": ["sensor.bedroom_aht_temperature",              1.759, 0.5522, -0.0907],
    "office":   ["sensor.office_aht_temperature",        13.836, 0.1896, -0.0381],
    "guest":   ["sensor.guest_room_aht_temperature_2",         9.534, 0.5188, -0.0980],
}
WALL_TS_RANGE = (0.0, 60.0)    # plausible wall-box temperatures
WALL_T_RANGE = (5.0, 40.0)     # plausible modelled room temperatures

# Accuracy feedback per tier (K), from the fallback assessment (21-28 Nov 2026). Tiers 1 and 2
# share the reference sensor, so their error is ~0 by construction; the wall model adds its fit
# RMSE per zone (living is an unrefitted placeholder, hence the conservative 1.5 K).
SOURCE_ERR_K = {"primary": 0.0, "fallback": 0.0}
WALL_RMSE_K = {"living": 1.5, "kitchen": 0.75, "bedroom": 0.54, "office": 0.52, "guest": 0.64}
UNKNOWN_ERR_K = 1.5            # any source the tables above do not know about

FLOORS = {"ground": ["living", "kitchen"], "first": ["bedroom", "office", "bath", "guest"], "attic": ["attic"]}
# fallback envelope for zones that have no entry in ENVELOPE (element, area m², U, b)
ENVELOPE_DEFAULT = [("wall", 8.0, U_WALL, 1), ("glass", 2.0 * GLASS_FRAME, U_GLASS, 1)]

# envelope per zone: (element, area m², U, b)
ENVELOPE = {
    "living":  [("wall", 6.7, U_WALL, 1), ("glass", (2.97 + 0.75) * GLASS_FRAME, U_GLASS, 1),
                ("floor", 20.0, U_FLOOR, B_FLOOR)],
    "kitchen": [("wall", 6.7, U_WALL, 1), ("glass", (1.96 + 0.9) * GLASS_FRAME, U_GLASS, 1),
                ("floor", 20.0, U_FLOOR, B_FLOOR)],
    "bedroom": [("wall", 6.7, U_WALL, 1), ("glass", 1.875 * GLASS_FRAME, U_GLASS, 1)],
    "office":   [("wall", 6.7, U_WALL, 1), ("glass", 1.2 * GLASS_FRAME, U_GLASS, 1)],
    "bath":    [("wall", 6.65, U_WALL, 1), ("glass", 0.15 * GLASS_FRAME, U_GLASS, 1)],
    "guest":   [("wall", 6.65, U_WALL, 1), ("glass", 1.875 * GLASS_FRAME, U_GLASS, 1)],
    "attic":   [("roof", 90.0, U_ROOF, 1), ("roofwindow", 2.4, U_ROOFWIN, 1)],
}
GROUP = {"wall": "Walls", "glass": "Windows & doors", "roof": "Roof", "roofwindow": "Roof windows",
         "floor": "Floor / crawl space"}


class HeatFlows(hass.Hass):

    """AppDaemon app that turns measurements into the heat balance of the house.

    Every UPDATE_S seconds it publishes sensor.hf_* entities (W): losses through each envelope element and by
    ventilation, and gains from sun, appliances and people. The MPC engine uses hf_gain_solar and the internal
    gains as inputs, and the dashboards use them for the house overview.
    """
    def initialize(self):
        """AppDaemon entry point: read the sensor chains, reset the smoothing state and schedule the update."""
        self.ema = {}
        self.tiers = self.args.get("temps") or T
        self.wall = self.args.get("wall_model") or WALL
        self.ent = dict(ENTITIES, **(self.args.get("entities") or {}))
        self.t_out_cfg = self.args.get("t_out") or self.ent["t_out"]
        self.run_in(self.update, 5)
        self.run_every(self.update, f"now+{UPDATE_S}", UPDATE_S)

    # --- helpers --------------------------------------------------------------------
    def producing_dhw(self, running):
        """True while the heat pump is loading the boiler (tap water), from the boiler temperature and the outlet.

        The boiler sensor reads in whole degrees, so the rise is taken over DHW_WINDOW_S; the outlet criterion
        catches the start before the first degree shows. After it ends it is held for DHW_HOLD_S.
        """
        now = datetime.now().timestamp()
        tank = self.num(self.ent["dhw_tank"])
        hist = getattr(self, "_tank_hist", [])
        if tank is not None:
            hist.append((now, tank))
        hist = [(t, v) for t, v in hist if now - t <= DHW_WINDOW_S + UPDATE_S]
        self._tank_hist = hist
        rising = False
        if len(hist) >= 2 and hist[-1][0] - hist[0][0] >= DHW_WINDOW_S / 2:
            rate = (hist[-1][1] - hist[0][1]) / (hist[-1][0] - hist[0][0]) * 3600
            rising = rate > DHW_RISE_K_H
        outlet = self.num(self.ent["hp_outlet"])
        sp = self.num(self.ent["hp_setpoint"])
        hot = running and outlet is not None and sp is not None and outlet - sp > DHW_OUTLET_K
        if running and (rising or hot):
            self._dhw_until = now + DHW_HOLD_S
        return now < getattr(self, "_dhw_until", 0)

    def num(self, entity_id, default=None):
        """Numeric state of an entity.

        Args:
            entity_id: Home Assistant entity id.
            default: Value returned when the state is missing, not numeric or not finite.

        Returns:
            The state as float, or ``default``.
        """
        try:
            v = float(self.get_state(entity_id))
        except (TypeError, ValueError):
            return default
        return v if math.isfinite(v) else default

    def mean(self, ids):
        """Mean of the numeric states of several entities, ignoring the ones without a value.

        Args:
            ids: Entity ids.

        Returns:
            The mean, or None when none of them has a value.
        """
        vals = [v for v in (self.num(i) for i in ids) if v is not None]
        return sum(vals) / len(vals) if vals else None

    def zone_temp(self, zone, t_out):
        """Temperature of one zone through its fallback chain: sensor tiers first, then the wall model.

        Args:
            zone: Zone name, key of the temps chains.
            t_out: Outdoor temperature (used by the wall model; None disables that tier).

        Returns:
            (value, source) with source one of "primary", "fallback", "wall model",
            or (None, None) when the whole chain is unavailable.
        """
        for i, ids in enumerate(self.tiers.get(zone, [])):
            v = self.mean(ids)
            if v is not None:
                return v, "primary" if i == 0 else "fallback"
        wall = self.wall.get(zone)
        if wall:
            ent, a, b, c = wall
            ts = self.num(ent)
            if ts is not None and WALL_TS_RANGE[0] < ts < WALL_TS_RANGE[1] \
                    and t_out is not None and -30 < t_out < 45:
                v = a + b * ts + c * t_out
                if WALL_T_RANGE[0] <= v <= WALL_T_RANGE[1]:
                    return v, "wall model"
        return None, None

    def smooth(self, key, value):
        """Exponential moving average with time constant TAU_GAINS_S, per key.

        Args:
            key: Name of the smoothed quantity.
            value: New sample; None or NaN keeps the previous average.

        Returns:
            The smoothed value (0 before the first valid sample).
        """
        a = UPDATE_S / TAU_GAINS_S
        if value is None or not math.isfinite(value):
            return self.ema.get(key, 0.0)
        if key not in self.ema or not math.isfinite(self.ema[key]):
            self.ema[key] = value
        self.ema[key] = self.ema[key] + a * (value - self.ema[key])
        return self.ema[key]

    def publish(self, key, value, name, icon="mdi:arrow-right-thin", extra=None):
        """Publish one heat flow as ``sensor.hf_<key>`` in W (skipped when the value is not finite).

        Args:
            key: Entity suffix.
            value: Heat flow in W.
            name: Readable name, used in the friendly name.
            icon: MDI icon.
            extra: Extra attributes merged into the entity attributes.
        """
        if value is None or not math.isfinite(value):
            return
        attrs = {
            "unit_of_measurement": "W", "device_class": "power", "state_class": "measurement",
            "friendly_name": f"Heat flow {name}", "icon": icon}
        if extra:
            attrs.update(extra)
        self.set_state(f"sensor.hf_{key}", state=str(round(value, 1)), attributes=attrs)

    def _notify(self, active, sources, degraded, total_err):
        """Create or clear one persistent notification when the degraded state flips.

        A persistent notification shows in the Home Assistant sidebar, so a silent fallback is
        never invisible: one notification for as long as any zone runs below its primary tier,
        dismissed again on full recovery. Best-effort: never breaks the update.

        Args:
            active: True when any zone is below its primary tier.
            sources: Source per zone ("primary" / "fallback" / "wall model").
            degraded: Zones that are not on their primary tier.
            total_err: Estimated extra measurement error of the whole house (W).
        """
        self._notified = active
        try:
            if active:
                zones = ", ".join(f"{z} ({sources[z]})" for z in degraded)
                self.call_service("persistent_notification/create",
                                  title="MPC heat flows: fallback actief",
                                  message=f"heat_flows draait op de fallback: {zones}. "
                                          f"Geschatte extra meetfout: ±{total_err:.0f} W. "
                                          f"Details: sensor.hf_data_quality.",
                                  notification_id="heat_flows_fallback")
            else:
                self.call_service("persistent_notification/dismiss",
                                  notification_id="heat_flows_fallback")
        except Exception as err:  # notifications are best-effort; keep the model running
            self.log(f"persistent_notification failed: {err!r}", level="WARNING")

    # --- main ----------------------------------------------------------------------
    def update(self, kwargs):
        """Scheduled callback: run one update and log, never raise, when it fails."""
        try:
            self._update()
        except Exception as err:  # keep running; show the reason in the main log
            self.log(f"Heat-flow update failed: {err!r}", level="ERROR")

    def _update(self):
        """Compute and publish all heat flows from the current indoor, outdoor and attic temperatures,
        ventilation rate, solar gains and electricity use.
        """
        ids = self.t_out_cfg if isinstance(self.t_out_cfg, list) else [self.t_out_cfg]
        t_out = self.mean(ids)
        if t_out is None:
            hp = self.num(self.ent["t_out_fallback"])
            t_out = hp - 1.7 if hp is not None and -30 < hp < 45 else None
        temps, sources = {}, {}
        for z in self.tiers:
            temps[z], sources[z] = self.zone_temp(z, t_out)
        if t_out is None or any(v is None for v in temps.values()):
            missing = [z for z, v in temps.items() if v is None] + ([] if t_out is not None else ["outdoor"])
            self.log(f"Heat flows skipped, no temperature for: {missing}", level="WARNING")
            return
        if sources != getattr(self, "_sources", None):
            self.log(f"Zone temperature sources: {sources}")
            self._sources = sources
        zs_in = [z for z in temps if z != "attic"]
        t_in = sum(temps[z] for z in zs_in) / len(zs_in) if zs_in else None

        # transmission per zone and element (uncalibrated); unknown zones get ENVELOPE_DEFAULT
        env = {z: ENVELOPE.get(z, ENVELOPE_DEFAULT) for z in temps}
        raw = {z: {el: u * a * b * (temps[z] - t_out) for el, a, u, b in parts} for z, parts in env.items()}
        h_t = sum(u * a * b for parts in env.values() for _, a, u, b in parts)

        # ventilation and infiltration (smoothed flows)
        qv = self.smooth("qv", self.num(self.ent["ventilation"], 0.0))
        qinf_now = self.num(self.ent["infiltration"])
        qinf = self.smooth("qinf", qinf_now if qinf_now is not None and 0 <= qinf_now < 400 else INFILTRATION_DEFAULT)
        h_v, h_inf = RHO_C * qv, RHO_C * qinf
        k = max(0.5, min(2.5, (H_REFERENCE - h_v - h_inf) / h_t))

        flows = {}
        for z, parts in raw.items():
            flows[z] = sum(parts.values()) * k
            self.publish(f"loss_{z}", flows[z], f"{z} to outside", "mdi:home-export-outline",
                         extra={"temperature_source": sources.get(z), "zone_temperature": round(temps[z], 2)})
        by_group = {}
        for parts in raw.values():
            for el, q in parts.items():
                by_group[GROUP[el]] = by_group.get(GROUP[el], 0.0) + q * k
        q_vent = h_v * (t_in - t_out)
        q_inf = h_inf * (t_in - t_out)
        by_group["Ventilation"] = q_vent
        by_group["Infiltration"] = q_inf
        self.publish("ventilation", q_vent, "ventilation", "mdi:fan")
        self.publish("infiltration", q_inf, "infiltration", "mdi:weather-windy")
        for key, el in (("walls", "Walls"), ("windows", "Windows & doors"), ("roof", "Roof"),
                        ("roof_windows", "Roof windows"), ("floor", "Floor / crawl space")):
            self.publish(key, by_group.get(el, 0.0), el.lower())

        # data-quality feedback: which tier each zone runs on and what that costs in accuracy.
        # The numbers are published as strings: the AppDaemon set_state chain drops attributes
        # whose value is 0.0 (exactly the all-primary case), strings always survive.
        hz = {z: sum(u * a * b for _, a, u, b in parts) for z, parts in env.items()}
        err_k = {z: (WALL_RMSE_K.get(z, UNKNOWN_ERR_K) if s == "wall model"
                     else SOURCE_ERR_K.get(s, UNKNOWN_ERR_K)) for z, s in sources.items()}
        err_w = {z: err_k[z] * hz.get(z, 0.0) * k for z in err_k}
        tiers_active = set(sources.values())
        worst = "wall model" if "wall model" in tiers_active else ("fallback" if "fallback" in tiers_active else "ok")
        degraded = [z for z, s in sources.items() if s != "primary"]
        total_err = sum(err_w.values())
        self.set_state("sensor.hf_data_quality", state=worst, attributes={
            "friendly_name": "Heat flow data quality", "icon": "mdi:clipboard-check",
            "zone_sources": sources, "degraded_zones": degraded,
            "estimated_error_w": f"{total_err:.1f}",
            "estimated_error_k": {z: f"{v:.2f}" for z, v in err_k.items()},
            "estimated_error_w_per_zone": {z: f"{v:.1f}" for z, v in err_w.items()}})
        if bool(degraded) != getattr(self, "_notified", False):
            self._notify(bool(degraded), sources, degraded, total_err)

        # between floors, positive = upward
        t_floor = {}
        for f, zs in FLOORS.items():
            known = [temps[z] for z in zs if z in temps]
            if known:
                t_floor[f] = sum(known) / len(known)
        if {"ground", "first", "attic"} <= set(t_floor):
            up1 = U_SLAB * A_SLAB * (t_floor["ground"] - t_floor["first"])
            up2 = U_SLAB * A_SLAB * (t_floor["first"] - t_floor["attic"])
        else:   # zone ids in FLOORS do not match the configured temps: keep the sensors alive at 0
            up1 = up2 = 0.0
        self.publish("ground_to_first", up1, "ground floor to first floor", "mdi:arrow-up-down")
        self.publish("first_to_attic", up2, "first floor to attic", "mdi:arrow-up-down")

        # gains (smoothed)
        running = (self.num(self.ent["hp_compressor"], 0) or 0) > 0
        dhw = self.producing_dhw(running)
        q_hp = self.num(self.ent["hp_capacity"], 0) * 1000 if running else 0.0
        heat = 0.0 if dhw else q_hp
        self.publish("to_dhw", q_hp if dhw else 0.0, "heat pump to boiler (tap water)", "mdi:water-boiler")
        grid = (self.num(self.ent["meter_in"], 0) - self.num(self.ent["meter_out"], 0)) * 1000
        electric = max(0.0, grid + self.num(self.ent["pv"], 0)
                       - self.num(self.ent["ev"], 0)
                       - self.num(self.ent["hp_power"], 0))
        hour = datetime.now().hour
        adults = int(self.num(self.ent["visitors"], 0)) + sum(
            self.get_state(p) == "home" for p in self.ent["persons"])
        people = adults * (60 if hour >= 23 or hour < 7 else 70) + 20
        solar = self.num(self.ent["solar_gain"], 0)
        gains = {"Heat pump": self.smooth("heat", heat), "Electricity indoors": self.smooth("el", electric),
                 "Sun through windows": self.smooth("solar", solar), "People": self.smooth("people", people)}
        for key, name in (("gain_heating", "Heat pump"), ("gain_electric", "Electricity indoors"),
                          ("gain_solar", "Sun through windows"), ("gain_people", "People")):
            self.publish(key, gains[name], name.lower(), "mdi:home-import-outline")

        total_in = sum(gains.values())
        total_out = sum(by_group.values())
        storage = total_in - total_out   # > 0: building mass warming up (or model error)
        self.publish("total_gains", total_in, "total gains", "mdi:home-import-outline")
        self.publish("total_losses", total_out, "total losses", "mdi:home-export-outline")
        self.publish("storage", storage, "into thermal mass (balance residual)", "mdi:scale-balance")
        self.set_state("sensor.hf_calibration", state=str(round(k, 2)), attributes={
            "friendly_name": "Heat flow calibration factor", "icon": "mdi:tune-vertical",
            "h_transmission_model": round(h_t, 1), "h_ventilation": round(h_v, 1),
            "h_infiltration": round(h_inf, 1), "h_reference": H_REFERENCE})

        # JSON for the Sankey page
        data = {"time": datetime.now(timezone.utc).isoformat(), "t_in": round(t_in, 2), "t_out": round(t_out, 2),
                "calibration": round(k, 2),
                "t_sources": sources, "t_quality": worst, "t_error_w": round(total_err, 1),
                "sources": [{"name": n, "w": round(max(v, 0), 1)} for n, v in gains.items()],
                "sinks": [{"name": n, "w": round(max(v, 0), 1)} for n, v in by_group.items()],
                "storage": round(storage, 1),
                "zones": {z: round(v, 1) for z, v in flows.items()},
                "between_floors": {"ground_to_first": round(up1, 1), "first_to_attic": round(up2, 1)}}
        try:
            os.makedirs(os.path.dirname(JSON_PATH), exist_ok=True)
            tmp = JSON_PATH + ".tmp"
            with open(tmp, "w") as f:
                json.dump(data, f)
            os.replace(tmp, JSON_PATH)
        except OSError as err:
            self.log(f"Could not write {JSON_PATH}: {err!r}", level="WARNING")
