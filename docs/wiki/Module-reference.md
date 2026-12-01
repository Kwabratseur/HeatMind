# Module reference

What every file does, and its key parts. All configuration keys with defaults are in the
[Configuration reference](Configuration-reference.md).

## mpc_engine.py — the AppDaemon app

The MPC loop (see [How it works](How-it-works.md) for the cycle itself). `MPCEngine` inherits its parts
from four mixins (`mpc_actuators`, `mpc_learn`, `mpc_outlook`, `mpc_price`, `mpc_trust`) and uses
`mpc_core` (pure numpy) and `mpc_health` (levels and checks). Long jobs (bootstrap, fit, price
predictor, 7-day outlook, profile comparison) run each in at most one background thread
(`run_background`); the new model and JSON are swapped under `_model_lock`, never mid-cycle.
`DEFAULTS` (98 keys) holds every setting; your `apps.yaml` wins and survives file updates.
State (model + logbook) is persisted to `/homeassistant/mpc/state.json`; `MODEL_VERSION` forces a
refit when raised. Each 15-min cycle writes the full `mpc.json` for the dashboard; a separate 60 s
timer (`publish_live`, `live_interval_s`) writes a tiny `live.json` with live measured values, so the
overview cards (e.g. boiler temperature) are near-realtime while the plan itself refreshes per cycle.

## mpc_core.py — model, fit and optimiser (pure numpy)

No Home Assistant code, so it is testable offline (`tests/test_network.py`).

- `configure()` — builds the thermal network from the room list (NZ + NF states, 15-minute steps):
  room temperatures `T_z` (controlled first, then uncontrolled), floor mass `T_m`, boundary outdoor
  `T_o` and attic `T_att`.
- The RC equations, the heat-delivery layer (heating curve `T_w`, emitter capacity `Q_max`,
  thermostat model with learned offset, electrical power via COP) and the disturbance `d_z` per
  zone (Kalman state) — see the equations on [How it works](How-it-works.md).
- Identification: Levenberg–Marquardt fit on the 24 h free-run error with measured heat as input,
  priors and ±3σ bounds, anchored to the measured heat-loss coefficient.
- Kalman filter for offset-free prediction (80 % of the 24 h mean disturbance persists, τ = 6 h).
- The optimiser: coordinate descent over 2 h blocks (setpoint shift, supply setpoint, fan level,
  blind position, per-zone fixed offset), one cost in euro (energy, comfort, air, quiet, end value).
- `PROFILES` — the named goal profiles and their weights.

## mpc_learn.py — learning mode and manual controls (mixin)

Why a learning mode exists: under normal operation the data are poorly exciting, so the fit cannot
separate emitter capacity from building capacity or the heating-curve slope from its offset. The
learning mode adds small, simulated-first variations (supply setpoint ±4 K, zone setpoints
±0.4 K on their own rhythm, master offset 0.3–1.5 K), always inside the comfort band, and counts
the extra electricity as the price of learning. It also contains the thermostat probe (parking
zones near their own temperature in quiet hours to learn the switching point) and the
`mpc_command` handling: `refit`, `restore`, `learn_on`/`learn_off` (days 0.5–14, default 3),
`clear_override`, plus continuous-learning changes.

## mpc_trust.py — graded trust and fallback (mixin)

Per-zone authority `alpha_z` from the 1 h prediction error (0→1 between 1.0 and 0.4 K RMSE), a
hold (2 h) for zones that got too cold while MPC gave them less heat, an overall factor `g` from
the 6 h validation error, and the blended-and-resimulated plan
`setpoint = normal + g·alpha·(MPC − normal)`. Full fallback only on real trouble (no model,
validation > 1.5 K, mean 1 h error > 1.5 K for 3 cycles, or more than half the zones held).
`TRUST_DEFAULTS` holds the thresholds.

## mpc_actuators.py — goals, ventilation and blinds (mixin)

Three layers: **guards** (fast rules that always win: CO2 above the guard limit, bathroom humidity,
manual changes by people or automations), **limits** (comfort band per zone with ATG /
NEN-EN 16798-1 bounds and night window, CO2 target/maximum, blinds at least open in daylight unless
overheating threatens), **preferences** (one cost in euro; the profile `input_select` sets the
weights, "Eigen" takes them from sliders). Contains the fan model (levels, power, flow curve fitted
from measured flow), the blind model (`fc_closed` solar reduction when closed), the solar-ratio
logic (`sol_ratio_h`, fitted nightly, live factor 0.3–3 decaying with τ = 2 h), and the
resident-facing pieces (preference handling, overrides, `resident_text`). `CRITERIA_DEFAULTS`,
`FAN_DEFAULTS`, `BLIND_DEFAULTS` hold the settings.

