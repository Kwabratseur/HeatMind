# UI → Lovelace: conversiestudie (fase 2/3)

> **Moved & historical (2026-12-03):** the HTML UI and Lovelace views live in
> [Kwabratseur/heatmind-dashboard](https://github.com/Kwabratseur/heatmind-dashboard) as HACS
> cards (`custom:heatmind-page`); this document remains as the conversion study / design notes.

Doel: de bestaande UI-elementen converteren naar Lovelace-cards **zonder functionaliteitsverlies**,
met de HTML-rendering (`www/house/*.html`) ernaast laten bestaan zolang Lovelace het nog niet
helemaal overneemt (dual rendering — zie ook `view_*.yaml`, die nu iframe-wrappers zijn).

## 1. Inventaris huidige UI

### A. `mpc.html` (view "Regeling", ~2000 regels, data: `mpc.json` per 15-min cyclus + `live.json` elke 60 s, poll 5 s + live HA-states voor helpers)

| View (ui.view) | Inhoud | Data |
|---|---|---|
| `overview` | KPI's, kostenopbouw, comfortband, betrouwbaarheid, dagtotalen | mpc.json |
| `detail` (per zone) | temperatuur-grafieken: gemeten/voorspeld/plan/setpoint/comfortband; per kamer klikbaar | mpc.json + live.json |
| `goals` | profielen (wat elk profiel nu zou doen), EV-laadvensters, batterijplan, eilandbedrijf | mpc.json |
| `outlook` | per-zone prognose-grafieken met horizon-marker | mpc.json |
| `network` | klikbaar knooppuntennetwerk (Sankey-achtig) met per-knoop detail | mpc.json |
| `params` | R/C-tabel per knoop, sleutelgetallen, gefitte parameters met verloop | mpc.json |
| `learn` | leermodus-knoppen (dagen), autoleer, appareils per kamer, fan-banden | mpc.json + HA helpers |
| `health` | Controles (health checks), entiteiten-overzicht, databronnen | mpc.json |
| header/controls | mode, toggle, CV-modus, profiel, nachtverlaging, bezoekers, events | HA helpers + mpc.json |

### B. Huis-pagina's (view "Huis" / "Huisoverzicht")

| Pagina | Inhoud | Data |
|---|---|---|
| `house.html` | gegenereerde huis-doorsnede (`house_section.svg` via `house_render` uit `huis.yaml`), bedieningsbalk (`huis_bediening.js`: mpc_active, nachtverlaging, voorkeurs-offset, bezoekers, CV-modus, profiel, status) | svg + HA helpers |
| `house_overview.html` | uitgebreide huis-overzicht (Kamers, Sankey) | mpc.json/live.json |
| `sankey.html` | thermische Sankey | mpc.json |

### C. Bestaande Lovelace-views
`view_mpc.yaml`, `view_huis.yaml`, `view_huisoverzicht.yaml` = iframe-wrappers rond bovenstaande pagina's (desktop/mobiel aspect-ratio).

## 2. Conversie-strategie (dual rendering)

1. **Nu**: native cards voor alles wat al uit HA-entiteiten/attributen Leesbaar is (status, thermostaten, helpers, grafieken van climate/sensor-entiteiten, huistekening als `picture`-card). De rich mpc.json-visuals (detail-grafieken, network, params, outlook, sankey) blijven iframe-totdat de custom card ze dekt.
2. **Fase 3**: de integratie exponeert mpc.json/live.json als entity-attributes (sensor platform) → dan kunnen native cards (history-graph, entities, markdown, custom card) alles overnemen.
3. **Custom card** `mpc-heating-card` (aparte HACS plugin-repo, geïnspireerd op heatpump-hydraulic-card): card-editor met presets, per-zone mapping, diagnostiek-tab. Neemt uiteindelijk detail/network/params/learn over.

## 3. Element → card mapping

| Huidig element | Lovelace card | Data | Status |
|---|---|---|---|
| Mode/toggle/marker/status header | `entities` + `button` (input_boolean.mpc_active, switch.mpc_heating_active) | HA entities | ✅ nu — zie `view_mpc_hacs.yaml` |
| Bedieningsbalk huis (nachtverlaging, offset, bezoekers, CV-modus, profiel) | `switch`/`number`/`select` cards op de input_* helpers | HA entities | ✅ nu |
| Per-zone thermostaat (temperatuur + setpoint) | `thermostat` card per climate.* | climate entities | ✅ nu |
| Per-zone temperatuur-grafiek (gemeten) | `history-graph` (climate/sensor entiteiten) | recorder | ✅ nu |
| mpc.json plan/voorspeld/comfortband per zone | `history-graph` op fase-3 sensoren (plan/sp per zone), anders iframe `mpc.html` | fase-3 sensor platform | ⬜ fase 3 |
| KPI's/overzicht (kosten, kWh, starts, rmse) | `entities`/`gauge` op fase-3 KPI-sensoren; nu iframe | fase-3 sensoren | ⬜ fase 3 |
| Network/Sankey (knooppunten, warmtestromen) | custom card `mpc-heating-card` (SVG, klikbaar); nu iframe sankey.html / house_overview.html | mpc.json | ⬜ custom card |
| Params (R/C, sleutelgetallen) | `markdown`/`attributes` card op fase-3 sensoren; nu iframe | fase-3 sensoren | ⬜ fase 3 |
| Learn-bediening (leermodus-knoppen, fan-banden) | `button`/`switch` op helpers + fase-3 services; grafiek = custom card | HA helpers + services | 🟡 nu knoppen, grafiek fase 3 |
| Health/controles + entiteiten-overzicht | `markdown` card op fase-3 health-sensor (nu in mpc.json iframe) | fase-3 sensor | ⬜ fase 3 |
| Events-lijst | `logbook` card (HA recorder) + fase-3 events-sensor | recorder | 🟡 nu logbook |
| Huis-doorsnede (house_section.svg) | `picture` card met `/local/house/house_section.svg` (house_render genereert uit huis.yaml — in fase 3 uit de wizard-kamers via `house.to_house_yaml`) | gegenereerd svg | ✅ nu |
| live meetwaarden (boiler etc.) | `entities`/`sensor` cards op de bronsensoren (live.json is voor de iframe-pagina's) | HA entities | ✅ nu |

## 4. Voorbeeld: gemengde native view

Zie `view_mpc_hacs.yaml` in de repo-root: status + bediening + thermostaten + history-graphs + huistekening als `picture`-card, met de iframe van `mpc.html` eronder als fallback voor de rich visuals. Werkt vandaag al met de AppDaemon-lijn (alle data uit bestaande entiteiten); de fase-3 sensoren schakelen de iframes uit.

## 5. Custom card spec (later, aparte HACS plugin-repo)

Geïnspireerd op heatpump-hydraulic-card: card-editor met presets (comfort/zuinig/away), per-zone mapping (welke climate/sensor hoort bij welke kamer uit de wizard), diagnostiek-sectie (mode, trust, rmse, hacs_marker, events), en de network/sankey-weergave. Data via de integratie (coordinator/attributes) — nooit direct uit mpc.json-bestanden.
