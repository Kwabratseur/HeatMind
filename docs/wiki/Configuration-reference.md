# Configuration reference (HACS integration)

> Looking for what a field means? See [All settings](Settings.md). This page is about the keys behind
> the fields, the health levels and the JSON block. Switches and sliders: [Entities](Entities.md).

All configuration lives in the **config entry** (wizard) and **options flow** of
`mpc_heating` — there is no `apps.yaml` anymore. Entity choices are validated by the Health
checks (`sensor.mpc_heating_status` attributes); a missing critical entity shows up as
`entities: fail` with the role and entity name.

## Wizard / options flow steps

| Step | Contents |
|---|---|
| name | instance name |
| rooms | per room: name, floor, controlled, `climate` entity, temperature sensor, emitter types; then collapsible sections: **Devices in this room** (blinds = `cover` entities, humidity sensor), **Airco split unit** (`split_cap_w`, `split_eer`, only with Hvac split), **Layout and use** (neighbours, passive radiator, shower room), **Starting values** (learned later). Blinds are picked per room; the engine's blinds block (`extras.blinds`) follows the first room with covers and keeps its tuning; an older house-level cover moves into its room the first time the options open |
| the building | dwelling type, year, `roof`, attic sensor, `plant_room`; folded away: `floor_area` (m²), `h_reference`, `wall_rc`, `roof_rc`, `floor_rc` (m²K/W), `window_u` (W/m²K), floor envelope, calibration factor |
| heating and hot water | `heat_source` (monoblock / split / ventilation heat pump / gas boiler / electric / district) and `dhw_source` (same / heat pump / electric / gas boiler / district). The form after it asks what fits: `hp_power`, `hp_capacity_kw`, `hp_compressor`, `hp_running_w`, and ≥ 1.55 for a boiler or district heat `source_meter` (counter or rate; the unit of the sensor decides), `source_level` (%), `source_on`, `source_max_kw`, `boiler_eta`, `gas_kwh_m3`; the supply temperature, setpoint and baseline, `master`, `cv_flow`, `wake_entity`; the tank, tap-water signal and water meter; **heat storage**: `storage_volume_l` (buffer + pipes + emitters, litres), `storage_kind`, `storage_sensor`, `collector_m2` |
| energy | `price` (+ `price_fallback`); ≥ 1.55 the fuel: `price_gas` (a sensor per m³, GJ or kWh), `fuel_price` (fixed amount per m³ or GJ) or `price_gas_ratio` (part of the electricity price); `grid_power` (+ = import; tells solar from grid charging, ≥ 1.32; ≥ 1.33 a **list**: one sensor per tariff (T1/T2) is summed, kW is scaled to W), `grid_export` (≥ 1.33, list, subtracted — for meters that report export separately), `feed_in_entity`: dynamic sell price (sensor/number with forecast attributes like the buy price; overrides `feed_in_price`); `feed_in_price` when there is no sensor (`export_price` of older versions is read as this), `pv_policy`; Solcast; `main_fuse_a` / `main_phases`; battery charge entity and capacity; `internal_gains` |
| energy → compare (≥ 1.33, read-only) | `compare_battery_soc` (HAEO battery charge sensor with a `forecast` attribute), `compare_load` (one or more HAFO load forecasts, summed), `compare_cost` (HAEO expected cost). Shown next to HeatMind's own plan on the Electricity page; nothing is controlled |
| weather and ventilation | `t_out` (+ `t_out_fallback`), `weather`, `solar_gain`, `ventilation` |
| presence | `presence` (list), `presence_override` (a switch that also counts as somebody home), `presence_away_k`, `presence_away_hours`, `presence_predict`, **`holiday_calendar`** (≥ 1.27.2: a `calendar` entity whose event "now" counts as away) |
| power failure and storm (≥ 1.31) | `backup_shed` (switches turned off during a power cut and back on after, ≥ 1.32), `storm_warning` / `storm_wind_kmh` (raise the battery's safety target before a storm, ≥ 1.32), `grid_status` (binary_sensor/sensor/switch that shows the grid), `grid_down_state` (its state while down, default `off`), `backup_setpoint` (room temperature on backup, default 18 °C), `grid_doubt_w` (≥ 1.34, default 150 W: "down" while the grid meter still imports this much is **not** a power cut — an inverter in island mode no longer drops the rooms to the backup temperature), `notify_entity` (≥ 1.34: optional `notify.*` target for a message when an incident stays open for an hour — see [Incidents](Incidents.md)) |
| extras | one JSON dict with actuator blocks (see below) |
| devices → home battery (≥ 1.31) | `power` (number, W; `charge_positive` sign), `min_soc` (number, %), `grid_charge` (switch), `max_w` / `max_discharge_w` (AC inverter charge/discharge limits in W), `eta` (one-way AC/DC efficiency per direction), `wear_eur_kwh`, `grid_cap_w` (peak shaving, 0 = off); ≥ 1.32: `actual` (measured battery power: HeatMind turns *Battery control* off with a notification when the battery does not follow for 3 cycles), `temp` (cold battery = less power), `ev_from_battery`, `taper_pct`; no charge↔discharge flip within 10 minutes; ≥ 1.35: `margin` (forecast margin 0..1, default 0.5 — extra floor for the next 3 h of forecast uncertainty) and `export_limit` / `export_limit_on` / `export_limit_off` (inverter export-limit number or zero-export switch, capped while the sell price is negative); ≥ 1.37: the time-slot fields `tou_soc`, `tou_charge`, `charge_current`, `volt`; ≥ 1.38: `driver` (`auto` / `power` / `slots` / `reserve` — *how the battery takes commands*, see [Battery & EV (level 5)](Battery-and-EV.md)), `tou_time` + `tou_count` (plan all slots of the day from slot 1's start time) and `reserve` (Powerwall/Enphase backup reserve %); ≥ 1.43: `peak_shaving` (switch, off while selling and on otherwise, so Deye Grid Peak Shaving does not block export) |

## Health roles (sensor keys)

| Role | Config key | Level | Critical |
|---|---|---|---|
| Outdoor temperature | `t_out` (+ `t_out_fallback`) | 0 | yes |
| Weather forecast (hourly) | `weather` | 4 | no |
| What tells the heat: electric power, or the meter, level or burner of a boiler | `hp_power`, `source_meter`, `source_level`, `source_on` | 1 | no |
| Heat the source delivers now | `hp_capacity_kw` | 3 | yes |
| Supply (outlet) temperature | `hp_outlet` | 3 | yes |
| Compressor frequency | `hp_compressor` | 3 | no (≥ 1.33: optional — without it the heat pump counts as running above `hp_running_w` electric power, default 300 W) |
| Supply setpoint (write) | `supply_setpoint` | 3 | no |
| Supply baseline (weather curve) | `supply_baseline` | — | no |
| Tapwater signal | `dhw` (binary sensor) / boiler tank | 3 | no; on while the heat pump warms the tank. Some heat pumps report it the other way round: with a tank and an outlet temperature HeatMind notices that after a few runs and turns it round itself. Those two temperatures also go before the signal: one that is on while the heat pump stands still does no harm |
| Attic temperature | `house.attic` | — | no |
| Ventilation rate | `ventilation` | 4 | no |
| Solar gain now | `solar_gain` / `solcast_now` | 4 | no |
| Internal gains | `internal_gains` (list) | 4 | no |
| Price (with forecast) | `price` (+ `price_fallback`) | 4 | no |
| Solcast day sensors | `solcast_days` (today/tomorrow feed the plan; day 3–7 feed the 7-day outlook) | — | no |
| Master thermostat (release guard) | `master` | — | no |
| Home battery | `battery_soc` + `battery_capacity_kwh` (`0` = no battery; island hours stay empty until capacity is set) | — | no |
| EV smart charging (≥ 1.34) | Devices → **Electric car** form: `current` (charger current number, enables smart charging), `soc`, `connected`, `connected_states`, `power`, `car_target`, `capacity_kwh`, `phases`, `volt`, `min_a`, `max_a`, `price_cap`. Without `current`: `plan` / `entity` (read-only HAEO plan). See [Battery & EV (level 5)](Battery-and-EV.md) | — | no |
| Water meter | `water_meter` (+ `water_tank_l`, `water_cold_c`) | — | no |
| Hot-water tank temperature | `dhw_tank` | — | no |

Zones: `id`, `name`, `climate`, optional temperature sensor, `floor`. Uncontrolled rooms:
`sensor` (optional: without one the room is estimated from its neighbours) and `passive`
(radiator without thermostat, uses the room's emitter capacity). These are starting values
for the fit, not fixed truths — the fit improves them from measurements.

## Extras JSON

One free-form JSON dict in the extras step for actuator blocks:

```json
{
  "fan":     {"entity": "fan.ventilation", "co2": "sensor.co2", "co2_guard": ["sensor.co2"],
              "demand": "sensor.fan_demand", "rh_guard": "sensor.rh_delta"},
  "blinds":  {"entity": "cover.blinds", "zone": "living"},
  "cooling": {"climate": "climate.heat_pump", "setpoint": "number.hp_cooling_setpoint",
              "t_indoor": "sensor.avg_air", "rh_indoor": "sensor.avg_humidity"},
  "boiler":  {"entity": "number.hp_dhw_setpoint", "tank": "sensor.hp_tank",
              "toggle": "switch.mpc_heating_boiler_actief"},
  "ev":      {"entity": "sensor.ev_charger_power_live", "plan": "sensor.ev_charger_power",
              "soc": "sensor.ev_battery_level", "now_w": 0}
}
```

- `ev.entity` = live charger power (W); `ev.plan` = the sensor whose **`forecast` attribute** holds
  the HAEO charge plan (`[{time, value kW}]`); `ev.soc` = EV battery %; `ev.now_w` = constant fallback
  for the future `ev_plan` when no plan exists.
- `fan`/`blinds`/`boiler` drive the fan, blind and DHW setpoint actuators; `cooling` switches on
  summer cooling (season detection, dew-point-limited supply, per-zone valves — see
  [How it works](How-it-works.md#summer-cooling-extras-block-cooling)).
- The same extras JSON can also carry engine settings that have no form field yet:
  `price_model`, `temp_sources`, `weights`, gate/master thresholds (`gate_*`, `master_*`).

## Engine behaviour keys (options, not per-entity)

`outlook_members` (ensemble size, default 40), plus the profile weights above.
Control settings with a form field: `master_offset`, `master_max_writes`, `gate_warm_k`,
`gate_hot_k`, `gate_cold_k`, `gate_sun_w`, `heat_nominal_w`, `dhw_threshold`,
`dhw_outlet_k`, `supply_margin_k` (≥ 1.36, default 1.5 K — margin of the lowest-supply water over the
most demanding room), `supply_lowest_c` (≥ 1.36, default 22 °C — floor for the lowest supply),
`supply_above_curve_k` (≥ 1.36.2, default 0 K — how far the supply may go above the heating curve when
a room needs it), `fit_time`. The label values of *The building* feed the performance indicators on the
Parameters tab. The learning modes
are driven by *Automatic learning* ([Entities](Entities.md)) and the `learn_on`/`learn_off` services (a session runs
0.5–14 days at full amplitude; auto-learning runs continuously within its daily budget).
`price_model.market` is an optional sensor with timestamped day-ahead market/feed-in prices in its
`prices` attribute. Published hours replace a flat buy-price fill; HeatMind derives the all-in buy
price from the current difference between the buy and market sensors, and the sell price in the same way
from `feed_in_entity` (≥ 1.50.1): with net metering that is the sensor you also buy at, with a feed-in
contract a sensor with the market price or your own template. A forecast of that sensor goes before the market
series; without the sensor the market series is the sell price. Beyond the published hours the fitted ridge model still fills the forecast.

Settings without a form field go in the extras JSON (`temp_sources`, `weights`, `gate_*`/`master_*`).
Everything else (cycle, horizon, comfort band, trust thresholds) is code-level and covered in
[How it works](How-it-works.md).
