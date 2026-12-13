"""Number-entities voor de numerieke controls (huis-offset, bezoekers, per-zone voorkeur,
away_k, away_hours). Onderdeel van het mpc_heating-device; de engine leest ze live.
"""
from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .entity import device_info
from .const import ENT_FELT_WEIGHT
from .const import ENT_BAT_SAFETY, ENT_BAT_RES_EV, ENT_BAT_RES_FLEX, ENT_EV_MIN, ENT_EV_OPP, ENT_EV_OPP_PRICE, ENT_EV_TARGET
from .const import (DOMAIN, ENT_AWAY_HOURS, ENT_AWAY_K, ENT_BAND, ENT_BEZOEKERS, ENT_DHW_FLOOR, ENT_DHW_MAX,
                    ENT_DHW_MINUTES, ENT_DHW_SHOWERS, ENT_LEER_BUDGET, ENT_LEER_SCHAAL, ENT_NACHT_MIN,
                    ENT_OFFSET, ENT_W_AIR, ENT_W_CALM, ENT_W_COMFORT, ENT_W_PRICE, ENT_W_SUN, ZONE_PREF_PREFIX,
                    CONF_PRESENCE_AWAY_HOURS, CONF_PRESENCE_AWAY_K)
from moprecont.house import build_house, effective_config


