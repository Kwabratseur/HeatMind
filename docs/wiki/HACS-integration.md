# HACS integration (`custom_components/mpc_heating`)

HeatMind is a custom integration, installed through HACS (branch `release`; the versions are in the
[changelog](https://github.com/Kwabratseur/HeatMind/blob/release/CHANGELOG.md)). Everything is set up
in the interface. The calculations are done by the [moprecont](https://pypi.org/project/moprecont/)
library, which Home Assistant installs by itself. Companion dashboard:
[Kwabratseur/heatmind-dashboard](https://github.com/Kwabratseur/heatmind-dashboard).

It needs Home Assistant 2025.1 or newer and is tested on 2025.1, 2026.2 and 2026.10.

## Install

1. HACS → ⋮ → **Custom repositories** → `https://github.com/Kwabratseur/HeatMind`, category
   **Integration** → Add (or the README badge; the repo is public, no token needed).
2. Install **HeatMind (MoPreCont)**, restart Home Assistant.
3. Settings → Devices & services → **Add integration** → "Home Heating MPC" (`mpc_heating`) →
   wizard: name → rooms → house → sensors → advanced → extras.
4. **Configure** changes everything later. **⋮ → Reconfigure** (≥ 1.48) only asks for the outdoor, power
   and price sensor, for example after replacing one. An update never needs the wizard again.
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

The status sensor shows *Shadow* or *Active* at once when you switch.

## What it exposes

- Every switch, choice, number, time and sensor: [Entities](Entities.md).
- Eleven [actions](Actions.md), such as `mpc_heating.refresh` and `mpc_heating.fit_now`.
- `/config/www/house/mpc.json`, `live.json` and the [house picture](House-render.md) for the dashboard.
- Two events the dashboard uses: `mpc_command` (buttons) and `mpc_corr` (accept or reject an appliance).
- Diagnostics (entry → ⋮ → *Download diagnostics*), safe to attach to an issue: rooms and entities are numbered, persons,
  places and keys are left out. The [debug report](Troubleshooting.md#reporting-a-problem) on the Health tab is the same as text. And repair issues when an important sensor is gone
  for an hour, the plan keeps failing or water seems to leak.

## Lovelace / dashboard

Install the companion repo `Kwabratseur/heatmind-dashboard` via HACS
(category Frontend) and add a `custom:heatmind-page` card (`page: mpc` or `page: house`). The pages are embedded in its single JS
bundle (`tools/embed_pages.py`), so no manual `www/` copy is needed; after an update a browser cache
clear suffices. The badge on the page shows the version of the dashboard.

## Releases and updates

HACS shows the **latest GitHub release tag** as the available version. Releases are made with
`bash tools/release.sh <version>`: manifest `version` bump → commit → annotated tag `vX.Y.Z` → push;
`release.yml` then builds the GitHub release with asset `mpc_verwarming.zip`. A manifest bump alone
does nothing. See [docs/RELEASING.md](https://github.com/Kwabratseur/HeatMind/blob/release/docs/RELEASING.md).

In HA: `update.heatmind_moprecont_home_heating_mpc` → install (optionally with explicit
`version: vX.Y.Z` via `update.install`, which also works before HACS' own poll) → **always
`homeassistant.restart`** after a custom-integration update → verify the `source` attribute, health
level and a clean `mpc_heating` log.

## Quality

HeatMind follows the [quality scale](https://www.home-assistant.io/docs/quality_scale/) that Home
Assistant uses for its own integrations. The state of every rule is in
[`quality_scale.yaml`](https://github.com/Kwabratseur/HeatMind/blob/release/custom_components/mpc_heating/quality_scale.yaml):
all rules up to and including Gold are met or do not apply; strict typing (Platinum) is still open. It
is a self-assessment: the scale is only awarded to integrations that are part of Home Assistant.

Tests run on every push: the integration in a real Home Assistant (three versions), every form and
action, every write to the house, simulated houses from very small to all-electric, and a check that
every module is tested for more than 95 %.
