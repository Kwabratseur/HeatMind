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
Areas and U-values come from the energy-label sheet; edit them below.
"""
import json
import math
import os
from datetime import datetime, timezone

import appdaemon.plugins.hass.hassapi as hass

UPDATE_S = 60
DHW_TANK = "sensor.tuya_heat_pump_local_d0xizu_water_tank_temperature"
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

T = {  # temperature per zone (room-air reference sensors)
    "living": ["sensor.livingroom_air_temperature"],
    "kitchen": ["sensor.kitchen_air_temperature"],
    "bedroom": ["sensor.bedroom_air_temperature"],
    "moira": ["sensor.office_laima_air_temperature"],
    "bath": ["sensor.guest_room_bathroom_temperature"],
    "guest": ["sensor.guestroom_air_temperature"],
    "attic": ["sensor.sonoff_snzb_02d_temperature_3", "sensor.ruuvitag_92a2_temperature"],
}
FLOORS = {"ground": ["living", "kitchen"], "first": ["bedroom", "moira", "bath", "guest"], "attic": ["attic"]}

# envelope per zone: (element, area m², U, b)
ENVELOPE = {
    "living":  [("wall", 6.7, U_WALL, 1), ("glass", (2.97 + 0.75) * GLASS_FRAME, U_GLASS, 1),
                ("floor", 20.0, U_FLOOR, B_FLOOR)],
    "kitchen": [("wall", 6.7, U_WALL, 1), ("glass", (1.96 + 0.9) * GLASS_FRAME, U_GLASS, 1),
                ("floor", 20.0, U_FLOOR, B_FLOOR)],
    "bedroom": [("wall", 6.7, U_WALL, 1), ("glass", 1.875 * GLASS_FRAME, U_GLASS, 1)],
    "moira":   [("wall", 6.7, U_WALL, 1), ("glass", 1.2 * GLASS_FRAME, U_GLASS, 1)],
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
        """AppDaemon entry point: reset the smoothing state and schedule the periodic update."""
        self.ema = {}
        self.run_in(self.update, 5)
        self.run_every(self.update, f"now+{UPDATE_S}", UPDATE_S)

    # --- helpers --------------------------------------------------------------------
    def producing_dhw(self, running):
        """True while the heat pump is loading the boiler (tap water), from the boiler temperature and the outlet.

        The boiler sensor reads in whole degrees, so the rise is taken over DHW_WINDOW_S; the outlet criterion
        catches the start before the first degree shows. After it ends it is held for DHW_HOLD_S.
        """
        now = datetime.now().timestamp()
        tank = self.num(DHW_TANK)
        hist = getattr(self, "_tank_hist", [])
        if tank is not None:
            hist.append((now, tank))
        hist = [(t, v) for t, v in hist if now - t <= DHW_WINDOW_S + UPDATE_S]
        self._tank_hist = hist
        rising = False
        if len(hist) >= 2 and hist[-1][0] - hist[0][0] >= DHW_WINDOW_S / 2:
            rate = (hist[-1][1] - hist[0][1]) / (hist[-1][0] - hist[0][0]) * 3600
            rising = rate > DHW_RISE_K_H
        outlet = self.num("sensor.tuya_heat_pump_local_d0xizu_water_outlet_temperature")
        sp = self.num("number.tuya_heat_pump_local_d0xizu_heating_temperature")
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

    def publish(self, key, value, name, icon="mdi:arrow-right-thin"):
        """Publish one heat flow as ``sensor.hf_<key>`` in W (skipped when the value is not finite).

        Args:
            key: Entity suffix.
            value: Heat flow in W.
            name: Readable name, used in the friendly name.
            icon: MDI icon.
        """
        if value is None or not math.isfinite(value):
            return
        self.set_state(f"sensor.hf_{key}", state=str(round(value, 1)), attributes={
            "unit_of_measurement": "W", "device_class": "power", "state_class": "measurement",
            "friendly_name": f"Heat flow {name}", "icon": icon})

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
        t_out = self.num("sensor.garden_temperature")
        if t_out is None:
            hp = self.num("sensor.tuya_heat_pump_local_d0xizu_ambient_temperature")
            t_out = hp - 1.7 if hp is not None and -30 < hp < 45 else None
        temps = {z: self.mean(ids) for z, ids in T.items()}
        if t_out is None or any(v is None for v in temps.values()):
            missing = [z for z, v in temps.items() if v is None] + ([] if t_out is not None else ["outdoor"])
            self.log(f"Heat flows skipped, no temperature for: {missing}", level="WARNING")
            return
        t_in = sum(temps[z] for z in ("living", "kitchen", "bedroom", "moira", "bath", "guest")) / 6

        # transmission per zone and element (uncalibrated)
        raw = {z: {el: u * a * b * (temps[z] - t_out) for el, a, u, b in parts} for z, parts in ENVELOPE.items()}
        h_t = sum(u * a * b for parts in ENVELOPE.values() for _, a, u, b in parts)

        # ventilation and infiltration (smoothed flows)
        qv = self.smooth("qv", self.num("sensor.ventilation_rate", 0.0))
        qinf_now = self.num("sensor.infiltration_rate")
        qinf = self.smooth("qinf", qinf_now if qinf_now is not None and 0 <= qinf_now < 400 else INFILTRATION_DEFAULT)
        h_v, h_inf = RHO_C * qv, RHO_C * qinf
        k = max(0.5, min(2.5, (H_REFERENCE - h_v - h_inf) / h_t))

        flows = {}
        for z, parts in raw.items():
            flows[z] = sum(parts.values()) * k
            self.publish(f"loss_{z}", flows[z], f"{z} to outside", "mdi:home-export-outline")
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
            self.publish(key, by_group[el], el.lower())

        # between floors, positive = upward
        t_floor = {f: sum(temps[z] for z in zs) / len(zs) for f, zs in FLOORS.items()}
        up1 = U_SLAB * A_SLAB * (t_floor["ground"] - t_floor["first"])
        up2 = U_SLAB * A_SLAB * (t_floor["first"] - t_floor["attic"])
        self.publish("ground_to_first", up1, "ground floor to first floor", "mdi:arrow-up-down")
        self.publish("first_to_attic", up2, "first floor to attic", "mdi:arrow-up-down")

        # gains (smoothed)
        running = (self.num("sensor.tuya_heat_pump_local_d0xizu_compressor_frequency", 0) or 0) > 0
        dhw = self.producing_dhw(running)
        q_hp = self.num("sensor.tuya_heat_pump_local_d0xizu_heating_cooling_capacity", 0) * 1000 if running else 0.0
        heat = 0.0 if dhw else q_hp
        self.publish("to_dhw", q_hp if dhw else 0.0, "heat pump to boiler (tap water)", "mdi:water-boiler")
        grid = (self.num("sensor.electricity_meter_power_consumption", 0) - self.num("sensor.electricity_meter_power_production", 0)) * 1000
        electric = max(0.0, grid + self.num("sensor.shed_solis_inverter_0402_inverter_ac_power", 0)
                       - self.num("sensor.192_168_1_205_unit_255_active_power_total", 0)
                       - self.num("sensor.tuya_heat_pump_local_d0xizu_machine_power", 0))
        hour = datetime.now().hour
        adults = int(self.num("input_number.visitors", 0)) + sum(
            self.get_state(p) == "home" for p in ("person.jeroen_van_t_ende", "person.laima"))
        people = adults * (60 if hour >= 23 or hour < 7 else 70) + 20
        solar = self.num("input_number.ga_house", 0)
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
