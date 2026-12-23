"""Sensors: expose the shadow-mode snapshot and the marker state to Lovelace.

``sensor.mpc_heating_status`` carries the coordinator snapshot (zones, sensors, rooms)
plus the marker state as attributes, so native cards can render status without the
mpc.json iframe (fase 3 takes over from there). State is "shadow" while the marker is
off — this build never controls the heating itself.
"""
from datetime import datetime, timezone

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .entity import device_info
from .const import DOMAIN, ENT_DHW_STATUS, MARKER_SWITCH_NAME, SOURCE_LABEL, API_VERSION
from moprecont.house import build_house, effective_config


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Add the status sensor for this config entry."""
    coordinator = hass.data[DOMAIN][entry.entry_id]
    ents = [MPCStatusSensor(coordinator, entry), MPCPlanSensor(coordinator, entry),
            MPCHfDataQuality(coordinator, entry), MPCApplianceLinks(coordinator, entry),
            MPCApplianceCorrelations(coordinator, entry),
            MPCHfTotalSensor(coordinator, entry, "hf_total_losses", "losses"),
            MPCHfTotalSensor(coordinator, entry, "hf_total_gains", "gains"),
            MPCHeatPumpForecast(coordinator, entry), MPCHouseRestPower(coordinator, entry),
            MPCPriceForecast(coordinator, entry, "buy"), MPCPriceForecast(coordinator, entry, "sell")]
    bcfg = (effective_config(entry).get("extras") or {}).get("boiler") or {}
    if bcfg.get("entity") and bcfg.get("tank"):
        ents.append(MPCHotWaterSensor(coordinator, entry))
    for r in build_house(effective_config(entry)).get("rooms", []):
        ents.append(MPCHfLossSensor(coordinator, entry, r["id"]))
    seen = set()
    for r in build_house(effective_config(entry)).get("rooms", []):
        for n in r.get("neighbours") or []:
            pair = tuple(sorted((r["id"], n)))
            if pair in seen or pair[0] == pair[1]:
                continue
            seen.add(pair)
            ents.append(MPCHfFlowSensor(coordinator, entry, pair[0], pair[1]))
    async_add_entities(ents)


def step_forecast(times, values):
    """[{time, value}] at every change of ``values``; each value holds until the next point. The last two
    points always stay: a reader lets the last value hold as long as the step before it."""
    rows = [(t, round(float(v), 4)) for t, v in zip(times, values)]
    n = len(rows)
    return [{"time": datetime.fromtimestamp(t, timezone.utc).isoformat(), "value": v}
            for i, (t, v) in enumerate(rows) if i == 0 or i >= n - 2 or v != rows[i - 1][1]]


def _slim_plan(plan):
    """Plan-copy voor sensor-attributes: zware reeksen (presence hist/pred, series, inp_series)
    eruit, zodat het attribuut onder de 16 kB recorder-limiet blijft (mpc.json houdt alles)."""
    plan = dict(plan or {})
    pr = plan.get("presence")
    if isinstance(pr, dict):
        pr = dict(pr)
        pr.pop("hist", None)
        pr.pop("pred", None)
        plan["presence"] = pr
    plan.pop("series", None)
    plan.pop("inp_series", None)
    plan.pop("health", None)     # staat al los als 'health'-attribuut
    plan.pop("outlook", None)    # idem
    plan.pop("network", None)    # mpc.json has it; too large for an attribute
    en = plan.get("energy")
    if isinstance(en, dict):     # the 48 h flow history is timeline data for mpc.json
        plan["energy"] = {k: v for k, v in en.items() if k != "hist"}
    ex = plan.get("extras")
    if isinstance(ex, dict) and isinstance(ex.get("boiler"), dict) and isinstance(ex["boiler"].get("deadline"), dict):
        b = dict(ex["boiler"])            # the hot-water forecast series lives on sensor.mpc_heating_tapwater
        b["deadline"] = {k: v for k, v in b["deadline"].items() if k != "tank_pred"}
        plan["extras"] = dict(ex, boiler=b)
    lr = plan.get("learning")
    if isinstance(lr, dict):     # the learning log / planned variation are timeline data for mpc.json
        lr = {k: v for k, v in lr.items() if k not in ("log", "learn_hist")}
        if isinstance(lr.get("info"), dict):
            lr["info"] = {k: v for k, v in lr["info"].items() if k != "planned"}
        plan["learning"] = lr
    return plan


class MPCStatusSensor(CoordinatorEntity, SensorEntity):
    """Status of the HACS integration: shadow/active + diagnostic attributes."""

    _attr_has_entity_name = False          # keep the entity id predictable: sensor.mpc_heating_status
    _attr_name = "MPC heating status"
    _attr_icon = "mdi:brain"
    # grote diagnostiek-attributen niet in de recorder (16 kB-limiet, waarschuwing elke minuut);
    # de live state houdt ze wel, en mpc.json/live.json hebben de volledige data
    _unrecorded_attributes = frozenset({"plan", "battery", "live", "layout", "outlook", "health", "presence",
                                        "zones", "sensors", "wrote", "fit_result", "house_scan"})

    def __init__(self, coordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_status"
        self._attr_device_info = device_info(entry)

    @property
    def native_value(self) -> str:
        marker = self.hass.states.get("switch.mpc_heating_active")
        if marker is not None and marker.state == "on":
            return "active"
        return "shadow"

    @property
    def extra_state_attributes(self) -> dict:
        house = build_house(effective_config(self._entry))
        data = self.coordinator.data or {}
        plan = data.get("plan") or {}
        measured = plan.get("measured") or {}
        sensor_of = {u["id"]: u.get("sensor") for u in house.get("uncontrolled", [])}
        layout = [{"id": r["id"], "name": r["name"], "floor": r["floor"], "controlled": r["controlled"],
                   "temp": measured.get(r["name"]),
                   "entity": r.get("climate") or sensor_of.get(r["id"]),
                   "emitter_types": r.get("emitter_types") or []}
                  for r in house.get("rooms", [])]
        health = (plan.get("health") if isinstance(plan, dict) else None) or data.get("health")
        outlook = (plan.get("outlook") if isinstance(plan, dict) else None) or data.get("outlook")
        # split-unit airco's (rooms ticked hvac_split): configured units + live decision,
        # so the dashboard can show them without reading mpc.json
        split = None
        sex = plan.get("extras") if isinstance(plan, dict) else None
        units = [{"zone": r.get("id"), "climate": r.get("climate")}
                 for r in house.get("rooms", []) if "hvac_split" in (r.get("emitter_types") or [])]
        if units or (isinstance(sex, dict) and sex.get("split")):
            eng = getattr(self.coordinator, "engine", None)
            act = getattr(eng, "_act", {}) or {}
            split = dict(sex.get("split")) if isinstance(sex, dict) and sex.get("split") else {}
            split["units"] = units
            running = act.get("split_running") or {}
            swaps = act.get("split_swaps") or {}
            if isinstance(running, dict):
                split["running"] = any(bool(v) for v in running.values())
            else:
                split["running"] = bool(running)
            if isinstance(swaps, dict):
                split["swaps_today"] = sum(v for v in swaps.values() if isinstance(v, (int, float)) and not isinstance(v, bool))
            else:
                split["swaps_today"] = swaps
        plan = _slim_plan(plan)
        return {
            "split": split,
            "source": SOURCE_LABEL,
            "api": API_VERSION,
            "presence": plan.get("presence") if isinstance(plan, dict) else None,
            "marker_entity": "switch.mpc_heating_active",
            "marker_on": self.native_value == "active",
            "rooms": [z["name"] for z in house.get("zones", [])],
            "uncontrolled": [u["name"] for u in house.get("uncontrolled", [])],
            "layout": layout,
            "zones": data.get("zones", {}),
            "sensors": data.get("sensors", {}),
            "shadow": self.native_value == "shadow",
            "plan": plan,
            "fit_result": data.get("fit_result"),
            "wrote": data.get("wrote"),
            "live": data.get("live"),
            "health": health,
            "outlook": outlook,
            "battery": (data.get("plan") or {}).get("battery"),
            # safety rails from the last write: follow check, direction dwell, auto-off, shed loads
            "battery_rails": {k: (data.get("wrote") or {}).get(k) for k in
                              ("battery", "battery_follow", "battery_dwell", "battery_disabled", "shed", "shed_restored")},
            "house_scan": data.get("house_scan"),
        }


class MPCHfDataQuality(CoordinatorEntity, SensorEntity):
    """Datakwaliteit van de warmtestromen: heeft elke zone een temperatuurbron? (vervangt AppDaemon heat_flows)."""

    _attr_has_entity_name = False
    _attr_name = "hf_data_quality"          # -> sensor.hf_data_quality (zelfde id als de dashboard-leest)
    _attr_icon = "mdi:thermometer-check"

    def __init__(self, coordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_hf_data_quality"
        self.entity_id = "sensor.hf_data_quality"
        self._attr_device_info = device_info(entry)
        self._entry = entry

    @property
    def native_value(self):
        from moprecont import heatflows as hf_mod
        eng = self.coordinator.engine
        from moprecont.core import mpc_core as mc
        worst, attrs = hf_mod.data_quality(getattr(eng, "_temp_sources", None) or {}, eng._p, mc,
                                           eng.house.get("rooms", []))
        self._attr_extra_state_attributes = attrs
        return worst


class _MPCApplianceBase(CoordinatorEntity, SensorEntity):
    """Appliance learning mode (appliances.py); state from the engine, refreshed every cycle."""

    _attr_has_entity_name = False

    def __init__(self, coordinator, entry: ConfigEntry, oid: str, uid: str) -> None:
        super().__init__(coordinator)
        self.entity_id = f"sensor.{oid}"               # the id the dashboard reads
        self._attr_name = oid
        self._attr_unique_id = f"{entry.entry_id}_{uid}"
        self._attr_device_info = device_info(entry)

    def _payload(self):
        from moprecont import appliances as appl_mod
        eng = self.coordinator.engine
        st = eng._act.get("appl") or {}
        get = lambda e: (lambda x: x.state if x is not None else None)(self.coordinator.hass.states.get(e))
        return appl_mod.payload(st, appl_mod.links(st, get))


class MPCApplianceLinks(_MPCApplianceBase):
    """Accepted appliance-room links, live, plus the fan-band analysis."""

    _attr_icon = "mdi:link-variant"

    def __init__(self, coordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry, "mpc_appliance_links", "appliance_links")

    @property
    def native_value(self):
        _cs, _c, ls, lk = self._payload()
        self._attr_extra_state_attributes = lk
        return ls


class MPCApplianceCorrelations(_MPCApplianceBase):
    """Appliance-room correlations: proposals, accepted links, learning progress."""

    _attr_icon = "mdi:lightning-bolt-circle"

    def __init__(self, coordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator, entry, "mpc_appliance_correlations", "appliance_correlations")

    @property
    def native_value(self):
        cs, corr, _ls, _l = self._payload()
        self._attr_extra_state_attributes = corr
        return cs


class MPCHfLossSensor(CoordinatorEntity, SensorEntity):
    """Warmteverlies per zone (W) uit compute_hf — entity-id sensor.hf_loss_<zone> (huis-plaatje)."""

    _attr_has_entity_name = False
    _attr_icon = "mdi:heat-wave"
    _attr_native_unit_of_measurement = "W"

    def __init__(self, coordinator, entry: ConfigEntry, zone: str) -> None:
        super().__init__(coordinator)
        self._zone = zone
        self._attr_name = f"hf_loss_{zone}"
        self._attr_unique_id = f"{entry.entry_id}_hf_loss_{zone}"
        self._attr_device_info = device_info(entry)

    @property
    def native_value(self):
        hf = ((self.coordinator.data or {}).get("live") or {}).get("hf") or {}
        return (hf.get("per_zone") or {}).get(self._zone)


class MPCHfTotalSensor(CoordinatorEntity, SensorEntity):
    """Totaal warmteverlies/-winst (W) — sensor.hf_total_losses / sensor.hf_total_gains."""

    _attr_has_entity_name = False
    _attr_icon = "mdi:heat-wave"
    _attr_native_unit_of_measurement = "W"

    def __init__(self, coordinator, entry: ConfigEntry, name: str, key: str) -> None:
        super().__init__(coordinator)
        self._key = key
        self._attr_name = name
        self._attr_unique_id = f"{entry.entry_id}_{name}"
        self._attr_device_info = device_info(entry)

    @property
    def native_value(self):
        hf = ((self.coordinator.data or {}).get("live") or {}).get("hf") or {}
        return hf.get(self._key)


class MPCHfFlowSensor(CoordinatorEntity, SensorEntity):
    """Inter-room heat flow (W, prior UA x dT) for one neighbour pair; feeds the house-page pills."""

    _attr_has_entity_name = False
    _attr_device_class = "power"
    _attr_native_unit_of_measurement = "W"
    _attr_state_class = "measurement"
    _attr_icon = "mdi:swap-horizontal"

    def __init__(self, coordinator, entry: ConfigEntry, a: str, b: str) -> None:
        super().__init__(coordinator)
        self._entry = entry
        self._a, self._b = a, b
        self._attr_unique_id = f"{entry.entry_id}_hf_flow_{a}_{b}"
        self._attr_device_info = device_info(entry)
        self.entity_id = f"sensor.mpc_heating_hf_flow_{a}_{b}"
        self._attr_name = f"MPC heating hf flow {a} {b}"

    @property
    def native_value(self):
        hf = ((self.coordinator.data or {}).get("live") or {}).get("hf") or {}
        v = (hf.get("flows") or {}).get(f"{self._a}>{self._b}")
        return round(float(v), 1) if v is not None else None

    @property
    def extra_state_attributes(self) -> dict:
        return {"source": SOURCE_LABEL, "pair": f"{self._a}>{self._b}"}


class MPCPlanSensor(CoordinatorEntity, SensorEntity):
    """The shadow MPC plan: per-zone planned setpoints + energy/cost of the plan."""

    _attr_has_entity_name = False
    _attr_name = "MPC heating plan"
    _attr_icon = "mdi:chart-timeline-variant"
    _unrecorded_attributes = frozenset({"goals", "extras", "presence", "trust", "fit", "zones",
                                        "measured", "setpoints", "overrides", "model", "kpi",
                                        "no_reading", "no_pref", "network"})

    def __init__(self, coordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_plan"
        self._attr_device_info = device_info(entry)

    @property
    def native_value(self) -> str:
        data = self.coordinator.data or {}
        if data.get("waiting_for_entities"):
            return "waiting"
        plan = data.get("plan") or {}
        if plan.get("error"):
            return "error"
        if plan.get("fallback"):
            return "fallback"
        return "ok" if plan.get("optimised") else "baseline"

    @property
    def extra_state_attributes(self) -> dict:
        plan = _slim_plan((self.coordinator.data or {}).get("plan") or {})
        plan["source"] = SOURCE_LABEL
        return plan


class MPCHouseRestPower(CoordinatorEntity, SensorEntity):
    """The rest of the house (W): grid - battery + own solar - heat pump - car, measured each cycle.
    Point 'internal gains' at it instead of a hand-made template that also catches battery and car
    flows (sensor.mpc_heating_house_rest_power). Unavailable without a grid meter."""

    _attr_has_entity_name = False
    _attr_name = "MPC heating house rest power"
    _attr_icon = "mdi:home-lightning-bolt-outline"
    _attr_native_unit_of_measurement = "W"
    _attr_device_class = SensorDeviceClass.POWER
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_house_rest_power"
        self.entity_id = "sensor.mpc_heating_house_rest_power"      # the id the docs name
        self._attr_device_info = device_info(entry)

    def _hl(self):
        return (((self.coordinator.data or {}).get("plan") or {}).get("house_load") or {})

    @property
    def available(self) -> bool:
        return super().available and self._hl().get("now_w") is not None

    @property
    def native_value(self):
        return self._hl().get("now_w")

    @property
    def extra_state_attributes(self) -> dict:
        hl = self._hl()
        return {"house_w": hl.get("house_w"), "profile_used": hl.get("used")}


class MPCHeatPumpForecast(CoordinatorEntity, SensorEntity):
    """Planned electrical power of the heat pump (kW) with a ``forecast`` attribute of {time, value}:
    the format HAEO reads, so HAEO can take the heat pump as a known Load (companions.py)."""

    _attr_has_entity_name = False
    _attr_name = "MPC heating heat pump power forecast"
    _attr_icon = "mdi:heat-pump-outline"
    _attr_native_unit_of_measurement = "kW"
    _attr_device_class = "power"
    _attr_state_class = "measurement"
    _unrecorded_attributes = frozenset({"forecast"})

    def __init__(self, coordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self._entry = entry
        self.entity_id = "sensor.mpc_heating_heat_pump_power_forecast"
        self._attr_unique_id = f"{entry.entry_id}_hp_power_forecast"
        self._attr_device_info = device_info(entry)

    def _fc(self):
        from moprecont.companions import hp_forecast
        plan = (self.coordinator.data or {}).get("plan") or {}
        return hp_forecast(plan.get("series"))

    @property
    def native_value(self):
        return self._fc()[0]

    @property
    def extra_state_attributes(self) -> dict:
        return {"forecast": self._fc()[1], "source": SOURCE_LABEL}


class MPCPriceForecast(CoordinatorEntity, SensorEntity):
    """The buying or selling price HeatMind plans with (EUR/kWh), 7 days ahead: published day-ahead prices,
    then HeatMind's own prediction. ``forecast`` is a list of {time, value} in the format HAEO reads. Only
    for reading. Unavailable without a price sensor, or when that sensor is HAEO's own."""

    _attr_has_entity_name = False
    _attr_icon = "mdi:cash-clock"
    _attr_native_unit_of_measurement = "€/kWh"
    _unrecorded_attributes = frozenset({"forecast"})

    def __init__(self, coordinator, entry: ConfigEntry, kind: str) -> None:
        super().__init__(coordinator)
        self._kind = kind
        self._attr_name = f"MPC heating {kind} price forecast"
        self.entity_id = f"sensor.mpc_heating_{kind}_price_forecast"
        self._attr_unique_id = f"{entry.entry_id}_{kind}_price_forecast"
        self._attr_device_info = device_info(entry)

    def _series(self):
        pf = getattr(self.coordinator.engine, "price_forecasts", None) or {}
        return (pf.get("t") or [], pf.get(self._kind) or [])

    @property
    def available(self) -> bool:
        return super().available and bool(self._series()[1])

    @property
    def native_value(self):
        values = self._series()[1]
        return round(values[0], 4) if values else None

    @property
    def extra_state_attributes(self) -> dict:
        return {"forecast": step_forecast(*self._series()), "interpolation_mode": "previous", "source": SOURCE_LABEL}


