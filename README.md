# HeatMind — MoPreCont

<img src="logo.png" alt="HeatMind" width="120">


**Mo**del-**Pre**dictive **Cont**rol for heating, for **Home Assistant**: a suite of AppDaemon apps that
optimizes per-room setpoints against weather and energy-price forecasts, learns the thermal
behaviour of your house from measurements, and renders a fully generated, interactive house
overview (architectural cross-section + thermal Sankey diagram).

The controller runs as a shadow alongside your existing thermostat: it fits a thermal zone
model from recorder history, tracks its own prediction error, plans setpoints per zone on a
quarter-hour price/weather horizon, and only acts when it trusts itself. Everything it does is
inspectable in dashboards served straight from `/local/house/`.

> **Status (2026-12-03, v1.5.x):** the native HACS integration on branch `release` is now the
> **primary line**: full config-flow setup (rooms → house → sensors → advanced → extras),
> active control with health level 0–4, presence-aware comfort (auto `person.*`, "I'm away"
> timer, adjustable away drop, learned presence prediction), services incl.
> `mpc_heating.import_appdaemon_config` (one-click migration from an existing `apps.yaml`).
> The AppDaemon apps in the repo root are the **legacy line**, kept for reference; with the
> marker `switch.mpc_heating_active` on, they stop writing `mpc.json`/`live.json` and go to
> shadow mode automatically.
>
> **Companion repository:** the UI lives in
> [**Kwabratseur/heatmind-dashboard**](https://github.com/Kwabratseur/heatmind-dashboard) —
> install it too via HACS (category Frontend). Its cards (`custom:heatmind-*`) and the
> `custom:heatmind-page` full-page card (MPC page + generated house picture) read everything
> from this integration's sensors; since v1.4 the pages are embedded in the single
> `heatmind-dashboard.js` (srcdoc), so no separate `www/` copy is needed.
>
> Licensed under **MIT** (see `LICENSE`). AI assistance in development is disclosed in
> [AI_USAGE.md](AI_USAGE.md) (EU AI Act Art. 50 style). `PUBLIC_FLIP.md` documents what was
> neutralized before publishing. Please report issues:
> <https://github.com/Kwabratseur/HeatMind/issues>

## Install via HACS (custom integration)

[![Open your Home Assistant instance and add this repository inside HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Kwabratseur&repository=HeatMind&category=integration)

Click the button above on the device where your Home Assistant runs — it opens HACS in your
instance and pre-fills this repository. Or add it manually:

1. HACS → ⋮ → **Custom repositories** → `https://github.com/Kwabratseur/HeatMind`, category **Integration** → Add.
   (Public repo: no GitHub token needed.)
2. **HeatMind — MoPreCont (Home Heating MPC)** → **Install** → restart Home Assistant.
3. Settings → Devices & services → **Add integration** → **HeatMind (MoPreCont)** → run the wizard
   (name → rooms → house level → sensors → advanced → extras). The house picture and all
   entities follow from this config flow.
4. Migrating from AppDaemon? Put your live `apps.yaml` at `/config/apps_mpc.yaml` and call the
   service **`mpc_heating.import_appdaemon_config`** (path `apps_mpc.yaml`) — the options are
   filled in automatically and a cycle runs immediately. Health level 4 is reachable this way.
5. The marker `switch.mpc_heating_active` starts **off**: the AppDaemon MPC (if installed)
   stays in control. Turn it **on** to hand control to the integration — the AppDaemon app then
   goes to shadow mode automatically (`hacs_marker` in `apps.yaml`).
6. Install the companion UI: HACS → **heatmind-dashboard** (Frontend) → Install. Add
   `custom:heatmind-page` (`page: mpc` / `page: house`) to a dashboard; the pages are embedded
   in the JS bundle, so no `www/` copy is needed.

Manual install (same thing the button does): copy `custom_components/mpc_heating/` to
`/config/custom_components/mpc_heating/` and restart Home Assistant.

## Screenshots

**Generated house overview** - the cross-section below is *generated* from `huis.yaml` by
the house generator, which now lives in [Kwabratseur/heatmind-dashboard](https://github.com/Kwabratseur/heatmind-dashboard)
(`house_render/`), live in Home Assistant (rooms clickable, recoloured by temperature, radiator
glow with the valve state, thermal Sankey underneath). On phones the section fits the screen
width (no more fixed-width crop) and the vertical Sankey runs its ribbons through a separate
corridor to the right of the rows, so flows never cross bars or labels; the card height is
always capped to the visible screen:

![House cross-section](www/house/house_section.svg)

The MPC dashboard (`mpc.html`) and house page (`house.html`) are served from `/local/house/`
after install (`mpc.html` now lives in [Kwabratseur/heatmind-dashboard](https://github.com/Kwabratseur/heatmind-dashboard);
see the [user guide](docs/wiki/User-guide.md) for what each tab shows.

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
| `update_mpc.sh` | Installer: copies apps + dashboards with backups, checks configs |
| `apps_mpc_template.yaml` | AppDaemon app config template (fill in your zones) |
| `configuration_mpc.yaml`, `automations_mpc.yaml` | Helpers and automations to merge |

The UI elements (house generator `house_render/`, dashboards in `www/house/`, Lovelace views
`view_*.yaml`) have moved to [Kwabratseur/heatmind-dashboard](https://github.com/Kwabratseur/heatmind-dashboard),
so they install and update automatically via HACS.

## Installation (AppDaemon apps — the stable line)

Full walkthrough with troubleshooting: see the **[wiki](https://github.com/Kwabratseur/HeatMind/wiki)**.
The short version:

1. **Install AppDaemon** (HA add-on) and copy the `*.py` files to its apps directory
   (default `/homeassistant/appdaemon/apps/`).
2. Copy `apps_mpc_template.yaml` into your `apps.yaml` and fill in your zones: only `id`, `name`
   and `climate` are required; `floor`, `envelope` (W/K), `emitter` (W/K), `solar`/`internal`
   shares and `neighbours` improve the starting point of the fit. Anything you do not have
   can stay `null`; the engine picks a capability level (see the Health tab).
3. Merge `configuration_mpc.yaml` into `configuration.yaml` (switch, preference helpers,
   weather template) and restart Home Assistant.
4. Copy the UI pages from [Kwabratseur/heatmind-dashboard](https://github.com/Kwabratseur/heatmind-dashboard)
   (`www/house/`, `view_*.yaml`) to `/homeassistant/www/house/` and add the views to your
   dashboard (raw editor).
5. **Describe your house** (recommended): run the discovery scan once; it walks your HA floors
   and areas into a reviewable `huis.yaml`.
6. Run in **shadow mode** (switch off) for at least a few days: watch the 1 h / 6 h
   prediction error per zone and whether the plan looks sensible.
7. Only then switch on `input_boolean.mpc_active`.

**Thermostats:** every standard Home Assistant `climate` entity works as a zone. If a master
thermostat guards the heat pump (any brand), configure it as `master`; MPC learns the needed
offset itself.

**House drawing (optional):** `house_discovery.py` scans your zones into `huis.yaml`; the
generator in [Kwabratseur/heatmind-dashboard](https://github.com/Kwabratseur/heatmind-dashboard)
(`house_render/build_overview.py`) turns it into the cross-section + thermal Sankey page.

## Deploy / update

```
bash update_mpc.sh          # copies apps + dashboards (with backups), regenerates the overview, checks apps.yaml/configuration.yaml
bash update_mpc.sh --dry-run
```

### Updating from GitHub

`pull_mpc.sh` turns a git push into a Home Assistant update in one command. Run it on
the machine that can reach your HA configuration (SSH add-on, VS Code add-on terminal,
or a shell on the host):

```
bash pull_mpc.sh            # clone (first run) or pull (later runs), then run update_mpc.sh
bash pull_mpc.sh --dry-run  # same, but update_mpc.sh only reports
```

It works like this:

1. Clones the repository into a scratch folder (or `git pull` if it is already there);
   `--ref v28.4.1` checks out a specific tag or branch.
2. Passes every other argument straight to `update_mpc.sh` (`--dry-run`, `--yes`,
   `--no-regen`, `--ha-dir`, `--apps-dir`), which copies the apps, regenerates the house
   overview and re-checks `apps.yaml` / `configuration.yaml`.
3. No `git` on the machine? Then it downloads the repository zipball instead — same result.

The repo is private, so the first run needs a **fine-grained personal access token**
with *Contents: read* for this repository. Put it in a token file — only the token
itself, one line — and `pull_mpc.sh` picks it up automatically:

```
echo 'github_pat_...' > /homeassistant/.mpc_github_token     # or ~/.mpc_github_token
chmod 600 /homeassistant/.mpc_github_token
bash pull_mpc.sh
```

Alternatives: `GITHUB_TOKEN=... bash pull_mpc.sh`, or point `MPC_TOKEN_FILE` at any
other path. The script tests the token against the GitHub API first, so an invalid,
expired or mis-scoped token gets a clear message instead of git's cryptic
`Invalid username or token`. Once the repo is public, remove the file: an anonymous
clone just works. The script removes the token URL from the clone's `.git/config` again
after the fetch, so at rest the token only lives in the token file (chmod 600) — still use a
read-only fine-grained token. After any update: restart AppDaemon (or reload
the apps) and bump the `?v=` cache numbers in your dashboard views.

**Releases:** pushing a tag (`git tag v28.4.2 && git push --tags`) triggers
`.github/workflows/release.yml`, which packs the repository as `mpc_verwarming.zip`
(everything under `mpc/`, matching the zip convention) and attaches it to a GitHub
release. Download that zip on the HA host, unzip it, and `bash mpc/update_mpc.sh` does
the rest — the pull script and the zip end up in the same place.

**One click from Home Assistant:** put an `input_button.mpc_update` helper on a
dashboard and add the `mpc_updater` block to `apps.yaml` (see `apps_mpc.yaml`).
Pressing the button runs the whole flow *inside the AppDaemon add-on*, via the
`mpc_updater` app: pull the latest version with `pull_mpc.sh`, install with
`update_mpc.sh --yes`, refresh `pull_mpc.sh` at its fixed path. This works because
the AppDaemon container sees both the HA configuration (mounted as `/homeassistant`)
and its own apps folder (`/config/apps`); a plain `shell_command` cannot do this,
because it runs in the HA core container, which has no access to the AppDaemon
apps folder. Every update explains itself in the AppDaemon log. External tools
connected to Home Assistant (like an assistant integration) can press the button
with the `input_button.press` action.

## Documentation

Full documentation lives in **[`docs/wiki/`](docs/wiki/Home.md)** (mirrored on the
[GitHub wiki](https://github.com/Kwabratseur/HeatMind/wiki)):

- [Installation](docs/wiki/Installation.md) — step by step, with capability levels
- [User guide](docs/wiki/User-guide.md) — the deep manual: every tab, daily use, learning mode
- [How it works](docs/wiki/How-it-works.md) — the model, the cycle, the optimiser, trust and safety
- [Module reference](docs/wiki/Module-reference.md) — what every file does, and its key parts
- [Configuration reference](docs/wiki/Configuration-reference.md) — every `apps.yaml` key with its default
- [House description](docs/wiki/House-description.md), [House render](docs/wiki/House-render.md), [Troubleshooting](docs/wiki/Troubleshooting.md)
- [Roadmap](docs/ROADMAP.md) — must-haves before sharing, then HACS (AppDaemon app) and a full custom-integration path
- [HACS transition plan](docs/HACS.md) — branch `vibe/hacs-transition-b12d9f`: coexistence with a parallel HACS integration via `switch.mpc_heating_active`, config-flow wizard skeleton in `custom_components/mpc_heating/`

## Tests

```
for t in tests/test_*.py; do python3 "$t" || break; done   # full suite (needs numpy + PyYAML)
python3 tests/test_house_render.py                          # stdlib only
```

Most tests need `numpy` and `PyYAML` (`pip install numpy pyyaml`); `test_house_render.py` and
`test_house_discovery.py` run stdlib-only. GitHub Actions runs the full suite on every push.

## Repository layout note

`docs/index.html` (1.1 MB, rebuilt with `python3 docs/build_docs.py`) and
`docs/handleiding/` (user guide with screenshots) are excluded from git; see `.gitignore`.
