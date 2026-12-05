# HACS integration (`custom_components/mpc_heating`)

The HACS integration is the **only** supported way to run HeatMind (branch `release`, current
release v1.16.2). It is fully config-flow driven and wraps the pure-numpy MPC engine from the [moprecont](https://pypi.org/project/moprecont/) library (formerly vendored in
`custom_components/mpc_heating/core/`. The legacy AppDaemon apps at the repo root are retired
(2026-12-03) and no longer write anything. Companion UI:
[Kwabratseur/heatmind-dashboard](https://github.com/Kwabratseur/heatmind-dashboard).

## Install

1. HACS → ⋮ → **Custom repositories** → `https://github.com/Kwabratseur/HeatMind`, category
   **Integration** → Add (or the README badge; the repo is public, no token needed).
2. Install **HeatMind (MoPreCont)**, restart Home Assistant.
3. Settings → Devices & services → **Add integration** → "Home Heating MPC" (`mpc_heating`) →
   wizard: name → rooms → house → sensors → advanced → extras.
4. Options flow (entry → ⋮ → Configure) edits everything later; a HACS code update never requires
   the wizard again unless the config schema version changes (`async_migrate_entry`).
5. One-time migration from an old AppDaemon install: copy the live `apps.yaml` to
   `/config/apps_mpc.yaml`, call `mpc_heating.import_appdaemon_config` — options are mapped
   automatically.

Manual install without HACS: copy `custom_components/mpc_heating/` to
`config/custom_components/mpc_heating/` and restart HA.

## The marker switch — who is in charge

`switch.mpc_heating_active` is the single owner of the heating:

| State | Behaviour |
|---|---|
| **off** (default, restored after restart) | shadow mode: the integration computes and publishes the plan but writes nothing |
| **on** | the integration writes zone setpoints, supply setpoint, fan, blinds, boiler setpoint |

The marker state is visible in `mpc.json` (`hacs_marker`) and the dashboard shows the HACS badge.
Since the AppDaemon line is retired there is no second writer anymore; the switch now simply means
"MPC steers" vs "shadow".

## What it exposes

- `switch.mpc_heating_active` — the marker switch.
- `sensor.mpc_heating_status` — the 15-minute coordinator snapshot (zones, sensors, health,
  level, layout) as attributes; `source: "mpc_heating (HACS)"` identifies the writer.
- `sensor.mpc_heating_plan` and the heat-flow sensors (`sensor.mpc_heating_hf_*`), also labelled
  with the source.
- Control entities under the `mpc_heating` device: profile/CV/air/comfort-class selects, night
  window (time + min), `number.mpc_heating_offset`, `number.mpc_heating_bezoekers`,
  per-zone `number.mpc_heating_voorkeur_<zone>`, weights for the "Eigen" profile, presence
  override, boiler switch, away settings (`number.mpc_heating_away_k` / `_away_hours`),
  auto-learning (`switch.mpc_heating_leermodus_auto`, `number.mpc_heating_leermodus_schaal`,
  `number.mpc_heating_leermodus_budget`).
- Sensors for appliance learning: `sensor.mpc_appliance_correlations`, `sensor.mpc_appliance_links`.
- Services (domain `mpc_heating`): `refresh` (force a plan cycle), `fit_now`, `restore_model`,
  `learn_on` / `learn_off` (learning session), `outlook_now`, `discover_house` (house/appliance scan),
  `presence_control`, `import_state`, `import_appdaemon_config`. Dashboard buttons fire the
  `mpc_command` event (refit, restore, learn_on/off, clear_override, discover); appliance
  accept/reject goes over the `mpc_corr` event.
- Publishes `/config/www/house/mpc.json` + `live.json` for the dashboard.

## Lovelace / dashboard

Install the companion repo `Kwabratseur/heatmind-dashboard` (current release **v1.6.10**) via HACS
(category Frontend) and add a `custom:heatmind-page` card (`page: mpc` or `page: house`). The pages are embedded in its single JS
bundle (`tools/embed_pages.py`), so no manual `www/` copy is needed; after an update a browser cache
clear suffices. The version shown in the source badge is `window.__heatmindDashV` — bumped manually
at each dashboard release. The historical conversion study is in
[docs/UI-LOVELACE.md](https://github.com/Kwabratseur/HeatMind/blob/release/docs/UI-LOVELACE.md).

## Releases and updates

HACS shows the **latest GitHub release tag** as the available version. Releases are made with
`bash tools/release.sh <version>`: manifest `version` bump → commit → annotated tag `vX.Y.Z` → push;
`release.yml` then builds the GitHub release with asset `mpc_verwarming.zip`. A manifest bump alone
does nothing. See [docs/RELEASING.md](https://github.com/Kwabratseur/HeatMind/blob/release/docs/RELEASING.md).

In HA: `update.heatmind_moprecont_home_heating_mpc` → install (optionally with explicit
`version: vX.Y.Z` via `update.install`, which also works before HACS' own poll) → **always
`homeassistant.restart`** after a custom-integration update → verify the `source` attribute, health
level and a clean `mpc_heating` log.

## Tests

`tests/test_hacs_*.py` cover the integration offline (imports, config-flow markers, coordinator,
plan, history/forecast, house building, HA-compat shims); the full suite runs in CI
(`.github/workflows/tests.yml`) on every push.
