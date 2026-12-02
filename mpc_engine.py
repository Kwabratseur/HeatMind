"""AppDaemon app: model-predictive control of the heating, with a shadow mode.

Every 15 minutes:
  1. Kalman update of the RC model (temperatures + per-zone heat disturbance)   -> offset-free predictions
  2. Baseline = what the user wants: setpoints from last week at the same time (or a recent manual change)
  3. Optimise a 36 h plan: common setpoint shift (pre-heat / coast / night setback), supply setpoint, fan level
     and blind position, against one cost in euro whose weights come from the chosen profile (mpc_actuators.py)
  4. input_boolean.mpc_active on  -> write the first step to the thermostats and the heat pump
                              off -> shadow mode: plan is computed and logged, nothing is written
  5. Track prediction errors; refit nightly and, if errors stay large, at most once a day extra.
     A refit is only accepted when it predicts the last 2 days better than the current model.
  6. Write /homeassistant/www/house/mpc.json for the dashboard and sensor.mpc_* entities.
"""
import json
import math
import os
import threading
import time
import traceback
from datetime import datetime, timezone

import numpy as np

import appdaemon.plugins.hass.hassapi as hass
import mpc_core as mc
import mpc_health as mh
from mpc_actuators import ActuatorMixin, mc_float
from mpc_cooling import CoolingMixin
from mpc_outlook import OutlookMixin
from mpc_learn import LEER_HELPERS, LearnMixin
from mpc_price import PriceMixin, BoilerMixin
from mpc_trust import TrustMixin
from house_discovery import load_house

DT = int(mc.DT)
MODEL_VERSION = 7          # bump to force a fresh fit after changes to the inputs
H_STEPS = 36 * mc.STEPS_PER_H
WEEK = 7 * 86400
LEAD_SHORT, LEAD_LONG = 4, 24          # 1 h and 6 h ahead, for tracking

DEFAULTS = {
    # per zone: id, name, climate; optional building fields (see mpc_core.configure):
    # floor, envelope (W/K), solar, internal (shares), emitter (W/K), neighbours (ids)
    "zones": [
        {"id": "living", "name": "Woonkamer", "climate": "climate.livingroom", "floor": 0, "envelope": 14.8,
         "solar": 0.30, "internal": 0.32, "emitter": 80, "neighbours": ["kitchen"]},
        {"id": "kitchen", "name": "Keuken", "climate": "climate.kitchen", "floor": 0, "envelope": 11.6,
         "solar": 0.25, "internal": 0.30, "emitter": 60},
        {"id": "bedroom", "name": "Slaapkamer", "climate": "climate.bedroom", "floor": 1, "envelope": 8.0,
         "solar": 0.17, "internal": 0.14, "emitter": 45, "neighbours": ["study", "guest"]},
        {"id": "study", "name": "Kantoor", "climate": "climate.study", "floor": 1, "envelope": 5.5,
         "solar": 0.11, "internal": 0.12, "emitter": 35, "neighbours": ["guest"]},
        {"id": "guest", "name": "Logeerkamer", "climate": "climate.guest_room", "floor": 1, "envelope": 8.0,
         "solar": 0.17, "internal": 0.12, "emitter": 45},
    ],
    "floor_envelope": 3.0,              # W/K ground floor to crawl space (example value; measure or estimate yours)
    "calibration": 1.0,                 # prior: label U·A -> reality (1.0 = no correction)
    "heat_nominal_w": 6000,             # level 0 only: heat output when the thermostat calls for heat
    "toggle": "input_boolean.mpc_active",
    # marker entity of a parallel HACS integration (custom_components/mpc_heating, switch.mpc_heating_active).
    # While it is "on", this engine forces shadow mode, so AppDaemon-MPC and the HACS integration never write
    # at once; empty string disables the check (see docs/HACS.md, coexistence protocol).
    "hacs_marker": "switch.mpc_heating_active",
    "master": None,                     # a master thermostat that gates the heat pump, e.g. climate.master_thermostat; null = none
    "master_offset": 0.5,
    # gate:   (default) MPC decides whether the heat pump runs: the plan's heat need (which already weighs the ATG
    #         limits, the comfort band and your preferences) switches the master thermostat clearly on (above max(master thermostat, house
    #         average) + max(x90, 0.5) + 0.3) or off (1 K under min(master thermostat, house average)), with hysteresis.
    #         Outside active control (shadow, fallback, switch off) the master thermostat gets the house temperature as below.
    # house:  the master thermostat is the house thermostat it always was: its temperature is calibrated to the house
    #         average (House thermostat automation) and its setpoint becomes the planned house temperature
    #         (mean of the planned zone setpoints, corrected by the learned release threshold). Pre-heating raises
    #         it; otherwise the master thermostat's own switching stops the heat pump when the house is warm enough.
    # follow: master thermostat setpoint = highest zone setpoint + offset (once its release curve is learned: just enough above
    #         its own temperature to release, but never above that cap)
    # gate:   as follow while the plan needs heat, otherwise 1 K under the master thermostat's own temperature, so the heat pump
    #         stops (no buffer losses and no passive emission of the convectors)
    "master_mode": "gate",
    "master_ref": None,                 # fresh house-average temperature sensor (the master's own reading often arrives only at polls)
    "gate_on_w": 400,                   # gate: release when the plan needs at least this much heat in the next 30 min
    "gate_off_w": 100,
    "gate_warm_k": 0.5,                 # gate veto: house average this much above the preferred temperature
    "gate_hot_k": 0.5,                  # gate veto: a room this much above preference + warm_k (default 1 K)
    "gate_sun_w": 1500,                 # gate veto: expected window gain in the next hour (W), house not cold
    "gate_cold_k": 0.5,                 # a room this far under its lower limit lifts the room and sun veto                  # gate: block below this (in between the last state stays: hysteresis)
    "master_max_writes": 30,            # master thermostat cloud quota: at most this many setpoint writes per day
    "master_lower_k": 0.3,
    "master_override_hours": 3,         # master thermostat set by someone else: MPC leaves it alone this long
    "master_house_offset": 0.0,         # house mode: extra K on the planned house temperature              # lower the master thermostat only when at least this much lower (and an hour after the last write)
    # the real heating setpoint; it goes unavailable after a restart until the heat-pump-local value below is changed once
    "supply_setpoint": "number.heat_pump_heating_setpoint",
    "supply_readback": ["number.heat_pump_heating_setpoint",
                        "number.heat_pump_heating_temperature"],
    "wake_entity": "number.heat_pump_heating_temperature",
    "wake_in_shadow": True,             # also wake the integration in shadow mode (setpoint +1 K for 30 s, then restored)
    "h_reference": None,                # W/K, measured heat-loss coefficient incl. ventilation (heat_flows.py); null = fit it
    "floor_area": 100,                  # m² usable floor area, for per-m² indicators
    # opgegeven schilwaarden (energielabel/blad); het model rekent er een effectieve waarde uit terug
    "elements": {"wall_rc": 6.0, "roof_rc": 4.0, "floor_rc": 8.0, "window_u": 2.9},   # typical label-sheet values as prior
    "supply_limits": [28, 50],
    "supply_baseline": "sensor.supply_setpoint_baseline",   # your weather-compensated supply setpoint = what "normal" would do
    "t_out": "sensor.outdoor_temperature",
    "t_out_fallback": "sensor.heat_pump_ambient_temperature",
    "t_attic": ["sensor.attic_temperature", "sensor.corridor_temperature"],
    # house description written by house_discovery (relative to this file, or an absolute path). When it exists,
    # rooms, neighbours, floors, the attic and the uncontrolled rooms come from there instead of zones/t_attic;
    # null = always use zones and t_attic from this config.
    "house_file": "huis.yaml",
    "hp_capacity_kw": "sensor.heat_pump_heating_cooling_capacity",
    "hp_power": "sensor.heat_pump_machine_power",
    "hp_outlet": "sensor.heat_pump_water_outlet_temperature",
    "hp_compressor": "sensor.heat_pump_compressor_frequency",
    "dhw": "binary_sensor.heat_pump_producing_hot_water",   # fallback only
    # tap water is being produced when the boiler temperature rises fast; the binary sensor above is also
    # "on" while the heat pump heats the buffer, so it cannot separate space heating from tap water
    "dhw_derivative": "sensor.heat_pump_dhw_derivative",
    "dhw_threshold": 5.0,               # °C/h boiler rise that counts as loading the boiler
    "dhw_outlet_k": 8.0,                # outlet this far above the space-heating setpoint = loading the boiler
    "dhw_setpoint": "number.heat_pump_hot_water_temperature",   # boiler setpoint
    "dhw_tank": "sensor.heat_pump_water_tank_temperature",
    "solar_gain": "sensor.hf_gain_solar",
    "internal_gains": ["sensor.hf_gain_electric", "sensor.hf_gain_people"],
    # fase 3: de geaccepteerde apparaat-koppelingen (mpc_appliances) als per-zone warmtegift:
    # de engine zet het geleerde contrast (delta_k) met de DC-gain van het model om naar watt,
    # koelende apparaten (fan, afzuigkap, raam) als NEGATIEVE interne winst. None/leeg = uit.
    "appliance_links": "sensor.mpc_appliance_links",
    "ventilation": "sensor.ventilation_rate",
    "solcast_now": "sensor.solcast_pv_forecast_power_now",
    # today/tomorrow drive the plan; day 3-7 (disabled by default in the Solcast integration) feed the 7-day outlook
    "solcast_days": ["sensor.solcast_pv_forecast_forecast_today", "sensor.solcast_pv_forecast_forecast_tomorrow",
                     "sensor.solcast_pv_forecast_forecast_day_3", "sensor.solcast_pv_forecast_forecast_day_4",
                     "sensor.solcast_pv_forecast_forecast_day_5", "sensor.solcast_pv_forecast_forecast_day_6",
                     "sensor.solcast_pv_forecast_forecast_day_7"],
    "price": "sensor.mpc_energy_prices",     # created by configuration_mpc.yaml (template sensor over your price source)
    "price_fallback": None,
    "weather_forecast": "sensor.mpc_weather_hourly",
    # overview / island operation
    "ventilation_fan": "fan.ventilation",
    "ev_power": "sensor.ev_charger_power",     # W, charger
    "ev_plan": "sensor.ev_charger_power",                               # HAEO plan, kW with forecast
    "ev_soc": "sensor.ev_battery_level",
    "battery_soc": "sensor.pv_inverter_battery_soc",       # %
    "battery_capacity_kwh": 0,          # 0 = no home battery yet; set to 32 when installed
    "battery_reserve": 0.10,            # fraction the inverter never discharges
    "essential_load_w": 300,            # fridge, network, pumps, lights during an outage
    "survival_temp": 17.0,              # island mode: keep every zone at least this warm
    "survival_supply": 35.0,
    "state_dir": "/homeassistant/mpc",
    "json_path": "/homeassistant/www/house/mpc.json",
    "live_path": "/homeassistant/www/house/live.json",   # near-realtime meetwaarden voor het dashboard (elke live_interval_s)
    "live_interval_s": 60,                                # 0 = uit; mpc.json wijzigt nog steeds alleen per 15-min cyclus
    "fit_days": 10,
    "fit_time": "03:20:00",
    "learn_probe_target": 40,           # learning mode probes a thermostat at night until it has this many cycling quarters
    "learn_auto": True,                  # permanent low-amplitude excitation while MPC controls (no manual session needed); UI-helper mpc_leermodus_auto overrides this live
    "learn_auto_scale": 0.25,           # amplitude of the auto-learning (1.0 = the amplitude of an explicit session); UI-helper mpc_leermodus_schaal
    "learn_auto_budget": 0.15,          # EUR per day the auto-learning may cost; UI-helper mpc_leermodus_budget
    "override_hours": 1,                # a manual change lasts until the next change in the pattern, at least this long
    "hold_hours": 2,
    "refit_rmse": 0.6,          # K, mean 6 h-ahead RMSE that triggers an extra refit
    "fallback_rmse": 1.5,       # K, mean 1 h-ahead RMSE that stops active control (fallback_cycles in a row)
    "fallback_cold": 1.0,       # K below the wanted temperature while MPC gave less heat: that zone back to normal
    "min_quality_rmse": 0.8,    # (old, no longer used: see quality_rmse / quality_rmse_stop)
    # graded trust (mpc_trust.py): authority per zone from its 1 h error, overall factor from the validation error
    "trust_rmse": [0.4, 1.0],           # K: full authority up to the first, none from the second
    "quality_rmse": [0.6, 1.0],         # K validation 6 h: factor 1 up to the first, 0.3 from the second
    "quality_rmse_stop": 1.5,           # K validation 6 h: above this MPC stops
    "zone_hold_hours": 2,               # a zone on the safety net stays on normal this long
    "fallback_cycles": 3,               # cycles in a row with a too large 1 h error before MPC stops
    "weights": {},                      # overrides of single weights, e.g. {w_under: 6.0}
    # goals: helper entities (see configuration_mpc.yaml); missing helpers fall back to the Balans profile
    "criteria": {},
    # helpers you switch yourself that matter for the heating, shown on the Gezondheid tab
    "panel_helpers": [
        {"entity": "input_boolean.gas_boiler_on", "label": "Noodketel (OpenTherm)",
         "note": "Alleen in noodgevallen; dan bedient House thermostat de gasketel."},
        {"entity": "input_number.visitors", "label": "Bezoekers",
         "note": "Telt mee in de CO2-balans (infiltratie en personenschatting)."},
        {"entity": "input_number.fixed_costs_energy", "label": "Vaste energiekosten",
         "note": "Bepaalt de prijsbewuste boilertemperatuur (sensor.dhw_setpoint)."},
    ],
    "export_price": 0.05,               # EUR/kWh (number or sensor), only used by the Zon profile
    "base_load_w": 400,                 # household load that PV covers first
    # cold-snap lookahead: the 7-day outlook feeds the 36 h plan (terminal value + horizon)
    "snap_delta_k": 4.0,                # K colder than now (outlook p10) within the window = a cold snap
    "snap_window_h": [24, 120],         # how far ahead in the outlook to look (hours)
    "snap_boost": 1.5,                  # extra terminal-value weight at full snap strength (term_scale)
    "snap_horizon_h": 72,               # plan this far ahead during a snap (36 h normally)
    # extra 7-day planning outputs (see mpc_outlook.py)
    "ev_max_w": 7400,                   # charger max power (W) for the recommended charge windows
    "ev_daily_kwh": 0,                  # fallback daily EV energy when HAEO has no plan (0 = no windows)
    "ev_heat_penalty": 0.02,            # EUR per kW of heat-pump p90 in the charge-window score
    "dhw_shift": True,                  # shift tap water in the 7-day outlook to the cheapest hours of the day
    "dhw_max_w": 3000,                  # max DHW power per step in the shifted profile
    "battery_max_w": 5000,              # inverter limit for the 7-day battery charge/discharge plan
    "comfort_alert_margin": 1.0,        # K below setpoint in the zone p10 band = comfort alert
    "attr_members": 6,                  # ensemble members per uncertainty source (band attribution)
    # ventilation as an actuator (set to null to leave the fan alone)
    "fan": {
        "entity": "fan.ventilation",
        "co2": "sensor.guest_room_co2_value_2",          # extract air = house average
        "co2_guard": ["sensor.guest_room_co2_value_2"],  # add the room sensors once they are reliable
        "rh_guard": "sensor.delta_humidity_bathroom_indoor",
        "demand": "sensor.calculated_fan_setting",      # douche/hoge RH: jouw logica vraagt 100 % -> MPC volgt
        "volume": 267.82,
    },
    # blinds as an actuator (set to null to leave them alone)
    "blinds": {"entity": "cover.blinds_cover", "zone": "living"},
    # summer: robust season switch (running-mean outdoor with hysteresis + calendar window) and
    # non-condensing floor cooling; in summer (or hand koelen/uit) the heating plan is vetoed, with
    # hand verwarmen/koelen/uit via input_select.mpc_cv_modus (see mpc_cooling.py)
    "cooling": {
        "climate": "climate.heat_pump",      # hvac_mode heat/cool/off
        "setpoint": "number.heat_pump_cooling_setpoint",
        "t_indoor": "sensor.average_air_temperature",                   # for the indoor dew point
        "rh_indoor": "sensor.average_house_humidity",
    },
}


