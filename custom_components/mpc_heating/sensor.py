"""Sensors: status, plan, forecasts and the heat balance, for Lovelace and other integrations.

``sensor.mpc_heating_status`` carries the coordinator snapshot (zones, sensors, rooms) plus the marker
state as attributes; its state is "shadow" while the marker switch is off and "active" while it is on.
A sensor whose value cannot be computed (a source is gone, no plan yet) is unavailable, not frozen.
"""
from datetime import datetime, timezone
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import EntityCategory, UnitOfPower, UnitOfTemperature
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_state_change_event

from moprecont import appliances as appl_mod
from moprecont import heatflows as hf_mod
from moprecont.companions import hp_forecast
from moprecont.core import mpc_core as mc
from moprecont.house import build_house, effective_config

from .actuators import MARKER
from .const import API_VERSION, ENT_DHW_STATUS, SOURCE_LABEL
from .coordinator import HeatMindConfigEntry, MPCCoordinator
from .entity import HeatMindCoordinatorEntity

PARALLEL_UPDATES = 0        # the coordinator does all the reading


async def async_setup_entry(
    hass: HomeAssistant, entry: HeatMindConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """The sensors of this config entry, with a heat loss per room and a heat flow per pair of rooms."""
    coordinator = entry.runtime_data
    cfg = effective_config(entry)
    rooms = build_house(cfg).get("rooms", [])
    names = {r["id"]: r["name"] for r in rooms}
    ents: list[SensorEntity] = [
        MPCStatusSensor(coordinator, entry), MPCPlanSensor(coordinator, entry),
        MPCHfDataQuality(coordinator, entry), MPCApplianceLinks(coordinator, entry),
        MPCApplianceCorrelations(coordinator, entry),
        MPCHfTotalSensor(coordinator, entry, "losses"), MPCHfTotalSensor(coordinator, entry, "gains"),
        MPCHeatPumpForecast(coordinator, entry), MPCHouseRestPower(coordinator, entry),
        MPCPriceForecast(coordinator, entry, "buy"), MPCPriceForecast(coordinator, entry, "sell")]
    bcfg = (cfg.get("extras") or {}).get("boiler") or {}
    if bcfg.get("entity") and bcfg.get("tank"):
        ents.append(MPCHotWaterSensor(coordinator, entry))
    ents += [MPCHfLossSensor(coordinator, entry, r["id"], r["name"]) for r in rooms]
    pairs = sorted({tuple(sorted((r["id"], n))) for r in rooms for n in r.get("neighbours") or [] if n != r["id"]})
    ents += [MPCHfFlowSensor(coordinator, entry, a, b, names) for a, b in pairs]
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


OUTLOOK_SERIES = ("P", "load", "cop", "T_o", "pv", "price", "zones")


def _slim_outlook(outlook):
    """The outlook without its hourly series: the pages read those from mpc.json, and this sensor changes every minute."""
    if not isinstance(outlook, dict):
        return outlook
    out = {k: v for k, v in outlook.items() if k not in OUTLOOK_SERIES}
    if isinstance(out.get("battery"), dict):
        out["battery"] = {k: v for k, v in out["battery"].items() if not (isinstance(v, (list, tuple)) and len(v) > 12)}
    return out


class _HeatMindSensor(HeatMindCoordinatorEntity, SensorEntity):
    """A sensor on the coordinator. ``_needs_value``: without a value it is unavailable (its source is
    gone or there is no plan), so a dashboard or automation never mistakes it for a measurement."""

    _needs_value = False

    @property
    def available(self) -> bool:
        return super().available and (not self._needs_value or self.native_value is not None)

    @property
    def _plan(self) -> dict[str, Any]:
        return (self.coordinator.data or {}).get("plan") or {}


class MPCStatusSensor(_HeatMindSensor):
    """Status of the integration: shadow/active + diagnostic attributes."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["shadow", "active"]
    # grote diagnostiek-attributen niet in de recorder (16 kB-limiet, waarschuwing elke minuut);
    # de live state houdt ze wel, en mpc.json/live.json hebben de volledige data
    _unrecorded_attributes = frozenset({"plan", "battery", "live", "layout", "outlook", "health", "presence",
                                        "zones", "sensors", "wrote", "fit_result", "house_scan"})

    def __init__(self, coordinator: MPCCoordinator, entry: HeatMindConfigEntry) -> None:
        super().__init__(coordinator, entry, "sensor.mpc_heating_status", "status", unique="status")

    async def async_added_to_hass(self) -> None:
        """Follow the marker switch, so the status changes at once and not at the next live tick."""
        await super().async_added_to_hass()

        @callback
        def _marker_changed(_event: Event) -> None:
            self.async_write_ha_state()

        self.async_on_remove(async_track_state_change_event(self.hass, [MARKER], _marker_changed))

    @property
    def native_value(self) -> str:
        marker = self.hass.states.get(MARKER)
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
        plan.pop("battery", None)        # it has its own attribute here
        return {
            "split": split,
            "source": SOURCE_LABEL,
            "api": API_VERSION,
            "presence": plan.get("presence") if isinstance(plan, dict) else None,
            "marker_entity": MARKER,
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
            "outlook": _slim_outlook(outlook),
            "battery": (data.get("plan") or {}).get("battery"),
            # safety rails from the last write: follow check, direction dwell, auto-off, shed loads
            "battery_rails": {k: (data.get("wrote") or {}).get(k) for k in
                              ("battery", "battery_follow", "battery_dwell", "battery_disabled", "battery_resent",
                               "shed", "shed_restored")},
            "house_scan": data.get("house_scan"),
        }


class MPCHfDataQuality(_HeatMindSensor):
    """Datakwaliteit van de warmtestromen: heeft elke zone een temperatuurbron?"""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: MPCCoordinator, entry: HeatMindConfigEntry) -> None:
        super().__init__(coordinator, entry, "sensor.hf_data_quality", "heat_flow_data_quality")

    @property
    def native_value(self) -> str:
        eng = self.coordinator.engine
        worst, attrs = hf_mod.data_quality(getattr(eng, "_temp_sources", None) or {}, eng._p, mc,
                                           eng.house.get("rooms", []))
        self._attr_extra_state_attributes = attrs
        return worst


class _MPCApplianceBase(_HeatMindSensor):
    """Appliance learning mode (appliances.py); state from the engine, refreshed every cycle."""

    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def _payload(self) -> tuple:
        st = self.coordinator.engine._act.get("appl") or {}

        def get(entity_id: str) -> str | None:
            state = self.coordinator.hass.states.get(entity_id)
            return state.state if state is not None else None
        return appl_mod.payload(st, appl_mod.links(st, get))


class MPCApplianceLinks(_MPCApplianceBase):
    """Accepted appliance-room links, live, plus the fan-band analysis."""

    def __init__(self, coordinator: MPCCoordinator, entry: HeatMindConfigEntry) -> None:
        super().__init__(coordinator, entry, "sensor.mpc_appliance_links", "appliance_links", unique="appliance_links")

    @property
    def native_value(self) -> Any:
        _cs, _c, ls, lk = self._payload()
        self._attr_extra_state_attributes = lk
        return ls


class MPCApplianceCorrelations(_MPCApplianceBase):
    """Appliance-room correlations: proposals, accepted links, learning progress."""

    def __init__(self, coordinator: MPCCoordinator, entry: HeatMindConfigEntry) -> None:
        super().__init__(coordinator, entry, "sensor.mpc_appliance_correlations", "appliance_correlations",
                         unique="appliance_correlations")

    @property
    def native_value(self) -> Any:
        cs, corr, _ls, _l = self._payload()
        self._attr_extra_state_attributes = corr
        return cs


class _HeatFlowBase(_HeatMindSensor):
    """A part of the live heat balance (W); unavailable while the balance cannot be computed."""

    _needs_value = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_device_class = SensorDeviceClass.POWER
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfPower.WATT

    @property
    def _hf(self) -> dict[str, Any]:
        return ((self.coordinator.data or {}).get("live") or {}).get("hf") or {}


class MPCHfLossSensor(_HeatFlowBase):
    """Warmteverlies per zone (W) uit compute_hf — sensor.hf_loss_<zone>. One per room, updated every
    minute and also on the house page, so off by default in a new installation."""

    _attr_entity_registry_enabled_default = False

    def __init__(self, coordinator: MPCCoordinator, entry: HeatMindConfigEntry, zone: str, name: str) -> None:
        super().__init__(coordinator, entry, f"sensor.hf_loss_{zone}", "room_heat_loss", placeholders={"room": name})
        self._zone = zone

    @property
    def native_value(self) -> float | None:
        return (self._hf.get("per_zone") or {}).get(self._zone)


class MPCHfTotalSensor(_HeatFlowBase):
    """Totaal warmteverlies/-winst (W) — sensor.hf_total_losses / sensor.hf_total_gains."""

    def __init__(self, coordinator: MPCCoordinator, entry: HeatMindConfigEntry, key: str) -> None:
        super().__init__(coordinator, entry, f"sensor.hf_total_{key}", f"total_heat_{key}")
        self._key = key

    @property
    def native_value(self) -> float | None:
        return self._hf.get(self._key)


class MPCHfFlowSensor(_HeatFlowBase):
    """Inter-room heat flow (W, UA x dT) for one pair of rooms; feeds the house-page pills. Positive =
    from the first to the second room of the entity id."""

    def __init__(self, coordinator: MPCCoordinator, entry: HeatMindConfigEntry, a: str, b: str,
                 names: dict[str, str]) -> None:
        super().__init__(coordinator, entry, f"sensor.mpc_heating_hf_flow_{a}_{b}", "heat_flow", unique=f"hf_flow_{a}_{b}",
                         placeholders={"from_room": names[a], "to_room": names[b]})
        self._a, self._b = a, b

    @property
    def native_value(self) -> float | None:
        flows = self._hf.get("flows") or {}
        if (v := flows.get(f"{self._a}>{self._b}")) is not None:
            return round(float(v), 1)
        # the model lists a pair in its own room order: the same flow, seen from the other room
        v = flows.get(f"{self._b}>{self._a}")
        return round(-float(v), 1) if v is not None else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"source": SOURCE_LABEL, "pair": f"{self._a}>{self._b}"}


class MPCPlanSensor(_HeatMindSensor):
    """The plan: per-zone planned setpoints + energy/cost of the plan."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["ok", "baseline", "fallback", "waiting", "error"]
    _unrecorded_attributes = frozenset({"goals", "extras", "presence", "trust", "fit", "zones",
                                        "measured", "setpoints", "overrides", "model", "kpi",
                                        "no_reading", "no_pref", "network"})

    def __init__(self, coordinator: MPCCoordinator, entry: HeatMindConfigEntry) -> None:
        super().__init__(coordinator, entry, "sensor.mpc_heating_plan", "plan", unique="plan")

    @property
    def native_value(self) -> str:
        if (self.coordinator.data or {}).get("waiting_for_entities"):
            return "waiting"
        plan = self._plan
        if plan.get("error"):
            return "error"
        if plan.get("fallback"):
            return "fallback"
        return "ok" if plan.get("optimised") else "baseline"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        plan = _slim_plan(self._plan)
        plan["source"] = SOURCE_LABEL
        return plan


class MPCHouseRestPower(_HeatMindSensor):
    """The rest of the house (W): grid - battery + own solar - heat pump - car, measured each cycle.
    Point 'internal gains' at it instead of a hand-made template that also catches battery and car
    flows (sensor.mpc_heating_house_rest_power). Unavailable without a grid meter."""

    _needs_value = True
    _attr_native_unit_of_measurement = UnitOfPower.WATT
    _attr_device_class = SensorDeviceClass.POWER
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator: MPCCoordinator, entry: HeatMindConfigEntry) -> None:
        super().__init__(coordinator, entry, "sensor.mpc_heating_house_rest_power", "house_rest_power",
                         unique="house_rest_power")

    @property
    def native_value(self) -> float | None:
        return (self._plan.get("house_load") or {}).get("now_w")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        hl = self._plan.get("house_load") or {}
        return {"house_w": hl.get("house_w"), "profile_used": hl.get("used")}


