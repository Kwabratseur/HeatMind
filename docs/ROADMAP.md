# Roadmap — Home Heating MPC

> **Status 23 december 2026 (v1.48.0 / dashboard v1.16):** de HACS-integratie op `release` is de
> enige lijn. De AppDaemon-apps zijn gestopt.

## Nog open

1. **Opname als officiële integratie van Home Assistant.** Alle kwaliteitseisen tot en met niveau
   Gold zijn ingevuld of niet van toepassing (stand per eis:
   [`quality_scale.yaml`](../custom_components/mpc_heating/quality_scale.yaml)). Open is nog:
   - *strikte typering* (niveau Platinum): coördinator, formulieren, schrijfacties en engine, en
     `py.typed` in moprecont;
   - de aanvraag zelf. Die vraagt een kleine eerste versie (één platform per keer), documentatie op
     home-assistant.io en een beheerder die de beoordeling doorloopt. HACS blijft tot die tijd de route.
2. **Keuzelijsten met Nederlandse waarden** (profiel, verwarmingsstand, lucht). De namen zijn vertaald,
   de keuzes niet, omdat automatiseringen en het dashboard de waarden gebruiken. Vertalen vraagt een
   overgang voor beide.
3. **Klok bij zomer- en wintertijd voor batterijen met tijdvakken** (eis D9 in
   [Battery control requirements](wiki/Battery-control-requirements.md)).
4. **Een tijdas met wat gemeten is en wat verwacht wordt.** De balk onder de Diorama toont nu alleen de stroomprijs.
   Daar komen, op dezelfde uren, de buitentemperatuur, de zon en de prijs bij: links van *nu* gemeten (doorgetrokken lijn),
   rechts verwacht (gestippeld), met wat HeatMind van plan is eronder. De eerste versie, met alleen het weer, staat in het spel van
   HeatMind Lab ([heatmind-game](https://github.com/Kwabratseur/heatmind-game)). In een echt huis klopt de verwachting niet altijd: laat ook zien wat er
   eerder voor deze uren was voorspeld.
5. **Hybride verwarming** (een warmtepomp met een cv-ketel voor de koude dagen): HeatMind rekent met één opwekker voor de
   kamers. Ook het hogere rendement van een ketel op koeler water zit nog niet in het plan.

Verbeteringen aan de regeling zelf (comfort, voorspelling, tests tegen BOPTEST) staan bij
[moprecont](https://github.com/Kwabratseur/moprecont/issues).

## Vaste afspraken per release

De controle `tests/test_docs.py` laat CI falen als dit niet gebeurt:

- de versie staat in `CHANGELOG.md`, zonder gaten;
- elke entiteit, actie en instelling staat in de wiki. De pagina *All settings* wordt gemaakt uit de
  formulieren: `python3 tools/wiki_settings.py`;
- alle links in de wiki kloppen.

## Afgehandeld in v1.48.0

- **Kwaliteitseisen van Home Assistant** — zeventien eisen stonden nog open of ten onrechte op klaar:
  vertaalde namen en meldingen, controle van sensoren bij het instellen, foutmeldingen van acties,
  *Opnieuw configureren*, niet beschikbaar zonder gegevens, en meer dan 95 % testdekking per onderdeel
  op drie versies van Home Assistant.
- **Schermafbeeldingen in de documentatie** — stonden er al sinds v1.33 (wiki *Screenshots*, namen
  geanonimiseerd), maar bleven hier als open staan.
- **Wiki** — bijgewerkt van v1.39 tot en met v1.48, met nieuwe pagina's voor alle entiteiten en alle
  instellingen; de wijzigingenlijst is aangevuld met v1.41.2 tot en met v1.45.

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
