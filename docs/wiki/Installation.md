# Installation

Two ways to run HeatMind, both from this one repository:

- **Option A — HACS integration** (recommended for new installs): native config-flow wizard,
  options flow, services, marker switch, Lovelace card. See [HACS integration](HACS-integration.md).
- **Option B — AppDaemon apps**: the classic package at the repo root; `git clone` (or download)
  and `bash update_mpc.sh` does the copying for you. Continue below.

Both can even run side by side during a transition — the marker switch
`switch.mpc_heating_active` decides who is in charge ([HACS integration](HACS-integration.md#coexistence-with-the-appdaemon-line-the-marker-switch)).

## Option A: HACS integration (short)

1. HACS → ⋮ → **Custom repositories** → `https://github.com/Kwabratseur/HeatMind`, category **Integration** → Add (or the README badge).
2. Install **HeatMind (MoPreCont)**, restart Home Assistant.
3. Settings → Devices & services → **Add integration** → "Home Heating MPC" → wizard: name → rooms → house → sensors → advanced → extras.
4. Migrating from an existing AppDaemon setup: copy the live `apps.yaml` to `/config/apps_mpc.yaml` and call
   service `mpc_heating.import_appdaemon_config` (path: `apps_mpc.yaml`) — options are filled automatically and a cycle runs at once.
5. Install the companion UI repo [Kwabratseur/heatmind-dashboard](https://github.com/Kwabratseur/heatmind-dashboard)
   (HACS, category Frontend) and add a `custom:heatmind-page` card (`page: mpc` or `page: house`) to a dashboard —
   the full pages are embedded in its single JS file (srcdoc), so no `www/` copy is needed.

Details: [HACS integration](HACS-integration.md).

## Option B: AppDaemon apps

### Prerequisites

- Home Assistant with the **AppDaemon add-on** (or a stand-alone AppDaemon pointed at HA).
- One `climate` entity per room you want to control, and an outdoor temperature sensor. Everything
  else is optional: the engine detects what your installation has and adapts (levels 0–4, see below).
- The **EnergyZero** integration (or any source that can publish day-ahead prices with a forecast
  attribute; without it the engine falls back to a static price pattern and tells you on Health).
- Optional but recommended: a Solcast (PV forecast) integration, per-room temperature sensors, a
  CO2 sensor, ventilation and blind entities, heat-pump internals (power, outlet, compressor,
  supply setpoint).

## 1. Install the apps

Copy the Python files to the AppDaemon apps directory (default `/homeassistant/appdaemon/apps/`):

```
mpc_engine.py  mpc_core.py  mpc_learn.py  mpc_trust.py  mpc_actuators.py
mpc_outlook.py  mpc_price.py  mpc_health.py  heat_flows.py  house_discovery.py
```

Or, if you cloned the repo: `bash update_mpc.sh` copies the apps **with backups**, installs the
dashboards, regenerates the house overview and checks `apps.yaml` and `configuration.yaml` for
missing keys. `--dry-run` shows what it would do.

## 2. Configure the engine in apps.yaml

Copy `apps_mpc_template.yaml` into your AppDaemon `apps.yaml` and fill in your zones:

```yaml
mpc_engine:
  module: mpc_engine
  class: MPCEngine
  zones:
    - id: living            # short, unique, stable (state is keyed on it)
      name: Living room
      climate: climate.living
      floor: 0              # 0 = ground floor, 1 = first floor, ...
      envelope: 30          # U·A to outside in W/K (energy label or rough estimate)
      emitter: 120           # radiator capacity in W/K (≈ power at ΔT50 / 50)
      solar: 0.6            # share of solar gain through its windows
      internal: 0.3         # share of internal gains
      neighbours: [kitchen] # rooms sharing interior walls
  master: climate.heatpump   # optional: master thermostat guarding the heat pump
  t_out: sensor.outdoor_temperature
  hp_power: sensor.heatpump_power      # level 1
  price: sensor.mpc_energy_prices      # level 4 (day-ahead prices)
  # ... every key is listed with its default in Configuration reference
```

Only `id`, `name` and `climate` are required per zone. Anything you do not have stays `null`;
the engine picks a capability level from what exists and shows on the Health tab what the next
level needs. **Master thermostat:** any standard HA `climate` entity works. If a master thermostat
guards the heat pump, configure it as `master`; the engine learns the offset at which it releases
the heat pump (there is no brand lock-in).

## 3. Merge the helpers into configuration.yaml

Merge `configuration_mpc.yaml` into your `configuration.yaml` (or add its packages): the
`input_boolean.mpc_active` switch, preference helpers, the `input_select` goal helpers, the
weather template, and the recorder settings. Restart Home Assistant.

## 4. Add your own automations (optional)

`automations_mpc.yaml` contains examples of automations that step aside while MPC is steering
(e.g. your old night-setback automation). Paste them in via the automation editor.

## 5. Install the dashboards

- Copy `www/house/*` to `/homeassistant/www/house/`.
- Add `view_mpc.yaml` (controls page) and `view_huisoverzicht.yaml` (generated house overview) as
  dashboard views via the raw editor. Bump the iframe `?v=N` when you update the HTML.
- `view_huis.yaml` is the per-room controls view.

## 6. Describe your house (recommended)

Run the discovery scan once (button "Scan house" on the Health tab, or `house_discovery.py` on
AppDaemon start when `huis.yaml` is missing). It walks your HA floors/areas/entities and writes a
reviewable `huis.yaml`; you correct neighbours, floor assignments and sensor choices. See
[House description](House-description.md).

## 7. First run: shadow mode

Leave `input_boolean.mpc_active` **off**. The engine now:

1. loads ~10 days of recorder history and runs the first fit (a few minutes, in the background);
2. plans every quarter hour exactly as if it were steering, and logs everything;
3. on the Health tab, shows the model quality and what it still needs.

Watch the prediction error per zone (1 h and 6 h) for a few days. Only then switch on
`input_boolean.mpc_active`. MPC never jumps: trust grows with prediction quality
(see [How it works](How-it-works.md)).

## Updating

- **One-click from HA**: the `input_button.mpc_update` button (app `mpc_updater.py`) runs
  `pull_mpc.sh`, which pulls the latest release from GitHub and installs it with
  `update_mpc.sh`. All output lands in the AppDaemon log; a failed update explains itself there.
  (`pull_mpc.sh` reads a read-only token from `$GITHUB_TOKEN`, `$MPC_TOKEN_FILE`,
  `~/.mpc_github_token` or `/homeassistant/.mpc_github_token`; without git it falls back to the
  zipball, so it also works in the HA-core container.)
- **Manually**: `bash pull_mpc.sh [--ref vX.Y.Z] [--dry-run] [--yes]` or just
  `bash update_mpc.sh` again on an already-cloned repo. It backs up the replaced files
  (`backup_<date>/`), copies apps + dashboards and regenerates the house overview.
- **HACS line**: update via HACS (release tags); maintainers release with
  `bash tools/release.sh <version>` (see [Releasing](https://github.com/Kwabratseur/HeatMind/blob/release/docs/RELEASING.md)).

Your own values live in `apps.yaml` (which is never overwritten) and in
`/homeassistant/mpc/state.json` (model + logbook: do not delete it, that would mean learning
again). Raising `MODEL_VERSION` in the config forces a fresh fit. Before updating to a version
whose defaults changed, snapshot them with `python3 tools/export_config.py` (see the tip below).

## Capability levels

The engine determines from your entities what it can do, so a house with one thermostat still
gets a (simpler) model:

| Level | Needs | Unlocks |
|---|---|---|
| 0 | thermostat(s) + outdoor temperature | single/multi-zone RC model, pre-heat, cool-down time |
| 1 | + electric power of the heat pump/boiler | cost-aware pre-heating, COP from defaults |
| 2 | + per-room temperatures with valve/heating state | coupled multi-zone network, per-room errors |
| 3 | + heat-pump internals and a writable supply setpoint | heating-curve + COP fit, DHW detection, supply control |
| 4 | + ventilation, solar and internal gains, price forecast | the full model incl. island operation |

The Health tab shows your level, what is missing for the next one, and a diagnosis report.

**Tip — snapshot your config before an update:** `python3 tools/export_config.py` prints the
built-in `DEFAULTS` as an apps.yaml block. Run it against the *old* code (`--engine /path/to/old_mpc_engine.py`)
before updating to a version whose defaults changed, paste the output into your `apps.yaml`, and your
installation keeps its own zones/entities instead of inheriting the built-in (demo) defaults.

## Tests

```
for t in tests/test_*.py; do python3 "$t" || break; done   # full suite (20 files); runs in CI (GitHub Actions)
python3 tests/test_house_render.py     # stdlib only
python3 tests/test_house_discovery.py  # stdlib
python3 tests/test_network.py          # needs numpy + PyYAML
python3 tests/test_hacs_imports.py     # HACS integration imports (stdlib + shims)
```