class MPCHeatPumpForecast(_HeatMindSensor):
    """Planned electrical power of the heat pump (kW) with a ``forecast`` attribute of {time, value}:
    the format HAEO reads, so HAEO can take the heat pump as a known Load (companions.py)."""

    _needs_value = True
    _attr_native_unit_of_measurement = UnitOfPower.KILO_WATT
    _attr_device_class = SensorDeviceClass.POWER
    _attr_state_class = SensorStateClass.MEASUREMENT
    _unrecorded_attributes = frozenset({"forecast"})

    def __init__(self, coordinator: MPCCoordinator, entry: HeatMindConfigEntry) -> None:
        super().__init__(coordinator, entry, "sensor.mpc_heating_heat_pump_power_forecast", "heat_pump_power_forecast",
                         unique="hp_power_forecast")

    @property
    def native_value(self) -> float | None:
        return hp_forecast(self._plan.get("series"))[0]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"forecast": hp_forecast(self._plan.get("series"))[1], "source": SOURCE_LABEL}


class MPCPriceForecast(_HeatMindSensor):
    """The buying or selling price HeatMind plans with (EUR/kWh), 7 days ahead: published day-ahead prices,
    then HeatMind's own prediction. ``forecast`` is a list of {time, value} in the format HAEO reads. Only
    for reading. Unavailable without a price sensor, or when that sensor is HAEO's own."""

    _needs_value = True
    _attr_native_unit_of_measurement = "€/kWh"
    _unrecorded_attributes = frozenset({"forecast"})

    def __init__(self, coordinator: MPCCoordinator, entry: HeatMindConfigEntry, kind: str) -> None:
        super().__init__(coordinator, entry, f"sensor.mpc_heating_{kind}_price_forecast", f"{kind}_price_forecast",
                         unique=f"{kind}_price_forecast")
        self._kind = kind

    def _series(self) -> tuple[list, list]:
        pf = getattr(self.coordinator.engine, "price_forecasts", None) or {}
        return (pf.get("t") or [], pf.get(self._kind) or [])

    @property
    def native_value(self) -> float | None:
        values = self._series()[1]
        return round(values[0], 4) if values else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"forecast": step_forecast(*self._series()), "interpolation_mode": "previous", "source": SOURCE_LABEL}


class MPCHotWaterSensor(_HeatMindSensor):
    """Hot water for the evening showers: state = expected tank temperature at 'ready by'; attributes =
    the plan (preload, window, boost) and what was learned about the showers. Unavailable while the tank
    sensor gives no temperature."""

    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_device_class = SensorDeviceClass.TEMPERATURE

    def __init__(self, coordinator: MPCCoordinator, entry: HeatMindConfigEntry) -> None:
        super().__init__(coordinator, entry, ENT_DHW_STATUS, "hot_water", unique="tapwater")

    @property
    def _boiler(self) -> dict[str, Any]:
        return (self._plan.get("extras") or {}).get("boiler") or {}

    @property
    def available(self) -> bool:
        return super().available and self._boiler.get("tank") is not None

    @property
    def native_value(self) -> float | None:
        return (self._boiler.get("deadline") or {}).get("tank_at_ready")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        b = self._boiler
        dl = dict(b.get("deadline") or {})
        if dl.get("tank_pred"):
            dl["tank_pred"] = dl["tank_pred"][:64]
        return {"plan": dl or None, "showers": b.get("showers"), "boost": b.get("boost"),
                "tank": b.get("tank"), "setpoint": b.get("sp"), "reason": b.get("reason")}
