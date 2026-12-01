# Configuration reference

Every setting with its default, read from the code. Put deviating values in your AppDaemon
`apps.yaml` under `mpc_engine:` — your `apps.yaml` wins over the defaults and survives file
updates. Keys you leave out fall back to the example house in `mpc_engine.py`, so set every key
from `apps_mpc_template.yaml` explicitly, even when the value is `null`.

## Zone schema (`zones`)

| Key | Required | Meaning |
|---|---|---|
| `id` | yes | short, unique, stable — the learned state is keyed on it |
| `name` | yes | display name |
| `climate` | yes | HA `climate` entity of the room |
| `floor` | start value | 0 = ground floor, 1 = first floor, ... (top floor borders attic/roof) |
| `envelope` | start value | U·A to outside in W/K (façade + windows), from energy label or estimate |
| `emitter` | start value | radiator/convector capacity in W/K (≈ power at ΔT50 / 50) |
| `solar` | start value | share of the solar gain through its windows (normalised) |
| `internal` | start value | share of the internal gains |
| `neighbours` | start value | zones exchanging heat through doors/interior walls |

These are starting points for the fit, not fixed truths: the fit improves them from measurements.
With a `huis.yaml` present, rooms come from that file instead (see
[House description](House-description.md)); zones are matched to it by their `climate` entity.

## House-level keys (selection)

`master` (master thermostat guarding the heat pump; its release offset is learned),
`t_out`, `hp_power`, `hp_capacity_kw`, `hp_outlet`, `hp_compressor`, `supply_setpoint`,
`price` (with forecast attribute), `ventilation`, `solar_gain`, `internal_gains`,
`toggle` (`input_boolean.mpc_active`), `house_file`, `state_file`, `MODEL_VERSION` — all with
their meaning and default in the tables below.

## All keys with defaults

### Engine defaults (mpc_engine.py, DEFAULTS)

| Key | Default | Description |
|---|---|---|
| `zones` | `[
        {"id": "living", "name": "Woonkamer", "climate": "climate.livingroom", "floor…` | per zone: id, name, climate; optional building fields (see mpc_core.configure): floor, envelope (W/K), solar, internal (shares), emitter (W/K), neighbours (ids) |
