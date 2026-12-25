"""Number entities for the numeric goals and settings; the engine reads them live in run_cycle.

No device class on purpose: with one, Home Assistant lets the user show the number in another unit
(°F, W, minutes) and the state would change with it, while the engine reads the state in the unit below.
"""
from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from moprecont.house import build_house, effective_config

from .const import (CONF_PRESENCE_AWAY_HOURS, CONF_PRESENCE_AWAY_K, ENT_ANT_HOURS, ENT_AWAY_HOURS, ENT_AWAY_K,
                    ENT_BAND, ENT_BAT_RES_EV, ENT_BAT_RES_FLEX, ENT_BAT_SAFETY, ENT_BEZOEKERS, ENT_DHW_FLOOR, ENT_DHW_MAX,
                    ENT_DHW_MINUTES, ENT_DHW_SHOWERS, ENT_EV_MIN, ENT_EV_OPP, ENT_EV_OPP_PRICE, ENT_EV_TARGET,
                    ENT_FELT_WEIGHT, ENT_LEER_BUDGET, ENT_LEER_SCHAAL, ENT_NACHT_MIN, ENT_OFFSET, ENT_W_AIR,
                    ENT_W_CALM, ENT_W_COMFORT, ENT_W_PRICE, ENT_W_SUN, ZONE_PREF_PREFIX)
from .coordinator import HeatMindConfigEntry
from .devices import ev_configured
from .entity import HeatMindEntity

PARALLEL_UPDATES = 0        # a new value only changes this entity; nothing is sent to a device
CONF = EntityCategory.CONFIG


class _MPCNumber(HeatMindEntity, RestoreEntity, NumberEntity):
    _attr_mode = NumberMode.BOX

    def __init__(self, entry: HeatMindConfigEntry, entity_id: str, key: str, default: float, min_v: float,
                 max_v: float, step: float, unit: str | None, category: EntityCategory | None = CONF,
                 placeholders: dict[str, str] | None = None) -> None:
        super().__init__(entry, entity_id, key, placeholders=placeholders)
        self._attr_native_value = default
        self._attr_native_min_value = min_v
        self._attr_native_max_value = max_v
        self._attr_native_step = step
        if unit:
            self._attr_native_unit_of_measurement = unit
        self._attr_entity_category = category

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None:
            try:
                v = float(last.state)
                if self._attr_native_min_value <= v <= self._attr_native_max_value:
                    self._attr_native_value = v
            except (TypeError, ValueError):
                pass

    async def async_set_native_value(self, value: float) -> None:
        self._attr_native_value = value
        self.async_write_ha_state()


