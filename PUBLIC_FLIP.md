# Publication checklist — completed

This repo used to be private and contained the author's own house. Before making it
public, the following was neutralized (all generic demo placeholders now):

## 1. License
- [x] MIT — see `LICENSE`

## 2. Author defaults in the code
- [x] `mpc_core.py` (`DEFAULT_BUILDING`), `mpc_engine.py` (`DEFAULTS`), `mpc_cooling.py`,
      `mpc_price.py`, `mpc_appliances.py`, `heat_flows.py`: the author's zones (incl. room
      names), climate entity ids, master thermostat id and sensor ids are replaced by a
      generic demo house (`living` / `kitchen` / `bedroom` / `office` / `guest` with
      placeholder climate entities). House-specific measured values (`h_reference`,
      `floor_area`, `elements`, `calibration`) are neutral demo values or `null`.
      Note for the author: your own `apps.yaml`/ `huis.yaml` in Home Assistant are not
      touched by `update_mpc.sh` (a differing `huis.yaml` is kept), and the engine takes
      zones/rooms from `huis.yaml` when it exists — so your live setup keeps working.

## 3. Example files are demo versions
- [x] `huis_voorbeeld.yaml` — generic demo house (the old author scan was removed together
      with `huis_cromwijk.yaml`; all references now point to `huis_voorbeeld.yaml`)
- [x] `house_render/installation_example.yaml`, `house_render/snapshot_example.json` —
      placeholder entity ids and demo values; `www/house/house_overview.html` +
      `house_section.svg` regenerated from them
- [x] `apps_mpc.yaml` — demo app config (same app blocks as `apps_mpc_template.yaml`)
- [x] `www/house/house.html`, `www/house/mpc.html`, `www/house/huis_bediening.js` —
      placeholder entity ids
- [x] `configuration_mpc.yaml`, `automations_mpc.yaml` — generic helpers/automations with
      placeholder entity ids
- [x] demo house: `huis_voorbeeld.yaml` + `house_render/house_apartment.yaml` +
      `installation_apartment.yaml`; docs point at these

## 4. Docs
- [x] `docs/screenshots/*.jpg` (author's dashboards) removed; README shows only the
      generated `house_section.svg`
- [x] `LEESMIJ.md` remains Dutch (author's manual); the wiki (`docs/wiki/`, mirrored on the
      GitHub wiki) and `README.md` are English
- [x] entity ids / local IPs swept: `grep -rn "sensor\.|climate\.|192\.168" .` only matches
      generic placeholders

## 5. Hygiene
- [x] all tests pass (`for t in tests/test_*.py; do python3 "$t"; done`; CI runs them on
      every push)
- [x] fresh-clone check: `bash update_mpc.sh --dry-run`
- [x] `python3 -m pyflakes *.py house_render/*.py tests/*.py docs/*.py` clean
