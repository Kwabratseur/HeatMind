# Configuration reference (HACS integration)

All configuration lives in the **config entry** (wizard) and **options flow** of
`mpc_heating` — there is no `apps.yaml` anymore. Entity choices are validated by the Health
checks (`sensor.mpc_heating_status` attributes); a missing critical entity shows up as
`entities: fail` with the role and entity name.

## Wizard / options flow steps

| Step | Contents |
|---|---|
| name | instance name |
| rooms | per room: name, floor, controlled, `climate` entity, temperature sensor, emitter types; then collapsible sections: **Devices in this room** (blinds = `cover` entities, humidity sensor), **Airco split unit** (`split_cap_w`, `split_eer`, only with Hvac split), **Layout and use** (neighbours, passive radiator, shower room), **Starting values** (learned later). Blinds are picked per room; the engine's blinds block (`extras.blinds`) follows the first room with covers and keeps its tuning; an older house-level cover moves into its room the first time the options open |
| energy (≥ 1.31) | `grid_power` (+ = import; tells solar from grid charging, ≥ 1.32; ≥ 1.33 a **list**: one sensor per tariff (T1/T2) is summed, kW is scaled to W), `grid_export` (≥ 1.33, list, subtracted — for meters that report export separately), `feed_in_entity`: dynamic sell price (sensor/number with forecast attributes like the buy price; overrides `feed_in_price`); battery charge entity and capacity |
| compare (≥ 1.33, read-only) | `compare_battery_soc` (HAEO battery charge sensor with a `forecast` attribute), `compare_load` (one or more HAFO load forecasts, summed), `compare_cost` (HAEO expected cost). Shown next to HeatMind's own plan on the Electricity page; nothing is controlled |
| power failure (≥ 1.31) | `backup_shed` (switches turned off during a power cut and back on after, ≥ 1.32), `storm_warning` / `storm_wind_kmh` (raise the battery's safety target before a storm, ≥ 1.32), `grid_status` (binary_sensor/sensor/switch that shows the grid), `grid_down_state` (its state while down, default `off`), `backup_setpoint` (room temperature on backup, default 18 °C), `grid_doubt_w` (≥ 1.34, default 150 W: "down" while the grid meter still imports this much is **not** a power cut — an inverter in island mode no longer drops the rooms to the backup temperature), `notify_entity` (≥ 1.34: optional `notify.*` target for a message when an incident stays open for an hour — see [Incidents](Incidents.md)) |
| presence | `master`, `presence` (list), `presence_override`, `presence_away_k`, `presence_away_hours`, `presence_predict`, **`holiday_calendar`** (≥ 1.27.2: a `calendar` entity whose event "now" counts as away) |
| devices → home battery (≥ 1.31) | `power` (number, W; `charge_positive` sign), `min_soc` (number, %), `grid_charge` (switch), `max_w` / `max_discharge_w` (AC inverter charge/discharge limits in W), `eta` (one-way AC/DC efficiency per direction), `wear_eur_kwh`, `grid_cap_w` (peak shaving, 0 = off); ≥ 1.32: `actual` (measured battery power: HeatMind turns *Battery control* off with a notification when the battery does not follow for 3 cycles), `temp` (cold battery = less power), `ev_from_battery`, `taper_pct`; no charge↔discharge flip within 10 minutes; ≥ 1.35: `margin` (forecast margin 0..1, default 0.5 — extra floor for the next 3 h of forecast uncertainty) and `export_limit` / `export_limit_on` / `export_limit_off` (inverter export-limit number or zero-export switch, capped while the sell price is negative); ≥ 1.37: the time-slot fields `tou_soc`, `tou_charge`, `charge_current`, `volt`; ≥ 1.38: `driver` (`auto` / `power` / `slots` / `reserve` — *how the battery takes commands*, see [Battery & EV (level 5)](Battery-and-EV.md)), `tou_time` + `tou_count` (plan all slots of the day from slot 1's start time) and `reserve` (Powerwall/Enphase backup reserve %); ≥ 1.43: `peak_shaving` (switch, off while selling and on otherwise, so Deye Grid Peak Shaving does not block export) |
| house | floor envelope, calibration factor, attic sensor, roof, heat source (monoblock / split / gas boiler / electric / district / ventilation heat pump), tap-water source (`dhw_source`: same / heat pump / electric / gas boiler / district), boiler efficiency, plant room, outdoor unit, **heat storage**: `storage_volume_l` (buffer + pipes + emitters, litres), `storage_kind` (system water / buffer / combi tank with tap water), `storage_sensor`, `collector_m2` (solar collector) — passed to moprecont as `storage` (≥ 1.30) |
| sensors | outdoor temperature (+ fallback), weather forecast, heat-pump sensors, supply setpoint/baseline, tapwater, price |
| advanced | all remaining health roles (see below) |
| extras | one JSON dict with actuator blocks (see below) |

## Health roles (sensor keys, advanced step)

| Role | Config key | Level | Critical |
|---|---|---|---|
| Outdoor temperature | `t_out` (+ `t_out_fallback`) | 0 | yes |
| Weather forecast (hourly) | `weather` | 4 | no |
| Heat pump electric power | `hp_power` | 1 | no |
| Heat pump thermal capacity | `hp_capacity_kw` | 3 | yes |
| Supply (outlet) temperature | `hp_outlet` | 3 | yes |
| Compressor frequency | `hp_compressor` | 3 | no (≥ 1.33: optional — without it the heat pump counts as running above `hp_running_w` electric power, default 300 W) |
| Supply setpoint (write) | `supply_setpoint` | 3 | no |
| Supply baseline (weather curve) | `supply_baseline` | — | no |
| Tapwater signal | `dhw` (binary sensor) / boiler tank | 3 | no |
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

## Control entities created by the integration

Under the `mpc_heating` device: `switch.mpc_heating_active` (marker), selects for profile / CV
mode / air quality / comfort class, night window (`time.mpc_heating_nacht_start/_end`,
`number.mpc_heating_nacht_min`), `number.mpc_heating_offset`, `number.mpc_heating_bezoekers`,
per-zone `number.mpc_heating_voorkeur_<zone>`, Eigen-profile weights
(`number.mpc_heating_w_comfort/_w_air/_w_price/_w_calm/_w_sun`), `number.mpc_heating_band`,
presence (`switch.mpc_heating_presence_override`, `number.mpc_heating_away_k`,
`number.mpc_heating_away_hours`), `switch.mpc_heating_boiler_actief`, auto-learning
(`switch.mpc_heating_leermodus_auto` — default on, `number.mpc_heating_leermodus_schaal` 0.25,
`number.mpc_heating_leermodus_budget` € 0.15/day), anticipation (≥ 1.29, default on):
`switch.mpc_heating_preheat`, `switch.mpc_heating_precool`,
`switch.mpc_heating_anticipate_cold_snap`, `switch.mpc_heating_anticipate_heatwave`, and the solar
surplus policy `select.mpc_heating_pv_policy`. Home battery (≥ 1.31, with a capacity set):
`switch.mpc_heating_battery_control` (default off = plan only), `number.mpc_heating_battery_trading`
(0 own use … 0.5 lower bill … 1 arbitrage), `select.mpc_heating_battery_mode` (presets),
`number.mpc_heating_battery_safety` (%), `number.mpc_heating_battery_backup_hours` (>0 replaces the %),
`number.mpc_heating_battery_reserve_ev` and `_reserve_flex` (kWh); and the solar (auto / self_consume / export_first; starts at the
Energy option and overrides it). EV smart charging (≥ 1.34, with a charger-current entity):
`switch.mpc_heating_ev_control` (default off = plan only, never written), `select.mpc_heating_ev_mode`
(cheapest / solar first / now / off), `time.mpc_heating_ev_ready`, a `switch.mpc_heating_ev_day_<weekday>`
per weekday, `number.mpc_heating_ev_target`, `number.mpc_heating_ev_min`,
`number.mpc_heating_ev_opportunistic` (cheap top-up level) and `number.mpc_heating_ev_cheap_price`.
Heating extras (≥ 1.36): `switch.mpc_heating_lowest_supply` (default on) and
`number.mpc_heating_felt_weight` (0–1, default 0). Appliance-learning results show in
`sensor.mpc_appliance_correlations` / `sensor.mpc_appliance_links`.
Incidents (≥ 1.34) are listed on the Health tab and in the dashboard banner — see [Incidents](Incidents.md).

## Engine behaviour keys (options, not per-entity)

`outlook_members` (ensemble size, default 40), plus the profile weights above.
Control settings with a form field: `master_offset`, `master_max_writes`, `gate_warm_k`,
`gate_hot_k`, `gate_cold_k`, `gate_sun_w`, `heat_nominal_w`, `h_reference`, `floor_area` (m²),
`wall_rc`, `roof_rc`, `floor_rc` (m²K/W), `window_u` (W/m²K), `export_price`, `dhw_threshold`,
`dhw_outlet_k`, `supply_margin_k` (≥ 1.36, default 1.5 K — margin of the lowest-supply water over the
most demanding room), `supply_lowest_c` (≥ 1.36, default 22 °C — floor for the lowest supply),
`supply_above_curve_k` (≥ 1.36.2, default 0 K — how far the supply may go above the heating curve when
a room needs it), `fit_time`. The last five label values feed the performance indicators on the
Parameters tab. The learning modes
are driven by the entities listed above and the `learn_on`/`learn_off` services (a session runs
0.5–14 days at full amplitude; auto-learning runs continuously within its daily budget).
`price_model.market` is an optional sensor with timestamped day-ahead market/feed-in prices in its
`prices` attribute. Published hours replace a flat buy-price fill; HeatMind derives the all-in buy
price from the current difference between the buy and market sensors and uses the market series
directly for export. Beyond the published hours the fitted ridge model still fills the forecast.

Settings without a form field go in the extras JSON (`temp_sources`, `weights`, `gate_*`/`master_*`).
Everything else (cycle, horizon, comfort band, trust thresholds) is code-level and covered in
[How it works](How-it-works.md).
