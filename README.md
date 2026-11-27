# home-heating-mpc

Model-predictive control (MPC) for home heating on **Home Assistant + AppDaemon**.
A self-learning RC thermal network model of the house is fitted on recorder history;
every 15 minutes an optimiser plans the next 36 h (setpoints, heat-pump flow temperature,
ventilation, blinds, DHW) against one total cost in euro — energy at the dynamic price,
comfort bands (NEN-EN 16798-1 ATG), CO2 and cycling. A 7-day outlook with a calibrated
uncertainty band prices the whole week for EV charging, battery and grid planning.

Private development repository. Distribution happens as a zip
(`mpc_verwarming_latest.zip`) with the same layout as the `mpc/` directory here.

## Layout

```
mpc/
  mpc_engine.py … mpc_trust.py, heat_flows.py, house_discovery.py   AppDaemon apps (copy to the apps dir)
  update_mpc.sh        one-command installer/updater on the HA host (backups, config checks, regen)
  apps_mpc.yaml / apps_mpc_template.yaml                            app config (merge into apps.yaml)
  configuration_mpc.yaml                                            helpers, templates, recorder excludes
  automations_mpc.yaml, view_*.yaml                                 automations + dashboard views
  www/house/               dashboard pages (mpc.html, house.html, house_overview.html, …)
  house_render/            generator for the interactive house overview (English UI)
  tests/                   offline tests (no HA needed): python3 tests/test_network.py …
  docs/                    build_docs.py → index.html (full docs incl. flowcharts); handleiding/ guides
  LEESMIJ.md               installation & usage guide (currently Dutch)
  huis_cromwijk.yaml       example house description (house_discovery.py writes huis.yaml per house)
```

## Quick start on the Home Assistant host

```bash
unzip mpc_verwarming_latest.zip -d /homeassistant/mpc_verwarming/
cd /homeassistant/mpc_verwarming/
bash mpc/update_mpc.sh --dry-run     # see what it would do
bash mpc/update_mpc.sh               # install (keeps backups of everything it overwrites)
```

Then merge `configuration_mpc.yaml` into `configuration.yaml`, add the app blocks to
`apps.yaml`, add the views, restart Home Assistant and AppDaemon, and watch the
**Gezondheid** (Health) tab. Run in shadow mode (`input_boolean.mpc_active` off) for a few
days before letting MPC write setpoints. See `mpc/LEESMIJ.md` for the full walkthrough.

## How it works (short)

- `mpc_core.py` — pure-numpy RC network (rooms + floor mass, neighbours, attic), system
  identification (`fit_building`), Kalman disturbance estimator, block-wise optimiser.
- `mpc_engine.py` — the AppDaemon app: 15-minute cycle, mixins for actuators, outlook,
  learning, price prediction, graded trust and safety fallback.
- `mpc_outlook.py` — hourly 7-day ensemble (40 members): energy band calibrated against
  measured kWh per lead day, total/net load, EV charge windows, battery plan, per-profile
  week cost, island-mode matrix, comfort alerts, per-source uncertainty attribution,
  cold-snap lookahead into the 36 h plan.
- Gradual trust (`mpc_trust.py`): per-zone authority from the 1 h prediction error; hard
  fallback only on real problems (no model, validation error > 1.5 K, persistent 1 h error).

## Tests

```bash
cd mpc
python3 tests/test_network.py          # RC network fit + optimiser on synthetic data
python3 tests/test_house_discovery.py  # house scan on a registry fixture
python3 tests/test_house_render.py     # house overview renderer
```

## Notes

- Runtime state (`state.json`, model, 8-day logbook) lives in `/homeassistant/mpc/` on the
  HA host, never in this repo. `huis.yaml` (your house description) is also per-installation.
- `docs/index.html`, the flowchart SVGs and the guide PDFs/PNGs are generated
  (`build_docs.py`, `mmdc`, the handleidingen) and therefore not committed; the sources
  (`.mmd`, `sections.py`, `guide*.html`) are.
