# Before making this repository public

This repo is currently private and contains the author's own house. Work through this
checklist before flipping to public; until then everything here stays all-rights-reserved.

## 1. License
- [ ] Choose a license (MIT or Apache-2.0) and add `LICENSE`

## 2. Neutralize author defaults in the code
- [ ] `mpc_core.py`, `mpc_engine.py`, `mpc_learn.py`: the `DEFAULTS` contain the author's
      zones (incl. room names), climate entity ids and the master thermostat id.
      Replace with a generic demo house, or make zones required in `apps.yaml`.
      Note: the author's own `apps.yaml` (in Home Assistant) then needs its zones explicitly.

## 3. Replace personal example files with demo versions
- [ ] `huis_cromwijk.yaml` — author's floor plan (room sizes, adjacencies)
- [ ] `house_render/installation_example.yaml` — author's sensor/entity ids
- [ ] `house_render/snapshot_example.json` — author's measured values
- [ ] `apps_mpc.yaml` — author's app config (zones, master thermostat id)
- [ ] `www/house/house.html`, `www/house/mpc.html` — dashboards wired to author's entities
- [ ] `house_render/README.md` screenshots/links, if any
- [ ] A demo house already exists: `huis_voorbeeld.yaml`; add a matching installation yaml,
      snapshot and `apps_mpc_demo.yaml`, and make the docs point at those

## 4. Docs
- [ ] `LEESMIJ.md` is Dutch; keep or translate — `README.md` is English either way
- [ ] `docs/handleiding/` (author's dashboard screenshots) is not in git; add neutral demo
      screenshots if wanted

## 5. Hygiene
- [ ] Run the tests (`python3 tests/test_house_render.py`)
- [ ] Fresh clone test: `bash update_mpc.sh --dry-run`
- [ ] Sweep for entity ids / local IPs (`grep -rn "sensor\.\|climate\.\|192\.168" .`)
