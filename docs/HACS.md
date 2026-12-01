# HACS-transitie — plan (branch `vibe/hacs-transition-b12d9f`)

Doel: dit project stapsgewijs overzetten naar een HACS-integratie, zodát de HACS-versie
**naast de nu draaiende AppDaemon-MPC getest kan worden** zonder de werkende installatie
onderuit te halen. Dit document is het ontwerp; de open keuzes staan onderaan
("Beslissingen nog te nemen" — met de proposed defaults die op deze branch al zijn
geïmplementeerd).

Status van deze branch:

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

Geïmplementeerd in `custom_components/mpc_heating/config_flow.py`:

1. **Naam** (default "Home Heating MPC", unique-id afleiding, abort bij dubbel).
2. **Zones**: multi-select van alle `climate.*`-entiteiten — één per geregelde zone (verplicht).
3. **Sensoren (optioneel)**: buitentemperatuur, warmtepompvermogen, energieprijs (single-select met custom_value, dus ook handmatig in te typen).

Entry start **altijd in shadow-mode** (marker UIT).

Latere stappen (fase 2/3), in logische volgorde, mirror van de apps.yaml-blokken:

4. master thermostaat + modus (gate/house/follow) en offset;
5. heatpump: supply setpoint/readback, vermogen, dhw/boiler (incl. `boiler:`-banden);
6. prijsmodel (entiteit met uurtarieven, fallback, wind), solcast, EV, accu;
7. gewichten/criteria, panel-helpers, fan/blinds/cooling;
8. import van bestaande `state.json` (fit/trust) — "wil je verdergaan waar de AppDaemon-versie stopte?"

Migratie apps.yaml → config entry: mappingtabel in §5.

## 4. UI

- **Nu**: de bestaande static dashboards onder `/local/house/` blijven leidend (mpc.json + live.json). De HACS-skeleton toont alleen de marker switch met diagnostische attributen (zones/sensoren-snapshot).
- **Later**: een custom Lovelace-card als aparte HACS **plugin**-repo, geïnspireerd op
  [heatpump-hydraulic-card](https://github.com/Sturmi77/heatpump-hydraulic-card): card-editor met
  presets, zone-mapping assistant, en een diagnostiek-sectie (mode, trust, rmse, events,
  hacs_marker). Data via de integratie (coordinator) of via de bestaande `mpc.json`/`live.json`.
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

- Fase 1 (HACS appdaemon + hacs.json): gestart op deze branch — skeleton + coexistence-protocol.
- Fase 2 (generalisatie): wizard-stappen 4–8, state-import, demo-config in CI.
- Fase 3 (volledige integratie): I/O-rewrite (coordinator met 15-min + 60-s live update, entities i.p.v. input_*, services i.p.v. events, Lovelace-card). Kern (`mpc_core.py`, `mpc_learn.py`, `mpc_trust.py`, `mpc_price.py`, `heat_flows.py`, `house_render/`) blijft herbruikbaar.