## mpc_outlook.py — 7-day outlook with uncertainty band (mixin)

Hourly 7-day simulation for energy planning: MPC plan for the first 36 h, normal schedule after.
Ensemble band (default 40 members) from correlated outdoor-temperature error (≈0.4 K + 0.0125 K/h),
sun p10–p90, internal gains ±15 %, and the Kalman disturbance spread; **calibrated daily** against
the real per-lead errors. Publishes `sensor.mpc_heat_pump_energy_7d` (per day p10/p50/p90 + costs,
hourly kW in HAEO format). Also computes: household/net load with PV, recommended EV charge
windows, a greedy 7-day battery plan, one week simulation per optimiser profile, island autonomy
per start day, and comfort alerts. Includes the boiler/DHW logic (`dhw_availability`,
`dhw_stats`, the price-ranked boiler setpoint advice `sensor.mpc_dhw_setpoint`).

## mpc_price.py — price predictor beyond the published day-ahead prices (mixin)

Ridge regression on the last `train_days` (21) days of hourly data:
`price ≈ hour profile (weekday/weekend) + a·wind + b·wind² + c·sun + d·T_out`, with wind from the
local weather, sun from own Solcast PV as a proxy for national solar, and outdoor temperature for
demand. Spread from the residuals, growing with lead time. Missing inputs fall back to the
training mean (that day then leans on the hour profile). The prediction is shifted to the marginal
price via the mean difference over the last known 24 h. Health shows R² against an hour-profile-only
baseline and the learned effects.

## mpc_health.py — capability levels and health checks

