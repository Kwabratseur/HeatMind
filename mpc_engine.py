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
from datetime import datetime, timedelta, timezone

import numpy as np

import appdaemon.plugins.hass.hassapi as hass
import mpc_core as mc
import mpc_health as mh
from mpc_actuators import ActuatorMixin, mc_float
from mpc_outlook import OutlookMixin
from mpc_learn import LEER_HELPERS, LearnMixin
from mpc_price import PriceMixin, BoilerMixin
from mpc_trust import TrustMixin, TRUST_DEFAULTS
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
         "solar": 0.17, "internal": 0.14, "emitter": 45, "neighbours": ["moira", "guest"]},
        {"id": "moira", "name": "Moira", "climate": "climate.laima_office", "floor": 1, "envelope": 5.5,
         "solar": 0.11, "internal": 0.12, "emitter": 35, "neighbours": ["guest"]},
        {"id": "guest", "name": "Logeerkamer", "climate": "climate.guest_room", "floor": 1, "envelope": 8.0,
         "solar": 0.17, "internal": 0.12, "emitter": 45},
    ],
    "floor_envelope": 2.9,              # W/K ground floor to crawl space: ±52 m², Rc 8,6, b ≈ 0,5
    "calibration": 1.47,                # prior: label U·A -> reality
    "heat_nominal_w": 6000,             # level 0 only: heat output when the thermostat calls for heat
    "toggle": "input_boolean.mpc_active",
    "master": "climate.tado_home_su1411475456_local_climate",   # set to null if it does not gate the heat pump
    "master_offset": 0.5,
    # gate:   (default) MPC decides whether the heat pump runs: the plan's heat need (which already weighs the ATG
    #         limits, the comfort band and your preferences) switches the Tado clearly on (above max(Tado, house
    #         average) + max(x90, 0.5) + 0.3) or off (1 K under min(Tado, house average)), with hysteresis.
    #         Outside active control (shadow, fallback, switch off) the Tado gets the house temperature as below.
    # house:  the Tado is the house thermostat it always was: its temperature is calibrated to the house
    #         average (House thermostat automation) and its setpoint becomes the planned house temperature
    #         (mean of the planned zone setpoints, corrected by the learned release threshold). Pre-heating raises
    #         it; otherwise the Tado's own switching stops the heat pump when the house is warm enough.
    # follow: Tado setpoint = highest zone setpoint + offset (once its release curve is learned: just enough above
    #         its own temperature to release, but never above that cap)
    # gate:   as follow while the plan needs heat, otherwise 1 K under the Tado's own temperature, so the heat pump
    #         stops (no buffer losses and no passive emission of the convectors)
    "master_mode": "gate",
    "master_ref": "sensor.average_house_temperature",   # fresh house average (the Tado reading arrives only at polls)
    "gate_on_w": 400,                   # gate: release when the plan needs at least this much heat in the next 30 min
    "gate_off_w": 100,
    "gate_warm_k": 0.5,                 # gate veto: house average this much above the preferred temperature
    "gate_hot_k": 0.5,                  # gate veto: a room this much above preference + warm_k (default 1 K)
    "gate_sun_w": 1500,                 # gate veto: expected window gain in the next hour (W), house not cold
    "gate_cold_k": 0.5,                 # a room this far under its lower limit lifts the room and sun veto                  # gate: block below this (in between the last state stays: hysteresis)
    "master_max_writes": 30,            # Tado cloud quota: at most this many setpoint writes per day
    "master_lower_k": 0.3,
    "master_override_hours": 3,         # Tado set by someone else: MPC leaves it alone this long
    "master_house_offset": 0.0,         # house mode: extra K on the planned house temperature              # lower the Tado only when at least this much lower (and an hour after the last write)
    # the real heating setpoint; it goes unavailable after a restart until the tuya-local value below is changed once
    "supply_setpoint": "number.heating_tuya_heat_pump_local_d0xizu_heating_setpoint",
    "supply_readback": ["number.heating_tuya_heat_pump_local_d0xizu_heating_setpoint",
                        "number.tuya_heat_pump_local_d0xizu_heating_temperature"],
    "wake_entity": "number.tuya_heat_pump_local_d0xizu_heating_temperature",
    "wake_in_shadow": True,             # also wake the integration in shadow mode (setpoint +1 K for 30 s, then restored)
    "h_reference": 190.0,               # W/K, measured heat-loss coefficient incl. ventilation (heat_flows.py)
    "floor_area": 105,                  # m² gebruiksoppervlak, voor kentallen per m²
    # opgegeven schilwaarden (energielabel/blad); het model rekent er een effectieve waarde uit terug
    "elements": {"wall_rc": 6.34, "roof_rc": 3.0, "floor_rc": 8.6, "window_u": 2.9},
    "supply_limits": [28, 50],
    "supply_baseline": "sensor.boiler_setpoint",   # your weather-compensated supply setpoint = what "normal" would do
    "t_out": "sensor.garden_temperature",
    "t_out_fallback": "sensor.tuya_heat_pump_local_d0xizu_ambient_temperature",
    "t_attic": ["sensor.sonoff_snzb_02d_temperature_3", "sensor.ruuvitag_92a2_temperature"],
    # house description written by house_discovery (relative to this file, or an absolute path). When it exists,
    # rooms, neighbours, floors, the attic and the uncontrolled rooms come from there instead of zones/t_attic;
    # null = always use zones and t_attic from this config.
    "house_file": "huis.yaml",
    "hp_capacity_kw": "sensor.tuya_heat_pump_local_d0xizu_heating_cooling_capacity",
    "hp_power": "sensor.tuya_heat_pump_local_d0xizu_machine_power",
    "hp_outlet": "sensor.tuya_heat_pump_local_d0xizu_water_outlet_temperature",
    "hp_compressor": "sensor.tuya_heat_pump_local_d0xizu_compressor_frequency",
    "dhw": "binary_sensor.heating_tuya_heat_pump_local_d0xizu_producing_hot_water",   # fallback only
    # tap water is being produced when the boiler temperature rises fast; the binary sensor above is also
    # "on" while the heat pump heats the buffer, so it cannot separate space heating from tap water
    "dhw_derivative": "sensor.heating_tuya_heat_pump_local_d0xizu_dhw_derivative",
    "dhw_threshold": 5.0,               # °C/h boiler rise that counts as loading the boiler
    "dhw_outlet_k": 8.0,                # outlet this far above the space-heating setpoint = loading the boiler
    "dhw_setpoint": "number.tuya_heat_pump_local_d0xizu_hot_water_temperature",   # boiler setpoint
    "dhw_tank": "sensor.tuya_heat_pump_local_d0xizu_water_tank_temperature",
    "solar_gain": "sensor.hf_gain_solar",
    "internal_gains": ["sensor.hf_gain_electric", "sensor.hf_gain_people"],
    "ventilation": "sensor.ventilation_rate",
    "solcast_now": "sensor.solcast_pv_forecast_power_now",
    # today/tomorrow drive the plan; day 3-7 (disabled by default in the Solcast integration) feed the 7-day outlook
    "solcast_days": ["sensor.solcast_pv_forecast_forecast_today", "sensor.solcast_pv_forecast_forecast_tomorrow",
                     "sensor.solcast_pv_forecast_forecast_day_3", "sensor.solcast_pv_forecast_forecast_day_4",
                     "sensor.solcast_pv_forecast_forecast_day_5", "sensor.solcast_pv_forecast_forecast_day_6",
                     "sensor.solcast_pv_forecast_forecast_day_7"],
    "price": "sensor.meter_switchboard_power_balance_shadow_price",
    "price_fallback": "sensor.energyzero_today_energy_all_in_current_price",
    "weather_forecast": "sensor.mpc_weather_hourly",
    # overview / island operation
    "ventilation_fan": "fan.itho_wifi_nrg_itho_24b4_nrg_itho_24b4_fan",
    "ev_power": "sensor.192_168_1_205_unit_255_active_power_total",     # W, charger
    "ev_plan": "sensor.ev_charger_power",                               # HAEO plan, kW with forecast
    "ev_soc": "sensor.polestar_4645_battery_charge_level",
    "battery_soc": "sensor.shed_solis_inverter_0402_battery_soc",       # %
    "battery_capacity_kwh": 0,          # 0 = no home battery yet; set to 32 when installed
    "battery_reserve": 0.10,            # fraction the inverter never discharges
    "essential_load_w": 300,            # fridge, network, pumps, lights during an outage
    "survival_temp": 17.0,              # island mode: keep every zone at least this warm
    "survival_supply": 35.0,
    "state_dir": "/homeassistant/mpc",
    "json_path": "/homeassistant/www/house/mpc.json",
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
        "entity": "fan.itho_wifi_nrg_itho_24b4_nrg_itho_24b4_fan",
        "co2": "sensor.guest_room_co2_value_2",          # extract air = house average
        "co2_guard": ["sensor.guest_room_co2_value_2"],  # add the room sensors once they are reliable
        "rh_guard": "sensor.delta_humidity_bathroom_indoor",
        "demand": "sensor.calculated_fan_setting",      # douche/hoge RH: jouw logica vraagt 100 % -> MPC volgt
        "volume": 267.82,
    },
    # blinds as an actuator (set to null to leave them alone)
    "blinds": {"entity": "cover.blinds_cover", "zone": "living"},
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