async def async_setup_entry(
    hass: HomeAssistant, entry: HeatMindConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """The numeric goals; the battery's and the EV's only when configured, one preference per zone."""
    cfg = effective_config(entry)
    boiler = (cfg.get("extras") or {}).get("boiler") or {}
    ents = [
        _MPCNumber(entry, ENT_OFFSET, "offset", 0.0, -2.0, 2.0, 0.5, "K", None),
        _MPCNumber(entry, ENT_BEZOEKERS, "visitors", 0.0, 0.0, 20.0, 1.0, None, None),
        _MPCNumber(entry, ENT_AWAY_K, "away_setback", float(cfg.get(CONF_PRESENCE_AWAY_K) or 2.0), 0.0, 10.0, 0.5, "K"),
        _MPCNumber(entry, ENT_AWAY_HOURS, "away_hours", float(cfg.get(CONF_PRESENCE_AWAY_HOURS) or 8.0), 0.5, 720.0, 0.5, "h"),
        _MPCNumber(entry, ENT_NACHT_MIN, "night_minimum", 18.0, 15.0, 22.0, 0.5, "°C"),
        _MPCNumber(entry, ENT_BAND, "comfort_band", 1.0, 0.0, 3.0, 0.25, "K"),
        _MPCNumber(entry, ENT_W_COMFORT, "weight_comfort", 6.0, 0.0, 20.0, 0.5, None),
        _MPCNumber(entry, ENT_W_AIR, "weight_air", 0.05, 0.0, 1.0, 0.05, None),
        _MPCNumber(entry, ENT_W_PRICE, "weight_price", 0.7, 0.0, 1.0, 0.05, None),
        _MPCNumber(entry, ENT_W_CALM, "weight_calm", 0.02, 0.0, 0.2, 0.01, None),
        _MPCNumber(entry, ENT_W_SUN, "weight_sun", 0.0, 0.0, 1.0, 0.05, None),
        _MPCNumber(entry, ENT_LEER_SCHAAL, "learning_amplitude", 0.25, 0.0, 1.0, 0.05, None),
        _MPCNumber(entry, ENT_LEER_BUDGET, "learning_budget", 0.15, 0.0, 2.0, 0.05, "€"),
        # hot water ready for the evening showers: 0 = learn it from the measured showers
        _MPCNumber(entry, ENT_DHW_SHOWERS, "showers", 0.0, 0.0, 12.0, 1.0, None),
        _MPCNumber(entry, ENT_DHW_MINUTES, "shower_minutes", 0.0, 0.0, 40.0, 1.0, "min"),
        _MPCNumber(entry, ENT_DHW_MAX, "hot_water_max", float(boiler.get("max") or 60.0), 45.0, 75.0, 1.0, "°C"),
        _MPCNumber(entry, ENT_DHW_FLOOR, "hot_water_lukewarm", 42.0, 35.0, 50.0, 0.5, "°C"),
        # comfort as felt: 0 = air temperature only, 1 = cold walls/windows and humidity count fully
        _MPCNumber(entry, ENT_FELT_WEIGHT, "felt_weight", 0.0, 0.0, 1.0, 0.1, None),
        # how long before it comes the plan reacts to cold, heat and expensive days in the 7-day outlook
        _MPCNumber(entry, ENT_ANT_HOURS, "anticipation_hours", 120.0, 0.0, 120.0, 6.0, "h"),
    ]
    if float(cfg.get("battery_capacity_kwh") or 0) > 0:
        ents += [
            _MPCNumber(entry, ENT_BAT_SAFETY, "battery_safety", float(cfg.get("battery_safety_pct") or 20.0),
                       0.0, 100.0, 5.0, "%"),
            _MPCNumber(entry, ENT_BAT_RES_EV, "battery_reserve_ev", 0.0, 0.0, 100.0, 0.5, "kWh"),
            _MPCNumber(entry, ENT_BAT_RES_FLEX, "battery_reserve_flex", 0.0, 0.0, 100.0, 0.5, "kWh"),
            # 0 = only own solar, 0.5 = also charge cheap from the grid, 1 = also sell back
            _MPCNumber(entry, "number.mpc_heating_battery_trading", "battery_trading", 0.5, 0.0, 1.0, 0.05, None),
            # >0: the safety target is this many hours of the house's use (heat, hot water) instead of a %
            _MPCNumber(entry, "number.mpc_heating_battery_backup_hours", "battery_backup_hours", 0.0, 0.0, 72.0, 1.0, "h"),
        ]
    if ev_configured(entry):
        ents += [
            _MPCNumber(entry, ENT_EV_TARGET, "ev_target", 90.0, 20.0, 100.0, 5.0, "%"),
            _MPCNumber(entry, ENT_EV_MIN, "ev_minimum", 30.0, 0.0, 100.0, 5.0, "%"),
            _MPCNumber(entry, ENT_EV_OPP, "ev_opportunistic", 70.0, 0.0, 100.0, 5.0, "%"),
            _MPCNumber(entry, ENT_EV_OPP_PRICE, "ev_cheap_price", 0.16, -0.5, 1.0, 0.01, "€/kWh"),
        ]
    # 0 = no fixed preference: the zone follows its week pattern ("Volg weekpatroon" sets 0)
    ents += [_MPCNumber(entry, f"{ZONE_PREF_PREFIX}{z['id']}", "room_preference", 0.0, 0.0, 25.0, 0.5, "°C", None,
                        {"room": z["name"]}) for z in build_house(cfg).get("zones", [])]
    async_add_entities(ents)