def floor_step(ts):
    """Start of the 15-minute interval that contains ``ts`` (epoch s)."""
    return int(ts // DT * DT)


def to_float(v):
    """Float value of a state, or None when it is missing, not numeric or not finite."""
    try:
        f = float(v)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def parse_time(s):
    """Epoch seconds of a number, datetime or ISO-8601 string; None when it cannot be parsed."""
    if isinstance(s, (int, float)):
        return float(s)
    if isinstance(s, datetime):
        return s.timestamp()
    try:
        return datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def padrow(v, n):
    """List (possibly shorter, with None) as a float array of length n, NaN where missing (ring rows written
    before a room was added)."""
    out = np.full(n, np.nan)
    for i, x in enumerate((v or [])[:n]):
        if x is not None:
            out[i] = x
    return out


def nan_list(a, nd=2):
    """Array as a JSON-friendly list: rounded floats, None for missing values."""
    return [None if (v is None or not np.isfinite(v)) else round(float(v), nd) for v in np.asarray(a, float)]


class MPCEngine(TrustMixin, LearnMixin, OutlookMixin, PriceMixin, BoilerMixin, ActuatorMixin, CoolingMixin, hass.Hass):

    # ------------------------------------------------------------------ setup
    """AppDaemon app: model-predictive control of the heating, ventilation and blinds.

    Combines the RC model (mpc_core), goals and actuators (ActuatorMixin), the 7-day outlook (OutlookMixin),
    the learning mode and manual commands (LearnMixin) and graded trust (TrustMixin). See the module
    docstring for the 15-minute cycle.
    """
    def initialize(self):
        """AppDaemon entry point.

        Merges the configuration over DEFAULTS, configures the network, loads state.json (discarding the model
        when MODEL_VERSION changed), detects the level, sets up actuators and learning, registers the listeners
        and schedules the 15-minute cycle, the nightly fit and the bootstrap.
        """
        self.cfg = dict(DEFAULTS, **{k: v for k, v in self.args.items() if k in DEFAULTS})
        for k in ("t_attic", "internal_gains", "solcast_days", "supply_readback"):
            v = self.cfg.get(k)
            self.cfg[k] = [] if not v else ([v] if isinstance(v, str) else list(v))
        self.zones = self.cfg["zones"]
        rooms = self.load_house_file()
        if not self.zones:
            self.log("FOUT: geen zones geconfigureerd (apps.yaml 'zones' leeg en geen bruikbare house_file) - "
                     "MPC kan niet draaien; vul zones in of controleer house_file", level="ERROR")
            self.health = [{"id": "zones", "status": "fail", "title": "Geen zones geconfigureerd",
                            "detail": "Zowel 'zones' in apps.yaml als house_file zijn leeg of ongeldig.",
                            "advice": "Vul 'zones' in apps.yaml in of controleer 'house_file'."}]
        else:
            self.health = []
        info = mc.configure({"zones": rooms, "floor_envelope": self.cfg["floor_envelope"],
                             "calibration": self.cfg["calibration"], "attic": not self.attic_outdoor})
        self.log(f"building: {info}" + (f" from {self.house['path']}" if self.house else " from the zones config"))
        os.makedirs(self.cfg["state_dir"], exist_ok=True)
        self.state_path = os.path.join(self.cfg["state_dir"], "state.json")
        self.st = self.load_state()
        if self.st.get("version") != MODEL_VERSION:
            for k in ("params", "plant", "fit"):
                self.st.pop(k, None)
            self.st["version"] = MODEL_VERSION
        self._migrate_ring()
        old_topo = self.check_topology(rooms)
        self.p = mc.params_from_json(self.st.get("params"), *(old_topo or (None, None)))
        self.plant = dict(mc.DEFAULT_PLANT, **self.st.get("plant", {}))
        if old_topo:
            self.remap_plant(old_topo[0])
            self.st["params"] = mc.params_to_json(self.p) if self.st.get("params") else None
            if not self.st["params"]:
                self.st.pop("params")
        if len(self.plant.get("UA", [])) != mc.NC:
            self.plant["UA"] = list(mc.DEFAULT_PLANT["UA"])
        if len(self.plant.get("th_offset") or []) != mc.NC:
            self.plant.pop("th_offset", None)
        self.level = mh.detect(self)
        self.heat_source = ("thermal" if self.level["caps"]["hp_thermal"] else
                            "electric" if self.level["caps"]["hp_electric"] else "nominal")
        self.log(f"level {self.level['level']}, heat input from {self.heat_source}")
        self.est = mc.Estimator(self.p)
        self.week = None
        self.pv10 = None
        self.week_time = 0
        self.written = {}                 # entity -> (value, epoch) of our own writes
        self.last_plan = None
        self.busy = False
        # long jobs (fit, 7-day outlook, profile comparison) run in their own thread so AppDaemon stays responsive;
        # the lock keeps a cycle and the moment a new model is swapped in from overlapping
        self._model_lock = threading.RLock()
        self._bg = {}
        self._hcache = {}
        self._hfail = set()
        self.listen_state(self.on_toggle, self.cfg["toggle"])
        self.run_in(self.init_pref_offset, 5)
        try:
            pc = self.get_plugin_config() or {}
            self._lat, self._lon = pc.get("latitude"), pc.get("longitude")
        except Exception:
            self._lat = self._lon = None
        self.setup_actuators()
        self.setup_cooling()
        self.outlook = None
        self.learn_master_offset = None
        self.setup_learning()
        self._leer_helper_init()      # leermodus-helpers: eerste lezing + live bijhouden via events (mpc_learn)
        self.log(f"actuators: fan {'on' if self.fan_cfg else 'off'}, blinds {'on' if self.blind_cfg else 'off'}")
        for z in self.zones:
            self.listen_state(self.on_setpoint, z["climate"], attribute="temperature", zone=z["id"])
        start = datetime.fromtimestamp(floor_step(time.time()) + DT + 60, timezone.utc)
        self.run_every(self.cycle, start, DT)
        live_s = int(self.cfg.get("live_interval_s") or 0)
        if live_s > 0 and self.cfg.get("live_path"):
            self.run_every(self.publish_live, datetime.fromtimestamp(floor_step(time.time()) + live_s, timezone.utc), live_s)
        self.run_daily(self.nightly_fit, self.cfg["fit_time"])
        self.run_in(lambda kw: self.run_background("bootstrap", self.bootstrap, {}), 15)
        self.log(f"MPC engine started, mode {self.mode()}, model from {self.st.get('fit', {}).get('time', 'defaults')}")

    def load_house_file(self):
        """Rooms for the network: from huis.yaml when it exists (step 2), else the ``zones`` config.

        Sets ``self.zones`` (controlled zones, as before), ``self.rooms`` (all rooms, controlled first),
        ``self.uncontrolled`` (rooms that are only predicted), ``self.attic_outdoor`` (no attic node: the roof of
        the top floor sees the outdoor air) and ``self.house`` (what was loaded, for the dashboard).
        """
        self.house, self.uncontrolled, self.attic_outdoor = None, [], False
        rooms = [dict(z, controlled=True) for z in self.zones]
        hf = self.cfg.get("house_file")
        if hf:
            path = hf if os.path.isabs(hf) else os.path.join(os.path.dirname(os.path.abspath(__file__)), hf)
            try:
                h = load_house(path, self.cfg["zones"])
            except Exception as err:
                h = None
                self.log(f"house file {path} not usable, using the zones config: {err!r}", level="WARNING")
            if h:
                self.house = dict(h, path=path)
                self.zones = h["zones"]
                rooms = h["rooms"]
                self.uncontrolled = h["uncontrolled"]
                if h["attic_sensors"]:
                    self.cfg["t_attic"] = list(h["attic_sensors"])
                else:
                    self.cfg["t_attic"] = []
                    self.attic_outdoor = True
                for n in h["notes"]:
                    self.log(f"huis.yaml: {n}", level="WARNING")
        self.rooms = rooms
        self.room_names = [r.get("name", r["id"]) for r in rooms]
        return rooms

    def check_topology(self, rooms):
        """Compare the network with the one the stored model belongs to.

        Returns:
            (old room ids, old floor levels) when the rooms or floors changed and a stored model exists (its
            values are then carried over by room id and floor level, and the next fit replaces it without the
            usual 5 % test), else None.
        """
        sig = {"rooms": [r["id"] for r in rooms], "floors": [int(f) for f in mc.FLOOR_LEVELS],
               "pairs": [list(p) for p in mc.NEIGH + mc.NEIGH_V], "attic": not self.attic_outdoor}
        old = self.st.get("topology")
        self.st["topology"] = sig
        if old is None:
            # first start with this version: the stored model belongs to the zones config (5 zones, 2 floors)
            old = {"rooms": [z["id"] for z in self.cfg["zones"]],
                   "floors": sorted({int(z.get("floor", 0)) for z in self.cfg["zones"]}),
                   "pairs": None, "attic": bool(self.cfg.get("t_attic"))}
        changed = old.get("rooms") != sig["rooms"] or old.get("floors") != sig["floors"] or \
            (old.get("pairs") is not None and old.get("pairs") != sig["pairs"]) or old.get("attic") != sig["attic"]
        if not changed or not self.st.get("params"):
            return None
        self.st["topology_new"] = {"t": int(time.time()), "from": old.get("rooms"), "to": sig["rooms"]}
        added = [r for r in sig["rooms"] if r not in (old.get("rooms") or [])]
        self.st.setdefault("events", []).append({"t": int(time.time()), "text":
            "Nieuwe huisbeschrijving: " + (f"kamers erbij: {', '.join(added)}; " if added else "") +
            f"{len(sig['floors'])} verdiepingen, " + ("zolder" if sig["attic"] else "dak naar buiten") +
            ". Het model start vanuit het oude en wordt bij de eerstvolgende fit vervangen."})
        return old.get("rooms"), old.get("floors")

    def remap_plant(self, old_rooms):
        """Carry emitter capacities and thermostat offsets over by zone id after the rooms changed."""
        ids = [z["id"] for z in self.zones]
        for key in ("UA", "th_offset"):
            v = self.plant.get(key)
            if not v or not old_rooms:
                continue
            old_ctrl = old_rooms[:len(v)]
            new = list(mc.DEFAULT_PLANT["UA"]) if key == "UA" else [mc.THERMOSTAT_OFFSET] * mc.NC
            for i, rid in enumerate(old_ctrl):
                if rid in ids:
                    new[ids.index(rid)] = v[i]
            self.plant[key] = new

    def load_state(self):
        """Read state.json; an empty state when it is missing or damaged."""
        try:
            with open(self.state_path) as f:
                st = json.load(f)
            st["ring"] = {int(k): v for k, v in st.get("ring", {}).items()}
            if "tado_gate" in st and "master_gate" not in st:
                st["master_gate"] = st.pop("tado_gate")
            return st
        except (OSError, ValueError):
            return {"ring": {}, "fit": {}, "overrides": {}, "events": [], "refits": []}

    def _migrate_ring(self):
        """One-time: ring rows written before the bad-input flag carry no source information, so
        tracking must not trust them (otherwise one sensor outage poisons the trust window for
        48 h and keeps MPC on the safety net for a day)."""
        if not self.st.get("ring_trust_v2"):
            for r in self.st["ring"].values():
                r["bad"] = True
            self.st["ring_trust_v2"] = True

    def save_state(self):
        """Write state.json atomically, keeping 8 days of log and the last 60 events."""
        cut = time.time() - 8 * 86400
        self.st["ring"] = {k: v for k, v in self.st["ring"].items() if k >= cut}
        self.st["events"] = self.st.get("events", [])[-60:]
        tmp = self.state_path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self.st, f)
        os.replace(tmp, self.state_path)

    def event(self, text):
        """Log a message and keep it in the event list shown on the dashboard."""
        self.log(text)
        self.st.setdefault("events", []).append({"t": int(time.time()), "text": text})

    def hacs_active(self):
        """True when a parallel HACS integration owns control (its marker entity is "on").

        The marker is ``switch.mpc_heating_active`` of custom_components/mpc_heating; an empty
        ``hacs_marker`` config disables the check. See docs/HACS.md for the coexistence protocol.
        """
        ent = self.cfg.get("hacs_marker")
        return bool(ent) and self.get_state(ent) == "on"

    def mode(self):
        """Current mode: ``shadow`` (switch off or a parallel HACS integration in control), ``fallback`` or ``active``."""
        if self.get_state(self.cfg["toggle"]) != "on":
            return "shadow"
        if self.hacs_active():
            return "shadow"
        return "fallback" if self.st.get("fallback") else "active"

    # ------------------------------------------------------------------ history
    def fetch(self, entity, start, end, attrs):
        """One history request; None when it failed (time-out), [] when there were no changes."""
        kw = {} if attrs else {"minimal_response": True, "no_attributes": True}
        for attempt in range(2):
            try:
                raw = self.get_history(entity_id=entity, start_time=datetime.fromtimestamp(start, timezone.utc),
                                       end_time=datetime.fromtimestamp(end, timezone.utc), **kw)
            except TypeError:
                kw = {}                       # older AppDaemon without these options
                continue
            except Exception as err:
                self._herr = repr(err)
                continue
            if raw is None:
                continue
            return raw[0] if raw and isinstance(raw, list) and isinstance(raw[0], list) else (raw or [])
        return None

    def history(self, entity, start, end, attribute=None, mapper=None, attrs=False):
        """Change points (epoch, value) of a state or attribute; value None when unavailable.
        Fetched in 1-day pieces, without attributes unless needed: a 10-day request with all attributes
        of a fast-changing heat-pump sensor times out in the supervisor proxy."""
        key = (entity, int(start), int(end), attrs)
        rows = self._hcache.get(key)
        if rows is None:
            rows = []
            t = start
            while t < end:
                part = self.fetch(entity, t, min(end, t + 86400), attrs)
                if part is None:
                    if entity not in self._hfail:
                        self.log(f"history {entity} from {datetime.fromtimestamp(t):%d-%m %H:%M} failed: "
                                 f"{getattr(self, '_herr', 'no result')}", level="WARNING")
                    self._hfail.add(entity)
                else:
                    rows.extend(part)
                t += 86400
            self._hcache[key] = rows
        out = []
        for r in rows:
            # attribute-only changes move last_updated, not last_changed
            t = parse_time(r.get("last_updated") or r.get("last_changed"))
            if t is None:
                continue
            if mapper:
                v = mapper(r)
            elif attribute:
                v = to_float((r.get("attributes") or {}).get(attribute))
            else:
                v = to_float(r.get("state"))
            out.append((t, v))
        out.sort(key=lambda x: x[0])
        return out

    def series(self, entities, grid, attribute=None, mapper=None, agg="mean", attrs=False, dt=DT):
        """One or more entities resampled onto a 15-minute grid.

        Args:
            entities: Entity id or list of ids (None entries are skipped).
            grid: Interval start times (epoch s).
            attribute: Attribute to read instead of the state.
            mapper: Function row -> value, for derived values (e.g. hvac_action).
            agg: ``mean`` or ``sum`` over the entities.
            attrs: Fetch attributes (needed for mapper functions that read them).
            dt: Interval length (s); 15 minutes unless a finer grid is asked for.

        Returns:
            Array on the grid, NaN where nothing is known.
        """
        if isinstance(entities, str):
            entities = [entities]
        entities = entities or []
        cols = [mc.resample_steps(self.history(e, grid[0] - 3600, grid[-1] + dt, attribute, mapper,
                                               attrs or attribute is not None), grid, dt)
                for e in entities if e]
        if not cols:
            return np.full(len(grid), np.nan)
        M = np.vstack(cols)
        with np.errstate(all="ignore"):
            if agg == "sum":
                return np.where(np.isnan(M).all(axis=0), np.nan, np.nansum(M, axis=0))
            return np.nanmean(M, axis=0) if len(cols) > 1 else M[0]

    def dataset(self, start, end):
        """All measurements needed for fitting and baselines, on a 15-minute grid.

        Args:
            start: Start time (epoch s).
            end: End time (epoch s).

        Returns:
            dict of arrays (Tz, sp, valve, T_o, T_att, Qhp, Pel, dhw, Tw_meas, sup_sp, S, I, Qv, price, and when
            configured fan, co2, E, blind, master_*), gap-filled, plus ``avail`` (data coverage per source) and
            ``failed`` (entities whose history could not be fetched).
        """
        self._hcache = {}
        self._hfail = set()
        grid = np.arange(floor_step(start), floor_step(end), DT, dtype=float)
        c = self.cfg
        hvac = lambda r: (0.0 if r.get("state") == "off" else
                          1.0 if (r.get("attributes") or {}).get("hvac_action") == "heating" else 0.0)
        sp_map = lambda r: (15.0 if r.get("state") == "off" else to_float((r.get("attributes") or {}).get("temperature")))
        Tz = np.column_stack([self.series(z["climate"], grid, "current_temperature") for z in self.zones] +
                             [self.series(r["sensor"], grid) for r in self.uncontrolled])
        sp = np.column_stack([self.series(z["climate"], grid, mapper=sp_map, attrs=True) for z in self.zones])
        valve = np.column_stack([self.series(z["climate"], grid, mapper=hvac, attrs=True) for z in self.zones])
        T_o = self.series(c["t_out"], grid)
        if np.isnan(T_o).mean() > 0.2:
            fb = self.series(c["t_out_fallback"], grid) - 1.7
            T_o = np.where(np.isnan(T_o), fb, T_o)
        comp = self.series(c["hp_compressor"], grid)
        outlet = self.series(c["hp_outlet"], grid)
        d = {
            "grid": grid, "Tz": Tz, "sp": sp, "valve": valve, "T_o": T_o,
            "T_att": self.series(c["t_attic"], grid),
            "Qhp": self.series(c["hp_capacity_kw"], grid) * 1000.0,
            "Pel": self.series(c["hp_power"], grid),
            "dhw": self.dhw_series(grid),
            "tank": self.series(c["dhw_tank"], grid) if c.get("dhw_tank") else np.full(len(grid), np.nan),
            "tank_sp": self.series(c["dhw_setpoint"], grid) if c.get("dhw_setpoint") else np.full(len(grid), np.nan),
            "Tw_meas": np.where(comp > 5, outlet, np.nan),
            "sup_sp": self.series(c["supply_readback"], grid),
            "S": self.series(c["solar_gain"], grid),
            "I": self.series(c["internal_gains"], grid, agg="sum"),
            "Qv": self.series(c["ventilation"], grid),
            "solcast": self.series(c["solcast_now"], grid),
            "price": self.series(c["price"], grid),
        }
        lv = self.level["caps"]
        av = {"thermostaten": float(np.isfinite(Tz[:, :mc.NC]).mean()), "buitentemperatuur": float(np.isfinite(T_o).mean())}
        if self.uncontrolled:
            av["ongestuurde kamers"] = float(np.isfinite(Tz[:, mc.NC:]).mean())
        if lv["hp_thermal"]:
            av["warmtepompvermogen"] = float(np.isfinite(d["Qhp"]).mean())
        if lv["hp_electric"]:
            av["elektrisch vermogen"] = float(np.isfinite(d["Pel"]).mean())
        if lv["supply_control"]:
            av["aanvoer-setpoint"] = float(np.isfinite(d["sup_sp"]).mean())
        if lv["hp_internal"]:
            av["aanvoertemperatuur"] = float(np.isfinite(outlet).mean())
        if self.fan_cfg:
            fan_map = lambda r: (0.0 if r.get("state") == "off" else to_float((r.get("attributes") or {}).get("percentage")))
            d["fan"] = self.series(self.fan_cfg["entity"], grid, mapper=fan_map, attrs=True)
            d["Qv_raw"] = d["Qv"].copy()
            if self.fan_cfg.get("co2"):
                d["co2"] = self.series(self.fan_cfg["co2"], grid)
        if self.blind_cfg:
            d["blind"] = self.series(self.blind_cfg["entity"], grid, attribute="current_position")
        if c.get("master"):
            d["master_T"] = self.series(c["master"], grid, "current_temperature")
            d["master_sp"] = self.series(c["master"], grid, mapper=lambda r: to_float((r.get("attributes") or {}).get("temperature")), attrs=True)
            d["master_on"] = self.series(c["master"], grid, mapper=lambda r: (None if r.get("state") in (None, "unavailable", "unknown") else
                                       1.0 if (r.get("attributes") or {}).get("hvac_action") == "heating" else 0.0), attrs=True)
        d = self.fill(d)
        if self.attic_outdoor:
            d["T_att"] = d["T_o"].copy()            # no attic node: the roof of the top floor sees the outdoor air
        if "co2" in d:
            f = self.fan_cfg
            d["E"] = mc.co2_emission(d["co2"], d["Qv"], f["infiltration"], f["volume"], f["co2_out"])
        d["avail"] = av
        if self.heat_source != "thermal":
            d["Qhp"] = self.heat_estimate(d["Qhp"], d["Pel"], d["valve"], d["sup_sp"], d["T_o"])
        if c.get("dhw") and c.get("dhw_tank") and self.get_state(c["dhw"]) is not None:
            b = self.series(c["dhw"], grid, mapper=lambda r: 1.0 if r.get("state") == "on" else 0.0)
            d["dhw_binary_frac"] = float(np.nanmean(b)) if np.isfinite(b).any() else None
            d["dhw_tank_frac"] = float(np.mean(d["dhw"]))
        d["failed"] = sorted(self._hfail)
        return d

    def dhw_series(self, grid):
        """Fraction of each step in which the heat pump loaded the boiler (tap water) instead of heating.

        The heat pump gives the boiler priority: when the boiler is a set amount below its setpoint it stops
        space heating and loads the boiler. There is no reliable signal for that, so it is detected per 5 minutes
        from two signs, either one is enough:

        - the boiler temperature rises faster than ``dhw_threshold`` (°C/h, heat-pump-local tank sensor);
        - the outlet runs more than ``dhw_outlet_k`` above the space-heating setpoint while the compressor runs
          (catches the start, before the boiler sensor shows its first whole degree).

        The 5-minute flags are averaged per 15-minute step, so a step with 5 minutes of tap water counts as 1/3.
        Falls back on the derivative sensor and then the binary sensor when the tank and outlet are unknown.
        """
        c = self.cfg
        sub = 3
        h = DT / sub
        g = (np.asarray(grid, float)[:, None] + np.arange(sub) * h).ravel()
        flags = np.full(len(g), np.nan)
        if c.get("dhw_tank"):
            gb = np.concatenate([[g[0] - h], g])
            tank = self.series(c["dhw_tank"], gb, dt=h)
            rise = np.diff(tank) * (3600.0 / h)
            if np.isfinite(rise).mean() > 0.5:
                flags = np.where(np.isnan(rise), np.nan, (rise > c["dhw_threshold"]).astype(float))
        if c.get("hp_outlet") and c.get("supply_readback") and c.get("hp_compressor"):
            out = self.series(c["hp_outlet"], g, dt=h)
            ssp = self.series(c["supply_readback"], g, dt=h)
            comp = self.series(c["hp_compressor"], g, dt=h)
            ok = np.isfinite(out) & np.isfinite(ssp) & np.isfinite(comp)
            hot = np.where(ok, ((out - ssp > c.get("dhw_outlet_k", 8.0)) & (comp > 5)).astype(float), np.nan)
            flags = np.where(np.isnan(flags), hot, np.where(np.isnan(hot), flags, np.maximum(flags, hot)))
        if np.isfinite(flags).mean() > 0.5:
            f = flags.reshape(-1, sub)
            with np.errstate(all="ignore"):
                return np.nan_to_num(np.nanmean(f, axis=1), nan=0.0)
        if c.get("dhw_derivative"):
            thr = c["dhw_threshold"]
            m = lambda r: (None if to_float(r.get("state")) is None else 1.0 if to_float(r.get("state")) > thr else 0.0)
            out = self.series(c["dhw_derivative"], grid, mapper=m)
            if np.isfinite(out).mean() > 0.5:
                return out
        return self.series(c["dhw"], grid, mapper=lambda r: 1.0 if r.get("state") == "on" else 0.0)

    @staticmethod
    def fill(d):
        """Gap filling: short gaps interpolated, unknown gains get neutral values."""
        def interp(a, maxgap=8):
            """Linear interpolation over gaps of at most ``maxgap`` steps; longer gaps stay NaN."""
            a = np.array(a, float)
            ok = ~np.isnan(a)
            if ok.sum() < 2:
                return a
            idx = np.arange(len(a))
            filled = np.interp(idx, idx[ok], a[ok])
            last = np.where(ok, idx, -10 ** 9)
            last = np.maximum.accumulate(last)
            nxt = np.where(ok, idx, 10 ** 9)
            nxt = np.minimum.accumulate(nxt[::-1])[::-1]
            gap = (nxt - last) <= maxgap
            return np.where(ok | gap, filled, np.nan)
        def hold(a):
            """Setpoints are step signals: an unavailable integration does not change them."""
            a = np.array(a, float)
            ok = ~np.isnan(a)
            if not ok.any():
                return a
            idx = np.where(ok, np.arange(len(a)), 0)
            idx = np.maximum.accumulate(idx)
            out = a[idx]
            first = np.argmax(ok)
            out[:first] = a[first]
            return out
        for k in ("T_o", "T_att"):
            d[k] = interp(d[k], 16)
        d["sup_sp"] = hold(d["sup_sp"])
        d["Tz"] = np.column_stack([interp(d["Tz"][:, z]) for z in range(d["Tz"].shape[1])])
        d["sp"] = np.column_stack([hold(d["sp"][:, z]) for z in range(mc.NC)])
        d["valve"] = np.nan_to_num(d["valve"], nan=0.0)
        d["Qhp"] = np.nan_to_num(d["Qhp"], nan=0.0)
        d["dhw"] = np.nan_to_num(d["dhw"], nan=0.0)
        d["S"] = np.nan_to_num(interp(d["S"]), nan=0.0)
        med_I = np.nanmedian(d["I"]) if np.isfinite(d["I"]).any() else 400.0
        d["I"] = np.where(np.isnan(d["I"]), med_I, d["I"])
        med_v = np.nanmedian(d["Qv"]) if np.isfinite(d["Qv"]).any() else 60.0
        d["Qv"] = np.where(np.isnan(d["Qv"]), med_v, d["Qv"])
        d["T_att"] = np.where(np.isnan(d["T_att"]), np.nanmean(d["Tz"], axis=1) - 2, d["T_att"])
        return d

    # ------------------------------------------------------------------ fitting
    def bootstrap(self, kwargs):
        """First run after start: load the last week, fit when the model is missing or older than 2 days,
        fill the log with history and run a cycle.

        Runs in its own thread (fetching a week of history takes a minute or more); the 15-minute cycle waits
        meanwhile (``busy``), so it never sees a half-loaded week.
        """
        self.busy = True
        try:
            self.refresh_week(force=True)
            age = time.time() - self.st.get("fit", {}).get("epoch", 0)
            if not self.st.get("params"):
                self.fit_model("first start")                     # without any model the cycle cannot run: wait
            elif self.st.get("topology_new"):
                self.run_background("fit", self._fit_job, "nieuwe huisbeschrijving")
            elif age > 2 * 86400:
                self.run_background("fit", self._fit_job, "model older than 2 days")
            self.backfill()
            if time.time() - (self.st.get("price_model") or {}).get("t", 0) > 86400:
                self.run_background("price", self.fit_price_model)
        except Exception:
            self.log("bootstrap failed:\n" + traceback.format_exc(), level="ERROR")
        finally:
            self.busy = False
        self.cycle({})

    def nightly_fit(self, kwargs):
        """Scheduled callback for the nightly refit (building model and price predictor), in the background."""
        self.run_background("fit", self._fit_job, "nightly", True)

    def run_background(self, name, fn, *args):
        """Run ``fn(*args)`` in its own thread unless a job with the same name is still running.

        AppDaemon runs an app's callbacks on one worker thread; a 2-minute fit there blocks every other callback
        (thermostat changes, dashboard commands). The job only swaps in its result under ``_model_lock``.
        Returns False when the job was already running.
        """
        t = self._bg.get(name)
        if t is not None and t.is_alive():
            self.log(f"{name} already running, request skipped")
            return False

        def wrap():
            """Thread body: run the job and log any exception instead of losing it."""
            try:
                fn(*args)
            except Exception:
                self.log(f"background job {name} failed:\n" + traceback.format_exc(), level="ERROR")
        t = threading.Thread(target=wrap, name=f"mpc-{name}", daemon=True)
        self._bg[name] = t
        t.start()
        return True

    def dhw_future(self, lp):
        """Planned boiler setpoint per 15-minute step of the plan (24 h of the hourly plan, then None)."""
        if not self.dhw_cfg() or not lp:
            return None
        try:
            plan = self.dhw_plan(lp["grid"], lp["price"])
        except Exception:
            return None
        out = [None] * len(lp["grid"])
        for i, (_, sp, _) in enumerate(plan):
            for k in range(i * 4, min(i * 4 + 4, len(out))):
                out[k] = sp
        return out

    def compute_cycles(self):
        """Compressor starts per day over the last week, from the raw state changes of the compressor.

        A start is a step from idle to running, with a threshold that follows the sensor's unit:
        > 5 Hz for a frequency sensor, > 300 W for a power sensor (the water-side circulation
        pump alone draws up to ~200 W, so a power threshold below that counts pump starts that
        are not compressor starts). A short run lasts under 10 minutes. Each day is labelled
        with the share of quarters in which MPC was active, so days with and without MPC can
        be compared. Tap-water runs count as starts too (the heat pump starts for them either way).
        """
        c = self.cfg
        now = time.time()
        unit = str(self.get_state(c["hp_compressor"], attribute="unit_of_measurement") or "").strip().lower()
        drempel = 300.0 if "w" in unit else 5.0     # W/kW power sensor vs Hz frequency sensor
        rows = self.history(c["hp_compressor"], now - 8 * 86400, now)
        on, t_on, days = False, None, {}
        for t, v in rows:
            if v is None:
                continue
            run = v > drempel
            d = datetime.fromtimestamp(t).date().isoformat()
            if run and not on:
                days.setdefault(d, {"starts": 0, "short": 0, "run_s": []})["starts"] += 1
                t_on = t
            elif on and not run and t_on is not None:
                dd = days.setdefault(datetime.fromtimestamp(t_on).date().isoformat(), {"starts": 0, "short": 0, "run_s": []})
                dd["run_s"].append(t - t_on)
                if t - t_on < 600:
                    dd["short"] += 1
            on = run
        ring = self.st.get("ring", {})
        share = {}
        for ts, r in ring.items():
            d = datetime.fromtimestamp(int(ts)).date().isoformat()
            a = share.setdefault(d, [0, 0])
            a[1] += 1
            a[0] += r.get("mode") == "active"
        today = datetime.now().date().isoformat()
        out = []
        first = min(days) if days else None
        for d in sorted(days):
            if d == today or d == first:                   # only whole days (the first one is cut off)
                continue                                  # only whole days
            s = share.get(d, [0, 0])
            rs = days[d]["run_s"]
            out.append({"date": d, "starts": days[d]["starts"], "short": days[d]["short"],
                        "run_min": round(float(np.median(rs)) / 60, 0) if rs else None,
                        "mpc_share": round(s[0] / s[1], 2) if s[1] else 0.0})
        mpc = [x["starts"] for x in out if x["mpc_share"] >= 0.8]
        norm = [x["starts"] for x in out if x["mpc_share"] <= 0.2]
        last24 = sum(1 for i in range(1, len(rows)) if rows[i][1] is not None and rows[i][1] > drempel
                     and (rows[i - 1][1] or 0) <= drempel and rows[i][0] > now - 86400)
        self.cycle_info = {"t": int(now), "days": out[-7:], "last24": last24,
                           "mpc_avg": round(float(np.mean(mpc)), 1) if mpc else None, "mpc_n": len(mpc),
                           "normal_avg": round(float(np.mean(norm)), 1) if norm else None, "normal_n": len(norm)}
        return self.cycle_info

    def _fit_job(self, reason, with_price=False):
        """Background fit: building model (and the price predictor), then a fresh plan with the result."""
        accepted = self.fit_model(reason)
        if with_price:
            try:
                self.fit_price_model()
            except Exception as err:
                self.log(f"price model fit failed: {err!r}", level="WARNING")
        if accepted:
            self.run_in(self.cycle, 1)

    def fit_model(self, reason):
        """Fit on all but the last 2 days, validate on those 2 days, keep the better model."""
        t0 = time.time()
        end = floor_step(t0)
        data = self.dataset(end - self.cfg["fit_days"] * 86400, end)
        crit = {z["climate"] for z in self.zones} | {self.cfg[k] for k in ("hp_capacity_kw", "hp_outlet", "hp_compressor", "t_out")}
        missing = [e for e in data["failed"] if e in crit]
        if missing:
            tries = self.st.get("fit_retries", 0) + 1
            self.st["fit_retries"] = tries
            self.event(f"Refit ({reason}) uitgesteld: historie ophalen mislukt voor {', '.join(missing)}"
                       + (", nieuwe poging over 20 min" if tries <= 4 else ", wacht op de nachtelijke fit"))
            if tries <= 4:
                self.run_in(self.refit_cb, 1200, reason=reason)
            self.save_state()
            return False
        self.st["fit_retries"] = 0
        try:
            fan_fit = self.fit_fan_curve(data)
        except Exception as err:
            fan_fit = {"skipped": repr(err)}
        if "master_on" in data:
            try:
                gate = mc.gating_curve(data["master_sp"] - data["master_T"], data["master_on"])
                if gate:
                    gate["t"] = int(t0)
                    self.st["master_gate"] = gate
            except Exception as err:
                self.log(f"master gating fit failed: {err!r}", level="WARNING")
        n_val = 2 * 96
        train = {k: (v[:-n_val] if isinstance(v, np.ndarray) else v) for k, v in data.items()}
        val = {k: (v[-n_val - 1:] if isinstance(v, np.ndarray) else v) for k, v in data.items()}
        try:
            caps = self.level["caps"]
            if caps["hp_thermal"] and caps["hp_internal"]:
                plant, pinfo = mc.fit_plant(train, self.plant)
            else:
                plant, pinfo = dict(self.plant), {"skipped": f"niveau {self.level['level']}: geen interne warmtepompdata",
                                                  "heat_source": self.heat_source}
            # where each thermostat really holds the temperature (cycling steps)
            th, th_n = mc.thermostat_offsets(train)
            plant["th_offset"] = [round(v, 2) if v is not None else mc.THERMOSTAT_OFFSET for v in th]
            pinfo["th_offset_n"] = th_n
            # sun on the windows: fitted on the whole week (the newest sunny days matter most, and this is
            # not a parameter the validation window judges)
            if data.get("solcast") is not None:
                sfit = mc.fit_solar_ratio(data["grid"], data["S"], data["solcast"])
                if sfit:
                    plant["sol_ratio"], plant["sol_ratio_h"] = sfit["ratio"], sfit["hourly"]
                    pinfo["sol_ratio"] = sfit
            for part in (train, val):
                part["Qrad"] = mc.measured_emitter_heat(plant, part)
            h_target = self.cfg["h_reference"] - mc.RHO_C * float(np.nanmean(train["Qv"])) if self.cfg.get("h_reference") else None
            p_new, sc_train = mc.fit_building(train, p_init=self.p, h_target=h_target)
            # radiator capacity per zone in closed loop, then refine the building with the new heat split
            plant, cinfo = mc.calibrate_emitters(p_new, plant, train)
            pinfo.update(cinfo)
            if "UA" in cinfo:
                for part in (train, val):
                    part["Qrad"] = mc.measured_emitter_heat(plant, part)
                p_new, sc_train = mc.fit_building(train, p_init=p_new, h_target=h_target, iters=10)
            pinfo["h_model"] = round(mc.model_h(p_new), 1)
            if fan_fit is not None:
                pinfo["fan_curve"] = fan_fit
            pinfo["h_target"] = None if h_target is None else round(h_target, 1)
        except Exception as err:
            self.event(f"Refit ({reason}) failed: {err}")
            self.st.setdefault("refits", []).append({"t": int(t0), "reason": reason, "accepted": False, "error": str(err)})
            return False
        sc_new = mc.score(p_new, val, L=96)
        val_old = dict(val, Qrad=mc.measured_emitter_heat(self.plant, val))
        sc_old = mc.score(self.p, val_old, L=96) if self.st.get("params") else {"rmse_all": float("inf")}
        new, old = sc_new.get("rmse_all", float("inf")), sc_old.get("rmse_all", float("inf"))
        # closed-loop validation: what the MPC actually uses
        vstarts = mc.make_segments(len(val["T_o"]) - 1, 96, 24, ~np.isnan(val["Tz"][:, :mc.NC]).any(axis=1))
        cl_new = mc.closed_loop_score(p_new, plant, val, vstarts) if len(vstarts) else float("nan")
        cl_old = mc.closed_loop_score(self.p, self.plant, val, vstarts) if len(vstarts) and self.st.get("params") else float("inf")
        sc_new["rmse_closed_loop"] = round(cl_new, 3) if math.isfinite(cl_new) else None
        pinfo["cl_val_new"], pinfo["cl_val_old"] = sc_new["rmse_closed_loop"], (round(cl_old, 3) if math.isfinite(cl_old) else None)
        # a new model has to be clearly better (noise in a 2-day validation is a few %): >= 5 % open loop, or
        # >= 10 % closed loop while open loop is at most 10 % worse.
        # after a change of the house description the old model has prior values for new rooms: the first fit
        # replaces it as long as it is a valid model
        # after three rejected fits in a row the bar comes down (2 % / 5 %): the model then drifted slowly
        # ahead and each small improvement was swallowed by the validation noise, so nothing ever changed
        # without the user pressing "Fit nu"
        thr = (0.95, 0.9) if self.st.get("mismatch", 0) < 3 else (0.98, 0.95)
        topo_new = bool(self.st.get("topology_new")) and math.isfinite(new)
        accepted = (new < thr[0] * old or not self.st.get("params") or topo_new
                    or (math.isfinite(cl_new) and cl_new < thr[1] * cl_old and new < 1.1 * old))
        rec = {"t": int(t0), "reason": reason, "accepted": bool(accepted), "val_new": round(new, 3),
               "val_old": round(old, 3) if math.isfinite(old) else None, "seconds": round(time.time() - t0, 1),
               "thr": round(thr[0], 3)}
        self._model_lock.acquire()          # swap the model only between cycles
        try:
            return self._fit_apply(accepted, rec, reason, t0, new, old, cl_new, cl_old, p_new, plant, pinfo, sc_new, sc_train, th)
        finally:
            self._model_lock.release()

    def _fit_apply(self, accepted, rec, reason, t0, new, old, cl_new, cl_old, p_new, plant, pinfo, sc_new, sc_train, th):
        """Second half of :meth:`fit_model`, under the model lock: keep or reject the new model, record the attempt."""
        self.st.setdefault("refits", []).append(rec)
        self.st["refits"] = self.st["refits"][-30:]
        if accepted:
            if self.st.get("params"):
                self.st["prev_model"] = {"params": self.st.get("params"), "plant": self.st.get("plant"), "fit": self.st.get("fit")}
            self.p, self.plant = p_new, plant
            self.st["params"] = mc.params_to_json(p_new)
            self.st["plant"] = {k: v for k, v in plant.items()}
            self.st["fit"] = {"time": datetime.now().isoformat(timespec="minutes"), "epoch": int(t0), "reason": reason,
                              "train": sc_train, "val": sc_new, "plant_info": pinfo}
            self.st["mismatch"] = 0
            self.st.pop("topology_new", None)
            self.est.set_model(self.p)
            self.st.setdefault("param_history", []).append(self.param_summary(p_new, plant, sc_new, int(t0)))
            self.st["param_history"] = self.st["param_history"][-60:]
            self.event(f"Model refit ({reason}) accepted: validation RMSE {new:.2f} K (was {old:.2f} K)")
        else:
            self.st["mismatch"] = self.st.get("mismatch", 0) + 1
            gain = (1 - new / old) * 100 if math.isfinite(old) and old > 0 else 0.0
            cl_txt = (f"; gesloten lus {cl_new:.3f} tegen {cl_old:.3f} K" if math.isfinite(cl_new) and math.isfinite(cl_old) else "")
            self.event(f"Model refit ({reason}) niet overgenomen: validatie {new:.2f} K tegen huidig {old:.2f} K "
                       f"({gain:+.1f} % beter, minstens {round((1 - rec.get('thr', 0.95)) * 100)} % nodig in de open lus{cl_txt}). "
                       "Thermostaat-offsets en zonverhouding zijn wel bijgewerkt.")
            # direct measurements that the building validation does not judge: keep them even when the building
            # model is not replaced (otherwise the thermostat probe and the sun profile would never land)
            th_new = [v for v in th]
            cur = list(self.plant.get("th_offset") or [mc.THERMOSTAT_OFFSET] * mc.NC)
            self.plant["th_offset"] = [round(v, 2) if v is not None else cur[z] for z, v in enumerate(th_new)]
            for k in ("sol_ratio", "sol_ratio_h"):
                if k in plant:
                    self.plant[k] = plant[k]
            self.st["plant"] = {k: v for k, v in self.plant.items()}
        # learned behaviour per fit attempt (accepted or not): feeds the sparklines on the Leren-tab
        gate = self.st.get("master_gate") or {}
        self.st.setdefault("learn_hist", []).append({
            "t": int(t0), "x50": gate.get("x50"), "x90": gate.get("x90"),
            "th": [round(float(v), 2) if v is not None else None for v in (self.plant.get("th_offset") or [])]})
        self.st["learn_hist"] = self.st["learn_hist"][-60:]
        # every attempt, accepted or not, with what it measured: the dashboard and the learning mode read this
        self.st["fit_last"] = {"time": datetime.now().isoformat(timespec="minutes"), "epoch": int(t0), "reason": reason,
                               "accepted": bool(accepted), "val_new": round(new, 3),
                               "val_old": round(old, 3) if math.isfinite(old) else None,
                               "cl_new": round(cl_new, 3) if math.isfinite(cl_new) else None,
                               "cl_old": round(cl_old, 3) if math.isfinite(cl_old) else None, "plant_info": pinfo}
        self.log(f"heat pump fit: {pinfo}")
        if pinfo.get("usable", 0) <= 30 and "skipped" not in pinfo:
            self.event("Warmtepompfit overgeslagen, te weinig bruikbare kwartieren: " +
                       ", ".join(f"{k} {v}" for k, v in pinfo.items() if k in ("steps", "heat_on", "no_tapwater", "outlet_known", "supply_sp_known", "usable")))
        self.save_state()
        return accepted

    # ------------------------------------------------------------------ baseline & forecasts
    def refresh_week(self, force=False):
        """Keep the last 8 days of data in memory for baselines and profiles.

        A full fetch on start or after an incomplete fetch, otherwise once an hour only the last 3 hours.

        Args:
            force: Always fetch the full 8 days.
        """
        if not force and self.week is not None and time.time() - self.week_time < 3600:
            return
        end = floor_step(time.time())
        if force or self.week is None or self.st.get("week_incomplete"):
            self.week = self.dataset(end - 8 * 86400, end)
            self.st["week_incomplete"] = bool(self.week["failed"])
            if self.week["failed"]:
                self.log(f"week history incomplete: {self.week['failed']}, retry in 15 min", level="WARNING")
                self.week_time = time.time() - 3600 + 900
                return
        else:
            # only fetch the last 3 hours and append: a full 8-day fetch takes about a minute
            new = self.dataset(end - 3 * 3600, end)
            old = self.week
            keep = old["grid"] < new["grid"][0]
            merged = {k: (np.concatenate([v[keep], new[k]]) if isinstance(v, np.ndarray) else v) for k, v in old.items()}
            win = merged["grid"] >= end - 8 * 86400
            self.week = {k: (v[win] if isinstance(v, np.ndarray) else v) for k, v in merged.items()}
        self.week_time = time.time()

    def week_at(self, key, ts, z=None):
        """Value of a dataset series at time ``ts`` (and zone ``z``), or None outside the window or when unknown."""
        g = self.week["grid"]
        i = int(round((ts - g[0]) / DT))
        if 0 <= i < len(g):
            v = self.week[key][i] if z is None else self.week[key][i, z]
            return None if not np.isfinite(v) else float(v)
        return None

    def init_pref_offset(self, kwargs=None):
        """A new input_number starts at its minimum (−2 K), which would make the whole house 2 K cooler.
        The first time the engine sees the warmer/cooler helper it sets it to 0, once (remembered in the state)."""
        ent = self.crit_cfg.get("pref_offset")
        if not ent or self.st.get("pref_offset_init"):
            return
        v = to_float(self.get_state(ent))
        if v is None:
            return                                    # helper not created yet: try again at the next restart
        lo = to_float(self.get_state(ent, attribute="min"))
        if lo is not None and abs(v - lo) < 1e-6 and lo < 0:
            self.call_service("input_number/set_value", entity_id=ent, value=0)
            self.event(f"{ent} stond op zijn minimum ({v:+.1f} K, beginwaarde van een nieuwe helper): op 0 gezet")
        self.st["pref_offset_init"] = True
        self.save_state()

    def preference_inputs(self):
        """House-wide shift (K) and fixed preference per zone (°C, None = follow the week pattern) from the helpers."""
        cc = self.crit_cfg
        off = mc_float(self.get_state(cc["pref_offset"]) if cc.get("pref_offset") else None, 0.0)
        fixed = []
        for z in self.zones:
            ent = cc.get("pref_zone", "").format(id=z["id"]) if cc.get("pref_zone") else None
            v = mc_float(self.get_state(ent), 0.0) if ent else 0.0
            fixed.append(v if v >= 5 else None)          # 0 (or anything below 5) = follow the week pattern
        return float(np.clip(off, -3, 3)), fixed

    def baseline(self, grid, now, mode):
        """Wanted zone setpoints (the preference) and supply setpoint over the horizon.

        Per zone and step, in order of priority:
          1. a manual change that is still running (temporary, see :meth:`on_setpoint`);
          2. a fixed preference for the zone (``input_number.mpc_voorkeur_<zone>``), plus the house-wide shift;
          3. the week pattern: the pattern value of the same quarter last week, plus the house-wide shift.
        The pattern itself (without manual changes, fixed values or shift) is kept apart in ``self.sp_pattern``
        and logged as ``sp_pat``, so a one-off change never comes back next week. In shadow mode the thermostats'
        own setpoints are the pattern (that is how a schedule is learned before MPC takes over).
        """
        ring = self.st["ring"]
        N = len(grid)
        sp = np.zeros((N, mc.NC))
        pat = np.zeros((N, mc.NC))
        sup = np.zeros(N)
        cur_sp = [to_float(self.get_state(z["climate"], attribute="temperature")) for z in self.zones]
        cur_sup = self.read_supply()
        # the wanted supply: your own stooklijn sensor when configured (MPC's own last value is no baseline)
        sb = to_float(self.get_state(self.cfg["supply_baseline"])) if self.cfg.get("supply_baseline") else None
        if sb is not None:
            cur_sup = float(round(sb))
        off, fixed = self.preference_inputs() if mode == "active" else (0.0, [None] * mc.NC)
        self.pref_offset, self.pref_fixed = off, fixed
        hold = self.cfg["hold_hours"] * 3600
        for k, t in enumerate(grid):
            past = ring.get(int(t - WEEK), {})
            prow = past.get("sp_pat") or past.get("sp_base") or [None] * mc.NC
            for z in range(mc.NC):
                if mode == "shadow" and t - now < hold and cur_sp[z] is not None:
                    v = cur_sp[z]
                else:
                    v = prow[z]
                    if v is None:
                        v = self.week_at("sp", t - WEEK, z)
                    if v is None:
                        v = self.week_at("sp", t - 86400, z)
                    if v is None:
                        v = cur_sp[z] if cur_sp[z] is not None else 20.0
                pat[k, z] = v
                ov = self.st["overrides"].get(self.zones[z]["id"])
                if ov and t < ov["until"]:
                    sp[k, z] = ov["value"]
                else:
                    sp[k, z] = (fixed[z] if fixed[z] is not None else v) + off
            # the supply setpoint is a setting, not a daily schedule: the wanted value is the current one
            sup[k] = cur_sup if cur_sup is not None else 40.0
        self.sp_pattern = pat
        lo, hi = self.cfg["supply_limits"]
        return np.clip(sp, 5, 25), np.clip(sup, lo, hi)

    def override_until(self, z, now):
        """End of a manual change in zone z: the next change in the week pattern, at least ``override_hours``
        (minimum time) and at most 12 h, and never past the start of the night window."""
        c = self.cfg
        lo_t, hi_t = now + c["override_hours"] * 3600, now + 12 * 3600
        lp = self.last_plan or {}
        grid, pat = lp.get("grid"), lp.get("sp_pat")
        end = hi_t
        if grid is not None and pat is not None:
            k0 = int(np.clip(np.searchsorted(grid, now) - 1, 0, len(grid) - 1))
            ch = np.where(np.abs(pat[k0:, z] - pat[k0, z]) >= 0.2)[0]
            if len(ch):
                end = float(grid[k0 + ch[0]])
            night = (lp.get("ctx") or {}).get("night")
            if night is not None:
                nk = np.where(np.asarray(night)[k0:] & (grid[k0:] > now))[0]
                if len(nk) and not bool(np.asarray(night)[k0]):
                    end = min(end, float(grid[k0 + nk[0]]))
        return float(np.clip(end, lo_t, hi_t))

    def forecast_inputs(self, grid, now):
        """Disturbance forecasts for the 36 h horizon.

        Outdoor temperature from the weather forecast (bias-corrected to the garden sensor), attic from
        yesterday's shape, sun from Solcast scaled to window gains, internal gains and ventilation from last week,
        price from the price sensor's forecast (repeated per day beyond it).

        Args:
            grid: Interval start times (epoch s).
            now: Current time (epoch s).

        Returns:
            (inputs dict with T_o, T_att, S, I, Qv; price array; PV array in W).
        """
        c, N = self.cfg, len(grid)

        def profile(key, lag):
            """Value at t - lag; lag None = same time of day on the most recent past day."""
            vals = []
            for t in grid:
                lg = lag if lag else 86400 * math.ceil((t - now + DT) / 86400)
                vals.append(self.week_at(key, t - lg))
            return np.array([np.nan if v is None else v for v in vals], float)

        # outdoor temperature: weather forecast, bias-corrected to the garden sensor (bias fades in 6 h)
        t_now = to_float(self.get_state(c["t_out"])) or to_float(self.get_state(c["t_out_fallback"]))
        pts = []
        for f in (self.get_state(c["weather_forecast"], attribute="forecast") or []):
            t, v = parse_time(f.get("datetime")), to_float(f.get("temperature"))
            if t is not None and v is not None:
                pts.append((t, v))
        T_o = mc.interp_forecast(pts, grid)
        if T_o is None:
            T_o = profile("T_o", None)
            if t_now is not None and np.isfinite(T_o[0]):
                T_o = T_o + (t_now - T_o[0])
        if t_now is not None:
            T_o = T_o + (t_now - T_o[0]) * np.exp(-(grid - grid[0]) / (6 * 3600))
        T_o = np.where(np.isnan(T_o), t_now if t_now is not None else 5.0, T_o)
        # attic: yesterday's shape, shifted to today's level
        T_att = profile("T_att", None)
        att_now = np.nanmean([to_float(self.get_state(e)) or np.nan for e in c["t_attic"]]) if c["t_attic"] else np.nan
        if np.isfinite(att_now) and np.isfinite(T_att[0]):
            T_att = T_att + (att_now - T_att[0]) * np.exp(-(grid - grid[0]) / (6 * 3600))
        T_att = np.where(np.isnan(T_att), att_now if np.isfinite(att_now) else 19.0, T_att)
        if self.attic_outdoor:
            T_att = np.array(T_o, float).copy()
        # sun: Solcast PV forecast scaled to window gains
        pts, pts10 = [], []
        for e in c["solcast_days"]:
            for f in (self.get_state(e, attribute="detailedForecast") or []):
                t, v = parse_time(f.get("period_start")), to_float(f.get("pv_estimate"))
                v10 = to_float(f.get("pv_estimate10"))
                if t is not None and v is not None:
                    pts.append((t, v * 1000.0))
                    pts10.append((t, (v10 if v10 is not None else 0.5 * v) * 1000.0))
        pv = np.nan_to_num(mc.resample_steps(sorted(pts), grid, DT)) if pts else np.zeros(N)
        self.pv10 = np.nan_to_num(mc.resample_steps(sorted(pts10), grid, DT)) if pts10 else np.zeros(N)
        S = mc.solar_gain_forecast(self.plant, grid, pv)
        # live correction: when the windows get clearly more (or less) sun than the forecast says right now,
        # carry that factor into the next hours and let it fade out (tau 2 h)
        s_now = to_float(self.get_state(c["solar_gain"])) if c.get("solar_gain") else None
        self.sun_factor = 1.0
        if s_now is not None and S[0] > 150:
            self.sun_factor = float(np.clip(s_now / S[0], 0.3, 3.0))
            S = S * (1 + (self.sun_factor - 1) * np.exp(-(grid - grid[0]) / (2 * 3600)))
        elif s_now is not None and s_now > 500 and S[0] <= 150:
            S = np.maximum(S, s_now * np.exp(-(grid - grid[0]) / (2 * 3600)))
        # internal gains and ventilation: same time last week
        I = profile("I", WEEK)
        I = np.where(np.isnan(I), np.nanmedian(self.week["I"]), I)
        Qv = profile("Qv", WEEK)
        Qv = np.where(np.isnan(Qv), np.nanmedian(self.week["Qv"]), Qv)
        # price: the published EnergyZero day-ahead prices (sensor.mpc_energy_prices, template in
        # configuration_mpc.yaml); without them the HAEO forecast. Beyond the published prices the predictor
        # takes over (price_fill below).
        pts = self.market_points()
        if not pts:
            for f in (self.get_state(c["price"], attribute="forecast") or []):
                t, v = parse_time(f.get("time")), to_float(f.get("value"))
                if t is not None and v is not None:
                    pts.append((t, v))
        price = mc.resample_steps(sorted(pts), grid, DT) if pts else np.full(N, np.nan)
        for k in range(N):
            if np.isnan(price[k]) and k >= 96 and np.isfinite(price[k - 96]):
                price[k] = price[k - 96]
        p_now = to_float(self.get_state(c["price"])) or to_float(self.get_state(c["price_fallback"])) or 0.30
        price = np.where(np.isnan(price), p_now, price)
        # beyond the published day-ahead prices: the price predictor (wind, sun, temperature, hour, weekday)
        self.price_pts = sorted(pts)
        try:
            price = self.price_fill(grid, price, self.price_pts)[0]
        except Exception as err:
            self.log(f"price prediction failed: {err!r}", level="WARNING")
        return {"T_o": T_o, "T_att": T_att, "S": S, "I": I, "Qv": Qv, "hp_avail": self.dhw_availability(grid, now)}, price, pv

    def dhw_stats(self):
        """Tap-water habits from the last week: mean share per quarter of the day, typical run length (steps) and
        the boiler deficit (setpoint − boiler temperature) at which the heat pump starts loading the boiler."""
        w = self.week
        if w is None or "dhw" not in w:
            return None
        if getattr(self, "_dhw_stats_t", 0) == self.week_time:
            return self._dhw_stats
        d = np.nan_to_num(np.asarray(w["dhw"], float))
        qod = ((np.asarray(w["grid"]) + self.utc_offset()) % 86400 // DT).astype(int)
        prof = np.array([d[qod == q].mean() if (qod == q).any() else 0.0 for q in range(96)])
        on = d > 0.5
        runs, n = [], 0
        for v in on:
            if v:
                n += 1
            elif n:
                runs.append(n); n = 0
        starts = np.where(on[1:] & ~on[:-1])[0]              # index of the step before each start
        sp = to_float(self.get_state(self.cfg["dhw_setpoint"])) if self.cfg.get("dhw_setpoint") else None
        tank = np.asarray(w.get("tank", np.full(len(d), np.nan)), float)
        tsp = np.asarray(w.get("tank_sp", np.full(len(d), np.nan)), float)   # the setpoint at that time (it varies)
        defs = []
        for i in starts:
            s_i = tsp[i] if np.isfinite(tsp[i]) else sp
            if s_i is not None and np.isfinite(tank[i]):
                defs.append(s_i - tank[i])
        st = {"profile": prof, "run": int(np.median(runs)) if runs else 2, "n": len(runs),
              "start_deficit": float(np.median(defs)) if len(defs) >= 3 else None, "setpoint": sp}
        self._dhw_stats, self._dhw_stats_t = st, self.week_time
        return st

    def utc_offset(self):
        """Seconds the local time is ahead of UTC right now."""
        return -time.altzone if time.localtime().tm_isdst else -time.timezone

    def dhw_availability(self, grid, now):
        """Share of each step the heat pump is free for space heating (1 = always, 0 = loading the boiler).

        The boiler has priority. Expected boiler loading comes from three sources, the largest wins per step:
        the average share at that time of day last week; a run that is going on now (lasts the typical run length);
        and a boiler that is about as far below its setpoint as when the heat pump usually starts (expected within
        the next step). The optimiser then knows it cannot heat in those steps.
        """
        N = len(grid)
        st = self.dhw_stats()
        if not st:
            return np.ones(N)
        qod = ((np.asarray(grid) + self.utc_offset()) % 86400 // DT).astype(int)
        busy = st["profile"][qod].copy()
        run = max(1, st["run"])
        now_frac = self.dhw_series(np.array([floor_step(now) - DT], float))[0]
        self.dhw_now = float(now_frac)
        if now_frac > 0.5:
            busy[:run] = 1.0
            why = "boiler wordt nu geladen"
        else:
            why = None
            tank = to_float(self.get_state(self.cfg["dhw_tank"])) if self.cfg.get("dhw_tank") else None
            if st["start_deficit"] is not None and st["setpoint"] is not None and tank is not None \
                    and st["setpoint"] - tank >= st["start_deficit"] - 0.5:
                busy[:run] = np.maximum(busy[:run], 0.8)
                why = f"boiler {st['setpoint'] - tank:.0f} K onder setpoint, laadt meestal vanaf {st['start_deficit']:.0f} K"
        self.dhw_expect = why
        return np.clip(1.0 - busy, 0.0, 1.0)

    # ------------------------------------------------------------------ measurements of the last interval
    def last_interval(self, t0):
        """Measurements of the 15 minutes that just ended (temperatures, valves, heat, power, gains, setpoints).

        Args:
            t0: Start of the current interval (epoch s).

        Returns:
            dict with the measurements used by the Kalman update and the log.
        """
        grid = np.array([t0 - DT], float)
        c = self.cfg
        hvac = lambda r: (1.0 if (r.get("attributes") or {}).get("hvac_action") == "heating" else 0.0)
        q = self.series(c["hp_capacity_kw"], grid)[0] * 1000.0
        dhw = self.dhw_series(grid)[0]
        m = {
            "Tz": np.array([to_float(self.get_state(z["climate"], attribute="current_temperature")) or np.nan
                            for z in self.zones] + [to_float(self.get_state(r["sensor"])) or np.nan for r in self.uncontrolled]),
            "valve": np.array([self.series(z["climate"], grid, mapper=hvac, attrs=True)[0] for z in self.zones]),
            "Qhp": 0.0 if not np.isfinite(q) else q * (1 - (dhw if np.isfinite(dhw) else 0)),
            "Pel": self.series(c["hp_power"], grid)[0] if c.get("hp_power") else np.nan,
            "T_o": to_float(self.get_state(c["t_out"])) or to_float(self.get_state(c["t_out_fallback"])),
            "T_att": np.nanmean([to_float(self.get_state(e)) or np.nan for e in c["t_attic"]]) if c["t_attic"] else np.nan,
            "S": to_float(self.get_state(c["solar_gain"])) or 0.0,
            "I": sum(to_float(self.get_state(e)) or 0.0 for e in c["internal_gains"]) or 400.0,
            "Qv": to_float(self.get_state(c["ventilation"])) or 60.0,
            "sup": self.read_supply(),
            "sp": [to_float(self.get_state(z["climate"], attribute="temperature")) for z in self.zones],
            "price": to_float(self.get_state(c["price"])) or to_float(self.get_state(c["price_fallback"])),
            "dhw": dhw,
            "master": to_float(self.get_state(c["master"], attribute="temperature")) if c.get("master") else None,
            "fan": to_float(self.get_state(c["ventilation_fan"], attribute="percentage")),
            "ev": to_float(self.get_state(c["ev_power"])),
            "ev_soc": to_float(self.get_state(c["ev_soc"])),
            "bat_soc": to_float(self.get_state(c["battery_soc"])) if c["battery_capacity_kwh"] else None,
        }
        # inputs that silently fell back to a default (dead template platform / dead sensor) make the
        # Kalman state and the predictions wrong for every zone: flag the interval for tracking
        dead = lambda eid: bool(eid) and to_float(self.get_state(eid)) is None
        m["bad"] = bool(any(dead(e) for e in c["internal_gains"]) or dead(c.get("ventilation")))
        m["valve"] = np.nan_to_num(m["valve"])
        if self.heat_source != "thermal":
            dh = 0.0 if not np.isfinite(dhw) else dhw
            m["Qhp"] = float(self.heat_estimate(np.array([np.nan]), np.array([m["Pel"]]), m["valve"][None, :],
                                                np.array([m["sup"] if m["sup"] is not None else np.nan]),
                                                np.array([m["T_o"] if m["T_o"] is not None else 5.0]))[0]) * (1 - dh)
        if not np.isfinite(m["T_att"]):
            m["T_att"] = np.nanmean(m["Tz"]) - 2
        if self.attic_outdoor and m["T_o"] is not None:
            m["T_att"] = m["T_o"]
        return m

    def measured_cop(self, m):
        """COP of the last 15 minutes: space-heating heat / electricity, only for steady space heating."""
        pel = m["Pel"] - self.plant["standby"] if np.isfinite(m["Pel"]) else np.nan
        if m["Qhp"] > 500 and pel > 200 and (not np.isfinite(m["dhw"]) or m["dhw"] < 0.05):
            return round(float(np.clip(m["Qhp"] / pel, 0.5, 9.0)), 2)
        return None

    def emitter_split(self, m):
        """Split the measured heat-pump heat over the zones by valve state, emitter capacity and water temperature.

        Args:
            m: Measurements from :meth:`last_interval`.

        Returns:
            Heat per zone (W).
        """
        tw = mc.water_temp(self.plant, m["sup"] if m["sup"] is not None else 40.0, m["T_o"])
        w = m["valve"] * np.asarray(self.plant["UA"]) * np.maximum(tw - np.nan_to_num(m["Tz"][:mc.NC], nan=20.0), 0)
        tot = w.sum()
        usable = max(m["Qhp"] - self.plant["q_loss"] * (tot > 0), 0)
        return w / tot * usable if tot > 0 else np.zeros(mc.NC)

    def appliance_effects(self):
        """Live per-zone warmte-effect (W) van de geaccepteerde apparaat-koppelingen (fase 3).

        Elke geaccepteerde koppeling (attribuut ``links`` op sensor.mpc_appliance_links, gevuld
        door mpc_appliances) levert een gemeten contrast delta_k in een zone: warm of koel. De
        DC-gain van het fitted model (K per W in steady state, mc.zone_dc_gain) zet dat om naar
        een warmtestroom in watt: een koelend apparaat is een NEGATIEVE interne winst voor die
        zone. De elektrische watts van power-koppelingen zitten al in de huis-totale internal
        gains (heat_flows telt al het binnenlandse elektrische vermogen) en worden van m["I"]
        afgetrokken: geen dubbeltelling, de warmte zelf telt via Iz per zone. Switch-koppelingen
        (raam, afzuigkap) hebben geen wattage: alleen het teken-effect via delta_k.

        Returns (Iz (NZ,) W per zone, E_own W af te trekken van de huis-totale winst, n actief).
        """
        iz = np.zeros(mc.NZ)
        e_own = 0.0
        eid = self.cfg.get("appliance_links")
        if not eid or getattr(self.est, "Ad", None) is None:
            return iz, e_own, 0
        try:
            links = self.get_state(eid, attribute="links")
        except Exception:
            return iz, e_own, 0
        if not isinstance(links, list):
            return iz, e_own, 0
        zidx = {zid: i for i, zid in enumerate(mc.ZONES)}
        dc = mc.zone_dc_gain((self.est.Ad, self.est.Bd))
        n = 0
        for lk in links:
            if not isinstance(lk, dict) or not lk.get("on") or lk.get("delta_k") is None:
                continue
            i = zidx.get(lk.get("zone"))
            if i is None or i >= mc.NZ or not dc[i] > 1e-9:
                continue
            iz[i] += float(lk["delta_k"]) / float(dc[i])
            if lk.get("kind") == "power" and lk.get("w"):
                e_own += float(lk["w"])
            n += 1
        return iz, e_own, n

    # ------------------------------------------------------------------ main loop
    def cycle(self, kwargs):
        """Scheduled 15-minute callback; skipped while another long job (fit, outlook) runs."""
        if self.busy:
            return
        self.busy = True
        try:
            with self._model_lock:
                self._cycle()
        except Exception:
            self.log("MPC cycle failed:\n" + traceback.format_exc(), level="ERROR")
        finally:
            self.busy = False

    def _cycle(self):
        """One MPC cycle.

        1. Kalman update with the last interval.
        2. Normal setpoints (last week / override) and forecasts.
        3. Goals, authority per zone, optimisation, blending by trust, learning excitation.
        4. Log the step and the 1 h / 6 h predictions.
        5. Tracking, refit trigger, hard safety, writing setpoints and actuators.
        6. Sensors, health checks, dashboard JSON; schedule profile comparison and outlook hourly.
        """
        now = time.time()
        t0 = floor_step(now)
        self.level = mh.detect(self)
        mode = self.mode()
        hacs = self.hacs_active()
        prev_hacs = self.st.get("hacs_active")
        if hacs != prev_hacs:
            self.st["hacs_active"] = hacs
            if hacs:
                self.event(f"HACS-integratie neemt over ({self.cfg.get('hacs_marker')} aan): MPC blijft in shadow-mode")
            elif prev_hacs:
                self.event("HACS-integratie niet meer actief: MPC hervat de normale werking")
        self.wake_heat_pump(force=(mode == "active"))
        self.refresh_week()
        m = self.last_interval(t0)
        self.last_m = m
        if m["T_o"] is None or np.isnan(m["Tz"][:mc.NC]).sum() > 2:
            self.publish_status(mode, "Te weinig metingen beschikbaar, cyclus overgeslagen")
            return
        self.summer = self.season(m["T_o"], now)

        # fase 3: geaccepteerde apparaat-koppelingen (fan, afzuigkap, raam, ...) als per-zone
        # warmtegift/koellast; de elektrische watts ervan zijn al in de huis-totale winst
        iz_links, e_own, n_links = self.appliance_effects()
        self.last_iz = iz_links
        if e_own:
            m["I"] = max(m["I"] - e_own, 0.0)

        # 1. state estimation (Kalman, with the disturbance per zone)
        if self.est.x is None:
            self.est.init(m["Tz"])
        else:
            known, hv = mc.zone_heat_inputs(self.p, m["S"], m["I"], m["Qv"], self.est.T[:mc.NZ],
                                            Iz=iz_links)
            q = mc.pad_q(self.emitter_split(m)) + known + hv * (m["T_o"] - self.est.T[:mc.NZ])
            innov = self.est.step(m["T_o"], m["T_att"], q, m["Tz"])
            self.st["last_innovation"] = nan_list(innov, 3)

        # 2. baseline and forecasts
        # cold-snap lookahead from the last 7-day outlook: during a predicted snap the plan runs longer
        # (snap_horizon_h) and values heat left in the house at the end of the horizon more (term_scale)
        snap = self.cold_snap()
        n_h = max(H_STEPS // mc.STEPS_PER_H, min(int(self.cfg["snap_horizon_h"]), 96)) \
            if snap.get("strength", 0) > 0 else H_STEPS // mc.STEPS_PER_H
        grid = np.arange(t0, t0 + n_h * mc.STEPS_PER_H * DT, DT, dtype=float)
        self.expire_overrides(now)
        sp_base, sup_base = self.baseline(grid, now, mode)
        inp, price, pv = self.forecast_inputs(grid, now)
        if np.any(iz_links) or e_own:
            # de koppeling geldt als constant over de horizon (live stand); de watts van
            # power-koppelingen zitten ook in de verwachte internal gains: aftrekken
            inp["I"] = np.maximum(np.asarray(inp["I"], float) - e_own, 0.0)
            inp["Iz"] = np.tile(iz_links, (len(inp["I"]), 1))

        # 3. goals and optimisation
        sysd = (self.est.Ad, self.est.Bd)
        overridden = np.array([z["id"] in self.st["overrides"] for z in self.zones])
        self.auth = self.authority(now)
        fixed = overridden | self.auth["held"]
        lo, hi = self.cfg["supply_limits"]
        sc = self.level["caps"]["supply_control"]
        cr = self.criteria()
        ctx = self.build_ctx(grid, sp_base, inp, price, pv, cr, now)
        ctx["term_scale"] = float(min(3.0, 1.0 + self.cfg["snap_boost"] * snap.get("strength", 0.0)))
        self.gate_ctx = {"Tz": m["Tz"][:mc.NC], "pref": ctx["warm"][0] - cr["w"].get("warm_k", 1.0),
                         "warm": ctx["warm"][0], "lower": ctx["lower"][0], "sun": float(np.mean(inp["S"][:4]))}
        prev = (self.last_plan or {}).get("opt", {}).get("decisions")
        # the lasting part of the Kalman disturbance (24 h mean) stays in the prediction; only the deviation from
        # it fades out (tau 6 h). Without this the model forgets heat it structurally misses and plans too much.
        d_slow = self.persistent_disturbance()
        p_pred = dict(self.p, b=self.p["b"] + d_slow)
        d0_pred = self.est.d - d_slow
        opt = mc.optimise(sysd, p_pred, self.plant, self.est.T, d0_pred, inp, sp_base, sup_base, ctx,
                          sup_limits=(lo, hi), fixed_zones=fixed, weights=cr["w"],
                          init=self.shift_decisions(prev), **({} if sc else {"sup_delta": (0,)}))
        base = opt["base_res"]
        self.last_plan = {"t0": t0, "grid": grid, "opt": opt, "base": base, "sp_base": sp_base, "sp_pat": self.sp_pattern,
                          "sup_base": sup_base, "price": price, "pv": pv, "inp": inp, "criteria": cr, "ctx": ctx,
                          "x0": self.est.T, "d0": d0_pred, "p": p_pred, "d_slow": d_slow, "fixed": fixed, "snap": snap}
        opt = self.blend(opt, self.auth, sp_base, sup_base, ctx, inp, cr["w"])
        weak = fixed | (self.auth["g"] * self.auth["alpha"] < 0.5)
        opt = self.apply_learning(opt, ctx, grid, inp, weak, price)
        self.last_plan["opt"] = opt
        self.last_plan["aut"] = self.island(sysd, inp)
        self.last_plan["ev_plan"] = self.ev_plan(grid)

        # 4. log this step and the predictions that will be checked later
        running = opt if mode == "active" else {"res": base}
        ring = self.st["ring"]
        row = ring.setdefault(t0, {})
        row.update({
            "T": nan_list(m["Tz"]), "sp": [None if v is None else round(v, 2) for v in m["sp"]],
            "sup": m["sup"], "P": None if not np.isfinite(m["Pel"]) else round(float(m["Pel"])),
            "To": round(m["T_o"], 2), "price": m["price"], "mode": mode,
            "tank": to_float(self.get_state(self.cfg["dhw_tank"])) if self.cfg.get("dhw_tank") else None,
            "tank_sp": to_float(self.get_state(self.cfg["dhw_setpoint"])) if self.cfg.get("dhw_setpoint") else None,
            "dhw": None if not np.isfinite(m["dhw"]) else round(float(m["dhw"]), 2),
            "sp_plan": nan_list(opt["sp"][0]), "sup_plan": round(float(opt["sup"][0]), 1),
            "sp_base": nan_list(sp_base[0]), "sup_base": round(float(sup_base[0]), 1),
            "sp_pat": nan_list(self.sp_pattern[0]),
            "P_plan": round(float(opt["res"]["P"][0])), "applied": mode == "active",
            "cop": self.measured_cop(m),
            "cop_pred": round(float(mc.cop(self.plant, (base if mode != "active" else opt["res"])["Tw"][0], m["T_o"])), 2),
            "d": nan_list(self.est.d, 0),
            "iz": nan_list(iz_links, 1), "e_own": round(e_own),
            "flows": self.edge_flows(m),
            "master": m["master"], "master_plan": self.master_value(opt["sp"][0], live=True, demand=self.plan_demand(opt), peek=True),
            "master_T": to_float(self.get_state(self.cfg["master"], attribute="current_temperature")) if self.cfg.get("master") else None,
            "Qv": round(m["Qv"], 1), "fan": m["fan"], "ev": None if m["ev"] is None else round(m["ev"]),
            "ev_soc": m["ev_soc"], "bat_soc": m["bat_soc"],
            "fan_plan": None if opt.get("fan") is None else round(float(opt["fan"][0])),
            "blind": None if not self.blind_cfg else mc_float(self.get_state(self.blind_cfg["entity"], attribute="current_position"), None),
            "blind_plan": None if opt.get("blind") is None else round(float(opt["blind"][0])),
            "co2": None if not ctx.get("co2") else round(ctx["co2"]["C0"]),
            "fan_mpc": bool(mode == "active" and self.fan_active()),
            "blind_mpc": bool(mode == "active" and self.blind_cfg and self.blind_active()),
        })
        if opt["res"].get("C") is not None:
            ring.setdefault(int(t0 + LEAD_SHORT * DT), {})["co2_pred1"] = round(float(opt["res"]["C"][LEAD_SHORT]))
        for lead, key in ((LEAD_SHORT, "pred1"), (LEAD_LONG, "pred6")):
            ring.setdefault(int(t0 + lead * DT), {})[key] = nan_list(running["res"]["T"][lead, :mc.NZ])
        if m.get("bad") or self.cool_heat_veto():     # the measured T of this row and the predictions stored into the
            for r in (row, ring.setdefault(int(t0 + LEAD_SHORT * DT), {}),   # future rows are garbage; in
                      ring.setdefault(int(t0 + LEAD_LONG * DT), {})):        # summer or a hand mode the plan is not applied
                r["bad"] = True
        self.st["ring"] = ring

        # 5. tracking, refit trigger and safety
        track = self.tracking(now)
        self.st["track"] = track
        self.maybe_refit(track, now)
        if mode == "active":
            reason = self.safety_hard(track, now)
            if reason:
                self.enter_fallback(reason, sp_base, sup_base)
                mode = "fallback"
            elif self.cool_heat_veto():
                # summer or a hand mode (koelen/uit): the heating plan is vetoed; cooling valves
                # and hvac instead (mpc_cooling.py)
                self.summer_control(opt, ctx, m, sp_base, overridden)
                self.write_actuators(opt)
            else:
                self.apply(opt, sp_base, overridden)
                self.write_actuators(opt)
                self.cool_hand_heat_write()
        elif mode == "fallback" and self.recovered(track):
            self.st["fallback"] = None
            self.event("Fouten weer klein: MPC neemt de regeling terug over")

        # 6. outputs
        self.st["cycle_seconds"] = round(time.time() - now, 1)
        self.publish(mode, opt, opt["base_terms"], track)
        try:
            self.publish_fan_sp(opt, mode)
        except Exception as err:
            self.log(f"ventilation_sp publiceren mislukt: {err!r}", level="WARNING")
        try:
            self.publish_cooling()
        except Exception as err:
            self.log(f"cooling publiceren mislukt: {err!r}", level="WARNING")
        try:
            self.publish_dhw(grid, (self.last_plan or {}).get("price"), mode)
        except Exception as err:
            self.log(f"boiler setpoint failed: {err!r}", level="WARNING")
        try:
            self.health = mh.checks(self, self.level)
        except Exception:
            self.log("health checks failed:\n" + traceback.format_exc(), level="WARNING")
            self.health = []
        if not self.hacs_active():
            self.write_json(mode, now)
        self.save_state()
        if time.time() - self.st.get("pareto_t", 0) > 3600:
            self.st["pareto_t"] = time.time()
            self.run_in(self.compute_pareto, 20)
        if self.outlook is None or time.time() - self.st.get("outlook_t", 0) > 3600:
            self.st["outlook_t"] = time.time()
            self.run_in(self.compute_outlook, 45)
            self.run_background("cycles", self.compute_cycles)

    def persistent_disturbance(self):
        """80 % of the mean Kalman disturbance per zone over the last 24 h (W), limited to ±400 W."""
        now = time.time()
        rows = [r["d"] for t, r in self.st.get("ring", {}).items() if now - 86400 <= t <= now and r.get("d")]
        if len(rows) < 48:
            return np.zeros(mc.NZ)
        D = np.array([padrow(r, mc.NZ) for r in rows], float)
        with np.errstate(all="ignore"):
            m = np.nan_to_num(mc.nanmean0(D, axis=0))
        return np.clip(0.8 * m, -400.0, 400.0)

    def shift_decisions(self, prev):
        """Warm start: the previous plan's block decisions, moved by the 15 minutes that passed (2 h blocks
        keep their value; only every 8th cycle the blocks move one place)."""
        if not prev:
            return None
        t0 = floor_step(time.time())
        if t0 % (2 * 3600) == 0:
            return {k: (v if k == "zoff" else v[1:] + v[-1:]) for k, v in prev.items()}
        return prev

    # ------------------------------------------------------------------ tracking / refit / safety
    def tracking(self, now):
        """Prediction errors and the cold check over the logged predictions.

        Args:
            now: Current time (epoch s).

        Returns:
            dict with rmse_1h / rmse_6h per zone and their mean and count (last 48 h), ``cold`` (shortfall per
            zone where MPC gave less heat than normal, last 2 h) and ``cold_all`` (shortfall regardless of cause).
        """
        ring = self.st["ring"]
        out = {}
        for key, name in (("pred1", "rmse_1h"), ("pred6", "rmse_6h")):
            errs = []
            for t, r in ring.items():
                if now - 48 * 3600 <= t <= now and key in r and "T" in r and not r.get("bad"):
                    errs.append(padrow(r[key], mc.NZ) - padrow(r["T"], mc.NZ))
            if errs:
                E = np.array(errs, float)
                with np.errstate(all="ignore"):
                    out[name] = nan_list(np.sqrt(mc.nanmean0(E ** 2, axis=0)), 3)
                    # safety and trust judge the zones MPC controls; uncontrolled rooms are reported apart
                    out[name + "_mean"] = round(float(np.sqrt(np.nanmean(E[:, :mc.NC] ** 2))), 3)
                    if mc.NZ > mc.NC and np.isfinite(E[:, mc.NC:]).any():
                        out[name + "_unc"] = round(float(np.sqrt(np.nanmean(E[:, mc.NC:] ** 2))), 3)
                    out[name + "_n"] = int(len(errs))
        # cold check: a zone far under the wanted temperature in the last 2 h counts only when MPC was the one
        # that held heat back there (a lower setpoint or a lower supply than normal) and the heat pump was not busy
        # with tap water. A room that is also too cold under normal control (too small emitter, tap-water run)
        # is not a reason to fall back: falling back gives it less heat, not more.
        cold = np.zeros(mc.NC)
        cold_all = np.zeros(mc.NC)
        for t, r in ring.items():
            if r.get("bad") or not (now - 2 * 3600 <= t <= now and r.get("T") and r.get("sp_base")):
                continue
            mpc_rows = r.get("applied") and r.get("sp_plan")
            dhw_busy = (r.get("dhw") or 0) > 0.5
            sup_less = bool(mpc_rows and r.get("sup_plan") is not None and r.get("sup_base") is not None
                            and r["sup_plan"] < r["sup_base"] - 0.5)
            for z in range(mc.NC):
                a, b = r["T"][z], r["sp_base"][z]
                if a is None or b is None:
                    continue
                short = b - mc.THERMOSTAT_OFFSET - a
                cold_all[z] = max(cold_all[z], short)
                sp_less = bool(mpc_rows and r["sp_plan"][z] is not None and r["sp_plan"][z] < b - 0.05)
                if (sp_less or sup_less) and not dhw_busy:
                    cold[z] = max(cold[z], short)
        out["cold"] = nan_list(cold, 2)
        out["cold_all"] = nan_list(cold_all, 2)
        return out

    def maybe_refit(self, track, now):
        """Extra refit only when the 6 h error stays high, at most once per 24 h; the nightly fit always runs."""
        r6 = track.get("rmse_6h_mean")
        hist = self.st.setdefault("high_error_cycles", 0)
        if r6 is not None and r6 > self.cfg["refit_rmse"] and track.get("rmse_6h_n", 0) >= 24:
            self.st["high_error_cycles"] = hist + 1
        else:
            self.st["high_error_cycles"] = 0
        last = max([r["t"] for r in self.st.get("refits", [])] or [0])
        if self.st["high_error_cycles"] >= 8 and now - last > 86400:
            self.st["high_error_cycles"] = 0
            self.run_in(self.refit_cb, 1, reason=f"6 h error {r6:.2f} K for 2 h")

    def refit_cb(self, kwargs):
        """Callback that starts a background refit with the reason given in kwargs."""
        if not self.run_background("fit", self._fit_job, kwargs.get("reason", "error trigger")):
            self.event("Er loopt al een fit; deze aanvraag is overgeslagen")

    def recovered(self, track):
        """True when MPC may take over again after a fallback (small 1 h error, no hard safety reason)."""
        r1 = track.get("rmse_1h_mean")
        self.st["bad_cycles"] = 0
        return (r1 is None or r1 < 0.6 * self.cfg["fallback_rmse"]) and self.safety_hard(track, time.time()) is None

    def enter_fallback(self, reason, sp_base, sup_base):
        """Stop active control: write the normal plan once and send a notification.

        Args:
            reason: Why MPC stops (shown on the dashboard and in the notification).
            sp_base: Normal setpoints (N, NZ).
            sup_base: Normal supply setpoints (N,).
        """
        if not self.st.get("fallback"):
            self.event(f"Terugval naar normale regeling: {reason}")
            self.write_setpoints(sp_base[0], float(sup_base[0]), np.zeros(mc.NC, bool))
            try:
                self.call_service("persistent_notification/create", title="MPC terugval",
                                  message=f"MPC schrijft geen setpoints meer: {reason}. De laatste-week-planning is teruggezet.",
                                  notification_id="mpc_fallback")
            except Exception:
                pass
        self.st["fallback"] = {"t": int(time.time()), "reason": reason}

    # ------------------------------------------------------------------ actuators
    def apply(self, opt, sp_base, fixed):
        """Write the first step of the plan: zone setpoints, master thermostat and supply.

        Args:
            opt: Optimiser result.
            sp_base: Normal setpoints (unused, kept for symmetry with enter_fallback).
            fixed: Zones that must not be written (manual overrides).
        """
        self.write_setpoints(opt["sp"][0], float(opt["sup"][0]), fixed, demand=self.plan_demand(opt))

    def write_setpoints(self, sp, sup, fixed, demand=None):
        """Write zone setpoints, the master thermostat setpoint and the supply setpoint where they differ.

        Args:
            sp: Setpoint per zone (°C), limited to 15–25.
            sup: Supply setpoint (°C), written as an integer.
            fixed: Zones to skip.
            demand: Whether the plan needs heat now (for master_mode ``gate``).
        """
        now = time.time()
        for z, zone in enumerate(self.zones):
            if fixed[z]:
                continue
            v = round(float(np.clip(sp[z], 15, 25)), 1)
            cur = to_float(self.get_state(zone["climate"], attribute="temperature"))
            if cur is None or abs(cur - v) >= 0.1:
                self.written[zone["climate"]] = (v, now)
                self.call_service("climate/set_temperature", entity_id=zone["climate"], temperature=v)
        if self.cfg.get("master"):
            self.write_master(self.master_value(sp, live=True, demand=demand), now,
                              gate=self.st.get("gate_on") if demand is not None and self.cfg.get("master_mode") == "gate" else None)
        v = float(round(sup))
        if not self.level["caps"]["supply_control"]:
            return
        if not self.wake_heat_pump(force=True):
            self.st["pending_supply"] = v          # written by wake_restore once the entity is back
            return
        cur = to_float(self.get_state(self.cfg["supply_setpoint"]))
        if cur is None or abs(cur - v) >= 1:
            self.written[self.cfg["supply_setpoint"]] = (v, now)
            self.call_service("number/set_value", entity_id=self.cfg["supply_setpoint"], value=v)

    def write_master(self, v, now, gate=None):
        """Write the master thermostat setpoint sparingly and robustly.

        The master thermostat cloud API has a daily quota and the integration may poll only hourly (at night), so after a
        write Home Assistant can show the old setpoint for up to an hour. Until the entity has been updated
        after MPC's last write, that write is taken as the current value. A setpoint that differs from MPC's
        last write after such an update was set by someone else (app, dashboard, schedule): MPC then leaves
        the master thermostat alone for master_override_hours when the change came from a person through Home Assistant; a
        difference that only shows up at a poll (usually the master thermostat schedule ending the overlay) is written again.

        Values are rounded to 0.5 K. Raising is written at once; lowering only when it is at least
        master_lower_k lower and the last write is half an hour old. At most master_max_writes writes a day.

        Args:
            v: Wanted master thermostat setpoint (°C).
            now: Current time (epoch s).
        """
        c = self.cfg
        ent = c["master"]
        v = round(v, 1)
        ha_val = to_float(self.get_state(ent, attribute="temperature"))
        full = self.get_state(ent, attribute="all") or {}
        ha_upd = parse_time(full.get("last_updated")) or 0
        last = self.st.get("master_last") or {}
        if now < self.st.get("master_override", 0):
            return
        cur = ha_val
        if last.get("t"):
            if ha_upd < last["t"] + 60:
                cur = last["v"]                      # not polled since our write: trust what we sent
            elif ha_val is not None and abs(ha_val - last["v"]) >= 0.25 and not last.get("seen_other"):
                last["seen_other"] = True
                user = (full.get("context") or {}).get("user_id")
                if user and user != self.ad_user():
                    # changed by a person through Home Assistant: respect it
                    hours = c["master_override_hours"]
                    self.st["master_override"] = now + hours * 3600
                    self.event(f"master thermostat-setpoint is door een gebruiker op {ha_val:.1f} °C gezet: MPC laat de master thermostat {hours} u met rust")
                    return
                # only seen at a poll: most often the master thermostat's own schedule ending the overlay set from HA
                self.event(f"master thermostat staat op {ha_val:.1f} °C (eigen schema of de master thermostat-app); MPC zet hem terug op {v:.1f} °C. "
                           "Stel in de master thermostat-app handmatige wijzigingen in op 'tot ik het wijzig' om dit te voorkomen.")
                cur = ha_val
        day = datetime.now().date().isoformat()
        cnt = self.st.setdefault("master_writes", {})
        if cnt.get("day") != day:
            cnt.clear()
            cnt.update({"day": day, "n": 0})
        if cur is not None and gate is not None:
            # switch mode: only write when the master thermostat is not clearly on the right side of its own temperature
            t_master, t_avg = self.master_refs()
            refs = [t for t in (t_master, t_avg) if t is not None]
            if refs and ((gate and cur >= max(refs) + 0.5) or (not gate and cur <= min(refs) - 0.5)):
                return
        elif cur is not None:
            if abs(cur - v) < 0.25:
                return
            if v < cur and (cur - v < c["master_lower_k"] or now - last.get("t", 0) < 1800):
                return
        if cnt["n"] >= c["master_max_writes"]:
            if not cnt.get("warned"):
                cnt["warned"] = True
                self.event(f"master thermostat: dagbudget van {c['master_max_writes']} schrijfacties bereikt, MPC laat hem tot morgen staan")
            return
        cnt["n"] += 1
        self.st["master_last"] = {"v": v, "t": now}
        self.written[ent] = (v, now)
        self.call_service("climate/set_temperature", entity_id=ent, temperature=v)
        self.ad_user()

    def read_supply(self):
        """Current heating setpoint: the real entity, else the heat-pump-local read-back, else the last good value."""
        for e in self.cfg["supply_readback"]:
            v = to_float(self.get_state(e))
            if v is not None:
                if e == self.cfg["supply_setpoint"]:
                    self.st["last_supply_ok"] = v
                    self.st["wake_failures"] = 0
                return v
        return self.st.get("last_supply_ok")

    def wake_heat_pump(self, force=False):
        """After a restart the heating_ entities stay unavailable until the heat-pump-local heating temperature
        is changed once. Nudge it by 1 K, then restore the last known setpoint 30 s later."""
        c = self.cfg
        state = self.get_state(c["supply_setpoint"]) if c.get("supply_setpoint") else None
        if state is None:
            return False                       # not configured or does not exist: nothing to wake
        if state != "unavailable":
            # a number or "unknown": heat-pump-local only learns the value of this parameter group when the
            # heat pump sends it, but writing works fine in the meantime
            return True
        if not (force or c["wake_in_shadow"]) or not c.get("wake_entity"):
            return False
        now = time.time()
        if now - self.st.get("last_wake", 0) < 600 or self.st.get("wake_failures", 0) >= 3:
            return False
        cur = to_float(self.get_state(c["wake_entity"]))
        if cur is None:
            return False
        good = self.st.get("last_supply_ok") or cur      # never restore a guessed value: fall back to what was there
        nudge = cur + 1 if cur < 60 else cur - 1
        self.st["last_wake"] = now
        self.written[c["wake_entity"]] = (nudge, now)
        self.call_service("number/set_value", entity_id=c["wake_entity"], value=nudge)
        self.event(f"Warmtepomp-integratie wakker gemaakt (heating temperature {cur:.0f} -> {nudge:.0f} °C), "
                   f"setpoint {good:.0f} °C wordt over 90 s teruggezet")
        self.run_in(self.wake_restore, 90, value=good, original=cur)
        return False

    def wake_restore(self, kwargs):
        """Second half of the wake procedure: restore the supply setpoint 90 s after the nudge.

        Counts failed attempts; after three it stops and sends a notification.
        """
        c = self.cfg
        v = float(self.st.pop("pending_supply", None) or kwargs["value"])
        target = c["supply_setpoint"] if self.get_state(c["supply_setpoint"]) not in (None, "unavailable") else c["wake_entity"]
        self.written[target] = (v, time.time())
        self.call_service("number/set_value", entity_id=target, value=v)
        if target == c["supply_setpoint"]:
            self.st["last_supply_ok"] = v
            self.st["wake_failures"] = 0
            self.event(f"Heating setpoint weer beschikbaar, teruggezet op {v:.0f} °C")
        else:
            n = self.st.get("wake_failures", 0) + 1
            self.st["wake_failures"] = n
            self.event(f"Heating setpoint nog niet beschikbaar; heating temperature teruggezet op {v:.0f} °C (poging {n}/3)")
            if n >= 3:
                self.event("Wakker maken gestopt na 3 pogingen; zet de heating temperature één keer met de hand")
                try:
                    self.call_service("persistent_notification/create", notification_id="mpc_wake", title="MPC: warmtepomp-integratie",
                                      message="De heating setpoint blijft unavailable. Verander de heating temperature van de warmtepomp één keer met de hand.")
                except Exception:
                    pass
        self.save_state()                    # keep the attempt counter across AppDaemon restarts

    def on_setpoint(self, entity, attribute, old, new, kwargs):
        """A setpoint change made by a person, while MPC is active, is a temporary manual change for that zone.

        Only a change with a Home Assistant user in its context counts (dashboard, app, the house page). Changes
        without a person behind them are not: a reload of the YAML configuration or a restart recreates the generic
        thermostats with an old restored setpoint, and automations or integrations have no user either. In that
        case MPC puts its own value back straight away. MPC's own writes (AppDaemon's user) are ignored as well.
        """
        v = to_float(new)
        if v is None or self.mode() != "active":
            return
        mine = self.written.get(entity)
        if mine and abs(mine[0] - v) < 0.05 and time.time() - mine[1] < 300:
            return
        zone = kwargs["zone"]
        full = self.get_state(entity, attribute="all") or {}
        user = (full.get("context") or {}).get("user_id")
        if not user or user == self.ad_user():
            if mine and abs(mine[0] - v) >= 0.05 and zone not in self.st["overrides"]:
                self.event(f"Thermostaat {self.zone_name(zone)} sprong zonder gebruiker naar {v} °C "
                           f"(herladen, herstart of automation); MPC zet hem terug op {mine[0]} °C")
                self.written[entity] = (mine[0], time.time())
                self.call_service("climate/set_temperature", entity_id=entity, temperature=mine[0])
            return
        z = next((i for i, zz in enumerate(self.zones) if zz["id"] == zone), None)
        now = time.time()
        until = self.override_until(z, now) if z is not None else now + self.cfg["override_hours"] * 3600
        self.st["overrides"][zone] = {"value": v, "until": until}
        self.event(f"Handmatige wijziging {self.zone_name(zone)}: {v} °C tot "
                   f"{datetime.fromtimestamp(until).strftime('%H:%M')} (daarna weer de voorkeur; telt niet mee voor volgende week)")

    def ad_user(self):
        """Home Assistant user id that AppDaemon's own service calls carry (learned from our own status sensor)."""
        if not self.st.get("ad_user_id"):
            st_full = self.get_state("sensor.mpc_status", attribute="all") or {}
            self.st["ad_user_id"] = (st_full.get("context") or {}).get("user_id")
        return self.st.get("ad_user_id")

    def expire_overrides(self, now):
        """Remove manual overrides whose time is up."""
        for z in [k for k, v in self.st["overrides"].items() if v["until"] <= now]:
            del self.st["overrides"][z]

    def on_toggle(self, entity, attribute, old, new, kwargs):
        """Listener for the main switch.

        On is a clean start: fallback, manual overrides (zones, master thermostat, fan, blinds), zone holds and the error
        counter are cleared, and MPC plans and writes at once. Off restores the normal plan (shadow mode).
        """
        if new == "on":
            cleared = [n for n, k in (("zones", "overrides"), ("master thermostat", "master_override"), ("ventilator", "fan_override"),
                                      ("zonwering", "blind_override"), ("vangnet", "zone_hold"))
                       if self.st.get(k) and (not isinstance(self.st.get(k), (int, float)) or self.st[k] > time.time())]
            self.st["fallback"] = None
            self.st["overrides"] = {}
            self.st["zone_hold"] = {}
            self.st["bad_cycles"] = 0
            for k in ("master_override", "fan_override", "blind_override", "fan_guard_until"):
                self.st[k] = 0
            self.st.pop("master_last", None)          # write the master thermostat again even if HA still shows our old value
            self.event("MPC actief: setpoints worden door MPC gestuurd" +
                       (f" (handmatige wijzigingen gewist: {', '.join(cleared)})" if cleared else ""))
            self.save_state()
            self.run_in(self.cycle, 2)
        elif old == "on":
            self.event("MPC uit: schaduwmodus, laatste-week-planning teruggezet")
            if self.last_plan:
                self.write_setpoints(self.last_plan["sp_base"][0], float(self.last_plan["sup_base"][0]),
                                     np.zeros(mc.NC, bool))
            self.st["overrides"] = {}

    # ------------------------------------------------------------------ island operation
    def plan_demand(self, opt):
        """Heat the plan asks for in the next 30 minutes (W, mean over two steps, all zones)."""
        Q = opt["res"]["Q"][:2].sum(axis=1)
        return float(np.mean(Q)) if len(Q) else 0.0

    def master_refs(self):
        """(master thermostat's own temperature, house average): the master thermostat reading arrives only at polls, the average is fresh."""
        c = self.cfg
        t_master = to_float(self.get_state(c["master"], attribute="current_temperature"))
        t_avg = to_float(self.get_state(c["master_ref"])) if c.get("master_ref") else None
        return t_master, t_avg

    def gate_veto(self):
        """Reason to keep the heat pump off even though the plan asks for heat, or None.

        A guard on what residents feel, independent of the model: when the house is already warm, a room is
        clearly warmer than wanted, or strong sun is on the windows, heat now is what makes people intervene.
        A room that is really cold (more than ``gate_cold_k`` under its lower limit) lifts the room veto.
        """
        c = self.cfg
        g = getattr(self, "gate_ctx", None)
        if not g:
            return None
        T, pref, warm, lower = (np.asarray(g[k], float) for k in ("Tz", "pref", "warm", "lower"))
        ok = np.isfinite(T)
        if not ok.any():
            return None
        names = [z["name"] for z in self.zones]
        dev = float(np.mean((T - pref)[ok]))
        cold = bool(np.any((lower - T)[ok] > c.get("gate_cold_k", 0.5)))
        hot = [names[z] for z in range(mc.NC) if ok[z] and T[z] >= warm[z] + c.get("gate_hot_k", 0.5)]
        if dev >= c.get("gate_warm_k", 0.5):
            return f"huis al {dev:+.1f} K boven de voorkeur"
        if hot and not cold:
            return f"te warm in {', '.join(hot)}"
        if g.get("sun", 0.0) >= c.get("gate_sun_w", 1500.0) and dev >= -0.8 and not cold:
            return f"zon op de ramen ({g['sun']:.0f} W verwacht het komende uur)"
        return None

    def master_value(self, sp_row, live=False, demand=None, peek=False):
        """Setpoint for the thermostat that releases the heat pump (master thermostat). See master_mode in DEFAULTS.

        Args:
            sp_row: Zone setpoints of the current step.
            live: Read the master thermostat's current temperature (needed for gate / follow).
            demand: Heat the plan needs now (W, from :meth:`plan_demand`); None outside active control.
            peek: Compute only, without changing the remembered gate state.

        Returns:
            master thermostat setpoint (°C), or None without a configured master thermostat.
        """
        c = self.cfg
        if not c.get("master"):
            return None
        off = self.learn_master_offset if self.learn_master_offset is not None else c["master_offset"]
        cap = float(np.max(sp_row)) + off
        v = cap
        gate = self.st.get("master_gate") or {}
        th = np.asarray(self.plant.get("th_offset") or mc.THERMOSTAT_OFFSET, float)
        x50 = gate.get("x50")
        house = (float(np.mean(np.asarray(sp_row, float) - th)) + (float(np.clip(x50, 0.0, 0.6)) if x50 is not None else 0.15)
                 + c.get("master_house_offset", 0.0))
        mode = c.get("master_mode", "gate")
        if mode == "gate" and demand is not None and self.learn_master_offset is None:
            # MPC decides whether the heat pump runs (the plan already weighs ATG limits, band and preferences);
            # the master thermostat is only the switch, set clearly above or below its own temperature
            t_master, t_avg = self.master_refs()
            refs = [t for t in (t_master, t_avg) if t is not None]
            if refs:
                on = self.st.get("gate_on", True)
                if demand >= c["gate_on_w"]:
                    on = True
                elif demand <= c["gate_off_w"]:
                    on = False
                why = (f"plan vraagt {demand:.0f} W de komende 30 min" if on else
                       f"plan vraagt de komende 30 min maar {demand:.0f} W")
                veto = self.gate_veto() if on else None
                if veto:
                    on, why = False, veto
                if not peek:
                    if on != self.st.get("gate_on"):
                        self.event(f"Warmtepomp {'vrijgegeven' if on else 'geblokkeerd'} via de master thermostat ({why})")
                    self.st["gate_on"] = on
                    self.st["gate_reason"] = why
                margin = max(float(gate.get("x90") or 0.5), 0.5) + 0.3
                v = max(refs) + margin if on else min(refs) - 1.0
                return round(float(np.clip(v, 5, 25)), 1)
        if mode in ("house", "gate"):
            # outside active control, and in house mode: the master thermostat is the house thermostat it always was
            return round(float(np.clip(house, 5, 25)), 1)
        t_master = to_float(self.get_state(c["master"], attribute="current_temperature")) if live else None
        if live and self.learn_master_offset is None and t_master is not None:
            if gate.get("x90") is not None:
                # release reliably, but never above the highest zone setpoint + offset: the master thermostat (calibrated to
                # the house average) stays the limit that stops the heat pump when the house is warm enough
                v = min(cap, t_master + gate["x90"] + 0.2)
        return round(float(np.clip(v, 5, 25)), 1)

    def island(self, sysd, inp):
        """Island operation figures if the grid went down now (see mpc_core.autonomy).

        Args:
            sysd: Discrete system (Ad, Bd).
            inp: Forecast inputs.

        Returns:
            The autonomy dict, or None when the calculation fails.
        """
        c = self.cfg
        cap = float(c["battery_capacity_kwh"] or 0)
        soc = to_float(self.get_state(c["battery_soc"])) if cap else None
        avail = max(0.0, (soc or 0) / 100 - c["battery_reserve"]) * cap
        try:
            return mc.autonomy(sysd, self.p, self.plant, self.est.T, self.est.d, inp, t_min=c["survival_temp"],
                               sup=c["survival_supply"], essential_w=c["essential_load_w"], pv_w=self.pv10,
                               battery_kwh=avail, battery_cap_kwh=cap * (1 - c["battery_reserve"]))
        except Exception as err:
            self.log(f"autonomy failed: {err!r}", level="WARNING")
            return None

    def ev_plan(self, grid):
        """EV charging plan (W per step) from the HAEO forecast attribute; NaN without a plan."""
        pts = []
        for f in (self.get_state(self.cfg["ev_plan"], attribute="forecast") or []):
            t, v = parse_time(f.get("time")), to_float(f.get("value"))
            if t is not None and v is not None:
                pts.append((t, v * 1000.0))
        return mc.resample_steps(sorted(pts), grid, DT) if pts else np.full(len(grid), np.nan)

    def get_state(self, entity_id=None, attribute=None, **kw):
        """An entity that is not configured (None) is simply absent, never 'all states'."""
        if not entity_id:
            return None
        return super().get_state(entity_id, attribute=attribute, **kw)

    def heat_estimate(self, cap_w, pel, valve, sup, t_out):
        """Heat delivered by the heating system (W), from the best source the installation has:
        thermal  measured heat-pump output
        electric electric power x COP from defaults/fit
        nominal  share of emitters calling for heat x heat_nominal_w (level 0)"""
        if self.heat_source == "thermal":
            return np.nan_to_num(cap_w)
        if self.heat_source == "electric":
            tw = mc.water_temp(self.plant, np.where(np.isnan(sup), 40.0, sup), t_out)
            return np.maximum(np.nan_to_num(pel) - self.plant["standby"], 0) * mc.cop(self.plant, tw, t_out)
        ua = np.asarray(self.plant["UA"], float)
        return (np.nan_to_num(valve) @ ua) / ua.sum() * self.cfg["heat_nominal_w"]

    # ------------------------------------------------------------------ outputs
    def set_state(self, entity_id, state=None, attributes=None, **kw):
        """HA rejects NaN/inf with a 400; publish 'unknown' instead."""
        if isinstance(state, (float, np.floating)) and not math.isfinite(float(state)):
            state = "unknown"
        elif isinstance(state, np.generic):
            state = state.item()
        if isinstance(state, (int, float)) and not isinstance(state, bool):
            state = str(state)          # AppDaemon drops a state of 0 / 0.0, and HA then answers 400
        return super().set_state(entity_id, state=state, attributes=attributes, **kw)

    def publish_status(self, mode, text):
        """Publish sensor.mpc_status with a short reason (used when a cycle is skipped)."""
        self.set_state("sensor.mpc_status", state=mode, attributes={
            "friendly_name": "MPC status", "icon": "mdi:brain", "reason": text})

    def zone_prefs(self, lp):
        """Per zone for the dashboards: measured temperature, week-pattern value now, fixed preference, the
        preference in use (setpoint MPC builds its band around) and a running manual change."""
        out = []
        pat = getattr(self, "sp_pattern", None)
        fixed = getattr(self, "pref_fixed", [None] * mc.NC)
        m = getattr(self, "last_m", None) or {}
        for z, zone in enumerate(self.zones):
            ov = self.st["overrides"].get(zone["id"])
            T = m.get("Tz")[z] if m.get("Tz") is not None else None
            out.append({"id": zone["id"], "name": zone["name"], "climate": zone["climate"],
                        "T": None if T is None or not np.isfinite(T) else round(float(T), 1),
                        "pattern": None if pat is None else round(float(pat[0, z]), 1),
                        "fixed": fixed[z],
                        "pref": None if not lp else round(float(lp["sp_base"][0, z]), 1),
                        "override": None if not ov else {"value": ov["value"], "until": int(ov["until"])}})
        return out

    def resident_text(self, mode, gate, held):
        """One sentence for residents on the house overview: who is in control and why the heat pump is on or off."""
        if mode == "fallback":
            return "Gewone regeling: MPC is even gestopt (" + str((self.st.get("fallback") or {}).get("reason", "")) + ")."
        if mode != "active":
            return "Gewone regeling. MPC rekent alleen mee."
        why = self.st.get("gate_reason") or ""
        if gate is None:
            txt = "MPC regelt de verwarming."
        elif gate:
            txt = "Warmtepomp mag aan: " + (why or "er is warmte nodig") + "."
        else:
            txt = "Warmtepomp blijft uit: " + (why or "er is nu geen warmte nodig") + "."
        if self.st.get("overrides"):
            txt += " Je eigen instelling geldt voor: " + ", ".join(self.zone_name(k) for k in self.st["overrides"]) + "."
        if held:
            txt += " Gewone regeling in: " + ", ".join(held) + "."
        if getattr(self, "dhw_now", 0) > 0.5:
            txt += " De warmtepomp maakt nu warm water; daarna gaat het verwarmen verder."
        if self.learning_active():
            txt += " Leermodus staat aan (kleine variaties)."
        return txt

    def publish(self, mode, opt, base_cost, track):
        """Publish the HA sensors: status, prediction error, planned saving, profile, island figures and the
        plans (supply, power, setpoints, fan, blinds, CO2) with hourly forecast attributes.

        Args:
            mode: Current mode.
            opt: Optimiser result.
            base_cost: Cost terms of the normal plan.
            track: Tracking result.
        """
        lp = self.last_plan
        held = [self.zone_name(k) for k in self.st.get("zone_hold", {})]
        reason = (self.st.get("fallback") or {}).get("reason") or (
            "Plan wordt alleen berekend" if mode == "shadow" else
            "Stuurt setpoints" + (f"; op normaal: {', '.join(held)}" if held else ""))
        gate = self.st.get("gate_on") if self.cfg.get("master_mode") == "gate" else None
        self.set_state("sensor.mpc_status", state=mode, attributes={
            "friendly_name": "MPC status", "icon": "mdi:brain", "reason": reason,
            "last_fit": self.st.get("fit", {}).get("time"), "mismatch_refits": self.st.get("mismatch", 0),
            "overrides": list(self.st["overrides"].keys()),
            "heat_pump": None if gate is None or mode != "active" else ("vrij" if gate else "geblokkeerd"),
            "gate_reason": self.st.get("gate_reason"),
            "uitleg": self.resident_text(mode, gate, held),
            "pref_offset": getattr(self, "pref_offset", 0.0),
            "zones": self.zone_prefs(lp)})
        r6 = track.get("rmse_6h_mean")
        self.set_state("sensor.mpc_prediction_error_6h", state=r6 if r6 is not None else "unknown", attributes={
            "friendly_name": "MPC voorspelfout 6 u", "unit_of_measurement": "K", "state_class": "measurement",
            "icon": "mdi:target", "per_zone": track.get("rmse_6h")})
        saving = base_cost["energie"] - opt["terms"]["energie"]
        self.set_state("sensor.mpc_planned_saving", state=round(saving, 2), attributes={
            "friendly_name": "MPC besparing komende 36 u", "unit_of_measurement": "€", "icon": "mdi:cash-plus",
            "plan_energy_cost": round(opt["terms"]["energie"], 2), "baseline_energy_cost": round(base_cost["energie"], 2),
            "plan_kwh": round(opt["terms"]["kwh"], 1), "baseline_kwh": round(base_cost["kwh"], 1)})
        cr = lp["criteria"]
        self.set_state("sensor.mpc_profile", state=cr["profile"], attributes={
            "friendly_name": "MPC optimalisatieprofiel", "icon": "mdi:scale-balance", "air": cr["air"],
            "comfort_class": cr["cls"], "night_setback": cr["night"],
            "weights": {k: round(float(v), 3) for k, v in cr["w"].items()},
            "terms_plan": {k: (None if v is None else round(float(v), 2)) for k, v in opt["terms"].items()},
            "terms_base": {k: (None if v is None else round(float(v), 2)) for k, v in base_cost.items()},
            # flat copies: InfluxDB keeps numeric attributes as fields, nested dicts are dropped
            **{f"plan_{k}": round(float(v), 2) for k, v in opt["terms"].items() if v is not None},
            **{f"base_{k}": round(float(v), 2) for k, v in base_cost.items() if v is not None},
            "w_band": round(float(cr["w"]["band"]), 2), "w_alpha": round(float(cr["w"]["alpha"]), 2)})
        self.publish_trust_learning()
        aut = lp.get("aut")
        if aut:
            cap = self.cfg["battery_capacity_kwh"]
            self.set_state("sensor.mpc_island_coast_hours", state=aut["coast_h"], attributes={
                "friendly_name": f"Huis blijft boven {aut['t_min']:.0f} °C zonder verwarming", "unit_of_measurement": "h",
                "icon": "mdi:home-thermometer-outline", "state_class": "measurement"})
            self.set_state("sensor.mpc_island_heat_energy_24h", state=aut["heat_kwh_day"], attributes={
                "friendly_name": "Verwarming eilandbedrijf per dag (afgekoeld tot minimum)", "unit_of_measurement": "kWh",
                "icon": "mdi:heat-pump-outline", "first_24h": aut["heat_kwh_24h"]})
            self.set_state("sensor.mpc_island_autonomy_hours", state=aut["hours"] if cap else "unknown", attributes={
                "friendly_name": "Autonomie batterij + PV (p10) met minimale verwarming", "unit_of_measurement": "h",
                "icon": "mdi:home-battery-outline", "without_heating_h": aut["hours_noheat"],
                "battery_available_kwh": aut["battery_kwh"], "battery_configured": bool(cap)})
        times = [datetime.fromtimestamp(t, timezone.utc).isoformat() for t in lp["grid"]]
        # hourly points keep the attributes small for the recorder
        fc = lambda arr: [{"time": t, "value": round(float(v), 1)} for t, v in list(zip(times, arr))[::mc.STEPS_PER_H]]
        self.set_state("sensor.mpc_supply_setpoint_plan", state=round(float(opt["sup"][0]), 1), attributes={
            "friendly_name": "MPC aanvoertemperatuur plan", "unit_of_measurement": "°C", "forecast": fc(opt["sup"])})
        self.set_state("sensor.mpc_heat_pump_power_plan", state=round(float(opt["res"]["P"][0])), attributes={
            "friendly_name": "MPC warmtepomp vermogen plan", "unit_of_measurement": "W", "device_class": "power",
            "forecast": fc(opt["res"]["P"])})
        if opt.get("fan") is not None:
            self.set_state("sensor.mpc_fan_plan", state=round(float(opt["fan"][0])), attributes={
                "friendly_name": "MPC ventilatie plan", "unit_of_measurement": "%", "icon": "mdi:fan",
                "guard": getattr(self, "fan_guard_reason", None), "active": self.fan_active(), "forecast": fc(opt["fan"])})
        if opt.get("blind") is not None:
            self.set_state("sensor.mpc_blinds_plan", state=round(float(opt["blind"][0])), attributes={
                "friendly_name": "MPC zonwering plan", "unit_of_measurement": "%", "icon": "mdi:blinds",
                "guard": getattr(self, "blind_guard_reason", None), "active": self.blind_active(), "forecast": fc(opt["blind"])})
        if opt["res"].get("C") is not None:
            self.set_state("sensor.mpc_co2_forecast", state=round(float(opt["res"]["C"][0])), attributes={
                "friendly_name": "MPC CO2 verwachting", "unit_of_measurement": "ppm", "icon": "mdi:molecule-co2",
                "forecast": fc(opt["res"]["C"][1:])})
        for z, zone in enumerate(self.zones):
            self.set_state(f"sensor.mpc_setpoint_plan_{zone['id']}", state=round(float(opt["sp"][0, z]), 1), attributes={
                "friendly_name": f"MPC setpoint plan {zone['name']}", "unit_of_measurement": "°C",
                "forecast": fc(opt["sp"][:, z])})

    def publish_trust_learning(self):
        """Publish sensor.mpc_trust (authority per zone) and sensor.mpc_learning (learning mode, learned master thermostat
        release) with flat numeric attributes, so InfluxDB / Grafana can store them."""
        tj = self.trust_json()
        if tj:
            attrs = {"friendly_name": "MPC invloed", "unit_of_measurement": "%", "icon": "mdi:shield-half-full",
                     "state_class": "measurement", "model_pct": round(100 * tj["g"]), "supply_pct": round(100 * tj["a_sup"]),
                     "zones_held": sum(1 for z in tj["zones"] if z["hold_until"])}
            for z in tj["zones"]:
                attrs[f"zone_{z['id']}_pct"] = round(100 * z["alpha"] * tj["g"])
            mean = float(np.mean([z["alpha"] for z in tj["zones"]])) * tj["g"]
            self.set_state("sensor.mpc_trust", state=round(100 * mean), attributes=attrs)
        L = self.st.get("learn") or {}
        gate = self.st.get("master_gate") or {}
        info = (self.learn_info or {}).get("state") if L else None
        attrs = {"friendly_name": "MPC leermodus", "icon": "mdi:school-outline",
                 "cost_eur": L.get("cost_eur", 0.0), "kwh": L.get("kwh", 0.0), "steps": L.get("steps", 0),
                 "dropped": L.get("dropped", 0), "hours_left": round(max(0.0, (L["until"] - time.time()) / 3600), 1) if L else 0}
        if gate.get("x90") is not None:
            attrs.update({"master_x50": gate["x50"], "master_x90": gate["x90"]})
        th = self.plant.get("th_offset")
        if th:
            attrs.update({f"th_offset_{z['id']}": round(float(v), 2) for z, v in zip(self.zones, th)})
        # auto-learning: live settings (HA helpers when present, else apps.yaml) and today's counters
        ac = self.leer_auto_cfg()
        acc = self.st.get("learn_auto") or {}
        attrs.update({"auto_aan": bool(ac["aan"]), "auto_schaal": round(ac["schaal"], 2),
                      "auto_budget": round(ac["budget"], 2), "auto_bron": ac["bron"],
                      "auto_vandaag_eur": round(float(acc.get("cost_eur", 0.0)), 2),
                      "auto_vandaag_kwh": round(float(acc.get("kwh", 0.0)), 2),
                      "auto_steps": int(acc.get("steps", 0)), "auto_dropped": int(acc.get("dropped", 0))})
        if L:
            staat = "aan"
        elif not ac["aan"]:
            staat = "uit"
        elif self.mode() != "active":
            staat = "wacht"
        elif info == "pauze" or float(acc.get("cost_eur", 0.0)) >= ac["budget"]:
            staat = "pauze"
        else:
            staat = "auto"
        self.set_state("sensor.mpc_learning", state=staat, attributes=attrs)

    def now_values(self):
        """Latest measured values for the overview cards on the dashboard. The ring values come from the
        last 15-min cycle; the extra keys read the sensors directly, so live.json stays fresher than mpc.json."""
        c = self.cfg
        r = self.st["ring"].get(self.last_plan["t0"], {}) if self.last_plan else {}

        def live(key, ent, attr=None):
            v = to_float(self.get_state(ent, attribute=attr)) if ent else None
            return v if v is not None else r.get(key)

        return {"ev_soc": to_float(self.get_state(c["ev_soc"])),
                "fan": to_float(self.get_state(c["ventilation_fan"], attribute="percentage")),
                "T": r.get("T"), "sp": r.get("sp"), "sup": r.get("sup"), "P": r.get("P"), "Qv": r.get("Qv"),
                "master": r.get("master"), "ev": r.get("ev"), "bat_soc": r.get("bat_soc"), "price": r.get("price"),
                "tank": live("tank", c.get("dhw_tank")), "tank_sp": live("tank_sp", c.get("dhw_setpoint")),
                "t_out": live("To", c.get("t_out")), "hp_outlet": live("sup", c.get("hp_outlet")),
                "hp_power": live("P", c.get("hp_power")), "price_live": live("price", c.get("price"))}

    @staticmethod
    def param_summary(p, plant, sc, t):
        """Compact summary of a fitted model for the parameter history (network view).

        Args:
            p: Building parameters.
            plant: Plant parameters.
            sc: Validation scores.
            t: Fit time (epoch s).

        Returns:
            dict with the main conductances, capacities, gains, eta, validation error, all edge conductances
            and the capacity of every node (air zones then mass nodes, MJ/K).
        """
        r = lambda v, n=1: round(float(v), n)
        at = lambda key, i, scale=1.0: r(p[key][i] / scale) if len(p[key]) > i else None
        return {"t": t, "H_tr": r(mc.model_h(p)), "k_env": r(p["k_env"][0], 3), "H_floor": r(p["H_floor"][0]),
                "Hc": r(p["Hc"][0]), "H_slab": r(p["H_slab"][0]), "Hm0": at("Hm", 0), "Hm1": at("Hm", 1),
                "K0": at("K", 0), "K1": at("K", 1), "Cz": r(np.mean(p["Cz"]) / 1e6, 2),
                "Cm0": at("Cm", 0, 1e6), "Cm1": at("Cm", 1, 1e6), "g": r(np.sum(p["g"]), 2),
                "kI": r(p["kI"][0], 2), "eta": r(plant.get("eta", 0), 3), "val": r(sc.get("rmse_all", float("nan")), 3),
                "C": [round(float(c) / 1e6, 2) for c in np.concatenate([p["Cz"], p["Cm"]])],
                "G": [round(G, 1) for _, _, G, _ in mc.network_edges(p)]}

    def edge_flows(self, m):
        """Heat flow through every network edge now (W), from the estimated temperatures."""
        T = self.est.T
        temp = lambda n: m["T_o"] if n == "out" else m["T_att"] if n == "attic" else T[n]
        return [int(round(G * (temp(a) - temp(b)))) for a, b, G, _ in mc.network_edges(self.p)]

    def flow_history(self, n_edges):
        """Per edge: heat flow (W) every 15 minutes over the last 24 h, from the log."""
        t0 = self.last_plan["t0"]
        rows = [self.st["ring"].get(int(t), {}).get("flows") for t in range(t0 - 86400 + DT, t0 + DT, DT)]
        return [[(r[k] if r and len(r) == n_edges else None) for r in rows] for k in range(n_edges)]

    def performance(self):
        """Key figures of the fitted model, to compare with reference bands on the dashboard."""
        p, c = self.p, self.cfg
        w = self.week or {}
        qv = float(np.nanmean(w["Qv"])) if w.get("Qv") is not None and np.isfinite(w["Qv"]).any() else 60.0
        h_tr = mc.model_h(p)
        h_v = mc.RHO_C * qv
        C = float(np.sum(p["Cz"]) + np.sum(p["Cm"]))
        out = {"H_tr": round(h_tr, 1), "H_vent": round(h_v, 1), "H_tot": round(h_tr + h_v, 1),
               "C_MJ": round(C / 1e6, 1), "tau_h": round(C / (h_tr + h_v) / 3600, 1),
               "eta": round(float(self.plant.get("eta", 0)), 3), "area": c.get("floor_area"),
               "h_reference": c.get("h_reference"), "k_env": round(float(p["k_env"][0]), 3),
               "val": (self.st.get("fit", {}).get("val") or {}).get("rmse_all")}
        el = c.get("elements") or {}
        eff = {}
        k = float(p["k_env"][0]) / float(c.get("calibration") or 1.0)    # model vs label, relative to the prior
        if el.get("wall_rc"):
            eff["wall_rc"] = round(max(0.0, 1 / (k / (el["wall_rc"] + 0.17)) - 0.17), 2)
        if el.get("window_u"):
            eff["window_u"] = round(el["window_u"] * k, 2)
        if el.get("floor_rc"):
            kf = float(p["H_floor"][0]) / (mc.H_FLOOR_PRIOR * float(c.get("calibration") or 1.0))
            eff["floor_rc"] = round(max(0.0, 1 / (kf / (el["floor_rc"] + 0.17)) - 0.17), 2)
        out["elements"] = el
        out["effective"] = eff
        return out

    def network_json(self):
        """Current temperatures, conductances and the heat flowing through each of them."""
        m = getattr(self, "last_m", None)
        if m is None or self.est.x is None:
            return None
        T = self.est.T
        T_o, T_att = float(m["T_o"]), float(m["T_att"])
        temp = lambda n: T_o if n == "out" else T_att if n == "attic" else float(T[n])
        edges = []
        for a, b, G, kind in mc.network_edges(self.p):
            edges.append({"a": a, "b": b, "G": round(G, 1), "kind": kind, "flow": round(G * (temp(a) - temp(b)))})
        known, hv = mc.zone_heat_inputs(self.p, m["S"], m["I"], m["Qv"], T[:mc.NZ],
                                        Iz=getattr(self, "last_iz", None))
        Cs = np.concatenate([self.p["Cz"], self.p["Cm"]])
        gsum = np.zeros(mc.NX)
        for a, b, G, _ in mc.network_edges(self.p):
            for n in (a, b):
                if isinstance(n, int):
                    gsum[n] += G
        rad = mc.pad_q(self.emitter_split(m))
        lvl = mc.FLOOR_LEVELS
        nodes = []
        for i in range(mc.NX):
            room = i < mc.NZ
            f = int(mc.FLOOR[i]) if room else i - mc.NZ
            nd = {"id": i, "T": round(float(T[i]), 2), "C": round(float(Cs[i]) / 1e6, 2),
                  "zid": self.rooms[i]["id"] if room else f"mass{f}",
                  "floor": f, "level": int(lvl[f]), "controlled": bool(room and i < mc.NC),
                  "tau_h": round(float(Cs[i] / gsum[i] / 3600), 1),
                  "name": self.room_names[i] if room else ("Massa begane grond" if lvl[f] == 0 else
                                                           f"Massa verdieping {lvl[f]}" if mc.NF > 2 else "Massa verdieping")}
            if room:
                iz = getattr(self, "last_iz", None)
                nd["inputs"] = {"radiator": round(float(rad[i])),
                                "zon": round(float(self.p["g"][i] * m["S"])),
                                "intern": round(float(self.p["kI"][0] * mc.INT_SHARE[i] * m["I"])),
                                "ventilatie": round(float(hv * (T_o - T[i]))),
                                "constant (b)": round(float(self.p["b"][i])),
                                "storing (Kalman)": round(float(self.est.d[i]))}
                if iz is not None and iz[i]:
                    nd["inputs"]["apparaten"] = round(float(iz[i]))
                if i >= mc.NC:
                    nd["inputs"].pop("radiator")
                    meas = self.last_m["Tz"][i] if len(self.last_m["Tz"]) > i else np.nan
                    nd["measured"] = None if not np.isfinite(meas) else round(float(meas), 2)
            nodes.append(nd)
        default_ids = [z["id"] for z in DEFAULTS["zones"]]
        return {"nodes": nodes, "edges": edges, "T_out": round(T_o, 1), "T_attic": round(T_att, 1),
                "attic": not self.attic_outdoor, "uncontrolled": mc.NZ - mc.NC,
                "layout": "demo" if [r["id"] for r in self.rooms] == default_ids else "auto", "floors": mc.NF,
                "H_tr": round(mc.model_h(self.p), 1), "h_ref": self.cfg.get("h_reference"),
                "flow_hist": self.flow_history(len(edges)),
                "perf": self.performance(),
                "history": self.st.get("param_history") or (
                    [self.param_summary(self.p, self.plant, self.st.get("fit", {}).get("val", {}), self.st["fit"]["epoch"])]
                    if self.st.get("fit") else [])}

    def helper_meta(self, entities):
        """State and slider limits of HA helpers, so the dashboard can show them (and set them inside HA)."""
        out = {}
        for e in entities:
            st = self.get_state(e, attribute="all") if e else None
            if not st:
                continue
            a = st.get("attributes") or {}
            out[e] = {"state": st.get("state"), "name": a.get("friendly_name"), "min": a.get("min"), "max": a.get("max"),
                      "step": a.get("step"), "unit": a.get("unit_of_measurement"), "options": a.get("options")}
        return out

    def goals_json(self):
        """Goals block of the dashboard JSON: profile, weights, cost terms, comfort band, profile comparison,
        fan and blinds status and the helper entities with their limits.
        """
        lp = self.last_plan
        cr, opt, ctx = lp["criteria"], lp["opt"], lp["ctx"]
        r2 = lambda d: {k: (None if v is None else round(float(v), 2)) for k, v in d.items()}
        trm = ctx.get("trm")
        lims = mc.atg_limits(float(trm[0]), cr["cls"]) if trm is not None else (None, None)
        fan = ctx.get("fan")
        out = {"profile": cr["profile"], "profiles": list(mc.PROFILES) + ["Eigen"], "air": cr["air"],
               "co2_target": cr["co2_target"], "co2_max": cr["co2_max"], "cls": cr["cls"],
               "night": cr["night"], "night_start": str(cr["night_start"])[:5], "night_end": str(cr["night_end"])[:5],
               "night_min": cr["night_min"], "trm": None if trm is None else round(float(trm[0]), 1),
               "atg": [None if v is None else round(v, 1) for v in lims],
               "weights": {k: round(float(v), 3) for k, v in cr["w"].items()},
               "terms": r2(opt["terms"]), "terms_base": r2(opt["base_terms"]), "terminal": round(opt["terminal"], 2),
               "pareto": self.pareto, "n_eval": opt["n_eval"],
               "gate_on": self.st.get("gate_on") if self.cfg.get("master_mode") == "gate" else None,
               "gate_demand_w": round(self.plan_demand(opt)),
               "gate_reason": self.st.get("gate_reason"),
               "sun_factor": round(getattr(self, "sun_factor", 1.0), 2),
               "fan": None if not self.fan_cfg else {
                   "entity": self.fan_cfg["entity"], "active": self.fan_active(), "toggle": self.fan_cfg.get("toggle"),
                   "guard": getattr(self, "fan_guard_reason", None), "levels": self.fan_cfg["levels"],
                   "curve": self.st.get("fan_fit") or {"a": fan["qv_a"] if fan else None, "b": fan["qv_b"] if fan else None, "prior": True},
                   "current": fan["current"] if fan else None},
               "blind": None if not self.blind_cfg else {
                   "entity": self.blind_cfg["entity"], "active": self.blind_active(), "toggle": self.blind_cfg.get("toggle"),
                   "guard": getattr(self, "blind_guard_reason", None), "zone": self.zones[self.blind_zone]["name"],
                   "current": (ctx.get("blind") or {}).get("current"),
                   "day": None if not ctx.get("blind") else [bool(v) for v in ctx["blind"]["day"]]},
               "boiler": None if not self.dhw_cfg() else {
                   "toggle": self.dhw_cfg().get("toggle"),
                   "active": bool(self.dhw_cfg().get("toggle") and self.get_state(self.dhw_cfg()["toggle"]) == "on"),
                   "info": getattr(self, "dhw_info", None)},
               "entities": {k: v for k, v in self.crit_cfg.items() if isinstance(v, str) and "." in v},
               "helpers": self.helper_meta([v for v in self.crit_cfg.values() if isinstance(v, str) and "." in v]
                                           + [h["entity"] for h in self.cfg.get("panel_helpers") or []]
                                           + list(LEER_HELPERS)),
               "panel_helpers": [h for h in self.cfg.get("panel_helpers") or [] if self.get_state(h["entity"]) is not None]}
        return out

    def write_json(self, mode, now):
        """Write mpc.json for the dashboard: 48 h of log, 36 h of plan, goals, outlook, learning, trust,
        model, network, level, health and report.

        Args:
            mode: Current mode.
            now: Current time (epoch s).
        """
        lp = self.last_plan
        t0 = lp["t0"]
        past = np.arange(t0 - 48 * 3600, t0, DT, dtype=float)
        ring = self.st["ring"]
        rows = [ring.get(int(t), {}) for t in past]

        def col(key, z=None, nd=2):
            """One logged quantity over the last 48 h as a list (per zone when ``z`` is given)."""
            out = []
            for r in rows:
                v = r.get(key)
                if z is not None:
                    v = v[z] if isinstance(v, list) and z < len(v) else None
                out.append(None if v is None else round(float(v), nd))
            return out

        opt, base = lp["opt"], lp["base"]
        zones = []
        for z, zone in enumerate(self.zones):
            zones.append({
                "id": zone["id"], "name": zone["name"],
                "T": col("T", z), "pred6": col("pred6", z), "pred1": col("pred1", z),
                "sp": col("sp", z), "sp_plan_past": col("sp_plan", z), "sp_base_past": col("sp_base", z),
                "T_plan": nan_list(opt["res"]["T"][:-1, z]), "T_base": nan_list(base["T"][:-1, z]),
                "sp_plan": nan_list(opt["sp"][:, z]), "sp_base": nan_list(lp["sp_base"][:, z]),
                "lower": nan_list(lp["ctx"]["lower"][:, z], 1), "upper": nan_list(lp["ctx"]["upper"][:, z], 1),
                "rmse_1h": (self.st["track"].get("rmse_1h") or [None] * mc.NC)[z],
                "rmse_6h": (self.st["track"].get("rmse_6h") or [None] * mc.NC)[z],
                "d": round(float(self.est.d[z])),
                "d_hist": col("d", z, 0),          # Kalman-storing per zone over 48 u, voor de spark in het Model-blok
            })
        # uncontrolled rooms: measured and predicted only (no setpoint, no comfort band)
        uncontrolled = []
        for u, room in enumerate(self.uncontrolled):
            i = mc.NC + u
            uncontrolled.append({
                "id": room["id"], "name": room["name"], "sensor": room["sensor"], "level": room["floor"],
                "T": col("T", i), "pred6": col("pred6", i), "pred1": col("pred1", i),
                "T_plan": nan_list(opt["res"]["T"][:-1, i]), "T_base": nan_list(base["T"][:-1, i]),
                "rmse_1h": nan_list(padrow(self.st["track"].get("rmse_1h"), mc.NZ), 3)[i],
                "rmse_6h": nan_list(padrow(self.st["track"].get("rmse_6h"), mc.NZ), 3)[i],
                "neighbours": [self.room_names[j] for a, b in mc.NEIGH + mc.NEIGH_V for j in (a, b)
                               if i in (a, b) and j != i],
                "d": round(float(self.est.d[i])),
                "d_hist": col("d", i, 0),          # Kalman-storing ook voor de ongestuurde kamers
            })
        fit = self.st.get("fit", {})
        data = {
            "generated": datetime.now(timezone.utc).isoformat(), "mode": mode,
            "reason": (self.st.get("fallback") or {}).get("reason"), "snap": lp.get("snap"),
            "step_s": DT, "t_past0": int(past[0]), "t_now": int(t0), "n_past": len(past), "n_future": len(lp["grid"]),
            "zones": zones, "uncontrolled": uncontrolled,
            "house": None if not self.house else {"file": os.path.basename(self.house["path"]),
                                                  "rooms": len(self.rooms), "controlled": mc.NC,
                                                  "attic": not self.attic_outdoor, "notes": self.house["notes"]},
            "past": {"sup": col("sup", nd=1), "sup_plan": col("sup_plan", nd=1), "sup_base": col("sup_base", nd=1),
                     "P": col("P", nd=0), "P_plan": col("P_plan", nd=0), "price": col("price", nd=3),
                     "To": col("To", nd=1), "applied": [r.get("applied") for r in rows], "mode": [r.get("mode") for r in rows],
                     "master": col("master", nd=1), "master_plan": col("master_plan", nd=1), "Qv": col("Qv", nd=0),
                     "cop": col("cop", nd=2), "cop_pred": col("cop_pred", nd=2),
                     "fan": col("fan", nd=0), "fan_plan": col("fan_plan", nd=0), "blind": col("blind", nd=0),
                     "tank": col("tank", nd=1), "tank_sp": col("tank_sp", nd=1), "dhw": col("dhw", nd=2),
                     "blind_plan": col("blind_plan", nd=0), "co2": col("co2", nd=0), "co2_pred1": col("co2_pred1", nd=0),
                     "fan_mpc": [r.get("fan_mpc") for r in rows], "blind_mpc": [r.get("blind_mpc") for r in rows],
                     "ev": col("ev", nd=0), "ev_soc": col("ev_soc", nd=0), "bat_soc": col("bat_soc", nd=0)},
            "future": {"master_plan": [self.master_value(r) for r in opt["sp"]],
                       "dhw_sp": self.dhw_future(lp),
                       "Qv": nan_list(lp["inp"]["Qv"], 1), "ev_plan": nan_list(lp["ev_plan"], 0),
                       "sup": nan_list(opt["sup"], 1), "sup_base": nan_list(lp["sup_base"], 1),
                       "Tw": nan_list(opt["res"]["Tw"], 1), "P": nan_list(opt["res"]["P"], 0),
                       "cop": nan_list(mc.cop(self.plant, opt["res"]["Tw"], lp["inp"]["T_o"]), 2),
                       "heating": [bool(q > 1) for q in opt["res"]["Q"].sum(axis=1)],
                       "P_base": nan_list(base["P"], 0), "price": nan_list(lp["price"], 3),
                       "To": nan_list(lp["inp"]["T_o"], 1), "pv": nan_list(lp["pv"], 0),
                       "fan": None if opt.get("fan") is None else nan_list(opt["fan"], 0),
                       "fan_base": None if opt.get("fan") is None else nan_list(opt["base"]["fan"], 0),
                       "blind": None if opt.get("blind") is None else nan_list(opt["blind"], 0),
                       "blind_base": None if opt.get("blind") is None else nan_list(opt["base"]["blind"], 0),
                       "co2": None if opt["res"].get("C") is None else nan_list(opt["res"]["C"][1:], 0),
                       "co2_base": None if base.get("C") is None else nan_list(base["C"][1:], 0),
                       "night": None if lp["ctx"].get("night") is None else [bool(v) for v in lp["ctx"]["night"]],
                       "price_eff": nan_list(lp["ctx"]["price_eff"], 3)},
            "goals": self.goals_json(),
            "outlook": self.outlook,
            "learning": self.learning_json(),
            "trust": self.trust_json(),
            "cycles": getattr(self, "cycle_info", None),
            "kpi": {"cost_plan": round(opt["terms"]["energie"], 2), "cost_base": round(opt["base_terms"]["energie"], 2),
                    "starts_plan_day": round(opt["terms"].get("starts", 0) * 86400 / (len(lp["grid"]) * DT), 1),
                    "starts_base_day": round(opt["base_terms"].get("starts", 0) * 86400 / (len(lp["grid"]) * DT), 1),
                    "kwh_plan": round(opt["terms"]["kwh"], 1),
                    "kwh_base": round(opt["base_terms"]["kwh"], 1),
                    "under_kh_plan": round(mc.under_kh(opt["res"], lp["sp_base"]), 1),
                    "under_kh_base": round(mc.under_kh(base, lp["sp_base"]), 1),
                    "rmse_1h": self.st["track"].get("rmse_1h_mean"), "rmse_6h": self.st["track"].get("rmse_6h_mean"),
                    "terminal": round(opt.get("terminal", 0.0), 2)},
            "model": {"fit_time": fit.get("time"), "reason": fit.get("reason"), "plant_info": fit.get("plant_info"),
                      "last_attempt": {k: v for k, v in (self.st.get("fit_last") or {}).items() if k != "plant_info"},
                      "val_rmse_6h": fit.get("val", {}).get("rmse_6h"), "train_rmse_6h": fit.get("train", {}).get("rmse_6h"),
                      "mismatch": self.st.get("mismatch", 0), "refits": self.st.get("refits", [])[-5:],
                      "plant": {k: (round(v, 3) if isinstance(v, float) else v) for k, v in self.plant.items()}},
            "network": self.network_json(),
            "level": {k: v for k, v in self.level.items()},
            "health": getattr(self, "health", []),
            "report": mh.report(self, self.level, getattr(self, "health", [])),
            "autonomy": lp.get("aut"),
            "battery_kwh": self.cfg["battery_capacity_kwh"], "has_master": bool(self.cfg.get("master")),
            "now_values": self.now_values(),
            "overrides": [{"zone": k, "value": v["value"], "until": int(v["until"])} for k, v in self.st["overrides"].items()],
            "events": self.st.get("events", [])[-12:],
            "toggle": self.cfg["toggle"],
            "hacs_marker": {"entity": self.cfg.get("hacs_marker"), "active": self.hacs_active()},
        }
        path = self.cfg["json_path"]
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(data, f, separators=(",", ":"))
        os.replace(tmp, path)

    def publish_live(self, kwargs):
        """Write live.json: a tiny near-realtime snapshot (measured values, mode, countdown to the next
        cycle) that the dashboard polls every few seconds. The full mpc.json still only changes once per
        15-min cycle, because the plan itself is re-optimised there."""
        try:
            if self.hacs_active():
                return
            now = time.time()
            lp = self.last_plan or {}
            t0 = lp.get("t0")
            data = {"t": int(now), "generated": datetime.fromtimestamp(now, timezone.utc).isoformat(),
                    "mode": self.mode(),
                    "hacs_active": self.hacs_active(),
                    "cycle": {"t0": t0, "dt": DT, "next_in_s": None if t0 is None else max(0, int(t0 + DT - now))},
                    "now_values": self.now_values()}
            path = self.cfg.get("live_path")
            if not path:
                return
            os.makedirs(os.path.dirname(path), exist_ok=True)
            tmp = path + ".tmp"
            with open(tmp, "w") as f:
                json.dump(data, f, separators=(",", ":"))
            os.replace(tmp, path)
        except Exception as err:
            self.log(f"live.json schrijven mislukt: {err!r}", level="WARNING")

    def backfill(self):
        """Fill the log with measured values of the last 48 h so the dashboard is not empty on day one."""
        w = self.week
        ring = self.st["ring"]
        for i, t in enumerate(w["grid"]):
            if t < time.time() - 48 * 3600:
                continue
            r = ring.setdefault(int(t), {})
            if "T" not in r:
                r.update({"T": nan_list(w["Tz"][i]), "sp": nan_list(w["sp"][i]),
                          "sup": None if not np.isfinite(w["sup_sp"][i]) else round(float(w["sup_sp"][i]), 1),
                          "P": None if not np.isfinite(w["Pel"][i]) else round(float(w["Pel"][i])),
                          "To": None if not np.isfinite(w["T_o"][i]) else round(float(w["T_o"][i]), 2),
                          "price": None if not np.isfinite(w["price"][i]) else round(float(w["price"][i]), 3),
                          "sp_base": nan_list(w["sp"][i]), "mode": "history"})
            elif len(r["T"]) < w["Tz"].shape[1]:
                # rows logged before rooms were added to the house description: add the measured values of the new rooms
                r["T"] = [r["T"][z] if z < len(r["T"]) else v for z, v in enumerate(nan_list(w["Tz"][i]))]
            for key, src, nd in (("fan", "fan", 0), ("co2", "co2", 0), ("blind", "blind", 0), ("Qv", "Qv", 1)):
                if r.get(key) is None and src in w and np.isfinite(w[src][i]):
                    r[key] = round(float(w[src][i]), nd) if nd else int(round(float(w[src][i])))
