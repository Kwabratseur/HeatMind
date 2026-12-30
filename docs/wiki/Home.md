# HeatMind — Home Heating MPC

![HeatMind](https://raw.githubusercontent.com/Kwabratseur/HeatMind/release/docs/images/hero.png)

Model-predictive heating control for **Home Assistant**, distributed as a HACS integration
(`custom_components/mpc_heating`, repo `Kwabratseur/HeatMind`, branch `release`). It optimises
per-room setpoints against weather and energy-price forecasts, learns the thermal behaviour of
your house from recorder history, plans the week ahead with a calibrated uncertainty band, and
publishes everything to native HA entities plus `mpc.json` for the companion dashboard.

The controller runs as a **shadow** by default: it fits a thermal zone model from history, tracks
its own prediction error, plans setpoints per zone on a quarter-hour price/weather horizon, and only
writes when you switch `switch.mpc_heating_active` **on**. Everything is inspectable: the Health
checks in HA, the `mpc_heating` log, and the dashboard pages.

> **This wiki describes only the HACS integration.** The legacy AppDaemon apps that used to live at
> the repo root (`mpc_engine.py`, `apps.yaml`, `update_mpc.sh`, …) are retired as of 2026-12-03 and
> are no longer documented; the integration is the single supported line. Historical design docs
> (`docs/HACS.md`, `docs/UI-LOVELACE.md`) are kept as background only.

> 📖 **New here? Follow the [step-by-step Setup guide](Setup-guide.md)** — every wizard screen and field explained, from install to battery control.

## See what it does

- **In Home Assistant**: the question mark at the top of every dashboard page opens a two-minute tour and answers
  questions such as *Why is HeatMind doing this now?* *Explain every field* tells you what anything you point at is. See
  [the guided tour](Diorama.md#start-with-the-tour) and [Explain every field](Diorama.md#explain-every-field).
- **Before you install or buy anything**: the app [HeatMind Lab](HeatMind-Lab.md) simulates a house on your own
  computer. One click answers questions such as *Is a bigger battery worth it?*

## Install

1. HACS → ⋮ → **Custom repositories** → `https://github.com/Kwabratseur/HeatMind`, category **Integration** → Add (or the README badge).
2. Install **HeatMind (MoPreCont)** and restart Home Assistant.
3. Settings → Devices & services → **Add integration** → "Home Heating MPC" → config-flow wizard:
   name → rooms → the building → heating and hot water → energy → weather → presence.
4. Install the companion UI repo [Kwabratseur/heatmind-dashboard](https://github.com/Kwabratseur/heatmind-dashboard)
   (HACS, category Frontend) and add a `custom:heatmind-page` card (`page: mpc`, `page: house` or `page: diorama`).

See [Installation](Installation.md) for the full walkthrough and [HACS integration](HACS-integration.md)
for everything the integration exposes.

## At a glance

| | |
|---|---|
| Control cycle | every 15 minutes, plan horizon 36 h (up to 72 h when the 7-day outlook predicts a cold snap within your *Anticipation time*) |
| Outlook | 7 days ahead, hourly, calibrated p10–p90 band; per-day load/EV/battery/profiles/island/comfort |
| Model | RC network per room + building mass per floor, Kalman-filtered (offset-free MPC) |
| Learning | automatic fit on ~10 days of history (accepted only if it validates better); optional low-amplitude auto-learn probes (`learn_auto`) |
| Safety | graded trust per zone, comfort band (NEN-EN 16798-1), resident overrides, full fallback only on real trouble |
| Actuators | zone setpoints, supply setpoint, ventilation fan, blinds, boiler (DHW) setpoint |
| Price | day-ahead prices with forecast attribute + learned price predictor beyond them |
| Dashboards | companion dashboard repo: house overview (cross-section + Sankey), controls page with 7-day outlook, per-zone detail and health, and [Diorama](Diorama.md) in 3D |
| Try it first | [HeatMind Lab](HeatMind-Lab.md), an app for Linux, Windows and macOS with the same engine and a simulated house |
| Heat source | heat pump, gas boiler, district heating or electric boiler, and another one for the tap water if you like |
| Runs with | any standard HA `climate` entity per room; capability level adapts to the sensors you have (levels 0–4) |

## Architecture

Home Assistant provides measurements, history and your goals; the engine computes; results go back
as setpoints and `mpc_heating.*` entities, and to the dashboard as `mpc.json` / `live.json`.

`custom_components/mpc_heating/` wraps the pure-numpy engine from the [moprecont](https://github.com/Kwabratseur/moprecont) library (`moprecont.core.mpc_core`: model, fit,
optimiser) in a native `DataUpdateCoordinator` with config flow, options flow, services and the
marker switch. Long jobs (fit, outlook, profile comparison) run in background threads so a cycle
stays seconds. The flowcharts in `docs/flowcharts/` depict this same core.

## Pages

- **[Installation](Installation.md)** — install via HACS, step by step, capability levels.
- **[Heat sources](Heat-sources.md)** — heat pump, gas boiler, district heating, electric boiler: what to fill in for each.
- **[Diorama and the guided tour](Diorama.md)** — your house in 3D, and a tour and questions on every page.
- **[HeatMind Lab](HeatMind-Lab.md)** — the app: worked examples, how to read the results, and letting an AI assistant work with it.
- **[User guide](User-guide.md)** — daily use: control bar, tabs, preferences, health.
- **[How it works](How-it-works.md)** — the model, the quarter cycle, the optimiser, trust, the 7-day outlook.
- **[HACS integration](HACS-integration.md)** — entities, services, marker switch, Lovelace, releases.
- **[Module reference](Module-reference.md)** — what every integration module does.
- **[Entities](Entities.md)** — every switch, slider and sensor.
- **[All settings](Settings.md)** — every form field with its explanation, made from the forms themselves.
- **[Configuration reference](Configuration-reference.md)** — the keys behind the settings, the health levels and the JSON block.
- **[House & rooms](House-description.md)** — how rooms, floors and sensors are configured.
- **[Troubleshooting](Troubleshooting.md)** — health checks, levels, and what to do when something is off.

## Status

Public repository under the **MIT license**. The code ships with a generic demo house; your own
configuration lives in your Home Assistant config entry, never in this repo. See `PUBLIC_FLIP.md`
for the publication checklist (incl. the privacy scan) and `AI_USAGE.md` for the AI-usage disclosure.
