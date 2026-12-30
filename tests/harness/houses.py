"""House profiles per capability level, with realistic entity states, and sensor failure modes.

A profile is (config entry data, states table, expected level). ``profile(name)`` builds a fresh
copy; ``with_failure(p, entity, mode)`` breaks one entity the way it breaks in real houses.

Levels follow moprecont.health (LEVEL_TEXT):
    L-1  no outdoor temperature: no model possible
    L0   thermostat + outdoor temperature (the smallest real install: one room + loft/outside sensor)
    L1   + heat-pump electrical power
    L2   + temperature and valve state (hvac_action) per room, at least two rooms
    L3   + heat-pump internals (thermal power, supply temperature, compressor) and a supply setpoint
    L4   + ventilation, sun, internal gains and a price with forecast
    L4+  L4 plus the extras: DHW boiler and shower room, attic, battery, EV, master thermostat, weather
"""
import copy
import datetime as _dt

from .stubs import FakeState

# a fixed moment, so forecasts, presence and price ranks are reproducible: Tuesday 8 Dec 2026,
# 12:00 Amsterdam time (11:00 UTC)
NOW = _dt.datetime(2026, 12, 8, 11, 0, tzinfo=_dt.timezone.utc).timestamp()


def _iso(t):
    return _dt.datetime.fromtimestamp(t, _dt.timezone.utc).isoformat()