| `floor_envelope` | `3.0` | W/K ground floor to crawl space (example value; measure or estimate yours) |
| `calibration` | `1.0` | prior: label U·A -> reality (1.0 = no correction) |
| `heat_nominal_w` | `6000` | level 0 only: heat output when the thermostat calls for heat |
| `toggle` | `"input_boolean.mpc_active"` |  |
| `hacs_marker` | `"switch.mpc_heating_active"` | marker entity of a parallel HACS integration (custom_components/mpc_heating); while it is `on`, the engine forces shadow mode so both never write at once. Empty string disables the check. See [docs/HACS.md](../HACS.md) |
| `master` | `null` | a master thermostat that gates the heat pump, e.g. `climate.master_thermostat`; null = none |
| `master_offset` | `0.5` |  |
| `master_mode` | `"gate"` | gate:   (default) MPC decides whether the heat pump runs: the plan's heat need (which already weighs the ATG limits, the comfort band and your preferences) switches the master thermostat clearly on (above max(master thermostat, house average) + max(x90, 0.5) + 0.3) or off (1 K under min(master thermostat, house average)), with hysteresis. Outside active control (shadow, fallback, switch off) the master thermostat gets the house temperature as below. house:  the master thermostat is the house thermostat it always was: its temperature is calibrated to the house average (House thermostat automation) and its setpoint becomes the planned house temperature (mean of the planned zone setpoints, corrected by the learned release threshold). Pre-heating raises it; otherwise the master thermostat's own switching stops the heat pump when the house is warm enough. follow: master thermostat setpoint = highest zone setpoint + offset (once its release curve is learned: just enough above its own temperature to release, but never above that cap) gate:   as follow while the plan needs heat, otherwise 1 K under the master thermostat's own temperature, so the heat pump stops (no buffer losses and no passive emission of the convectors) |
| `master_ref` | `null` | fresh house-average temperature sensor (the master's own reading often arrives only at polls) |
| `gate_on_w` | `400` | gate: release when the plan needs at least this much heat in the next 30 min |
| `gate_off_w` | `100` |  |
| `gate_warm_k` | `0.5` | gate veto: house average this much above the preferred temperature |
| `gate_hot_k` | `0.5` | gate veto: a room this much above preference + warm_k (default 1 K) |
| `gate_sun_w` | `1500` | gate veto: expected window gain in the next hour (W), house not cold |
| `gate_cold_k` | `0.5` | a room this far under its lower limit lifts the room and sun veto                  # gate: block below this (in between the last state stays: hysteresis) |
| `master_max_writes` | `30` | master thermostat cloud quota: at most this many setpoint writes per day |
| `master_lower_k` | `0.3` |  |
| `master_override_hours` | `3` | master thermostat set by someone else: MPC leaves it alone this long |
| `master_house_offset` | `0.0` | house mode: extra K on the planned house temperature              # lower the master thermostat only when at least this much lower (and an hour after the last write) |
| `supply_setpoint` | `"number.heat_pump_heating_setpoint"` | the real heating setpoint; it goes unavailable after a restart until the heat-pump-local value below is changed once |
| `supply_readback` | `["number.heat_pump_heating_setpoint",
                       …` |  |
| `wake_entity` | `"number.heat_pump_heating_temperature"` |  |
| `wake_in_shadow` | `True` | also wake the integration in shadow mode (setpoint +1 K for 30 s, then restored) |
| `h_reference` | `null` | W/K, measured heat-loss coefficient incl. ventilation (heat_flows.py) |
| `floor_area` | `100` | m² gebruiksoppervlak, voor kentallen per m² |
| `elements` | `{"wall_rc": 6.0, "roof_rc": 4.0, "floor_rc": 8.0, "window_u": 2.9}` | opgegeven schilwaarden (energielabel/blad); het model rekent er een effectieve waarde uit terug |
| `supply_limits` | `[28, 50]` |  |
| `supply_baseline` | `"sensor.supply_setpoint_baseline"` | your weather-compensated supply setpoint = what "normal" would do |
| `t_out` | `"sensor.outdoor_temperature"` |  |
| `t_out_fallback` | `"sensor.heat_pump_ambient_temperature"` |  |
| `t_attic` | `["sensor.attic_temperature", "sensor.corridor_temperature"]` |  |
| `house_file` | `"huis.yaml"` | house description written by house_discovery (relative to this file, or an absolute path). When it exists, rooms, neighbours, floors, the attic and the uncontrolled rooms come from there instead of zones/t_attic; null = always use zones and t_attic from this config. |
| `hp_capacity_kw` | `"sensor.heat_pump_heating_cooling_capacity"` |  |
| `hp_power` | `"sensor.heat_pump_machine_power"` |  |
| `hp_outlet` | `"sensor.heat_pump_water_outlet_temperature"` |  |
| `hp_compressor` | `"sensor.heat_pump_compressor_frequency"` |  |
| `dhw` | `"binary_sensor.heat_pump_producing_hot_water"` | fallback only |
| `dhw_derivative` | `"sensor.heat_pump_dhw_derivative"` | tap water is being produced when the boiler temperature rises fast; the binary sensor above is also "on" while the heat pump heats the buffer, so it cannot separate space heating from tap water |
| `dhw_threshold` | `5.0` | °C/h boiler rise that counts as loading the boiler |
| `dhw_outlet_k` | `8.0` | outlet this far above the space-heating setpoint = loading the boiler |
| `dhw_setpoint` | `"number.heat_pump_hot_water_temperature"` | boiler setpoint |
| `dhw_tank` | `"sensor.heat_pump_water_tank_temperature"` |  |
| `solar_gain` | `"sensor.hf_gain_solar"` |  |
| `internal_gains` | `["sensor.hf_gain_electric", "sensor.hf_gain_people"]` |  |
| `ventilation` | `"sensor.ventilation_rate"` |  |
| `solcast_now` | `"sensor.solcast_pv_forecast_power_now"` |  |
| `solcast_days` | `["sensor.solcast_pv_forecast_forecast_today", "sensor.solcast_pv_forecast_forecast_tomo…` | today/tomorrow drive the plan; day 3-7 (disabled by default in the Solcast integration) feed the 7-day outlook |
| `price` | `"sensor.electricity_price"` |  |
| `price_fallback` | `"sensor.energy_price_today"` |  |
| `weather_forecast` | `"sensor.mpc_weather_hourly"` |  |
| `ventilation_fan` | `"fan.ventilation"` | overview / island operation |
| `ev_power` | `"sensor.ev_charger_power"` | W, charger |
| `ev_plan` | `"sensor.ev_charger_power"` | HAEO plan, kW with forecast |
| `ev_soc` | `"sensor.ev_battery_level"` |  |
| `battery_soc` | `"sensor.pv_inverter_battery_soc"` | % |
| `battery_capacity_kwh` | `0` | 0 = no home battery yet; set to 32 when installed |
| `battery_reserve` | `0.10` | fraction the inverter never discharges |
| `essential_load_w` | `300` | fridge, network, pumps, lights during an outage |
| `survival_temp` | `17.0` | island mode: keep every zone at least this warm |
| `survival_supply` | `35.0` |  |
| `state_dir` | `"/homeassistant/mpc"` |  |
| `json_path` | `"/homeassistant/www/house/mpc.json"` |  |
| `live_path` | `"/homeassistant/www/house/live.json"` | near-realtime measured values for the dashboard (written every `live_interval_s`; the page polls it every 5 s) |
| `live_interval_s` | `60` | `0` = off; `mpc.json` (plan + history) still only changes once per 15-min cycle |
| `fit_days` | `10` |  |
| `fit_time` | `"03:20:00"` |  |
| `learn_probe_target` | `40` | learning mode probes a thermostat at night until it has this many cycling quarters |
| `learn_auto` | `True` | permanent low-amplitude excitation while MPC controls (no manual session needed) |
| `learn_auto_scale` | `0.25` | amplitude of the auto-learning (1.0 = the amplitude of an explicit session) |
| `learn_auto_budget` | `0.15` | EUR per day the auto-learning may cost; it pauses for the rest of the day beyond that |
| `override_hours` | `1` | a manual change lasts until the next change in the pattern, at least this long |
| `hold_hours` | `2` |  |
| `refit_rmse` | `0.6` | K, mean 6 h-ahead RMSE that triggers an extra refit |
| `fallback_rmse` | `1.5` | K, mean 1 h-ahead RMSE that stops active control (fallback_cycles in a row) |
| `fallback_cold` | `1.0` | K below the wanted temperature while MPC gave less heat: that zone back to normal |
| `min_quality_rmse` | `0.8` | (old, no longer used: see quality_rmse / quality_rmse_stop) |
| `trust_rmse` | `[0.4, 1.0]` | K: full authority up to the first, none from the second |
| `quality_rmse` | `[0.6, 1.0]` | K validation 6 h: factor 1 up to the first, 0.3 from the second |
| `quality_rmse_stop` | `1.5` | K validation 6 h: above this MPC stops |
| `zone_hold_hours` | `2` | a zone on the safety net stays on normal this long |
| `fallback_cycles` | `3` | cycles in a row with a too large 1 h error before MPC stops |
| `weights` | `{}` | overrides of single weights, e.g. {w_under: 6.0} |
| `criteria` | `{}` | goals: helper entities (see configuration_mpc.yaml); missing helpers fall back to the Balans profile |
| `panel_helpers` | `[
        {"entity": "input_boolean.gas_boiler_on", "label": "Noodketel (OpenTherm)",
 …` | helpers you switch yourself that matter for the heating, shown on the Gezondheid tab |
| `export_price` | `0.05` | EUR/kWh (number or sensor), only used by the Zon profile |
| `base_load_w` | `400` | household load that PV covers first |
| `snap_delta_k` | `4.0` | K colder than now (outlook p10) within the window = a cold snap |
| `snap_window_h` | `[24, 120]` | how far ahead in the outlook to look (hours) |
| `snap_boost` | `1.5` | extra terminal-value weight at full snap strength (term_scale) |
| `snap_horizon_h` | `72` | plan this far ahead during a snap (36 h normally) |
| `ev_max_w` | `7400` | charger max power (W) for the recommended charge windows |
| `ev_daily_kwh` | `0` | fallback daily EV energy when HAEO has no plan (0 = no windows) |
| `ev_heat_penalty` | `0.02` | EUR per kW of heat-pump p90 in the charge-window score |
| `dhw_shift` | `True` | shift tap water in the 7-day outlook to the cheapest hours of the day |
| `dhw_max_w` | `3000` | max DHW power per step in the shifted profile |
| `battery_max_w` | `5000` | inverter limit for the 7-day battery charge/discharge plan |
| `comfort_alert_margin` | `1.0` | K below setpoint in the zone p10 band = comfort alert |
| `attr_members` | `6` | ensemble members per uncertainty source (band attribution) |
| `fan` | `{
        "entity": "fan.ventilation",
        "co2": "se…` | ventilation as an actuator (set to null to leave the fan alone) |
| `blinds` | `{"entity": "cover.blinds_cover", "zone": "living"}` | blinds as an actuator (set to null to leave them alone) |

### Goals / criteria (mpc_actuators.py, CRITERIA_DEFAULTS)

| Key | Default | Description |
|---|---|---|
| `profile` | `"input_select.mpc_profiel"` |  |
| `air` | `"input_select.mpc_luchtkwaliteit"` |  |
| `comfort_class` | `"input_select.mpc_comfortklasse"` |  |
| `night` | `"input_boolean.mpc_nachtverlaging"` |  |
| `night_start` | `"input_datetime.mpc_nacht_start"` |  |
| `night_end` | `"input_datetime.mpc_nacht_eind"` |  |
| `night_min` | `"input_number.mpc_nacht_min"` |  |
| `w_comfort` | `"input_number.mpc_w_comfort"` | EUR per K²h below the band (Eigen) |
| `w_air` | `"input_number.mpc_w_lucht"` | EUR per 100 ppm·h above the target (Eigen) |
| `w_price` | `"input_number.mpc_w_prijs"` | 0 = kWh, 1 = EUR (Eigen) |
| `w_calm` | `"input_number.mpc_w_rust"` | EUR per heat-pump start (Eigen) |
| `w_sun` | `"input_number.mpc_w_zon"` | 0..1 value PV surplus at the export price (Eigen) |
| `band` | `"input_number.mpc_bandbreedte"` | K below the preferred temperature (Eigen) |
| `pref_offset` | `"input_number.mpc_voorkeur_offset"` | K warmer/cooler for the whole house (all preferences) |
| `pref_zone` | `"input_number.mpc_voorkeur_{id}"` | fixed preference per zone; 0 = follow the week pattern |
| `default_profile` | `"Balans"` |  |

### Ventilation fan (mpc_actuators.py, FAN_DEFAULTS)

| Key | Default | Description |
|---|---|---|
| `entity` | `None` | fan entity with set_percentage |
| `toggle` | `"input_boolean.mpc_ventilatie_actief"` |  |
| `levels` | `[20, 35, 50, 75, 100]` |  |
| `power_w` | `40.0` | fan power at 100 % (CVE) |
| `qv_per_pct` | `None` | m³/h per %, fitted from history when null |
| `qv_offset` | `0.0` |  |
| `co2` | `None` | CO2 sensor that sees the house air (extract), for the planning model |
| `co2_guard` | `[]` | room sensors: above co2_guard_ppm the fan goes to 100 % at once |
| `co2_guard_ppm` | `1200` |  |
| `rh_guard` | `None` | bathroom humidity minus indoor humidity (%) |
| `rh_guard_delta` | `10.0` |  |
| `demand` | `None` | your own fan-demand sensor (%); at or above demand_guard MPC follows with 100 % |
| `demand_guard` | `99` |  |
| `override_minutes` | `60` | a change by someone else: MPC leaves the fan alone this long |
| `volume` | `268.0` | m³ house volume |
| `infiltration` | `45.0` | m³/h |
| `co2_out` | `420.0` |  |

### Blinds (mpc_actuators.py, BLIND_DEFAULTS)

| Key | Default | Description |
|---|---|---|
| `entity` | `None` | cover with set_cover_position (100 = open) |
| `toggle` | `"input_boolean.mpc_zonwering_actief"` |  |
| `zone` | `None` | zone id behind the blinds |
| `levels` | `[0, 25, 50, 75, 100]` | positions MPC may choose on a warm day (winter: only open/closed) |
| `fc_closed` | `0.65` | share of the solar heat that still enters when closed (inside blinds) |
| `dH_closed` | `0.0` | W/K less loss when closed: inside blinds hardly insulate |
| `min_day` | `100` | in daylight open, unless it is a warm day (shade_tout) |
| `shade_tout` | `15.0` | daytime shading (any position) only when the day's max outdoor temp exceeds this |
| `min_move_minutes` | `60` | at least this long between two moves MPC makes in daylight |
| `night_closed` | `True` | closed after sunset for privacy, open after sunrise |
| `override_hours` | `4` |  |

### Trust (mpc_trust.py, TRUST_DEFAULTS)

| Key | Default | Description |
|---|---|---|
| `trust_rmse` | `[0.4, 1.0]` |  |
| `quality_rmse` | `[0.6, 1.0]` |  |
| `quality_rmse_stop` | `1.5` |  |
| `zone_hold_hours` | `2` |  |
| `fallback_cycles` | `3` |  |

## Home Assistant entities published

Sensors the apps publish (state via AppDaemon; they exist as long as AppDaemon runs). The plan
sensors carry a `forecast` attribute with hourly values.

| Entity | Friendly name | Module |
|---|---|---|
| `sensor.hf_<key>` | Heat flow <naam> | `heat_flows.py` |
| `sensor.hf_calibration` | Heat flow calibration factor | `heat_flows.py` |
| `sensor.mpc_battery_plan_7d` | MPC batterijplan 7 dagen: verwachte besparing | `mpc_outlook.py` |
| `sensor.mpc_blinds_plan` | MPC zonwering plan | `mpc_engine.py` |
| `sensor.mpc_co2_forecast` | MPC CO2 verwachting | `mpc_engine.py` |
| `sensor.mpc_comfort_risk_7d` | MPC comfortrisico's komende 7 dagen | `mpc_outlook.py` |
| `sensor.mpc_dhw_setpoint` | MPC boilersetpoint | `mpc_price.py` |
| `sensor.mpc_ev_windows_7d` | MPC aanbevolen EV laadvensters (7 dagen) | `mpc_outlook.py` |
| `sensor.mpc_fan_plan` | MPC ventilatie plan | `mpc_engine.py` |
| `sensor.mpc_heat_pump_energy_7d` |  | `mpc_outlook.py` |
| `sensor.mpc_heat_pump_power_plan` | MPC warmtepomp vermogen plan | `mpc_engine.py` |
| `sensor.mpc_island_autonomy_hours` | Autonomie batterij + PV (p10) met minimale verwarming | `mpc_engine.py` |
| `sensor.mpc_island_coast_hours` | Huis blijft boven … °C zonder verwarming | `mpc_engine.py` |
| `sensor.mpc_island_heat_energy_24h` | Verwarming eilandbedrijf per dag (afgekoeld tot minimum) | `mpc_engine.py` |
| `sensor.mpc_island_week` | Eilandbedrijf per uitvalsdag (7 dagen vooruit) | `mpc_outlook.py` |
| `sensor.mpc_learning` |  | `mpc_engine.py` |
| `sensor.mpc_planned_saving` | MPC besparing komende 36 u | `mpc_engine.py` |
| `sensor.mpc_prediction_error_6h` | MPC voorspelfout 6 u | `mpc_engine.py` |
| `sensor.mpc_profile` | MPC optimalisatieprofiel | `mpc_engine.py` |
| `sensor.mpc_setpoint_plan_<zone>` | MPC setpoint plan <zone> | `mpc_engine.py` |
| `sensor.mpc_status` | MPC status | `mpc_engine.py` |
| `sensor.mpc_supply_setpoint_plan` | MPC aanvoertemperatuur plan | `mpc_engine.py` |
| `sensor.mpc_trust` | MPC leermodus | `mpc_engine.py` |
## Events

| Event | Direction | Data |
|---|---|---|
| `mpc_command` | HA → engine | `cmd`: `refit`, `restore`, `learn_on` (`days` 0.5–14, default 3), `learn_off`, `clear_override` (`zone`), plus `discover` (goes to the house scan) |
| `mpc_house_scanned` | house scan → HA | fired after a discovery scan finishes |

## Cooling (`cooling:` block, mpc_cooling.py COOL_DEFAULTS)

`null` disables cooling entirely. Keys: `summer_trm_on` (18.0 °C running-mean outdoor temperature
that starts summer), `summer_trm_off` (15.0), `persist_h` (12 h confirmation before a flip),
`months` ([5,6,7,8,9] calendar window — outside it cooling never runs), `dew_margin_k` (3.0 K
above the indoor dew point), `supply_max` (20.0 °C, hard block above it), `valve_sp_k` (1.5 K
above room temperature opens the zone valve), plus compressor protection limits. See
[How it works](How-it-works.md#summer-cooling-mpc_coolingpy-coolingmixin).

## Appliance learning (`appliances:` block, mpc_appliances.py)

Watches the configured appliance switches/plugs and proposes per-room heat attribution
(|contrast| ≥ 0.25 K, |t| ≥ 3, night window preferred); proposals are applied only after you
accept them in the UI. `null` disables it.

## Updater (mpc_updater.py)

`input_button.mpc_update` (default entity) runs `pull_mpc.sh`; optional keys: the button
entity, the clone path, the token file. Token lookup order: `$GITHUB_TOKEN`,
`$MPC_TOKEN_FILE`, `~/.mpc_github_token`, `/homeassistant/.mpc_github_token`.

## HACS integration settings

The integration does not read `apps.yaml`: its config lives in the config entry (wizard) and
the options flow — rooms (name/climate/sensor), house (floor envelope, calibration, attic),
optional sensors (`t_out`, `hp_power`, `price`). The one bridge key is `hacs_marker`
(see the engine table above): while `switch.mpc_heating_active` is on, the AppDaemon engine
stays in shadow. See [HACS integration](HACS-integration.md).
