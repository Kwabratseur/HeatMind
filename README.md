# Home Heating MPC

Model predictive heating control for **Home Assistant**: a suite of AppDaemon apps that
optimizes per-room setpoints against weather and energy-price forecasts, learns the thermal
behaviour of your house from measurements, and renders a fully generated, interactive house
overview (architectural cross-section + thermal Sankey diagram).

The controller runs as a shadow alongside your existing thermostat: it fits a thermal zone
model from recorder history, tracks its own prediction error, plans setpoints per zone on a
quarter-hour price/weather horizon, and only acts when it trusts itself. Everything it does is
inspectable in dashboards served straight from `/local/house/`.

> **Status:** private development repo. It currently contains the author's own house
> configuration (floor plan, entity ids, dashboards). See `PUBLIC_FLIP.md` before making it
> public. No license has been chosen yet: all rights reserved.

## Screenshots

**Generated house overview** - the cross-section below is *generated* from `huis.yaml` by
`house_render/`, live in Home Assistant (rooms clickable, recoloured by temperature, radiator
glow with the valve state, thermal Sankey underneath):

![House cross-section](www/house/house_section.svg)

**Dashboards** (screenshots in `docs/screenshots/`):

| | |
|---|---|
| ![House page](docs/screenshots/house.jpg) | ![Controls page](docs/screenshots/regeling.jpg) |
| *House page: cross-section + control bar* | *Controls page: plan per zone* |
| ![Rooms](docs/screenshots/rooms.jpg) | ![Goals](docs/screenshots/doelen.jpg) |
| *Per-room panel: temperature, preference, override* | *Goals: profiles, air quality, cost breakdown* |
| ![7 days](docs/screenshots/week.jpg) | ![Phone](docs/screenshots/phone.jpg) |
| *7-day outlook with calibrated uncertainty band* | *Control bar on a phone* |

## What is in the box

| File / folder | Role |
|---|---|
| `mpc_engine.py` | The MPC loop: re-plans zone setpoints every 15 min on quarter-hour prices and hourly weather |
| `mpc_core.py` | Thermal zone model (state space: envelope, solar, internal gains, emitters, zone coupling) |
| `mpc_learn.py` | Online model fit from recorder history (first fit reads ~10 days, then incremental) |
| `mpc_trust.py` | Confidence tracking: prediction error per horizon gates whether MPC is allowed to steer |
| `mpc_actuators.py` | Goals (euro-cost weights), ventilation and blinds; writes setpoints to standard HA climate entities |
| `mpc_outlook.py` | 7-day energy outlook with a calibrated uncertainty band; boiler (DHW) setpoint advice |
| `mpc_price.py` | Electricity price predictor beyond the published day-ahead prices |
| `mpc_health.py` | Self-diagnosis: levels show which data is present and what the next level needs |
| `heat_flows.py` | Measured heat balance (W) per room and per category (walls, windows, roof, ventilation, ...) |
| `house_discovery.py` | Scans your Home Assistant zones into a `huis.yaml` house description |
| `house_render/` | Generator: `huis.yaml` + installation yaml + snapshot → section SVG + interactive overview |
| `www/house/` | Dashboards (house overview, house controls, MPC status) served from `/local/house/` |
| `update_mpc.sh` | Installer: copies apps + dashboards with backups, regenerates the house overview, checks configs |
| `apps_mpc_template.yaml` | AppDaemon app config template (fill in your zones) |
| `configuration_mpc.yaml`, `automations_mpc.yaml`, `view_*.yaml` | Helpers, automations and dashboard views to merge |

## Installation

Full walkthrough with troubleshooting: see the **[wiki](https://github.com/Kwabratseur/home-heating-mpc/wiki)**.
The short version:

1. **Install AppDaemon** (HA add-on) and copy the `*.py` files to its apps directory
   (default `/homeassistant/appdaemon/apps/`).
2. Copy `apps_mpc_template.yaml` into your `apps.yaml` and fill in your zones: only `id`, `name`
   and `climate` are required; `floor`, `envelope` (W/K), `emitter` (W/K), `solar`/`internal`
   shares and `neighbours` improve the starting point of the fit. Anything you do not have
   can stay `null`; the engine picks a capability level (see the Health tab).
3. Merge `configuration_mpc.yaml` into `configuration.yaml` (switch, preference helpers,
   weather template) and restart Home Assistant.
4. Copy `www/house/` to `/homeassistant/www/house/` and add the views from `view_mpc.yaml`,
   `view_huis.yaml` and `view_huisoverzicht.yaml` to your dashboard (raw editor).
5. **Describe your house** (recommended): run the discovery scan once; it walks your HA floors
   and areas into a reviewable `huis.yaml`.
6. Run in **shadow mode** (switch off) for at least a few days: watch the 1 h / 6 h
   prediction error per zone and whether the plan looks sensible.
7. Only then switch on `input_boolean.mpc_active`.

**Thermostats:** every standard Home Assistant `climate` entity works as a zone. If a master
thermostat guards the heat pump (any brand), configure it as `master`; MPC learns the needed
offset itself.

**House drawing (optional):** `house_discovery.py` scans your zones into `huis.yaml`, and

```
python3 house_render/build_overview.py huis.yaml installatie.yaml snapshot.json house_overview.html
```

generates the cross-section + thermal Sankey page. `update_mpc.sh` does this for you on
every update (step 4), so the drawing always follows your `huis.yaml`.

## Deploy / update

```
bash update_mpc.sh          # copies apps + dashboards (with backups), regenerates the overview, checks apps.yaml/configuration.yaml
bash update_mpc.sh --dry-run
```

## Documentation

Full documentation lives in **[`docs/wiki/`](docs/wiki/Home.md)** (mirrored on the
[GitHub wiki](https://github.com/Kwabratseur/home-heating-mpc/wiki)):

- [Installation](docs/wiki/Installation.md) — step by step, with capability levels
- [User guide](docs/wiki/User-guide.md) — the deep manual: every tab, daily use, learning mode
- [How it works](docs/wiki/How-it-works.md) — the model, the cycle, the optimiser, trust and safety
- [Module reference](docs/wiki/Module-reference.md) — what every file does, and its key parts
- [Configuration reference](docs/wiki/Configuration-reference.md) — every `apps.yaml` key with its default
- [House description](docs/wiki/House-description.md), [House render](docs/wiki/House-render.md), [Troubleshooting](docs/wiki/Troubleshooting.md)

## Tests

```
python3 tests/test_house_render.py     # stdlib only
```

`tests/test_network.py` and `tests/test_house_discovery.py` need `numpy` and `PyYAML`
(`pip install numpy pyyaml`). GitHub Actions runs the stdlib tests on every push.

## Repository layout note

`docs/index.html` (1.1 MB, rebuilt with `python3 docs/build_docs.py`) and
`docs/handleiding/` (user guide with screenshots) are excluded from git; see `.gitignore`.
