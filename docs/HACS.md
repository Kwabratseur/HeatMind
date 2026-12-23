# HACS-transitie — plan (branch `vibe/hacs-transition-b12d9f`)

> **Historical:** the transition is complete — the HACS integration on `release` is the only supported
> line and the AppDaemon apps are retired. This document is the original design record and is not kept
> up to date; nothing in it is still to do. Open work is in [ROADMAP.md](ROADMAP.md), how HeatMind works
> now is in the [wiki](https://github.com/Kwabratseur/HeatMind/wiki).

Doel: dit project stapsgewijs overzetten naar een HACS-integratie, zodát de HACS-versie
**naast de nu draaiende AppDaemon-MPC getest kan worden** zonder de werkende installatie
onderuit te halen. Dit document is het ontwerp; de open keuzes staan onderaan
("Beslissingen nog te nemen" — met de proposed defaults die op deze branch al zijn
geïmplementeerd).

**Status 2026-12-03 (v1.5.3 op branch `release` — de integratie is nu de primaire lijn, niet
meer alleen shadow):** volledige config flow (rooms → house → sensors → advanced → extras),
actieve sturing met marker `switch.mpc_heating_active`, health level 0–4, services
(`refresh`, `fit_now`, `outlook_now`, `discover_house`, `import_state`,
`import_appdaemon_config`, `presence_control`), presence (auto `person.*`, weg-timer,
away_k, predictie), alle input-entities gekoppeld aan het device. De UI zit in het
companion-repo [Kwabratseur/heatmind-dashboard](https://github.com/Kwabratseur/heatmind-dashboard)
(sinds v1.4 als single-JS bundle; huisplaatje gegenereerd in JS uit de config flow).

Oorspronkelijk branch-plan (v0.2, additief naar `main`):

- `hacs.json` in de repo-root (HACS herkent de repo als integratie via `custom_components/`).
- `custom_components/mpc_heating/` — skeleton: config-flow wizard (naam → zones → sensoren),
  shadow-mode coordinator (15-min diagnostische snapshot), en de marker switch
  `switch.mpc_heating_active` (standaard **uit**).
- `mpc_engine.py` is "HACS-aware": nieuwe config key `hacs_marker` (default
  `switch.mpc_heating_active`). Zodra die AAN staat, forceert de AppDaemon-engine zichzelf
  in shadow-mode (`mode()` → `"shadow"`), logt een event bij de overgang, en publiceert
  `hacs_marker` in `mpc.json` en `hacs_active` in `live.json`. Lege string = check uit.
- `tests/test_hacs_aware.py` — dekt de marker-logica af (marker aan/uit/onbekend/uitgeschakeld,
  fallback/toggle-interactie).

---

## 0. Installeren via HACS (publieke repo)

De repo is **public** (`Kwabratseur/HeatMind`) — geen token nodig. In HA zelf: klik de
"Add to HACS"-knop in de README, óf:

1. HACS → ⋮ → **Custom repositories** → `https://github.com/Kwabratseur/HeatMind`, categorie **Integration** → Add.
2. "HeatMind — MoPreCont (Home Heating MPC)" verschijnt → **Install** → herstart Home Assistant.
3. Instellingen → Apparaten & services → **Integratie toevoegen** → "Home Heating MPC" → doorloop de wizard (naam → kamers → huis-niveau → sensoren).
4. De marker `switch.mpc_heating_active` staat **uit**: de AppDaemon-MPC blijft leidend. Zet hem aan om over te dragen (AppDaemon gaat via `hacs_marker` automatisch in shadow).

Handmatig alternatief (zonder HACS): kopieer `custom_components/mpc_heating/` naar
`config/custom_components/mpc_heating/` en herstart HA.

## 1. Coëxistentie-protocol (hoe beide naast elkaar kunnen draaien)

Probleem: twee MPC's die tegelijk naar dezelfde thermostaten/heatpump schrijven.

Oplossing: **één marker switch, wie de baas is is expliciet en zichtbaar**:

| Situatie | Gedrag |
|---|---|
| `switch.mpc_heating_active` UIT (default) | AppDaemon-MPC doet alles zoals nu; HACS-integratie draait in shadow (alleen lezen + diagnostiek) |
| `switch.mpc_heating_active` AAN | AppDaemon-MPC schakelt automatisch naar shadow (alleen plannen/loggen); HACS-integratie mag (later) schrijven |
| `input_boolean.mpc_active` UIT | Ongewijzigd: AppDaemon-MPC in shadow, ongeacht de marker |

- De marker wordt door de HACS-integratie zelf detayeld (`switch.py`, restore-state na restart, default off = veilig).
- De AppDaemon-engine leest de marker in `mode()` (`mpc_engine.py`), dus élke weg die via `mode()` gaat (setpoints, master, actuatoren, wake) is in één keer afgeschermd.
- Overgangen worden gelogd als event in `mpc.json` ("HACS-integratie neemt over …" / "… hervat de normale werking") en zijn zichtbaar in `hacs_marker`/`hacs_active` in de JSON.
- Config: `hacs_marker: ""` in `apps.yaml` schakelt de check uit (als je géén HACS-versie hebt geïnstalleerd, is de default entiteit onbekend → check staat effectief uit, zie test).

Testplan parallel:

1. Installeer de integratie via HACS (custom repo) of handmatig (`custom_components/` kopiëren + restart). Marker staat UIT → controleer in `mpc.json` dat `hacs_marker.active == false` en mode onveranderd is; log van AppDaemon toont géén overname-event.
2. Zet `switch.mpc_heating_active` AAN → binnen één 15-min cyclus staat AppDaemon-MPC in shadow (`mode == "shadow"`, event gelogd), HACS-coördinator draait zijn snapshot.
3. Zet de marker weer UIT → AppDaemon hervat (event "hervat de normale werking").
4. Vergelijk `mpc.json` van vóór/na: met marker UIT moet het plan identiek blijven.

Later (als de HACS-versie echt gaat sturen): state-handover — de HACS-integratie leest `state.json` van de AppDaemon-app (fit, trust, ring) bij overname, zodat de lerende status meegaat. Importstap in de config flow of een service `mpc_heating.import_state`.

## 2. Verpakking / repo-layout

- **Nu (deze branch)**: `hacs.json` + `custom_components/mpc_heating/` in de root → HACS categoriseert de repo als **integration**. De AppDaemon-apps blijven meanwhile geïnstalleerd via `pull_mpc.sh`/`update_mpc.sh` (huidige weg blijft werken).
- **AppDaemon-categorie van HACS** (voor de apps zelf als HACS-download): HACS verwacht daarvoor een `appdaemon/apps/`-layout in de repo. Dat is een aparte verpakkingsstap (bijv. in `release.yml` een tweede zip `mpc_appdaemon.zip` met de apps in `appdaemon/apps/`), óf de apps verhuizen in een eigen repo. **Beslissing nodig** — zie §6.
- **Updates**: met HACS gaat update via HACS zelf; `pull_mpc.sh` + `mpc_updater` (update-knop) blijven als fallback voor de AppDaemon-installatie. Beide paden documenteren in README.

## 3. Setup-wizard (config flow)

Geïmplementeerd in `custom_components/mpc_heating/config_flow.py` (fase 2 — per-kamer ontwerp):

1. **Naam** (default "Home Heating MPC", unique-id afleiding, abort bij dubbel).
2. **Kamers (menu, herhaalbaar)**: `rooms_menu` → `room` per kamer — naam, verdieping, geregeld?
   (thermostaat), climate-entiteit, temperatuursensor, priors (envelope/solar/internal/emitter),
   buren (multi-select van de andere kamers). Opnieuw toevoegen met dezelfde naam = bewerken;
   kamers zijn vrij toe te voegen/verwijderbaar. De **huistekening wordt hieruit gegenereerd**:
   `house.py::to_house_yaml()` produceert een huis.yaml-compatibel dict voor `house_render`,
   `house.py::build_house()` de engine-format (`load_house`-output). Getest in `tests/test_hacs_house.py`.
3. **Huis-niveau**: vloerschil (W/K), calibratie-prior, zoldersensoren.
4. **Sensoren (optioneel)**: buitentemperatuur, warmtepompvermogen, energieprijs.

Entry start **altijd in shadow-mode** (marker UIT).

Latere stappen (fase 2/3), in logische volgorde, mirror van de apps.yaml-blokken:

5. master thermostaat + modus (gate/house/follow) en offset;
6. heatpump: supply setpoint/readback, vermogen, dhw/boiler (incl. `boiler:`-banden);
7. prijsmodel (entiteit met uurtarieven, fallback, wind), solcast, EV, accu;
8. gewichten/criteria, panel-helpers, fan/blinds/cooling;
9. import van bestaande `state.json` (fit/trust) — "wil je verdergaan waar de AppDaemon-versie stopte?";
10. reconfigure/options flow om kamers later te wijzigen zonder de entry opnieuw aan te maken.

Migratie apps.yaml → config entry: mappingtabel in §5.

## 4. UI

Zie **[UI-LOVELACE.md](UI-LOVELACE.md)** voor de volledige conversiestudie (inventaris van
mpc.html/house-pagina's → card-mapping → dual-rendering strategie).

- **Nu**: `www/house/*.html` blijft leidend (dual rendering); `view_mpc_hacs.yaml` is een
  gemengde native view die alles wat al uit HA-entiteiten leest als gewone cards toont
  (status/marker, bediening, thermostaten, history-graphs, huistekening als `picture`-card)
  met de mpc.html-iframe als fallback voor de rich visuals.
- **Fase 3**: de integratie exponeert mpc.json/live.json als sensor-attributes → native cards
  nemen alles over.
- **Custom card** `mpc-heating-card` (aparte HACS **plugin**-repo, geïnspireerd op
  [heatpump-hydraulic-card](https://github.com/Sturmi77/heatpump-hydraulic-card)): card-editor
  met presets, per-kamer mapping uit de wizard, diagnostiek (mode, trust, rmse, hacs_marker),
  network/sankey-weergave. Neemt detail/network/params/learn over van de iframes.
  Card en integratie als aparte HACS-repo's houden de marketplace-route open.

## 5. Migratie: apps.yaml → config entry (mapping)

| apps.yaml (AppDaemon) | config entry (HACS) |
|---|---|
| `zones:` (id/name/climate/...) | wizard stap "zones" + per-zone options (fase 2) |
| `toggle: input_boolean.mpc_active` | marker switch `switch.mpc_heating_active` (+ later eigen switch) |
| `master`, `master_*`, `supply_setpoint`, `supply_readback` | wizard stap 4/5 |
| `hp_*`, `dhw*`, `boiler:`, `price_model:` | wizard stap 5/6 |
| `t_out`, `t_out_fallback`, `t_attic`, sensoren | wizard stap 3 (+ Uitgebreid in fase 2) |
| `weights`, `criteria`, `fan`, `blinds`, `cooling`, `panel_helpers` | wizard stap 7 |
| `state_dir`/`state.json` (fit, trust, ring) | importstap (fase 2), bestand blijft leesbaar |
| `house_file: huis.yaml` | house_discovery equivalent of handmatige invoer (fase 2/3) |
| `json_path`/`live_path` (dashboards) | integratie serveert zelf of card leest coordinator-data |

## 6. Beslissingen nog te nemen (proposed defaults op deze branch)

1. **Arbitratie**: marker switch, HACS wint bij AAN (geïmplementeerd). Alternatieven: AppDaemon wint, of geen automatische koppeling (handmatig toggle uitzetten).
2. **Route**: deze branch doet **beide**: HACS-integration skeleton + `hacs.json`; AppDaemon-apps blijven via update-script. Alternatief: alleen AppDaemon-categorie van HACS, of rechtsreeks volledige integratie.
3. **UI**: nu static dashboards, Lovelace-card (heatpump-hydraulic-card-stijl) als aparte plugin-repo in latere fase.
4. **Naam/domein**: `mpc_heating` / "Home Heating MPC", marker `switch.mpc_heating_active`.

## 7. Roadmap-koppeling (zie docs/ROADMAP.md)

De AppDaemon-lijn op `main` is sinds 2026-12-01 geclassificeerd als **stabiel v1.x**; dit project
werkt daarom met een **dubbele onderhoudslijn**: `main` krijgt alleen bugfixes/backward-compatible
wijzigingen, deze branch draagt fases 2–3.

- **Fase 1** (HACS + hacs.json): gedaan op deze branch — skeleton + coexistence-protocol (§1).
- **Fase 2** (generalisatie) — gestart op deze branch:
  - ✅ startup-validatie: lege `zones` zonder bruikbare `house_file` → ERROR-log + fail-entry in het Health-tab (`mpc_engine.initialize`);
  - ✅ "kaal" demo-config in CI: `tests/test_minimal_config.py` — level 0/−1 detectie en `mc.configure` met alleen zones + t_out, en DEFAULTS shippert een demo-huis;
  - ✅ wizard-stappen 4–8 (§3) en state-import uit `state.json`; de demo-bestanden voor AppDaemon zijn vervallen (de testhuizen staan in `tests/harness/houses.py`);
  - vervallen: zones verplicht in `apps.yaml` (AppDaemon is gestopt; de wizard vraagt minstens één kamer).
- **Fase 3** (volledige integratie) — gestart: ✅ vendored pure core in `custom_components/mpc_heating/core/`
  (`mpc_core`, `mpc_learn`, `mpc_trust` — alleen de import is naar try/except relative), ✅ `plan.py`
  (pure shadow-planner: `build_model` uit de wizard-kamers → `mc.configure`, Kalman-estimator,
  `mc.optimise` over een horizon; fallback = baseline-simulatie), ✅ `engine.py` (HA-adapter, houdt de
  estimator bij tussen cycli, schrijft nooit — shadow only), ✅ coordinator draait de engine elke 15 min,
  ✅ `sensor.mpc_heating_plan` + plan-attributes op `sensor.mpc_heating_status`, ✅ `tests/test_hacs_plan.py`.
  ✅ recorder-history + fit: `history.py` (recorder → DT-grid dataset, pure `series_from_rows`/
  `build_fit_data`), `engine.run_fit()` via `mc.fit_building`, params persist via HA `Store`,
  service `mpc_heating.fit_now`; ✅ forecast-inputs: `forecast.py` (weather/prijs/solcast attributes
  → per-step `inp`), engine gebruikt deze per cyclus; ✅ actuator-writes: `actuators.async_apply_plan`
  schrijft ALLEEN als `switch.mpc_heating_active` aan staat (anders pure shadow) — de AppDaemon-app
  blijft damit de fallback (zijn `hacs_marker` schakelt hem in shadow zodra de marker aan gaat);
  ✅ `sensor.mpc_heating_plan`/status-attributes als Lovelace-data; ✅ nachtelijke fit-timer
  (`async_track_time` op `fit_time`, default 03:20, via Store-persistente params);
  ✅ master-thermostaat gate + DHW/boiler: pure `control.py` (gate-hysterese, master-setpoint,
  prijsband-boiler met comfort floor), writes in `actuators.py` — ALLEEN bij marker aan;
  ✅ eerste Lovelace-card: `www/heatmind/heatmind-card.js` (custom:heatmind-card; handmatig
  als resource `/local/heatmind/heatmind-card.js`, plugin-repo volgt later), in view_mpc_hacs.yaml.
  ✅ **AppDaemon-paritylaag (gap-fill)**: de missende I/O-functies uit de AppDaemon-app als pure
  modules + engine-wiring in de integratie:
  - ✅ `price.py` — ridge-prijsmodel (uurprofiel weekdag/weekend + wind/zon/temperatuur), gefit met de
    nachtelijke fit uit recorder-historie; `_forecast_inputs` vult de prijs voorbij de day-ahead
    publicatie met `price_fill` (p10/p90-band incl. offset t.o.v. de marginale prijs);
  - ✅ `health.py` — niveau-detectie (0–4) + health-checks als `health`-attribuut van
    `sensor.mpc_heating_status` (Health-tab equivalent);
  - ✅ `outlook.py` — 7-daagse vooruitblik, 1x per uur (service `mpc_heating.outlook_now` forceert):
    koufront-lookahead (`cold_snap`), EV-laadvensters, greedy accu-plan (alleen met geconfigureerde
    accu), eilandbedrijf per dag (p50/p10, via `mc.autonomy`), comfortrisico's;
  - ✅ `discovery.py` + service `mpc_heating.discover_house` — huis-scan (floors/areas/entities →
    voorstel, merge houdt handmatige edits), huis_discovery-equivalent; resultaat in Store +
    `house_scan`-attribuut;
  - ✅ `live.py` — near-realtime snapshot elke 60 s (`LIVE_INTERVAL`) als `live`-attribuut
    (live.json-equivalent), zonder de 15-min cyclus opnieuw te draaien;
  - ✅ overrides/holds: handmatige setpoint-wijzigingen gedetecteerd via state-listener →
    zone-override (`control.override_until`, `override_hours`) en master-override
    (`master_override_hours`); zones met override worden niet geschreven;
  - ✅ master-write-quota: `control.master_write_decision` — max `master_max_writes`/dag, minstens
    30 min tussen writes, nooit tijdens een handmatige override;
  - ✅ supply-baseline: `supply_baseline`-entiteit (weersafhankelijke stooklijn) als `sup_base` in
    `plan.run_shadow_plan` (constant default als fallback);
  - ✅ accu-config (`battery_capacity_kwh`, `battery_soc`, `battery_reserve`, `essential_load_w`,
    `survival_temp`) + eiland-samenvatting in de outlook; `live`-attribuut meldt SoC/kWh;
  - ✅ service `mpc_heating.import_state` — leest AppDaemon `state.json` (fit/trust) in bij overname.
  - ✅ `publish.py` — de integratie schrijft zelf `www/house/mpc.json` (per 15-min cyclus) en
    `live.json` (per 60-s live-tick) in hetzelfde schema als de AppDaemon-app: de rich pages
    (`mpc.html` in heatmind-dashboard) lezen `/local/house/...` eerst en vallen terug op het
    AppDaemon-pad. Inclusief plan-series (sp/sup/T/P), netwerk (nodes/edges), learning en het
    pareto-profieltrade-off (`pareto.py`, per uur in de outlook) — de plan/network/params/learn
    grafieken krijgen zo echte HACS-data.
  - EV-laadplan blijft **plan-data** (net als in AppDaemon: de lader zelf wordt door HAEO aangestuurd,
    MPC schrijft er nooit naar); writes naar de lader zijn dus expres géén doel.
  ✅ daarna ook gedaan: het pareto-front over de profielen (tabblad Doelen), de kaart-editor en de
  kaart in een eigen repo ([heatmind-dashboard](https://github.com/Kwabratseur/heatmind-dashboard)).
  Vervangen: HeatMind stuurt sinds v1.34 zelf de laadpaal aan, als je dat aanzet.

## 8. Upgrades & migratie (wizard niet opnieuw nodig)

- **Config-entry versie**: `VERSION = 1` in `config_flow.py` + `async_migrate_entry` in `__init__.py`. Bij een schema-wijziging wordt `entry.data` gemigreerd — nooit gewist. Een gewone HACS-code-update triggert géén migratie en dus géén nieuwe wizard.
- **Options flow** (`options_flow.py`, via "Configureer" op de entry): kamers toevoegen/bewerken/verwijderen, huis-niveau en sensoren — voorgevuld uit de entry. `house.effective_config()` merge't `entry.data` met `entry.options` (options winnen); coordinator/switch lezen hieruit. `add_update_listener` herlaadt de entry automatisch na wijzigen.
- **HACS-update ≠ AppDaemon-update**: HACS vervangt alleen `custom_components/mpc_heating/`; de AppDaemon-apps blijven via `pull_mpc.sh`/`update_mpc.sh` (root-`*.py` + `www/house/`) — de dubbele lijn is dus volstrekt gescheiden. `hacs_marker` in de AppDaemon-app is default `switch.mpc_heating_active`; als die entiteit niet bestaat (geen HACS-installatie) is de check automatisch uit.
- **Later**: import van AppDaemon `state.json` (fit/trust) als wizard-stap, zodat de HACS-versie verdergaat waar de AppDaemon-versie stopte.

## 9. Fase 3 — werkverdeling I/O-rewrite (AppDaemon → custom integration)

Kern blijft herbruikbaar (pure numpy, geen HA-afhankelijkheden); alleen de I/O-laag wordt herschreven:

| AppDaemon (nu) | custom_components/mpc_heating (fase 3) | Opmerking |
|---|---|---|
| `mpc_core.py` | hergebruik, package `mpc_heating.core` | model/optimizer/Kalman, puur numpy |
| `mpc_learn.py`, `mpc_trust.py`, `mpc_price.py`, `heat_flows.py`, `house_render/` | hergebruik | ~70% van de logica |
| `mpc_engine.py` + mixins (`mpc_actuators`, `mpc_cooling`, `mpc_outlook`, `mpc_health`) | `coordinator.py` (DataUpdateCoordinator: 15-min cyclus + 60-s live) + `engine.py` (pure orchestratie, HA-vrij waar kan) | `run_every` → coordinator; `hass()` calls → state machine |
| `get_history` (AppDaemon) | `homeassistant.components.recorder` queries (async) | wrapper `history.py` |
| `mpc.json`/`live.json` naar `www/house/` | coordinator data + attributen; dashboards via Lovelace-card (zie §4) of integratie-served static path | `write_json`/`publish_live` → coordinator update |
| `input_*` helpers (`toggle`, panel_helpers, ...) | `switch`/`number`/`select`/`input_*`-vervangende entities per config entry | `toggle` → eigen switch; `hacs_marker` vervalt t.z.t. (coördinator decides) |
| `mpc_command` events (fit nu, leermodus, update) | services (`mpc_heating.fit_now`, `mpc_heating.set_mode`, ...) | `services.yaml` + `__init__.py` registratie |
| `state.json` in `state_dir` | `hass.data` + Storage-collectie (`Store`) met migratie/import uit AppDaemon-state | importstap in wizard (§3 stap 8) |
| `house_discovery.py` (scan) | service `mpc_heating.discover_house` + gegenereerde `huis.yaml` | house_render blijft |
| `mpc_updater.py` + `pull_mpc.sh`/`update_mpc.sh` | vervalt: updates via HACS | scripts blijven voor de AppDaemon-lijn |
| `mpc_appliances.py` | `appliances.py` (leerlaag op coordinator-data) | energie-sensoren als candidates (branch appliances-energy) |

Schatting: I/O-rewrite ~1500–2500 regels nieuw; kern hergebruik. Volgorde: coordinator+entities
→ services → card → state-import → AppDaemon-lijn afbouwen (marker-protocol §1 als tussenstap).
