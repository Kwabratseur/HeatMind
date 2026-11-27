# Home Heating MPC

Model predictive heating control for **Home Assistant**: a suite of AppDaemon apps that optimizes
per-room setpoints against weather and energy-price forecasts, learns the thermal behaviour of your
house from measurements, and renders a fully generated, interactive house overview (architectural
cross-section + thermal Sankey diagram).

The controller runs as a **shadow** alongside your existing thermostat: it fits a thermal zone model
from recorder history, tracks its own prediction error, plans setpoints per zone on a quarter-hour
price/weather horizon, and only acts when it trusts itself. Everything it does is inspectable in
dashboards served straight from `/local/house/`.

## At a glance

| | |
|---|---|
| Control cycle | every 15 minutes, plan horizon 36 h |
| Outlook | 7 days ahead, hourly, with a calibrated p10–p90 band |
| Model | RC network per room + building mass per floor, Kalman-filtered (offset-free MPC) |
| Learning | nightly fit on ~10 days of history; accepted only if it validates better; learning mode for persistent excitation |
| Safety | graded trust per zone, comfort band (NEN-EN 16798-1), resident overrides, full fallback only on real trouble |
| Actuators | zone setpoints, supply/flow temperature, ventilation fan, blinds, boiler (DHW) setpoint |
| Price | EnergyZero day-ahead prices + learned price predictor beyond them |
| Dashboards | house overview (generated drawing + Sankey), controls ("Regeling"), 7-day outlook, per-zone detail, health |
| Runs with | any standard HA `climate` entity per room; a master thermostat guarding the heat pump is learned, not assumed |

## Architecture

Home Assistant provides measurements, history and the goals you set; AppDaemon computes; results go
back to Home Assistant as setpoints and sensors, and to the dashboard as `mpc.json`.

See the flowcharts in the main repository
([architecture](https://github.com/Kwabratseur/home-heating-mpc/blob/main/docs/flowcharts/01_architectuur.svg) and
[modules](https://github.com/Kwabratseur/home-heating-mpc/blob/main/docs/flowcharts/02_modules.svg)).

`MPCEngine` is the AppDaemon app. It inherits its parts from mixins, each in its own module
(`mpc_actuators`, `mpc_learn`, `mpc_outlook`, `mpc_price`, `mpc_trust`), uses `mpc_core`
(pure numpy, no Home Assistant code, testable offline) for the model, fit and optimiser,
and `mpc_health` for capability levels and checks.

## Pages

- **[Installation](Installation.md)** — step by step, from a clean Home Assistant to a running MPC.
- **[User guide](User-guide.md)** — the deep manual: every dashboard tab, daily use, preferences, learning mode.
- **[How it works](How-it-works.md)** — the model, the quarter cycle, the optimiser, trust and safety.
- **[Module reference](Module-reference.md)** — what every file does, and its key parts.
- **[Configuration reference](Configuration-reference.md)** — every `apps.yaml` key with its default.
- **[House description](House-description.md)** — `huis.yaml` and the discovery scan.
- **[House render](House-render.md)** — the generated cross-section + Sankey page.
- **[Troubleshooting](Troubleshooting.md)** — levels, checks, and what to do when something is off.

## Status

Private development repo. It contains the author's own house configuration; see `PUBLIC_FLIP.md`
before making it public. No license has been chosen yet: all rights reserved.
