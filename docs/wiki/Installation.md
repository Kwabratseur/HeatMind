# Installation (HACS integration only)

HeatMind runs as a native Home Assistant integration installed via HACS. There is no AppDaemon
path anymore — the legacy apps at the repo root are retired (2026-12-03).

## Prerequisites

- Home Assistant with **HACS** (2.x recommended; 1.3.1 only serves the JS of the dashboard repo,
  not its `www/` pages).
- One `climate` entity per room you want to control, and an outdoor temperature sensor. Everything
  else is optional — the engine picks a capability level from what exists (levels 0–4, below).
- Recommended: a price sensor with a forecast attribute (e.g. EnergyZero day-ahead), a Solcast
  PV-forecast integration, per-room temperature sensors, ventilation, CO2, blinds, heat-pump
  internals (power, thermal capacity, outlet temperature, compressor frequency, writable supply
  setpoint), tapwater signal, home battery SoC + capacity, EV charger power + HAEO plan.

## 1. Add and install the repository

1. HACS → ⋮ → **Custom repositories** → `https://github.com/Kwabratseur/HeatMind`, category
   **Integration** → Add (or use the "Add to HACS" badge in the README — the repo is public,
   no token needed).
2. Install **HeatMind (MoPreCont)** in HACS, then **restart Home Assistant** (a custom-integration
   update is only loaded on restart; a config-entry reload does not reload the Python code).

Manual install without HACS: copy `custom_components/mpc_heating/` to
`config/custom_components/mpc_heating/` and restart HA.

## 2. Run the config-flow wizard

Settings → Devices & services → **Add integration** → "Home Heating MPC" (domain `mpc_heating`):

1. **name** — instance name;
2. **rooms** — per room: name, `climate` entity, temperature sensor (optional), floor;
3. **house** — floor envelope, calibration, attic sensor, uncontrolled rooms;
4. **sensors** — outdoor temperature (+ fallback), weather forecast, heat-pump sensors, supply
   setpoint/baseline, tapwater, price;
5. **advanced** — every health role (ventilation, solar, internal gains, Solcast days, master,
   battery, EV, …);
6. **extras** — one JSON dict for actuator blocks: `fan`, `blinds`, `cooling`, `boiler`, `ev`
   (see [Configuration reference](Configuration-reference.md#extras-json)).

The options flow (⋮ → Configure on the entry) edits all of this later without re-running the
wizard; a HACS code update never requires the wizard again unless the config schema version changes
(`async_migrate_entry` handles that).

**Migrating from an old AppDaemon setup:** copy the live `apps.yaml` to `/config/apps_mpc.yaml` and
call service `mpc_heating.import_appdaemon_config` — the options are mapped automatically and a
cycle runs at once.

## 3. Install the dashboard (companion repo)

HACS → ⋮ → Custom repositories → `https://github.com/Kwabratseur/heatmind-dashboard`, category
**Frontend** → Add → install → add a `custom:heatmind-page` card (`page: mpc` or `page: house`) to
a dashboard (current companion release: **v1.6.10**). The full pages (`mpc.html`,
`house_overview.html`) are embedded in the single JS bundle (since v1.4), so no `www/` copy or
iframe `?v=` bump is needed anymore; after a dashboard update a browser cache clear / hard refresh
is enough (check the source badge shows the new version — maintainers: bump
`window.__heatmindDashV` in `heatmind-dashboard.js` at every release). Since v1.6.10 the controls
page fills the whole card (`data-fit="fill"` in `iframe_fit.js`): its height no longer varies with
the content, long pages scroll inside the card.

## 4. First run: shadow mode

Leave `switch.mpc_heating_active` **off**. The integration now:

1. loads ~10 days of recorder history and runs the first fit (background, can take minutes);
2. plans every 15 minutes exactly as if it were steering, and writes `mpc.json` / `live.json`;
3. shows model quality and missing entities on the Health checks of `sensor.mpc_heating_status`.

Watch the 1 h / 6 h prediction error per zone for a few days (Health → `tracking` / `fit_quality`),
then switch `switch.mpc_heating_active` **on**. Trust grows with prediction quality — MPC never
jumps straight to full control.

Note: right after a HA restart the health level can read low for a cycle or two (entities are still
coming up, e.g. Tuya sensors can be `unknown` for a few minutes); it recovers on its own.

## Updating

- HACS refreshes repository info periodically; the `update.heatmind_moprecont_home_heating_mpc`
  entity shows the latest release tag. Installing with an explicit version also works before the
  poll: `update.install` with `data: {"version": "vX.Y.Z"}`.
- After every integration update: **`homeassistant.restart`** (mandatory — see above). The
  dashboard is frontend-only and needs no restart.
- Verify after restart: `source: "mpc_heating (HACS)"` on `sensor.mpc_heating_status` /
  `sensor.mpc_heating_plan`, health level, no `mpc_heating` errors/warnings in Settings → System →
  Logs, and the dashboard's health card shows the HACS badge.
- Maintainers release with `bash tools/release.sh <version>` — see
  [Releasing](https://github.com/Kwabratseur/HeatMind/blob/release/docs/RELEASING.md).

## Capability levels

The engine determines from your configured entities what it can do:

| Level | Needs | Unlocks |
|---|---|---|
| 0 | thermostat(s) + outdoor temperature | multi-zone RC model, pre-heat, cool-down time during outages |
| 1 | + electric power of the heat pump | cost-aware pre-heating on price |
| 2 | + per-room temperatures with valve/heating state | coupled multi-zone network, per-room prediction errors |
| 3 | + heat-pump internals and a writable supply setpoint | supply-temperature control, DHW detection, COP from power |
| 4 | + ventilation, solar, internal gains, price forecast | full model incl. island operation, 7-day outlook |

The Health checks show your level, what is missing for the next one (`next`), and a diagnosis
report. In the HACS integration the heat-pump model is intentionally not fitted separately
(health check `plant`): heat is estimated as electric power × COP (η × Carnot).

## Tests

```
for t in tests/test_*.py; do python3 "$t" || break; done   # full suite, also runs in CI (tests.yml)
python3 tests/test_hacs_imports.py     # integration import smoke test (stdlib + shims)
```
