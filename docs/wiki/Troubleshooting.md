# Troubleshooting

Start on the **Health tab**: it shows the capability level, what the next level needs, the model in
use and the last fit attempt with its reason, learned behaviour, and a diagnosis report where
every check says what was found and what to do about it.

## The engine will not start / plan

- **Level 0 missing**: check that every zone's `climate` entity exists and that `t_out` is a real
  sensor with a numeric state. The Health report lists what was found.
- **No model yet**: the first fit (bootstrap) loads ~10 days of history and can take minutes; the
  cycle waits for it. Look at Health for "fit running" and at the AppDaemon log for errors.
- **`apps.yaml` not picked up**: the block must be top-level under `mpc_engine:` with
  `module: mpc_engine` and `class: MPCEngine`; restart AppDaemon after changes.
- **Keys behaving unexpectedly**: everything you leave out falls back to the example house in
  `mpc_engine.py`. Set keys from `apps_mpc_template.yaml` explicitly, even as `null`.

## Prediction error stays large

- Check on Health which zones drive the error. A zone at its parameter bounds needs excitation:
  run the **learning mode** (2–3 days).
- Check the **solar ratio** on Health: a wrong `sol_ratio_h` (windows vs panels) shows up as a
  sun-dependent error.
- **Uncontrolled rooms** on the house page tell their own story: measured, predicted 6 h ago and
  expectation. A structural gap there usually means a wrong neighbour or floor assignment in
  `huis.yaml`.
- The **master release**: if the heat pump does not do what the plan says, check the release curve
  on Health (x50/x90) and whether MPC keeps the master at own temperature + x90 + 0.2 K.
- `refit` only accepts a model that predicts the last 2 days at least 5 % better (open loop) or
  10 % better closed-loop. That is intentional: with 2 days of validation data, a few percent is
  noise. Use *Previous model* to compare directly.

## Comfort problems

- **A zone is back on its normal setpoint**: it was "held" (too cold while MPC gave it less heat)
  or its authority reached 0 because its 1 h error grew. Health shows why; the hold lifts after
  `zone_hold_hours` (2 h).
- **Full fallback** (MPC writes nothing): no fitted model, validation error above
  `quality_rmse_stop` (1.5 K), mean 1 h error above 1.5 K for 3 cycles, or more than half the
  zones held. Fix the model (learning mode, `huis.yaml` review), then let it grow back — trust is
  graded, not switched.
- **Too warm in the sun**: the master veto blocks release when the coming hour has >1500 W sun on
  the windows while the house is not cold. The reason is on the master card and in the log.
- **Cold shower**: the boiler setpoint advice loads the tank in the cheapest hours. If you have
  `input_boolean.mpc_boiler_actief` on and run out, check the boiler card (how often it loaded) and
  the price ranking; `dhw_stats` learns the start deficit.

## Cycling

Above 24 starts per day or more than 7 short runs per week, Health warns. Fixes: a profile with a
higher **quiet** weight (`w_cycle`), check whether short runs are DHW (they count too), and check
the emitter capacity (a small `UA` means the heat pump cycles to hold a setpoint).

## State and recovery

- `state.json` (default `/homeassistant/mpc/state.json`) holds the model + logbook. Deleting it
  means learning again; keep backups with it.
- Raising `MODEL_VERSION` forces a fresh fit while keeping history.
- *Previous model* restores the model before the last accepted fit.
- After a `huis.yaml` change the engine carries learned values over (per room and floor) and
  refits in the background; the event shows under Events.

## Commands (also from automations)

Fire the HA event `mpc_command` with `cmd`: `refit`, `restore`, `learn_on`/`learn_off`,
`clear_override` (`zone`), `discover`. The dashboard sends these from the Health tab; a script or
automation can too.

## Dashboards

- The house page shows a snapshot outside HA: that is by design — open it through the HA view
  (`view_huisoverzicht.yaml`) for the live version.
- After updating `www/house/*.html`, bump the iframe `?v=N` in the views, or the browser may serve
  the old file from cache.
- Values not updating: the controls page reads `mpc.json`; if it stalls, check that AppDaemon can
  write to `/homeassistant/www/house/` and reload the page.

## HACS integration

- **Import errors after an update** (`Unexpected exception importing platform ...` in
  Settings → System → Logs): broken `config_flow`/`__init__`. `tests/test_hacs_imports.py`
  and `test_hacs_ha_compat.py` cover this offline; fix the import and reinstall via HACS.
- **Marker switch missing**: the integration creates `switch.mpc_heating_active` on setup; if
  it is gone after a restart, check that the config entry is still enabled (Settings → Devices
  & services). It restores its previous state; default is **off**.
- **Both systems write at once**: that cannot happen by design — while the marker is on, the
  AppDaemon engine forces shadow (`hacs_marker`). If you disabled the check with
  `hacs_marker: ""`, you own the coordination.
- **Services do nothing**: `mpc_heating.refresh` / `mpc_heating.fit_now` need the integration
  loaded; check the domain is `mpc_heating` and the entry is enabled.
- **No HACS update offered**: HACS compares the installed manifest version with the latest
  release **tag**. Releases are made with `bash tools/release.sh <version>` — a manifest bump
  alone does nothing (see [Releasing](https://github.com/Kwabratseur/HeatMind/blob/release/docs/RELEASING.md)).

## Tests (offline sanity check)

```
for t in tests/test_*.py; do python3 "$t" || break; done   # full suite (20 files); also in CI
python3 tests/test_house_render.py     # stdlib only
python3 tests/test_network.py          # numpy + PyYAML
```