class _MPCNumber(RestoreEntity, NumberEntity):
    _attr_has_entity_name = False
    _attr_mode = NumberMode.BOX

    def __init__(self, entry, entity_id, name, default, min_v, max_v, step, unit, icon):
        self._entry = entry
        self._attr_unique_id = f"{entry.entry_id}_{entity_id.split('.', 1)[1]}"
        self._attr_device_info = device_info(entry)
        self.entity_id = entity_id
        self._attr_name = name
        self._attr_native_value = default
        self._attr_native_min_value = min_v
        self._attr_native_max_value = max_v
        self._attr_native_step = step
        if unit:
            self._attr_native_unit_of_measurement = unit
        self._attr_icon = icon

    async def async_added_to_hass(self):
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
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    cfg = effective_config(entry)
    house = build_house(cfg)
    ents = [
        _MPCNumber(entry, ENT_OFFSET, "Warmer/koeler (hele huis)", 0.0, -2.0, 2.0, 0.5, "K", "mdi:thermometer-chevron-up"),
        _MPCNumber(entry, ENT_BEZOEKERS, "Bezoekers", 0.0, 0.0, 20.0, 1.0, None, "mdi:account-multiple"),
        _MPCNumber(entry, ENT_AWAY_K, "Verlaging bij afwezigheid", float(cfg.get(CONF_PRESENCE_AWAY_K) or 2.0), 0.0, 10.0, 0.5, "K", "mdi:home-export-outline"),
        _MPCNumber(entry, ENT_AWAY_HOURS, "Duur 'ik ben weg'", float(cfg.get(CONF_PRESENCE_AWAY_HOURS) or 8.0), 0.5, 720.0, 0.5, "h", "mdi:clock-outline"),
        _MPCNumber(entry, ENT_NACHT_MIN, "Nacht niet kouder dan", 18.0, 15.0, 22.0, 0.5, "°C", "mdi:thermometer-low"),
        _MPCNumber(entry, ENT_BAND, "Comfortband (Eigen profiel)", 1.0, 0.0, 3.0, 0.25, "K", "mdi:arrow-expand-vertical"),
        _MPCNumber(entry, ENT_W_COMFORT, "Gewicht comfort (Eigen)", 6.0, 0.0, 20.0, 0.5, None, "mdi:weight"),
        _MPCNumber(entry, ENT_W_AIR, "Gewicht luchtkwaliteit (Eigen)", 0.05, 0.0, 1.0, 0.05, None, "mdi:air-filter"),
        _MPCNumber(entry, ENT_W_PRICE, "Gewicht prijs (Eigen)", 0.7, 0.0, 1.0, 0.05, None, "mdi:currency-eur"),
        _MPCNumber(entry, ENT_W_CALM, "Gewicht rust (Eigen)", 0.02, 0.0, 0.2, 0.01, None, "mdi:power-sleep"),
        _MPCNumber(entry, ENT_W_SUN, "Eigen zon benutten (Eigen)", 0.0, 0.0, 1.0, 0.05, None, "mdi:white-balance-sunny"),
        _MPCNumber(entry, ENT_LEER_SCHAAL, "Autoleermodus amplitude", 0.25, 0.0, 1.0, 0.05, None, "mdi:sine-wave"),
        _MPCNumber(entry, ENT_LEER_BUDGET, "Autoleermodus dagbudget", 0.15, 0.0, 2.0, 0.05, "€", "mdi:cash"),
        # hot water ready for the evening showers: 0 = learn it from the measured showers
        _MPCNumber(entry, ENT_DHW_SHOWERS, "Douches per avond (0 = leren)", 0.0, 0.0, 12.0, 1.0, None, "mdi:shower"),
        _MPCNumber(entry, ENT_DHW_MINUTES, "Minuten per douche (0 = leren)", 0.0, 0.0, 40.0, 1.0, "min", "mdi:timer-outline"),
        _MPCNumber(entry, ENT_DHW_MAX, "Boiler maximaal", float(((cfg.get("extras") or {}).get("boiler") or {}).get("max") or 60.0),
                   45.0, 75.0, 1.0, "°C", "mdi:thermometer-high"),
        _MPCNumber(entry, ENT_DHW_FLOOR, "Douchen lauw onder", 42.0, 35.0, 50.0, 0.5, "°C", "mdi:thermometer-water"),
    ]
    if float(cfg.get("battery_capacity_kwh") or 0) > 0:
        ents += [
            _MPCNumber(entry, ENT_BAT_SAFETY, "Battery safety target", float(cfg.get("battery_safety_pct") or 20.0),
                       0.0, 100.0, 5.0, "%", "mdi:battery-lock"),
            _MPCNumber(entry, ENT_BAT_RES_EV, "Battery reserve for the EV", 0.0, 0.0, 100.0, 0.5, "kWh", "mdi:car-electric"),
            _MPCNumber(entry, ENT_BAT_RES_FLEX, "Battery reserve for flexible loads", 0.0, 0.0, 100.0, 0.5, "kWh", "mdi:washing-machine"),
            # >0: the safety target is this many hours of the house's use (heat, hot water) instead of a %
            # 0 = only own solar, 0.5 = also charge cheap from the grid, 1 = also sell back
            _MPCNumber(entry, "number.mpc_heating_battery_trading", "Battery trading", 0.5, 0.0, 1.0, 0.05, None, "mdi:swap-horizontal"),
            _MPCNumber(entry, "number.mpc_heating_battery_backup_hours", "Battery backup hours", 0.0, 0.0, 72.0, 1.0, "h", "mdi:home-lightning-bolt"),
        ]
    # comfort as felt: 0 = air temperature only, 1 = cold walls/windows and humidity count fully
    ents.append(_MPCNumber(entry, ENT_FELT_WEIGHT, "Felt comfort weight", 0.0, 0.0, 1.0, 0.1, None, "mdi:account-heart"))
    from .devices import ev_configured
    if ev_configured(entry):
        ents += [
            _MPCNumber(entry, ENT_EV_TARGET, "EV charge target", 90.0, 20.0, 100.0, 5.0, "%", "mdi:battery-charging-90"),
            _MPCNumber(entry, ENT_EV_MIN, "EV minimum charge (charge at once below)", 30.0, 0.0, 100.0, 5.0, "%", "mdi:battery-alert"),
            _MPCNumber(entry, ENT_EV_OPP, "EV charge in cheap quarters up to", 70.0, 0.0, 100.0, 5.0, "%", "mdi:battery-plus"),
            _MPCNumber(entry, ENT_EV_OPP_PRICE, "EV cheap price", 0.16, -0.5, 1.0, 0.01, "€/kWh", "mdi:cash-minus"),
        ]
    for z in house.get("zones", []):
        # 0 = no fixed preference: the zone follows its week pattern ("Volg weekpatroon" sets 0)
        ents.append(_MPCNumber(entry, f"{ZONE_PREF_PREFIX}{z['id']}", f"Voorkeur {z['name']}", 0.0,
                               0.0, 25.0, 0.5, "°C", "mdi:thermometer-lines"))
    async_add_entities(ents)