class MPCHotWaterSensor(CoordinatorEntity, SensorEntity):
    """Hot water for the evening showers: state = expected tank temperature at 'ready by';
    attributes = the plan (preload, window, boost) and what was learned about the showers."""

    _attr_has_entity_name = False
    _attr_icon = "mdi:water-boiler"
    _attr_native_unit_of_measurement = "°C"
    _attr_device_class = "temperature"

    def __init__(self, coordinator, entry: ConfigEntry) -> None:
        super().__init__(coordinator)
        self.entity_id = ENT_DHW_STATUS
        self._attr_name = "Warm water om te douchen"
        self._attr_unique_id = f"{entry.entry_id}_tapwater"
        self._attr_device_info = device_info(entry)

    def _boiler(self):
        plan = (self.coordinator.data or {}).get("plan") or {}
        return ((plan.get("extras") or {}).get("boiler")) or {}

    @property
    def native_value(self):
        dl = self._boiler().get("deadline") or {}
        return dl.get("tank_at_ready")

    @property
    def extra_state_attributes(self) -> dict:
        b = self._boiler()
        dl = dict(b.get("deadline") or {})
        if dl.get("tank_pred"):
            dl["tank_pred"] = dl["tank_pred"][:64]
        return {"plan": dl or None, "showers": b.get("showers"), "boost": b.get("boost"),
                "tank": b.get("tank"), "setpoint": b.get("sp"), "reason": b.get("reason")}
