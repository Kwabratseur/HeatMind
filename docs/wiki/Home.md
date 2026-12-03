# HeatMind (MoPreCont) — Home Heating MPC

Model-predictive heating (and summer cooling) control for **Home Assistant**: it optimizes
per-room setpoints against weather and energy-price forecasts, learns the thermal behaviour of
your house from measurements, plans the week ahead with a calibrated uncertainty band, and
renders a fully generated, interactive house overview (architectural cross-section + thermal
Sankey diagram).

The controller runs as a **shadow** alongside your existing thermostat: it fits a thermal zone
model from recorder history, tracks its own prediction error, plans setpoints per zone on a
quarter-hour price/weather horizon, and only acts when it trusts itself. Everything it does is
inspectable in dashboards served straight from `/local/house/` — or in native Lovelace cards
via the HACS integration.

## Two ways to run it (HACS integration is the primary line since v1.5, 2026-12-03)

The UI (Lovelace cards + full `mpc`/house pages) lives in the companion repo
[Kwabratseur/heatmind-dashboard](https://github.com/Kwabratseur/heatmind-dashboard) — install
both via HACS. The pages are embedded in the dashboard's single JS since v1.4 (no `www/` copy
needed), and the house picture is generated in JS from this integration's config flow.

| | HACS integration (`custom_components/mpc_heating`) — **recommended** | AppDaemon apps (repo root `*.py`) — legacy |
|---|---|---|
| Install | HACS → custom repository → Install, then *Add integration* (config-flow wizard) | `bash update_mpc.sh` copies the apps into the AppDaemon apps dir |
| Config | config entry + options flow (rooms, house, sensors) | `apps.yaml` block (`apps_mpc_template.yaml`) |
| Updates | HACS update (release tags) or `bash tools/release.sh` for maintainers | `bash pull_mpc.sh`, or the one-click `input_button.mpc_update` (`mpc_updater.py`) |
| UI | `switch.mpc_heating_active` marker, `sensor.mpc_heating_status`, services `mpc_heating.refresh` / `mpc_heating.fit_now`, `custom:heatmind-card`, `view_mpc_hacs.yaml` | `www/house/mpc.html` + `house_overview.html` iframes (`view_mpc.yaml`, `view_huisoverzicht.yaml`) |
| Coexistence | while the marker is **on**, the AppDaemon engine forces itself into shadow (`hacs_marker`), so the two never write at once | — |

Both lines share the same vendored core (`custom_components/mpc_heating/core/` mirrors
`mpc_core.py`/`mpc_learn.py`/`mpc_trust.py`). See [HACS integration](HACS-integration.md) and
[docs/HACS.md](https://github.com/Kwabratseur/HeatMind/blob/release/docs/HACS.md) for the
transition design and the coexistence protocol.

## At a glance

| | |
|---|---|
| Control cycle | every 15 minutes, plan horizon 36 h (72 h when the 7-day outlook predicts a cold snap) |
| Outlook | 7 days ahead, hourly, calibrated p10–p90 band; week planning for load/EV/battery/profiles/island/comfort |
| Model | RC network per room + building mass per floor, Kalman-filtered (offset-free MPC) |
| Learning | nightly fit on ~10 days of history, accepted only if it validates better; learning mode for persistent excitation; appliance-to-room correlation learning |
| Cooling | robust summer switch (EN 16798-1 running mean + calendar window), non-condensing floor cooling above the dew point |
| Safety | graded trust per zone, comfort band (NEN-EN 16798-1), resident overrides, full fallback only on real trouble |
| Actuators | zone setpoints, supply/flow temperature, ventilation fan, blinds, boiler (DHW) setpoint, cooling valves |
| Price | EnergyZero day-ahead prices + learned price predictor beyond them |
| Dashboards | generated house overview (cross-section + Sankey), controls page, 7-day outlook, per-zone detail, health — plus native Lovelace via the integration |
| Runs with | any standard HA `climate` entity per room; a master thermostat guarding the heat pump is learned, not assumed |

## Architecture

Home Assistant provides measurements, history and the goals you set; the engine computes;
results go back to Home Assistant as setpoints and sensors, and to the dashboard as `mpc.json`.

![Architecture](../flowcharts/01_architectuur.svg)

![Modules](../flowcharts/02_modules.svg)

`MPCEngine` (AppDaemon) inherits its parts from mixins, each in its own module
(`mpc_actuators`, `mpc_learn`, `mpc_outlook`, `mpc_price`, `mpc_trust`, `mpc_cooling`,
`mpc_appliances`), uses `mpc_core` (pure numpy, no Home Assistant code, testable offline) for
the model, fit and optimiser, and `mpc_health` for capability levels and checks. The HACS
integration (`custom_components/mpc_heating/`) wraps the same core in a native
`DataUpdateCoordinator` with config flow, options flow, services and a marker switch.

## Pages

- **[Installation](Installation.md)** — both install paths, step by step.
- **[User guide](User-guide.md)** — the deep manual: every dashboard tab, daily use, preferences, learning mode.
- **[How it works](How-it-works.md)** — the model, the quarter cycle, the optimiser, trust, cooling, the 7-day outlook.
- **[HACS integration](HACS-integration.md)** — the native integration: wizard, marker switch, services, Lovelace, releases.
- **[Module reference](Module-reference.md)** — what every file does, and its key parts.
- **[Configuration reference](Configuration-reference.md)** — every `apps.yaml` key with its default.
- **[House description](House-description.md)** — `huis.yaml` and the discovery scan.
- **[House render](House-render.md)** — the generated cross-section + Sankey page.
- **[Troubleshooting](Troubleshooting.md)** — levels, checks, and what to do when something is off.

## Status

Public repository under the **MIT license** (see `LICENSE`). The code ships with a generic demo
house; your own configuration lives in your Home Assistant, never in this repo. See
`PUBLIC_FLIP.md` for the publication checklist that was applied before going public, and
`AI_USAGE.md` for how AI assistance is used and disclosed in this project.
