# Roadmap — Home Heating MPC

> **Status 2026-12-15 (v1.38.0 / dashboard v1.16.0):** de HACS-integratie op `release` is de
> **enige** lijn; de AppDaemon-apps (repo-root `*.py`, `apps.yaml`) zijn gestopt en worden niet
> meer onderhouden. Wiki/docs beschrijven exclusief de integratie en zijn bijgewerkt naar v1.38.0.

## Nog echt open (geverifieerd tegen de code, 2026-12-15)

1. **Officiële HA marketplace (quality scale)** — nu alleen HACS. Vereist o.a. i18n, docs-standaarden
   en quality-scale checks; HACS blijft de praktische route.
2. **UI-screenshots in de docs** — expres verwijderd (privacy); alleen flowchart-SVG's, logo's en de
   benchmark-kaarten zitten in de repos. Optioneel: neutrale demo-screenshots toevoegen.
3. **Wiki bij elke release mee-updaten** — procesafspraak, geen code. De hiaten van v1.27–v1.38
   (batterij/EV level 5, incident timeline, nieuwe config-keys) zijn in deze round (2026-12-15)
   gedicht; hou dit vast per release.

## Afgehandeld sinds de vorige controle (v1.16.2 → v1.38.0)

- **Meertalige UI** — dashboard-pagina's en kaarten zijn EN/NL (taalswitch zonder reload; i18n-scan
  in `tools/i18n_scan.js` controleert dekkend). Docs/wiki blijven EN.
- **Gemixte warmtebronnen per eindgebruik** (issue #93/#90) — `dhw_source` + ketelrendement in de
  House step (v1.27–v1.28).
- **Variabele tarieven + EV** (#94) — tariefmeters per tarief gesommeerd (v1.33), EV smart charging
  met wallbox-stroom (v1.34).
- **"Tapwater op tijd klaar"** (#95) — douche-leren + goedkoop laden vóór de deadline (v1.26).
- **Thuisbatterij / level 5** — 7-daags plan met trading-slider, safety/backup/reserves, peak
  shaving, backup-mode bij stroomuitval (v1.31–v1.32), joint heat+battery planning en safety rails
  (v1.32), 15-min herplan + hoofdzekering + export-cap (v1.35), incident timeline + EV + notificaties
  (v1.34), lowest supply / felt comfort / comfort-kosten / bespaar-ledger (v1.36), Deye-ToU driver
  (v1.37), drie batterij-drivers power/slots/reserve (v1.38).

## Afgehandeld (geverifieerd in v1.16.2)

- **PII-resten** — `tests/registry_fixture.json` en `tests/huis_voorbeeld.yaml` verwijderd (alleen
  gebruikt door AppDaemon-tests); het importer-test leest een bevroren `tests/fixtures/appdaemon_defaults.json`.
- **Root-legacy opgeruimd** — de AppDaemon-bestanden (`mpc_*.py`, `heat_flows.py`, `house_discovery.py`,
  `apps_mpc*.yaml`, `automations_mpc.yaml`, `configuration_mpc.yaml`, `update_mpc.sh`, `pull_mpc.sh`,
  `view_huis.yaml`, root `www/`) en hun tests zijn uit de tree; ze staan nog in de git-historie.

- **Fase 0–3 (delen/publiceren):** MIT-licentie, demo-huis, CI (~29 testbestanden, groen),
  versietags via `tools/release.sh` + `release.yml`.
- **HACS-integratie als `Integration`** (niet appdaemon): `custom_components/mpc_heating` met
  volledige config flow + options flow incl. extras-JSON (`price_model`, `temp_sources`,
  `weights`, gate/master-thresholds), health levels 0–4, `import_appdaemon_config`.
- **AppDaemon-pariteit geport:** leermodes (sessie `learn_on`/`learn_off` + autoleer
  `switch.mpc_heating_leermodus_auto`/`_schaal`/`_budget`), appliance-learning + fan-bands
  (`appliances.py`, `mpc_corr`-events, `sensor.mpc_appliance_*`), controle-pariteit (gate-veto,
  persistent disturbance, compressorbeveiliging, wake/restore), koeling (`cooling.py`),
  weekpatroon-voorkeuren, nachtelijke fit-pariteit, heat-source uit echte data.
- **Runtime huis-render:** `house_page.py` rendert via de gevendorede `house_render` +
  `to_house_yaml()`; het dashboard genereert de huispagina additionally in JS
  (`custom:heatmind-page`, single-JS bundle sinds dashboard v1.4).
- **Dashboard v1.6.10:** controls-pagina vult de hele kaart (`data-fit="fill"`, hoogte constant),
  Health-tab met merged entiteiten/databronnen-tabel, stabiele toggles/pills.
- **HACS-versie:** beide repos vereisen HA ≥ 2025.1.0 (`hacs.json`); de oude "HACS 1.3.1→2.x"
  upgrade was lokale tooling, geen repo-item.
- **Oude open vragen:** config-blok → config flow (geregeld); huisoverzicht als Lovelace-card →
  `custom:heatmind-page` in het dashboard-repo (geregeld); meertalig → zie open item 4.

---

## Historie (bewaard voor context)

### Fase 0 — must-haves vóór delen ✅
MIT-licentie, persoonlijke data uit code/docs (checklist `PUBLIC_FLIP.md`), demo-huis als standaard,
CI groen, versietags.

### Fase 1 — HACS ✅
Repo als HACS **Integration** (`hacs.json`, `custom_components/mpc_heating`); updates via HACS
(`update.install` + `homeassistant.restart`).

### Fase 2 — generalisatie ✅
Zones/house/sensoren via config flow (geen DEFAULTS-huis meer), capability levels 0–4 werken zonder
optionele sensoren, health-roles in het advanced-step, import van oude `apps.yaml` via
`mpc_heating.import_appdaemon_config`.

### Fase 3 — echte integratie ✅ (v1.5.3 → v1.16.2)
I/O-laag herschreven rond `DataUpdateCoordinator` (15-min cyclus + live-snapshot), entities ipv
`input_*`, services ipv events, recorder direct bevraagd, `mpc.json`/`live.json` voor het dashboard.
Daarna de AppDaemon-parity-ronde (PR #29–#38): fit-pariteit, leermodes, appliance-learning,
controle-pariteit, koeling, extras-JSON.

### AppDaemon v1.x lijn — gestopt 2026-12-03
Was stabiel in productie; doubles als reference-history in git, niet meer in onderhoud.
