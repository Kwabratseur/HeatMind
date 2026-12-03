# HACS integration (custom_components/mpc_heating)

The repo's primary line (branch `release`, v1.5.x) is this native Home Assistant integration,
installable via HACS. It reuses the same MPC core (vendored in `custom_components/mpc_heating/core/`)
and is fully config-flow driven. It writes to your heating when the marker
`switch.mpc_heating_active` is **on** (default off = shadow); the legacy AppDaemon apps then
stop writing automatically. Companion UI: [Kwabratseur/heatmind-dashboard](https://github.com/Kwabratseur/heatmind-dashboard). The full transition design (Dutch) is in
[docs/HACS.md](https://github.com/Kwabratseur/HeatMind/blob/release/docs/HACS.md).

## Install

1. HACS → ⋮ → **Custom repositories** → `https://github.com/Kwabratseur/HeatMind`, category
   **Integration** → Add. (Or use the "Add to HACS" badge in the README.)
2. Install **HeatMind (MoPreCont)** in HACS and restart Home Assistant.
3. Settings → Devices & services → **Add integration** → "Home Heating MPC" (domain
   `mpc_heating`) → walk the wizard: name → rooms (name, climate entity, temperature sensor)
   → house (floor envelope, calibration, attic sensors) → optional sensors (outdoor
   temperature, heat-pump power, price).
4. The options flow lets you edit rooms/house/sensors later without re-running the wizard.
   A HACS code update never requires the wizard again unless the config schema version changes
   (`async_migrate_entry` handles that).

Manual install without HACS: copy `custom_components/mpc_heating/` to
`config/custom_components/mpc_heating/` and restart HA.

## Coexistence with the AppDaemon line (the marker switch)

Two controllers must never write to the same thermostats at once, so there is one explicit,
visible owner:

| Situation | Behaviour |
|---|---|
| `switch.mpc_heating_active` **off** (default) | AppDaemon MPC does everything; the integration only reads and snapshots |
| `switch.mpc_heating_active` **on** | the AppDaemon engine sees `hacs_marker` in `apps.yaml` and forces itself into shadow mode; the integration may write |
| `input_boolean.mpc_active` off | unchanged: AppDaemon MPC in shadow regardless of the marker |

The marker switch restores its state after a restart and defaults to off (safe). Transitions
are logged as events and are visible in `mpc.json` (`hacs_marker` / `hacs_active`). Set
`hacs_marker: ""` in `apps.yaml` to disable the check entirely.

## What it exposes

- `switch.mpc_heating_active` — the marker (see above).
- `sensor.mpc_heating_status` — the 15-minute coordinator snapshot (zones, sensors, rooms)
  plus the marker state as attributes; renders in any Lovelace card without the `mpc.json`
  iframe.
- Services (domain `mpc_heating`): **`refresh`** forces a new MPC cycle (plan + snapshot),
  **`fit_now`** fits the thermal model on recent recorder history and persists it
  (`services.yaml`).
- Config entry with schema `VERSION` and migration; entity ids are chosen in the wizard and
  editable in the options flow.

## Lovelace

- `view_mpc_hacs.yaml` — a mixed native view: `custom:heatmind-card` (copy
  `www/heatmind/heatmind-card.js` to `/config/www/heatmind/` and add it as a dashboard
  resource of type *module*) plus plain `entities` cards for the marker, the master switch and
  the status sensor. The iframe views (`view_mpc.yaml`, `view_huis.yaml`,
  `view_huisoverzicht.yaml`) keep working as the rich fallback.
- The conversion study (element → card mapping, custom card roadmap) is in
  [docs/UI-LOVELACE.md](https://github.com/Kwabratseur/HeatMind/blob/release/docs/UI-LOVELACE.md).

## Releases and updates

HACS shows the **latest GitHub release tag** as the available version (the manifest `version`
on the default branch only matters when no releases exist). Releases are made with
`bash tools/release.sh <version>`: manifest bump → commit → tag `vX.Y.Z` → push; a workflow
then builds `mpc_verwarming.zip` as a release asset. See
[docs/RELEASING.md](https://github.com/Kwabratseur/HeatMind/blob/release/docs/RELEASING.md).
After a HACS update: restart HA, then re-add the integration if needed (Devices & services).

## Tests

The integration has its own offline tests (`tests/test_hacs_*.py`: imports, config-flow
markers, coordinator, plan, history/forecast, house building, HA-compat shims). The full
suite runs in CI on every push.
