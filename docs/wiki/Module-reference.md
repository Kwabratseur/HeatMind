# Module reference — `custom_components/mpc_heating/`

> Since v1.25 the MPC engine (the `core/` model and every module without Home Assistant code: plan, outlook,
> ensemble, price, fit pipeline, heat flows, cooling, learning, trust, health, house) lives in the
> [moprecont](https://github.com/Kwabratseur/moprecont) library (`pip install moprecont`); the integration
> pins it in `manifest.json`. The module descriptions below still apply, under `moprecont.<name>`.
> Since v1.26 the cycle itself is `moprecont.engine.EngineCore`; `engine.py` here is the Home Assistant
> host (`ShadowEngine`): config entry, storage, recorder history, weather service calls.

What every integration module does. All configuration keys are in the
[Configuration reference](Configuration-reference.md).

## Integration modules

- **`__init__.py`** — entry setup: coordinator, platforms, services, event listeners
  (`mpc_command` for dashboard commands, `mpc_corr` for appliance decisions); state persisted in
  the config entry + storage.
- **`config_flow.py` / `options_flow.py`** — the wizard (name/rooms/house/sensors/advanced/outlook/extras)
  and the options flow; schema version + `async_migrate_entry`. The extras step takes free-form JSON
  (actuator blocks **and** engine settings such as `price_model`, `temp_sources`, `weights`, gate/master
  thresholds — see [Configuration reference](Configuration-reference.md)).
- **`coordinator.py`** — `DataUpdateCoordinator`: one MPC cycle every 15 min; publishes the status/plan
  sensors and `mpc.json`/`live.json`; writes NaN/Inf as null (JSON-safe).
- **`engine.py`** — the MPC loop: builds inputs from history + live states, runs the optimiser, applies
  trust gating, the master-release **gate veto**, the **persistent disturbance**, warm start after a
  restart, compressor-cycle protection and overrides, computes the outlook context, and owns the
  learning state (`learn_on`/`learn_off`, auto-learning budget).
- **`moprecont.core.mpc_core`** — pure numpy (no HA code, offline-testable): RC network build, equations,
  heat-delivery layer, Levenberg–Marquardt fit, Kalman filter, coordinate-descent optimiser, `PROFILES`.
- **`learn.py`** — learning modes: `start_session`/`finish_session`/`auto_acc`, per-block excitation
  levels, thermostat `probe_zones`, `master_margin`, and `apply()` which injects the probe pattern into
  the optimised plan once per cycle. Driven by `mpc_heating.learn_on`/`learn_off` and
  `switch.mpc_heating_leermodus_auto` + `number.mpc_heating_leermodus_schaal/_budget`.
- **`appliances.py`** — appliance learning (ported): `discover`/`scan` (Welch contrast per appliance×zone),
  `fan_bands`, `proposals`, `decide` (accept/reject/reset via the `mpc_corr` event), `links`/`zone_heat`
  (accepted links move appliance power into per-zone gains), `payload` for the sensors.
- **`control.py` / `criteria.py`** — control parity: setpoint writing with hysteresis, override handling,
  CV modes, compressor start/stop protection, wake/restore.
- **`cycles.py`** — compressor cycle counting (starts, short runs) for the cycling KPI.
- **`cooling.py`** — summer cooling: season switch (running-mean outdoor temperature + hysteresis +
  calendar window), dew-point-limited supply temperature (never condensing), per-zone valve control
  with hysteresis; heating plan is vetoed in summer.
- **`fan.py` / `blinds.py`** — fan model (CO2 balance, fan curve, guard limits, learned bands) and blind
  decisions (daylight model, warm-day levels, movement cost) incl. their optimiser models.
- **`dhw.py`** — tap-water detection from boiler/outlet behaviour and the DHW-aware availability in the plan.
- **`fitdata.py` / `fitpipe.py`** — recorder history loading (8-day ring) and the nightly fit pipeline:
  heat-source selection from real data, accept/reject validation, previous-model restore.
- **`forecast.py` / `outlook.py` / `ensemble.py`** — weather/price/PV forecasts, the 7-day outlook with
  calibrated ensemble bands, EV windows, battery plan, island autonomy, per-profile week simulation.
- **`price.py`** — day-ahead + ridge-regression price predictor (refit nightly, R² in Health).
- **`heatflows.py`** — heat-flow attribution (heat pump thermal/electric/nominal source, per-zone fallback
  chain) and the `sensor.mpc_heating_hf_*` sensors + `sensor.hf_data_quality`.
- **`health.py`** — capability levels (0–4), entity roles and the diagnosis checks shown on the Health tab.
- **`publish.py`** — writes `mpc.json` (plan, history, outlook, network, goals, kpi, model, learning,
  health, autonomy, sources coverage) and `live.json`; `source` label.
- **`network.py`** — RC-network block (nodes/edges/flows + `flow_hist` ring, 24 h) for the dashboard's network tab.
- **`live.py` / `week.py` / `ring.py` / `history.py`** — live snapshot values, the 7-day recorder dataset and
  ring buffers rebuilt from the recorder after a restart.
- **`plan.py` / `pareto.py`** — the 36 h plan structure and the hourly per-profile comparison (Goals tab).
- **`ev.py`** — HAEO charge-plan parsing (`forecast` attribute → W per MPC step), SoC, fallback `now_w`.
- **`discovery.py`** — house scan (`mpc_heating.discover_house`): candidate entities per role.
- **`trust.py`** — graded per-zone authority from prediction error and the fallback conditions.
- **`house.py` / `house_page.py`** — house/rooms model from the config entry and the house-page data;
  `layout` attribute drives the dynamic house map. (Presence is an engine-side block, not a separate module.)
- **`entity.py` / `sensor.py` / `switch.py` / `number.py` / `select.py` / `time.py`** — the
  [entities](Entities.md); `entity.py` holds the device, the fixed entity ids and the restore of old values.
- **`services.py` / `services.yaml`** — the [actions](Actions.md) and their error messages.
- **`actuators.py`** — everything HeatMind writes to the house, and why it did not write something.
- **`flow_common.py`** — what the wizard and the options share: the forms and the checks on sensors.
- **`repairs.py` / `incident_notify.py` / `diagnostics.py`** — repair issues, notices, the diagnostics file and the debug report (made by `moprecont.debuglog`).
- **`strings.json` / `translations/`** — every text in English and Dutch; `icons.json` the icons.

## Tests

- `tests/ha/` — the integration in a real Home Assistant: forms, actions, entities, writes, learning from
  the recorder, reload and removal.
- `tests/test_harness_*.py` — simulated houses from one room to all-electric, with sensors that fail.
- `tests/test_hacs_*.py` — single parts without Home Assistant. `tests/test_docs.py` — this wiki and the
  changelog keep up with the code.

All run in CI (`tests.yml`) on every push; the engine has its own tests in
[moprecont](https://github.com/Kwabratseur/moprecont).
