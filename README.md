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

## What is in the box

| File / folder | Role |
|---|---|
| `custom_components/mpc_heating/` | The integration: config flow, 15-min MPC cycle (`engine.py`, `plan.py`), nightly fit (`fitdata.py`, `fitpipe.py`), learning modes (`learn.py`, `appliances.py`), 7-day outlook (`ensemble.py`), health (`health.py`), heat flows (`heatflows.py`), actuators |
| `custom_components/mpc_heating/core/` | The thermal model (`mpc_core.py`: state space, Kalman estimator, optimiser) and its helpers |
| `docs/` | Wiki sources, roadmap, release notes process |
| `tests/` | Offline tests (`python3 tests/test_*.py`, also run in CI) |

The dashboard pages, the house drawing and the Lovelace card live in
[Kwabratseur/heatmind-dashboard](https://github.com/Kwabratseur/heatmind-dashboard) and install via HACS.

The AppDaemon apps that HeatMind started as are retired and removed from the tree (still in the
git history). Their configuration can be imported once with `mpc_heating.import_appdaemon_config`.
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
```

The tests need `numpy` and `PyYAML` (`pip install numpy pyyaml`). GitHub Actions runs the full suite on every push.

## Repository layout note

`docs/index.html` (1.1 MB, rebuilt with `python3 docs/build_docs.py`) and
`docs/handleiding/` (user guide with screenshots) are excluded from git; see `.gitignore`.
