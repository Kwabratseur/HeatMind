# Roadmap — Home Heating MPC

> **Status 2026-12-03 (v1.16.2):** de HACS-integratie is de **enige** lijn; de AppDaemon-apps
> (repo-root `*.py`, `apps.yaml`, `update_mpc.sh`) zijn gestopt en worden niet meer onderhouden.
> Wiki/docs beschrijven exclusief de integratie.

## Update 2026-12-03 — native HACS-integratie is de primaire lijn (v1.5.x op `release`)

✅ **Fase 0 (must-haves)** — gedaan (licentie, demo-huis, CI, versietags).
✅ **Fase 1 (HACS)** — gedaan als **Integration** (niet appdaemon): `custom_components/mpc_heating` met volledige config flow.
✅ **Fase 2 (generalisatie)** — goeddeels gedaan: config flow wizard + options flow (rooms/house/sensors/advanced/extras), health levels 0–4, `mpc_heating.import_appdaemon_config` importeert een bestaande `apps.yaml` in één service-call (health level 4 zonder handwerk), alle input-entities gekoppeld aan het device (Apparaten & services).
✅ **Fase 3 (echte integratie)** — gedaan: `release` = native integratie v1.5.3 (actieve sturing, coordinator, services incl. `presence_control`, presence met auto person.* + weg-timer + predictie, health, outlook, learn). UI zit in het companion-repo [Kwabratseur/heatmind-dashboard](https://github.com/Kwabratseur/heatmind-dashboard) (HACS frontend, sinds v1.4 als single-JS bundle met srcdoc; huisplaatje gegenereerd in JS uit de config flow).

**Nog open / mist:**
- AppDaemon helemaal obsoleet: `heat_flows`-sensoren (`hf_gain_*`, `ventilation_rate`) vervangen door core/solcast-sensoren als HACS-inputs.
- HACS 1.3.1 → 2.x upgraden (dan serveert `/hacsfiles/<repo>/` de hele repo incl. `www/`).
- Runtime huis-render: integratie publiceert gegenereerde SVG via `to_house_yaml()` + `house_render/build_overview.py` bij options-wijziging (nu: JS-generator in de page + offline generator).
- Officiële HA marketplace (quality scale) — HACS is nu de route.
- Wiki-pagina's actueel houden bij elke release; meertalig UI (nu NL, docs EN).

---

Van privé-project naar deelbaar project. Geschreven in het Nederlands; de wiki-pagina's zijn Engels.

Huidige staat (na PR #1 en de realtime-UI PR):

- Volledige testsuite (12 bestanden) draait in CI op elke push/PR; alle tests groen.
- AppDaemon-suite (13 modules, ~11k regels) met shadow-mode, trust-gating, online fit, 15-min MPC-cyclus.
- Dashboards uit `/local/house/`: huisoverzicht (gegenereerd, live via `hass()`), Regeling-pagina
  (`mpc.json` per cyclus + `live.json` elke 60 s voor near-realtime meetwaarden).
- Update-flow: `pull_mpc.sh` + `update_mpc.sh` + one-click knop (`input_button.mpc_update` via `mpc_updater`),
  met token-scrub uit `.git/config`; releases via tags → `mpc_verwarming.zip`.
- Nog privé: eigen huisconfig in DEFAULTS en voorbeeldbestanden (zie `PUBLIC_FLIP.md`).

---

## Stabiele lijn — AppDaemon v1.x ✅ (geclassificeerd 2026-12-01)

Criteria, alle gehaald: CI groen op `main` (tests + package), 14 offline testbestanden, geen open
issues, en de app draait sinds PR #1 t/m #6 in productie bij de auteur.

**Beleid dubbele onderhoudslijn:**

- `main` = stabiele AppDaemon-lijn: alleen bugfixes en backward-compatible wijzigingen. Breaking
  changes alleen met migratiepad (`tools/export_config.py` exporteert de oude DEFAULTS).
  Uitzondering: de **additieve** HACS-skeleton (`hacs.json`, `custom_components/`, docs) mag naar
  `main` — `update_mpc.sh` kopieert alleen root-`*.py` + `www/house/`, dus de AppDaemon-pull
  wordt daardoor niet geraakt (geverifieerd 2026-12-01; PR #7 gemerged).
- `vibe/hacs-transition-b12d9f` (PR #7) = fases 2–3: HACS-integratie, generalisatie, wizard, card.

---

## Fase 0 — Must-haves vóór delen ✅ (geregeld)

Gedaan: MIT-licentie (`LICENSE`), alle persoonlijke data uit code/voorbeeldbestanden/docs
(zie `PUBLIC_FLIP.md`), demo-huis als standaard, screenshots van het eigen dashboard verwijderd,
CI draait de volledige testsuite.

1. **Licentie kiezen** en `LICENSE` toevoegen (MIT of Apache-2.0) — nu "all rights reserved".
2. **Persoonlijke data eruit** (checklist in `PUBLIC_FLIP.md`):
   - `DEFAULTS` in `mpc_engine.py` / `mpc_core.py` / `mpc_learn.py`: zones, entity-id's, master-thermostaat
     vervangen door een generiek demo-huis óf zones verplicht maken in `apps.yaml` (aanbevolen: verplicht,
     met een werkend demo-huis als fallback).
   - `huis_voorbeeld.yaml`, `house_render/installation_example.yaml`, `snapshot_example.json`, `apps_mpc.yaml`,
     `www/house/*.html` vervangen door demo-versies (`huis_voorbeeld.yaml` bestaat al; maak dazu
     `installation_demo.yaml`, `snapshot_demo.json`, `apps_mpc_demo.yaml`).
   - Sweep: `grep -rn "sensor\.\|climate\.\|192\.168" .` — geen echte entity-id's/IP's meer.
3. **Docs Engels** (README is al Engels; `LEESMIJ.md` vertalen of verhuizen naar `docs/wiki/`), screenshots neutraal.
4. **CI groen** (klaar) + **versietags** (bestaat al via `release.yml`).
5. **Beveiligingsnotitie** in README: token alleen read-only, staat in tokenbestand met chmod 600,
   wordt na fetch uit `.git/config` gehaald (geregeld in PR #1).

## Fase 1 — HACS (aanbevolen eerste stap naar delen)

**In progress op branch `vibe/hacs-transition-b12d9f` — zie [HACS.md](HACS.md) voor het uitgewerkte plan**
(hacs.json + custom_components/mpc_heating skeleton + config-flow wizard + coëxistentie-protocol via
`switch.mpc_heating_active`, zodat de HACS-versie parallel getest kan worden naast de AppDaemon-MPC).

HACS ondersteunt **AppDaemon-apps** als eigen categorie (`appdaemon`). Dat betekent: geen code-rewrite
nodig, het project wordt als AppDaemon-app distributed.

Concreet:

1. `hacs.json` in de repo-root:
   ```json
   {"name": "Home Heating MPC", "render_readme": true, "homeassistant": "2025.1.0"}
   ```
   (categorie wordt door HACS zelf `appdaemon` bij een repo met `apps.yaml`-apps; verifieer tegen de
   HACS-docs bij uitvoering — de exacte `hacs.json`-velden en mapconventie kunnen per HACS-versie
   verschillen.)
2. **Repo-layout** aanpassen zodat HACS de app-bestanden op de juiste plek zet: óf apps in de root
   (zoals nu), óf in een `appdaemon/`-submap met een installatiestap die ze naar
   `config/appdaemon/apps/` kopieert. Kies één conventie en documenteer die.
3. **`apps.yaml`-inclusie**: HACS levert geen `apps.yaml` mee; Nutzer moeten het blok uit
   `apps_mpc_template.yaml` kopiëren. Verbeter: een `packages/`-achtige snippet of een duidelijke
   copy-paste sectie bovenaan het template. Nog beter op termijn: config via één `mpc:`-blok.
4. **Dashboards (`www/house/`)**: HACS appdaemon-categorie kopieert geen `www/`-bestanden. Oplossing:
   een kleine install-stap (script of documentatie) die `www/house/` naar `/config/www/house/` kopieert,
   óf de dashboards als HACS **frontend plugin** (lovelace card) — dat is fase 3-materiaal.
5. **Updates**: met HACS gaat update via HACS zelf (download/replace), dus `pull_mpc.sh` + `mpc_updater`
   worden optioneel in plaats van de primaire weg. Houd ze aan voor de huidige installatie; documenteer
   beide paden.
6. **README**: HACS-badge + "Add to HACS" knop + handmatige fallback (huidige `update_mpc.sh`).

## Fase 2 — Generalisatie (project deelbaar maken)

1. Zones **verplicht** in `apps.yaml` (geen DEFAULTS-huis meer); `house_file: null` moet een geldige start geven.
2. Demo-huis compleet: `huis_voorbeeld.yaml` + `installation_demo.yaml` + `snapshot_demo.json` +
   `apps_mpc_demo.yaml`; docs wijzen daarnaar.
3. Alle capability-levels werken zonder optionele sensoren (Health-tab gidst de gebruiker) — dit is al
   grotendeels zo; verifiëren met een "kaal" demo-config in CI (test die engine start met alleen zones).
4. Foutafhandeling bij startup: duidelijke logregel + Health-tab-melding als verplichte config ontbreekt.
5. Docs: installatie via HACS én handmatig, configuratiereferentie (compleet), troubleshooting,
   "hoe pas ik mijn huis aan" (house_discovery → huis.yaml → house_render).
6. Privacy/telemetrie: geen externe calls behalve GitHub (pull) en Solcast (optioneel, eigen key);
   documenteer dat.

## Fase 3 — Echte Home Assistant-integratie (HACS integration / HA marketplace)

**Status (v1.1.0):** naast de shadow-cyclus nu ook de AppDaemon-paritylaag in `custom_components/mpc_heating/`:
ridge-prijsmodel (`price.py`), health/level-rapport (`health.py`), 7-daagse vooruitblik incl. accu-plan en
eilandbedrijf (`outlook.py`), huis-scan via service `mpc_heating.discover_house` (`discovery.py`), 60-s
live-snapshot (`live.py`), zone/master overrides + master-write-quota, weersafhankelijke supply-baseline en
`mpc_heating.import_state` voor de AppDaemon `state.json`. Details en tests: zie [HACS.md](HACS.md) §7.

Dit is een **rewrite van de I/O-laag**, niet van de kern:

- **Herbruikbaar zoals ze is**: `mpc_core.py` (model/optimizer/Kalman, pure numpy), `mpc_learn.py`,
  `mpc_trust.py`, `mpc_price.py`, `heat_flows.py`, `house_render/` — ~70% van de logica.
- **Rewrite nodig**: `mpc_engine.py` + mixins zijn AppDaemon-gebaseerd (`hass.Hass`, `run_every`,
  `get_history`, bestandspublish). In een integratie wordt dat:
  - `custom_components/mpc_heating/manifest.json` (domein, `integration_type: "hub"`, config_flow ja).
  - **Config flow** (UI): zones, climate-entities, sensoren, gewichten — i.p.v. `apps.yaml`.
  - **DataUpdateCoordinator** met 15-min update + 60-s "live" update (ter vervanging van
    `run_every` + `mpc.json`/`live.json`).
  - **Entities**: `sensor`/`switch`/`number`/`select` platforms i.p.v. `input_*` helpers;
    recorder-vragen direct via `homeassistant.components.recorder` i.p.v. `get_history`.
  - **Services** voor acties (fit nu, leermodus, update) i.p.v. `mpc_command` events.
  - **Dashboards**: als custom Lovelace-card (HACS categorie `plugin`) óf via meer-info диалogen +
    een gegenereerde kaart op basis van `huis.yaml` (house_render blijft bruikbaar, geserved via
    een websocket-commando of static path van de integratie).
- **Marketplace**: de officiële HA marketplace accepteert alleen integraties die de quality-scale
  halen (docs, i18n, config flow, geen polling anti-patterns). HACS is de praktische route voor
  custom integraties; officieel instappen kan daarna.
- **Schatting**: I/O-rewrite ~1500-2500 regels nieuw; kern hergebruik; migratiepad: v1 (AppDaemon)
  blijft werken, integratie is opt-in v2. State (`state.json`) kan mee via een import-stap.

## Volgorde en risico's

| Stap | Wanneer | Risico |
|---|---|---|
| Fase 0 must-haves | vóór publiceren | lek van persoonlijke data (checklist!) |
| Fase 1 HACS appdaemon | eerste gedeelde versie | HACS-conventies verifiëren; www/-assets apart |
| Fase 2 generalisatie | direct na fase 1 | DEFAULTS-verwijdering is breaking voor huidige apps.yaml — documenteer migratie |
| Fase 3 integratie | gestart (PR #7) | dubbele onderhoudslijn loopt nu: AppDaemon v1.x is stabiel, fase 3 bouwt op de HACS-branch — zie [HACS.md](HACS.md) §8 voor de werkverdeling |

## Open vragen voor later

- Wil je één config-blok (`mpc:` in configuration.yaml) i.p.v. AppDaemon `apps.yaml`? (Nodig voor fase 3.)
- Huisoverzicht als Lovelace-card vs. gegenereerde pagina? (Card is marketplace-vriendelijker.)
- Meertalig (EN/NL) in de UI?