def _hourly_fc(vals):
    """HAEO/HAFO style forecast list [{time, value}] from the harness clock's current hour."""
    import datetime as _dt
    t0 = int(NOW // 3600 * 3600)
    return [{"time": _dt.datetime.fromtimestamp(t0 + 3600 * i, _dt.timezone.utc).isoformat(), "value": v}
            for i, v in enumerate(vals)]


def price_forecast(now=NOW, hours=36, cheap=(2, 3, 4, 5, 13, 14), base=0.28, low=0.12, peak=(17, 18, 19, 20), high=0.42):
    """Hourly price forecast attribute (EnergyZero/Nordpool style), local hours."""
    start = now - now % 3600
    out = []
    for k in range(hours):
        t = start + k * 3600
        h = _dt.datetime.fromtimestamp(t).hour
        v = low if h in cheap else high if h in peak else base
        out.append({"datetime": _iso(t), "value": v})
    return out


def weather_forecast(now=NOW, hours=48, t=4.0):
    start = now - now % 3600
    return [{"datetime": _iso(start + k * 3600), "temperature": t, "wind_speed": 12.0,
             "condition": "cloudy"} for k in range(hours)]


def _climate(temp, sp, action="heating", **extra):
    attrs = {"current_temperature": temp, "temperature": sp, "min_temp": 5.0, "max_temp": 30.0}
    if action is not None:
        attrs["hvac_action"] = action
    attrs.update(extra)
    return ("heat", attrs)


def _base_rooms(n_zones, valves=True):
    rooms = [
        {"name": "Woonkamer", "floor": 0, "controlled": True, "climate": "climate.woonkamer",
         "envelope": 14.8, "solar": 0.30, "internal": 0.32, "emitter": 80, "neighbours": ["Keuken"]},
        {"name": "Keuken", "floor": 0, "controlled": True, "climate": "climate.keuken",
         "envelope": 11.6, "solar": 0.25, "internal": 0.30, "emitter": 60},
        {"name": "Slaapkamer", "floor": 1, "controlled": True, "climate": "climate.slaapkamer",
         "envelope": 9.0, "solar": 0.2, "internal": 0.1, "emitter": 50},
    ][:n_zones]
    states = {
        "climate.woonkamer": _climate(20.6, 21.0, "heating" if valves else None),
        "climate.keuken": _climate(20.1, 20.5, "idle" if valves else None),
        "climate.slaapkamer": _climate(18.4, 18.0, "idle" if valves else None),
    }
    return rooms, {r["climate"]: states[r["climate"]] for r in rooms}


def _profiles():
    P = {}
    rooms, st = _base_rooms(1)
    P["L-1"] = ({"name": "L-1", "rooms": rooms}, dict(st), -1)

    # the Mastodon report of 8 Dec 2026: one room + a loft/outside temperature sensor
    rooms, st = _base_rooms(1)
    P["L0"] = ({"name": "L0", "rooms": rooms, "t_out": "sensor.buiten",
                "house": {"floor_envelope": 2.9, "calibration": 1.0, "attic": ["sensor.zolder"]}},
               {**st, "sensor.buiten": "4.2", "sensor.zolder": "9.5"}, 0)

    cfg1, st1, _ = copy.deepcopy(P["L0"])
    cfg1.update(name="L1", hp_power="sensor.wp_vermogen")
    st1["sensor.wp_vermogen"] = "850"
    P["L1"] = (cfg1, st1, 1)

    rooms, st = _base_rooms(3)
    cfg2 = dict(copy.deepcopy(cfg1), name="L2", rooms=rooms,
                price="sensor.stroomprijs")
    rooms.append({"name": "Badkamer", "floor": 1, "controlled": False, "sensor": "sensor.badkamer_t"})
    st2 = {**{k: v for k, v in st1.items() if not k.startswith("climate.")}, **st,
           "sensor.badkamer_t": "19.8", "sensor.stroomprijs": "0.28"}
    P["L2"] = (cfg2, st2, 2)

    cfg3 = dict(copy.deepcopy(cfg2), name="L3", hp_capacity_kw="sensor.wp_thermisch",
                hp_outlet="sensor.wp_aanvoer", hp_compressor="sensor.wp_compressor",
                supply_setpoint="number.wp_aanvoer_setpoint")
    st3 = {**st2, "sensor.wp_thermisch": "3.1", "sensor.wp_aanvoer": "34.5",
           "sensor.wp_compressor": "38", "number.wp_aanvoer_setpoint": ("35", {"min": 20, "max": 55, "step": 0.5})}
    P["L3"] = (cfg3, st3, 3)

    cfg4 = dict(copy.deepcopy(cfg3), name="L4", ventilation="sensor.ventilatie_debiet",
                solcast_now="sensor.solcast_nu", internal_gains="sensor.interne_winst")
    st4 = {**st3, "sensor.ventilatie_debiet": "110", "sensor.solcast_nu": ("0", {"forecast": []}),
           "sensor.interne_winst": "350",
           "sensor.stroomprijs": ("0.28", {"forecast": price_forecast()})}
    P["L4"] = (cfg4, st4, 4)

    cfg5 = copy.deepcopy(cfg4)
    cfg5["name"] = "L4+"
    for r in cfg5["rooms"]:
        if r["name"] == "Badkamer":
            r.update(shower=True, humidity="sensor.badkamer_rv")
    cfg5.update(weather="weather.thuis", master="climate.master", t_out_fallback="sensor.buiten_reserve",
                battery_soc="sensor.batterij_soc", battery_capacity_kwh=10,
                water_tank_l=200, water_cold_c=10,
                extras={"boiler": {"entity": "number.boiler_setpoint", "tank": "sensor.boiler_temp",
                                   "toggle": "input_boolean.mpc_boiler"},
                        "fan": {"entity": "fan.ventilatie", "levels": [20, 50, 100], "qv_per_pct": 2.0},
                        "ev": {"plan": "sensor.ev_laadplan"}})
    st5 = {**st4, "weather.thuis": ("cloudy", {"temperature": 4.0, "forecast": weather_forecast()}),
           "climate.master": _climate(20.4, 20.0, "heating"),
           "sensor.buiten_reserve": "4.0", "sensor.batterij_soc": "55",
           "number.boiler_setpoint": ("50", {"min": 40, "max": 60, "step": 1}),
           "sensor.boiler_temp": "51.5", "input_boolean.mpc_boiler": "on",
           "sensor.badkamer_rv": ("62", {"unit_of_measurement": "%"}),
           "fan.ventilatie": ("on", {"percentage": 35}),
           "sensor.ev_laadplan": ("unknown", {"forecast": []})}
    P["L4+"] = (cfg5, st5, 4)

    # all electric: PV, a 32 kWh battery HeatMind may steer, a dynamic sell price, an EV charger and a
    # grid-status sensor for power cuts (level 5)
    cfg6 = copy.deepcopy(cfg5)
    cfg6.update(name="L5", pv="sensor.pv_vermogen", battery_capacity_kwh=32, feed_in_entity="sensor.terugleverprijs",
                grid_status="binary_sensor.net_aanwezig", backup_setpoint=18.0,
                # a smart meter with import per tariff and export per tariff
                grid_power=["sensor.net_afname_t1", "sensor.net_afname_t2"],
                grid_export=["sensor.net_teruglevering_t1", "sensor.net_teruglevering_t2"],
                # HAEO and HAFO running next to HeatMind (read-only comparison)
                compare_battery_soc="sensor.battery_state_of_charge",
                compare_load=["sensor.wp_power_forecast", "sensor.rest_power_forecast"],
                compare_cost="sensor.grid_net_cost")
    cfg6["extras"]["battery"] = {"power": "number.omvormer_vermogen", "min_soc": "number.omvormer_min_soc",
                                 "grid_charge": "switch.omvormer_netladen", "max_w": 8000.0,
                                 "export_limit": "number.omvormer_terugleverlimiet", "export_limit_off": 8000.0}
    cfg6["main_fuse_a"] = 25
    # an EV HeatMind charges itself: wallbox current limit, car charge level, cable state, power
    cfg6["extras"]["ev"] = {"current": "number.laadpaal_stroom", "soc": "sensor.auto_lading",
                            "connected": "sensor.laadpaal_kabel", "power": "sensor.laadpaal_vermogen",
                            "car_target": "sensor.auto_laadlimiet", "capacity_kwh": 75.0}
    sell = [dict(f, value=round(f["value"] - 0.12, 3)) for f in price_forecast()]
    st6 = {**st5, "sensor.pv_vermogen": "0", "sensor.terugleverprijs": ("0.16", {"forecast": sell}),
           "binary_sensor.net_aanwezig": "on", "sensor.batterij_soc": "60",
           "number.omvormer_vermogen": ("0", {"min": -8000, "max": 8000, "step": 100}),
           "number.omvormer_min_soc": ("10", {"min": 0, "max": 100, "step": 1}),
           "switch.omvormer_netladen": "off",
           "sensor.net_afname_t1": ("0.0", {"unit_of_measurement": "kW"}), "sensor.net_afname_t2": ("0.6", {"unit_of_measurement": "kW"}),
           "sensor.net_teruglevering_t1": ("0", {"unit_of_measurement": "W"}), "sensor.net_teruglevering_t2": ("0", {"unit_of_measurement": "W"}),
           "sensor.battery_state_of_charge": ("60", {"unit_of_measurement": "%", "forecast": _hourly_fc([60 - (i % 24) for i in range(72)])}),
           "sensor.wp_power_forecast": ("0.5", {"unit_of_measurement": "kW", "forecast": _hourly_fc([0.5] * 72)}),
           "sensor.rest_power_forecast": ("0.25", {"unit_of_measurement": "kW", "forecast": _hourly_fc([0.25] * 72)}),
           "sensor.grid_net_cost": ("31.2", {"unit_of_measurement": "€"}),
           "number.omvormer_terugleverlimiet": ("8000", {"min": 0, "max": 8000, "step": 100}),
           "number.laadpaal_stroom": ("16", {"min": 0, "max": 32, "step": 1, "unit_of_measurement": "A"}),
           "sensor.auto_lading": ("62", {"unit_of_measurement": "%"}), "sensor.laadpaal_kabel": "vehicle_connected",
           "sensor.laadpaal_vermogen": ("0", {"unit_of_measurement": "W"}), "sensor.auto_laadlimiet": ("90", {"unit_of_measurement": "%"})}
    P["L5"] = (cfg6, st6, 5)
    return P


PROFILES = ("L-1", "L0", "L1", "L2", "L3", "L4", "L4+", "L5")


class Profile:
    """Config entry data + entity states + the level the health report must give."""

    def __init__(self, name, cfg, states, level):
        self.name, self.cfg, self.level = name, cfg, level
        self.states = states        # entity_id -> raw value: "str" or ("str", {attrs})

    def table(self, now=NOW):
        """entity_id -> FakeState (fresh objects, so a cycle's writes never leak into another run)."""
        upd = _dt.datetime.fromtimestamp(now, _dt.timezone.utc)
        out = {}
        for e, v in self.states.items():
            s, a = (v if isinstance(v, tuple) else (v, {}))
            out[e] = FakeState(e, s, copy.deepcopy(a), updated=upd)
        return out

    def entities(self):
        """Every entity id the configuration refers to (rooms, top-level keys, extras)."""
        found = []

        def walk(v):
            if isinstance(v, str) and "." in v and v.split(".")[0] in DOMAINS:
                found.append(v)
            elif isinstance(v, dict):
                for x in v.values():
                    walk(x)
            elif isinstance(v, list):
                for x in v:
                    walk(x)
        walk(self.cfg)
        return list(dict.fromkeys(found))

    def __repr__(self):
        return f"<Profile {self.name} level {self.level}>"


DOMAINS = {"sensor", "climate", "number", "input_number", "input_boolean", "binary_sensor", "switch",
           "weather", "fan", "cover", "select", "person", "device_tracker"}


def profile(name):
    cfg, st, lv = copy.deepcopy(_profiles()[name])
    return Profile(name, cfg, st, lv)


# ---------------------------------------------------------------- installation variants
# What the house picture and the plant model draw differently: where the heat pump stands, what the
# heat source is, the roof, a plant room. Each one takes other code paths in the renderer (an indoor
# heat pump shows its flow temperature, which was None right after setup on 8 Dec 2026).
INSTALLS = {
    "monoblock outside": {"heat_source": "monoblock", "outdoor_unit": True},
    "monoblock inside": {"heat_source": "monoblock", "outdoor_unit": False},
    "split": {"heat_source": "split"},
    "gas boiler": {"heat_source": "gas_boiler"},
    "electric boiler": {"heat_source": "electric_boiler"},
    "district heating": {"heat_source": "district"},
    "ventilation heat pump": {"heat_source": "ventilation_hp"},
    "flat roof": {"roof": "flat"},
    "plant room": {"plant_room": "Slaapkamer"},
}


def with_install(p, variant):
    """A copy of profile ``p`` with installation ``variant`` (a key of INSTALLS) in house settings."""
    q = Profile(f"{p.name}/{variant}", copy.deepcopy(p.cfg), copy.deepcopy(p.states), p.level)
    q.cfg.setdefault("house", {}).update(INSTALLS[variant])
    return q


# ---------------------------------------------------------------- a house without a heat pump
FUELS = {      # heat source: (its settings, its sensors)
    "gas_boiler": ({"source_meter": "sensor.gasmeter", "fuel_price": 1.4},
                   {"sensor.gasmeter": ("0.62", {"unit_of_measurement": "m³/h", "device_class": "volume_flow_rate"})}),
    "district": ({"source_meter": "sensor.warmte", "fuel_price": 40.0},
                 {"sensor.warmte": ("5.2", {"unit_of_measurement": "kW", "device_class": "power"})}),
    "electric_boiler": ({"hp_power": "sensor.ketel_vermogen"},
                        {"sensor.ketel_vermogen": ("4300", {"unit_of_measurement": "W", "device_class": "power"})}),
}


def with_source(p, source):
    """A copy of ``p`` that is heated by ``source`` (a key of FUELS): nothing of a heat pump is left, its own meter is there."""
    cfg, st = FUELS[source]
    q = Profile(f"{p.name}/{source}", copy.deepcopy(p.cfg), copy.deepcopy(p.states), p.level)
    for key in ("hp_power", "hp_capacity_kw", "hp_outlet", "hp_compressor", "supply_setpoint"):
        q.states.pop(q.cfg.pop(key, None), None)
    q.cfg.setdefault("house", {})["heat_source"] = source
    q.cfg.update(cfg)
    q.states.update(st)
    return q


# ---------------------------------------------------------------- hot water for the evening showers
def with_shower_plan(p, ready="18:30", until="21:30", showers=0, minutes=0, enabled=True, boost=True):
    """Profile ``p`` (needs the boiler of L4+) with the Goals-page hot-water settings the integration
    creates itself, and a Panasonic-style 'Powerful' select as the boost."""
    q = Profile(f"{p.name}/showers", copy.deepcopy(p.cfg), copy.deepcopy(p.states), p.level)
    b = q.cfg["extras"]["boiler"]
    b.update(max=65.0, hp_max_c=55.0)
    q.states["number.boiler_setpoint"] = ("50", {"min": 40, "max": 70, "step": 1})
    if boost:
        b.update(boost="select.wp_powerful", boost_on="Powerful 30 min", boost_off="Off")
        q.states["select.wp_powerful"] = ("Off", {"options": ["Off", "Powerful 30 min", "Powerful 60 min"]})
    q.states.update({
        "switch.mpc_heating_boiler_actief": ("on", {"gates_writes": True, "configured": True}),
        "switch.mpc_heating_tapwater_plan": "on" if enabled else "off",
        "time.mpc_heating_tapwater_klaar": f"{ready}:00", "time.mpc_heating_tapwater_tot": f"{until}:00",
        "time.mpc_heating_tapwater_klaar_weekend": f"{ready}:00", "time.mpc_heating_tapwater_tot_weekend": f"{until}:00",
        "number.mpc_heating_tapwater_douches": str(float(showers)),
        "number.mpc_heating_tapwater_minuten": str(float(minutes)),
        "number.mpc_heating_tapwater_max": "65.0", "number.mpc_heating_tapwater_grens": "42.0",
    })
    return q


# ---------------------------------------------------------------- failure modes
MODES = ("absent", "unavailable", "unknown", "junk", "no_attributes", "renamed", "unconfigured")


def _drop_from_cfg(v, entity):
    """Remove every reference to ``entity`` from a config structure."""
    if isinstance(v, dict):
        return {k: _drop_from_cfg(x, entity) for k, x in v.items() if x != entity}
    if isinstance(v, list):
        return [_drop_from_cfg(x, entity) for x in v if x != entity]
    return v


def with_failure(p, entity, mode):
    """A copy of profile ``p`` where ``entity`` fails in ``mode``:

    absent         configured, but the entity does not exist (integration not loaded, typo)
    unavailable    exists, state 'unavailable' (device offline)
    unknown        exists, state 'unknown' (fresh install, before the first reading)
    junk           a state that is not a number ('error', a Tuya fault string)
    no_attributes  the state is fine but every attribute is gone (climate without
                   current_temperature/hvac_action, price without forecast)
    renamed        Home Assistant gave the entity a suffixed id (``_2``) after a re-add
    unconfigured   the user never filled it in (only meaningful for optional roles)
    """
    q = Profile(f"{p.name}/{entity}:{mode}", copy.deepcopy(p.cfg), copy.deepcopy(p.states), None)
    raw = q.states.get(entity)
    attrs = copy.deepcopy(raw[1]) if isinstance(raw, tuple) else {}
    if mode == "absent":
        q.states.pop(entity, None)
    elif mode == "unavailable":
        q.states[entity] = ("unavailable", {})
    elif mode == "unknown":
        q.states[entity] = ("unknown", {k: None for k in attrs} if entity.startswith("climate.") else {})
    elif mode == "junk":
        q.states[entity] = ("E-17 sensor fault", attrs)
    elif mode == "no_attributes":
        if raw is not None:
            q.states[entity] = (raw[0] if isinstance(raw, tuple) else raw, {})
    elif mode == "renamed":
        if raw is not None:
            q.states[entity + "_2"] = q.states.pop(entity)
    elif mode == "unconfigured":
        q.cfg = _drop_from_cfg(q.cfg, entity)
        q.cfg["rooms"] = [r for r in q.cfg.get("rooms", []) if r.get("climate") or r.get("sensor")]
        q.states.pop(entity, None)
    else:
        raise ValueError(mode)
    return q