Levels 0–4 describe what the installation can do with the sensors it has (see
[Installation](Installation.md#capability-levels)); the engine switches features on and off from them,
so a house with one thermostat still gets a (simpler) model. The checks are the ones that had to be
done by hand while setting up the first house: each returns a status, what was found and what to do
about it. The Health tab shows the level, what is missing for the next one, the model in use and the
last fit attempt with its reason, learned behaviour (switching offsets, solar ratio, fan curve,
master release curve), and a diagnosis report.

## heat_flows.py — measured heat balance (stand-alone app)

A steady-state component model, updated every minute, per room and per category (walls, windows,
roof, ventilation, ...): `Q = k·U·A·b·(T_in − T_out)`, calibrated so the whole model matches the
measured heat-loss coefficient (14-day fit). Publishes `sensor.hf_*` (W, positive = heat leaving the
zone / flowing upward) and writes `heatflows.json` for the Sankey page. All entity ids it reads are
configurable via `entities:` in apps.yaml (plus `t_out` for the outdoor temperature, a single entity or
a list); zones come from `temps:`/`wall_model:` and unknown zone ids fall back to a default envelope.
Ventilation from the fan
model, infiltration from the CO2 balance, between floors via the slab. Gains are smoothed
(compressor cycles, τ = 1 h). Tap water is detected from the boiler temperature rising or the
outlet running far above the heating setpoint, published separately as `sensor.hf_to_dhw` and kept
out of the house balance. Areas and U-values come from the energy-label sheet and are edited in the
file.

## house_discovery.py — house scan (stand-alone app)

Walks the HA floor/area/entity registry and proposes a reviewable `huis.yaml`: controlled rooms
(area has a `climate` entity), uncontrolled rooms (no thermostat but a usable temperature sensor),
attic, outside, or skipped. Per room the best temperature sensor is chosen by rank (a thermostat's
own sensor first; sensors inside a heated box — CO2 modules, printers, inverters — last), with all
candidates kept for review. A later scan keeps every room already in the file and only adds new
ones (marked `nieuw: true`). Runs on AppDaemon start when `huis.yaml` is missing, or on the
"Scan house" button (`mpc_command` with `cmd: discover`). Details: [House description](House-description.md).

## house_render/ — the generated house overview

`build_overview.py huis.yaml installation.yaml snapshot.json house_overview.html` (standard library
only) turns the house description plus a small `installation.yaml` into a tidy SVG cross-section and
a self-contained interactive page with the thermal Sankey below it. In Home Assistant the page goes
live: it finds the parent page's `hass` object, fills every value with `data-slot` (outdoor
temperature, €/kWh, sun, Rc values, watts through walls/roof/floor), recolours rooms by temperature,
glows radiators with the valve state and rebuilds the Sankey from the measured `sensor.hf_*`.
Outside HA it shows the snapshot. Details: [House render](House-render.md).

## mpc_cooling.py — summer cooling (mixin)

Robust season switch (running-mean outdoor temperature with hysteresis + `persist_h`
confirmation + calendar `months`), non-condensing floor cooling above the indoor dew point
(`dew_margin_k`, hard block above `supply_max`), per-zone valve opening via
`setpoint = room + valve_sp_k`, compressor protection. Vetoes heating in summer; see
[How it works](How-it-works.md#summer-cooling-mpc_coolingpy-coolingmixin). `COOL_DEFAULTS` holds
the settings (also in the [Configuration reference](Configuration-reference.md)).

## mpc_appliances.py — appliance-to-room learning

Watches electrical appliances and learns which room each one warms (on/off contrast with a
Welch t-test on the room's excess temperature, night window preferred, plus power↔ΔT
correlation). Proposals only; the user accepts them before they change the internal-gain
split. See [How it works](How-it-works.md#appliance-learning-mpc_appliancespy).

## mpc_updater.py — one-click updates (stand-alone app)

`input_button.mpc_update` runs `pull_mpc.sh` (git pull of the latest release, or zipball
fallback without git), which installs via `update_mpc.sh`; output goes to the AppDaemon log.
The app updates itself like every other `.py`, and refreshes `pull_mpc.sh` after a successful
run. Token comes from `$GITHUB_TOKEN` / `$MPC_TOKEN_FILE` / `~/.mpc_github_token` /
`/homeassistant/.mpc_github_token` (read-only fine-grained PAT; the token is scrubbed from
`.git/config` after the pull).

## custom_components/mpc_heating/ — the HACS integration

Native packaging of the same core: `config_flow.py` + `options_flow.py` (wizard: name, rooms,
house, sensors; schema-versioned with migration), `coordinator.py` (15-min snapshot, never
writes while in shadow), `engine.py` (shadow engine with Kalman + fitted params in HA Store),
`plan.py`, `forecast.py`, `history.py`, `house.py`, `actuators.py` (writes only when the marker
switch is on), `sensor.py` (`sensor.mpc_heating_status`), `switch.py`
(`switch.mpc_heating_active`, restore-state, default off), `services.yaml` (`refresh`,
`fit_now`), `core/` (vendored `mpc_core.py`, `mpc_learn.py`, `mpc_trust.py`),
`manifest.json` (domain `mpc_heating`, version = release version), `translations/`
(en/nl). See [HACS integration](HACS-integration.md).

## Tools and scripts

- `update_mpc.sh` — installer/updater on the HA host: copies apps + dashboards with backups,
  installs/regenerates the house overview, checks `apps.yaml` and `configuration.yaml`.
  `--dry-run`, `--yes`, `--no-regen`, `--ha-dir`, `--apps-dir`.
- `pull_mpc.sh` — pulls the latest release from GitHub (git or zipball) and runs
  `update_mpc.sh`; used by `mpc_updater.py`.
- `tools/export_config.py` — exports the built-in `DEFAULTS` of the current (or `--engine`
  old) modules as a ready-to-paste `apps.yaml` block; run before updates that change defaults.
- `tools/release.sh <version>` — maintainer release: manifest bump → commit → tag `vX.Y.Z` →
  push; a tag workflow builds `mpc_verwarming.zip` as a release asset.

## tests/

20 offline test files: `test_house_render.py` (stdlib), `test_house_discovery.py` (stdlib, scans
a registry snapshot fixture), `test_network.py` (numpy + PyYAML: builds the network from a
house file, fits on 8 days of simulated data, checks simulation, optimisation, Kalman filter
and parameter carry-over), `test_mpc_core.py`, `test_mpc_cooling.py`, `test_mpc_appliances.py`,
`test_heat_flows.py`, `test_live_json.py`, `test_export_config.py`, `test_minimal_config.py`,
`test_dhw_comfort.py`, `test_fan_base.py`, `test_tracking_badrows.py`, and `test_hacs_*.py`
(imports, marker logic, control, history/forecast, house, plan, HA-compat). The full suite
(`for t in tests/test_*.py; do python3 "$t"; done`) runs in CI on every push.