class MPCEngine(TrustMixin, LearnMixin, OutlookMixin, PriceMixin, BoilerMixin, ActuatorMixin, hass.Hass):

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
        self.outlook = None
        self.learn_master_offset = None
        self.setup_learning()
        self.log(f"actuators: fan {'on' if self.fan_cfg else 'off'}, blinds {'on' if self.blind_cfg else 'off'}")
        for z in self.zones:
            self.listen_state(self.on_setpoint, z["climate"], attribute="temperature", zone=z["id"])
        start = datetime.fromtimestamp(floor_step(time.time()) + DT + 60, timezone.utc)
        self.run_every(self.cycle, start, DT)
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
            return st
        except (OSError, ValueError):
            return {"ring": {}, "fit": {}, "overrides": {}, "events": [], "refits": []}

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

    def mode(self):
        """Current mode: ``shadow`` (switch off), ``fallback`` or ``active``."""
        if self.get_state(self.cfg["toggle"]) != "on":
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
            configured fan, co2, E, blind, tado_*), gap-filled, plus ``avail`` (data coverage per source) and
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
            d["tado_T"] = self.series(c["master"], grid, "current_temperature")
            d["tado_sp"] = self.series(c["master"], grid, mapper=lambda r: to_float((r.get("attributes") or {}).get("temperature")), attrs=True)
            d["tado_on"] = self.series(c["master"], grid, mapper=lambda r: (None if r.get("state") in (None, "unavailable", "unknown") else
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

        - the boiler temperature rises faster than ``dhw_threshold`` (°C/h, tuya-local tank sensor);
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
        if "tado_on" in data:
            try:
                gate = mc.gating_curve(data["tado_sp"] - data["tado_T"], data["tado_on"])
                if gate:
                    gate["t"] = int(t0)
                    self.st["tado_gate"] = gate
            except Exception as err:
                self.log(f"tado gating fit failed: {err!r}", level="WARNING")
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
