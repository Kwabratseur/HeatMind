# Module reference — `custom_components/mpc_heating/`

What every integration module does. All configuration keys are in the
[Configuration reference](Configuration-reference.md).

> The Python files at the **repo root** (`mpc_engine.py`, `mpc_core.py`, `mpc_learn.py`, …) are the
> retired AppDaemon line (stopped 2026-12-03). They are kept in history for reference only — do not
> deploy them; the live code is under `custom_components/mpc_heating/` (with the pure core vendored
> in `core/`).

## Integration modules

- **`__init__.py`** — entry setup: coordinator, platforms, services, update listener; state persisted in the config entry + storage.
- **`config_flow.py` / `options_flow.py`** — the wizard (name/rooms/house/sensors/advanced/extras) and the options flow; schema version + `async_migrate_entry`.
- **`coordinator.py`** — `DataUpdateCoordinator`: one MPC cycle every 15 min; publishes the status/plan sensors and `mpc.json`/`live.json`; writes NaN/Inf as null (JSON-safe).
- **`engine.py`** — the MPC loop: builds inputs from history + live states, runs the optimiser, applies trust gating and overrides, computes the outlook context.
- **`core/mpc_core.py`** — pure numpy (no HA code, offline-testable): RC network build, equations, heat-delivery layer, Levenberg–Marquardt fit, Kalman filter, coordinate-descent optimiser, `PROFILES`.
- **`core/mpc_learn.py`** — learning-session logic (AppDaemon-era module, vendored); the HACS engine uses the lighter `learn.py` probe decision instead. Explicit multi-day learning sessions are **not** wired in HACS.
- **`learn.py`** — auto-learn probe decision (`decide_probe`/`register_probe`): fires only with `learn_auto` on and trust alpha ≥ 0.8, max one probe per `probe_min_hours`, within the daily budget.
- **`ensemble.py` / `outlook.py`** — the 7-day outlook: 40-member ensemble over uncertain outdoor temperature, sun, internal gains and model error, calibrated daily per lead; per-day energy/cost, hourly bands, EV windows, battery, island autonomy, profiles, cold-snap detection.
- **`health.py`** — capability levels (0–4), entity roles and the diagnosis checks shown on the Health tab.
- **`publish.py`** — writes `mpc.json` (plan, history, outlook, network, goals, kpi, model, health, autonomy) and `live.json`; `source` label.
- **`network.py`** — RC-network block (nodes/edges/flows + `flow_hist` ring, 24 h) for the dashboard's network tab.
- **`live.py` / `week.py`** — live snapshot values and the 7-day recorder dataset (ring buffer rebuilt from the recorder after a restart).
- **`ev.py`** — HAEO charge-plan parsing (`forecast` attribute → W per MPC step).
- **`presence.py` (engine-side presence block)** — presence state, away drop (`away_k`), week history + prediction.
- **`sensor.py` / `switch.py` / `number.py` / `select.py` / `time.py` / `binary_sensor.py`** — the `mpc_heating.*` entities (status, plan, heat-flows, marker switch, control entities).
- **`services.yaml`** — `refresh`, `fit_now`, `presence_control`, `import_appdaemon_config`.
- **`house.py` / `house_page.py` / `house_render/`** — house/rooms model from the config entry and the (dashboard-side) house page data; `layout` attribute drives the dynamic house map.
- **`appliances.py`** — data-only stub; appliance learning was **not** ported from AppDaemon (the sensor says so honestly).

## Tests

`tests/test_hacs_*.py` — integration offline tests (imports, config flow, coordinator, plan,
forecast, house, HA-compat shims); `tests/test_network.py` etc. cover the vendored core. Full suite
runs in CI (`tests.yml`).
