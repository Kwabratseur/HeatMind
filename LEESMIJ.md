# HeatMind in het Nederlands

HeatMind regelt de verwarming per kamer vooruit, op weer, prijs en wat het van je huis geleerd heeft. Het is een integratie voor
Home Assistant, te installeren via HACS. De formulieren, meldingen en pagina's zijn in het Nederlands als Home Assistant dat is.

1. **Installeren.** HACS → ⋮ → *Aangepaste repositories*: `https://github.com/Kwabratseur/HeatMind` (Integratie) en
   `https://github.com/Kwabratseur/heatmind-dashboard` (Dashboard). Installeer beide en herstart Home Assistant.
2. **Toevoegen.** Instellingen → Apparaten & diensten → *Integratie toevoegen* → HeatMind. De stappen: kamers, het gebouw,
   verwarming en tapwater, energie, weer en ventilatie, aanwezigheid. Alleen een thermostaat per kamer en een
   buitentemperatuur zijn echt nodig; de rest kan later onder *Configureren*.
3. **Warmtebron kiezen.** Warmtepomp, cv-ketel op gas, stadsverwarming of elektrische ketel. Eén gegeven is genoeg om te
   beginnen: het vermogen van de warmtepomp, de gasmeter of warmtemeter, of het signaal van de brander.
4. **Meekijken.** HeatMind begint in schaduwstand: het rekent en laat zien wat het zou doen, maar stuurt niets. Zet
   `switch.mpc_heating_active` pas aan als de voorspelling klopt.

**Gaat er iets mis?** Bediening → Gezondheid → *Kopieer debugrapport*, en plak dat in een
[issue](https://github.com/Kwabratseur/HeatMind/issues). Met *Anonimiseren* aan krijgen kamers en entiteiten een nummer.

De uitgebreide uitleg staat in het Engels: [handleiding stap voor stap](docs/wiki/Setup-guide.md),
[warmtebronnen](docs/wiki/Heat-sources.md), [alle instellingen](docs/wiki/Settings.md) en
[problemen oplossen](docs/wiki/Troubleshooting.md).

---

> **Alles hieronder gaat over de oude versie voor AppDaemon.** Die is op 3 december 2026 gestopt en de bestanden staan niet meer
> in deze repository. De tekst blijft staan voor wie nog overstapt en wil weten hoe iets werkte.

# De oude AppDaemon-versie (gestopt)

## Update met één commando (update_mpc.sh)
De zip uitpakken (b.v. naar `/homeassistant/mpc_verwarming/`) en daarna één regel draaien:

```
bash mpc/update_mpc.sh          # of eerst: bash mpc/update_mpc.sh --dry-run
```

Het script zoekt zelf de Home Assistant config-map en de AppDaemon apps-map, kopieert
alle apps (.py), de dashboard-bestanden (www/house) en het **gegenereerde huisoverzicht**
(house_overview.html + house_section.svg) **met back-up van alles wat het overschrijft**
(map `backup_<datum>` in de uitgepakte zip), **genereert het huisoverzicht daarna opnieuw
uit jouw eigen `huis.yaml`** (stap 4; `--no-regen` slaat dat over) en controleert daarna:

- `huis.yaml`: staat al in de apps-map én afwijkend → vraagt het (met `--yes` laat hij jouw
  versie staan; bewerkingen van house_discovery gaan daarin niet verloren);
- `apps.yaml`: welke app-blokken uit `apps_mpc.yaml` ontbreken;
- `configuration.yaml`: of de schakelaars, voorkeur-helpers, `sensor.mpc_energy_prices` en
  de weer-template er al in zitten (per onderdeel "staat erin / ontbreekt");
- de dashboard-views: herinnert aan `view_huis.yaml` / `view_mpc.yaml` met de juiste
  `?v=`-nummers (ophogen wanneer mpc.html/house.html bijgewerkt zijn) en aan
  `automations_mpc.yaml`.

Opties: `--dry-run` (alleen rapporteren), `--yes` (geen vragen), `--no-regen` (huisoverzicht
niet hergeneren), `--ha-dir`, `--apps-dir`, `--help`. Het script wijzigt nooit zelf apps.yaml, configuration.yaml of views: het vertelt
precies wat je handmatig nog moet samenvoegen. Terugdraaien kan door de back-ups terug te
zetten of de vorige zip opnieuw te installeren.

## Voor een ander huis (in het kort)
1. Kopieer `mpc_core.py`, `mpc_engine.py`, `mpc_health.py`, `mpc_actuators.py`, `mpc_outlook.py`, `mpc_price.py`, `mpc_learn.py`, `mpc_trust.py` naar je AppDaemon-appsmap en `www/house/mpc.html` naar `/config/www/house/`.
2. Zet `input_boolean.mpc_active` en de weer-template uit `configuration_mpc.yaml` in je configuratie.
3. Kopieer `apps_mpc_template.yaml` naar `apps.yaml`, vul je zones, buitentemperatuur en thermostaten in, en zet de rest op null.
4. Voeg de view uit `view_mpc.yaml` toe en open het tabblad **Gezondheid**: daar zie je je niveau, wat er voor het
   volgende niveau ontbreekt, en controles met advies. Vul stap voor stap aan.
5. Laat het minstens een paar dagen in schaduwmodus draaien voordat je de schakelaar omzet.


## Bestanden
| Bestand | Waar naartoe |
|---|---|
| `mpc_core.py`, `mpc_engine.py`, `mpc_health.py`, `mpc_actuators.py`, `mpc_outlook.py`, `mpc_price.py`, `mpc_learn.py`, `mpc_trust.py` | AppDaemon-appsmap (dezelfde map als `heat_flows.py`) |
| `heat_flows.py` | AppDaemon-appsmap (warmtestromen voor het huisoverzicht; levert ook de gemeten H en ventilatie) |
| `apps_mpc.yaml` | inhoud toevoegen aan `apps.yaml` |
| `configuration_mpc.yaml` | schakelaars, doelen-helpers, weer-template en recorder-exclude in `configuration.yaml` samenvoegen |
| `www/house/mpc.html` | `/config/www/house/` |
| `view_mpc.yaml` | nieuwe dashboard-view (Raw configuration editor) |
| `update_mpc.sh` | in de uitgepakte zip zelf: `bash mpc/update_mpc.sh` — kopieert apps + www (met back-up) en checkt apps.yaml en configuration.yaml |

## Volgorde
1. `configuration_mpc.yaml` samenvoegen, YAML controleren, HA herstarten.
   Controleer dat `sensor.mpc_weather_hourly` een attribuut `forecast` heeft.
2. De twee .py-bestanden in de appsmap zetten en `apps_mpc.yaml` toevoegen. AppDaemon laadt de app vanzelf.
   In het log zie je `MPC engine started` en na ±1 minuut `Model refit (first start) accepted`.
   De eerste fit leest 10 dagen recorderhistorie en kan 20–60 s duren; een melding
   "callback took longer than 10 s" is dan normaal.
3. `mpc.html` naar `/config/www/house/` en de view toevoegen.
4. Laat het minstens een paar dagen in **schaduwmodus** draaien (schakelaar uit).
   Kijk naar de voorspelfout 1 u / 6 u per zone en of het plan logisch is.
5. Pas daarna `input_boolean.mpc_active` aan. MPC schrijft dan elke 15 minuten de zone-setpoints,
   het Tado-setpoint (hoogste zone + 0,5 K, zodat Tado de warmtepomp niet blokkeert) en het
   aanvoer-setpoint van de warmtepomp.

## Veiligheid (gradueel vertrouwen, mpc_trust.py)
- Elke zone krijgt een invloed tussen 0 en 1: volledig bij een 1 u-voorspelfout tot 0,4 K, aflopend naar nul bij
  1,0 K (`trust_rmse`). Het toegepaste setpoint = normaal + invloed × (MPC-plan − normaal). De aanvoer beweegt
  met de gemiddelde invloed van de zones. Een totaalfactor uit de validatiefout (`quality_rmse`: 1 tot 0,6 K,
  0,3 vanaf 1,0 K) schaalt alles. Het gemengde plan wordt opnieuw doorgerekend, zodat de voorspelling klopt met
  wat er echt verstuurd wordt.
- **Vangnet per zone**: een zone die > 1 K te koud wordt terwijl MPC daar minder warmte gaf dan normaal (niet
  tijdens tapwater), of waarvan de invloed nul wordt, gaat 2 u terug naar normaal (`zone_hold_hours`). De andere
  zones blijven onder MPC. Een kamer die ook onder normale regeling te koud is, telt niet.
- **Volledige terugval** alleen bij echte problemen: geen model, validatiefout > 1,5 K (`quality_rmse_stop`),
  1 u-fout gemiddeld > 1,5 K drie kwartieren achter elkaar (`fallback_rmse`, `fallback_cycles`), of meer dan de
  helft van de zones op het vangnet. MPC neemt het vanzelf terug zodra de fout weer klein is.
- Handmatige setpoint-wijziging tijdens actief sturen = override: die zone blijft 3 u met rust, en jouw waarde
  wordt onderdeel van "vorige week" voor volgende week.
- Schakelaar uit = de laatste-week-setpoints worden direct teruggezet. Schakelaar weer aan = schone start:
  terugval, handmatige wijzigingen (zones, Tado, ventilator, zonwering) en het vangnet worden gewist en MPC
  stuurt meteen alles weer. Handig om te testen, of om een handmatige wijziging vroeg op te heffen.

## Overzicht en eilandbedrijf
- Tabblad **Alle regelingen**: per regelkring (5 zones, Tado, aanvoer, warmtepomp, ventilatie, EV, batterij)
  gemeten, ingesteld en gepland, 24 u terug en 36 u vooruit. Klik op een zone voor de detailweergave.
- Eilandbedrijf: het RC-model rekent elk kwartier uit hoe lang het huis zonder verwarming boven
  17 °C blijft, hoeveel stroom nodig is om 17 °C vast te houden, en (met batterij) hoe lang batterij +
  pessimistische Solcast-opwek (p10) dat volhouden. Sensors: `sensor.mpc_island_coast_hours`,
  `sensor.mpc_island_heat_energy_24h`, `sensor.mpc_island_autonomy_hours`.
- Eindwaarde: warmte die aan het eind van de 36 u in het gebouw zit telt mee (70 % van wat hij later
  zou kosten), zodat het plan niet "leegloopt" tegen het einde van de horizon.

## Niveaus en gezondheid
De engine bepaalt zelf welk niveau mogelijk is met de entiteiten die bestaan, en zet functies aan of uit:

| Niveau | Nodig | Wat je krijgt |
|---|---|---|
| 0 | thermostaat (climate) + buitentemperatuur | RC-model, voorverwarmen, afkoeltijd |
| 1 | + elektrisch vermogen warmtepomp | kostenbewust voorverwarmen |
| 2 | + meerdere kamers met klepstand (hvac_action) | gekoppeld netwerk per kamer |
| 3 | + thermisch vermogen, aanvoertemperatuur, compressor, aanvoer-setpoint | stooklijn/COP-fit, tapwater, aanvoer sturen |
| 4 | + ventilatie, zonnewinst, interne winst, prijsverwachting | volledig model, eilandbedrijf |

Zonder thermisch vermogen schat de engine de warmte uit elektrisch vermogen × COP (niveau 1–2) of uit
klepstand × `heat_nominal_w` (niveau 0). Het tabblad **Gezondheid** toont het niveau, wat er voor het
volgende niveau ontbreekt, alle controles met advies, en een diagnoserapport om te kopiëren
(bijvoorbeeld voor een AI-assistent).

## Opslag
`/homeassistant/mpc/state.json` bevat de modelparameters en het logboek van 8 dagen
(gemeten, gepland, voorspeld, uitgevoerd). Weggooien = opnieuw leren.

## Doelen (multicriteria)
MPC minimaliseert één totaalbedrag in euro's. Elke term heeft een gewicht dat zegt wat iets je waard is:

| Term | Maat | Gewicht |
|---|---|---|
| Energie | kWh × effectieve prijs (warmtepomp + ventilator) | vast (de munteenheid) |
| Comfort | K²·u onder de comfortband, boven de ATG-bovengrens; K·u onder je setpoint binnen de band | `w_under`, `w_over`, `w_track` |
| Lucht | ppm·u boven het CO2-doel (lineair), boven het maximum (kwadratisch) | `w_iaq` |
| Rust | aantal starts van de warmtepomp; wijzigingen van setpoint, aanvoer, ventilator en zonwering | `w_cycle`, `w_move…` |

- **Effectieve prijs** = α·dynamische prijs + (1−α)·gemiddelde. α = 0 minimaliseert kWh, α = 1 euro's.
  Met `w_pv` telt stroom tijdens een verwacht PV-overschot (Solcast min `base_load_w`) als terugleverprijs.
  Gebruik je de HAEO-schaduwprijs, dan zit dat er meestal al in; het profiel Zon is vooral voor een kale uurprijs.
- **Comfortband** per zone en kwartier: voorkeur = je setpoint (vorige week of handmatig), ondergrens =
  voorkeur − bandbreedte, maar een kamer die je warmer houdt dan de ATG-ondergrens (NEN-EN 16798-1, lopend
  gemiddelde buitentemperatuur) zakt nooit onder die grens. Bovengrens = ATG-bovengrens van je klasse.
  In de winter ligt de ATG-ondergrens vrijwel vast; de winst zit dan vooral in "band in plaats van punt".
- **Nachtverlaging**: binnen het venster zakt de ondergrens naar `mpc_nacht_min` (per zone te overschrijven met
  `night_min` in de zone-config) en telt "onder setpoint" niet. MPC beslist zelf of verlagen loont; bij een
  warmtepomp met trage massa en lage aanvoer is het antwoord vaak "nauwelijks", en dat zie je in het plan.
- **Profielen**: Comfort, Balans, Zuinig, Goedkoop, Gezonde lucht, Zon en Eigen (schuiven). Het tabblad
  **Doelen** laat per profiel zien wat het de komende 36 u zou kosten en opleveren (elk uur berekend).
  Klik op een rij om dat profiel te kiezen. Losse gewichten kun je ook vastzetten met `weights:` in apps.yaml.

## Ventilatie als actuator
- MPC kiest per blok van 2 u een ventilatorstand uit `levels`. Het model: debiet = a + b·% (gefit uit
  ventilator-% en `ventilation`, standaard 1,89 m³/u per %), warmteverlies ρc·Qv·ΔT (CVE: zonder
  terugwinning), ventilatorvermogen `power_w`·(%/100)³ en een CO2-balans van het huis
  (V·dC/dt = E − (Qv + infiltratie)(C − 420)). De CO2-bron E wordt elke dag uit de gemeten CO2 terugberekend
  en "zelfde tijd vorige week" vooruit gelegd, net als de setpoints.
- Zomernachtventilatie is geen aparte regel: als het morgen boven de ATG-bovengrens dreigt te komen en het
  's nachts buiten koeler is, wint "ventilator hoog" de afweging vanzelf.
- **Bewakers winnen altijd**: CO2 boven `co2_guard_ppm` in een van de `co2_guard`-sensoren of badkamer-RH
  (`rh_guard`) boven `rh_guard_delta` → direct 100 % en 30 min nadraaien. Iemand (of een automation) die de
  ventilator wijzigt → MPC blijft `override_minutes` van de ventilator af.
- **De realtime-logica is een vloer, geen heerser** (mpc_actuators.py): MPC plant de ventilator, maar de
  harde behoeften reageren binnen seconden in plaats van op de volgende cyclus. `demand` (bijv.
  `sensor.calculated_fan_setting`), `rh_guard` en `co2_guard` hebben eigen listeners die (na `floor_debounce_s`,
  20 s) de ventilator naar 100 % zetten zolang de nood actief is. Alleen omhoog, nooit omlaag: zodra de nood
  voorbij is, pakt het MPC-plan de ventilator weer terug. Handbedening blijft winnen (override). Het gewenste
  stand nu staat in `sensor.ventilation_sp` (attr `plan_3h` = de komende 3 u, `vloer` = actieve reden).
- Het planmodel ziet het huis als één goed gemengde ruimte (de afzuiglucht). Een slaapkamer met de deur dicht
  kan hoger zitten; daarvoor zijn de bewakers. Zet de kamersensoren in `co2_guard` zodra ze betrouwbaar zijn.
- Schakelaar `input_boolean.mpc_ventilatie_actief`: uit = MPC plant en toont, maar schrijft niet naar de
  ventilator. Zet de oude ventilatie-automation (bijv. `itho_badkamer`) uit zodra je deze aanzet, anders
  ziet MPC elke wijziging van die automation als handbediening.

## Zomer en koelen (mpc_cooling.py)
- **Robuuste seizoenschakelaar**: zomer = de EN 16798-1-weekloop van de daggemiddelde buitentemperatuur
  (`trm`) met hysteresis (aan bij `summer_trm_on` 18 °C, uit bij `summer_trm_off` 15 °C), een
  bevestigingsvenster van `persist_h` (12 u) voor elke omschakeling én een kalendervenster
  (`months`, standaard mei t/m september). In december kan de warmtepomp dus nooit mee gaan koelen: een
  warme dag schuift een 7-daags gemiddelde hooguit een graad op, en buiten het venster gebeurt er niets.
- **In de zomer staat de verwarming gepauzeerd**: MPC schrijft geen stooksetpoints en geen aanvoer-
  setpoint; de tracking-regels van een zomercyclus worden als "niet toegepast" gemarkeerd zodat het model
  er niet op wordt afgerekend. 's Nachts koelt de ventilator (zie hierboven: dat is geen aparte regel,
  het plan wint de afweging vanzelf zodra een kamer boven de ATG-bovengrens dreigt te komen).
- **Alleen niet-condenserend koelen**: de koel-aanvoertemperatuur volgt het binnendauwpunt + `dew_margin_k`
  (3 K), geklemd tussen `supply_min` (12 °C) en `supply_max` (20 °C). Geen bruikbaar dauwpunt, of een
  dauwpunt dat de aanvoer boven `supply_max` zou duwen → koelen geblokkeerd; draait de compressor dan,
  dan stopt hij meteen (dauwpunt slaat de minimumlooptijd, condensatie gaat voor alles).
- **Kleppen per kamer**: een Tado-klep opent door het zone-setpoint `valve_sp_k` (1,5 K) boven de kamertemperatuur
  te zetten, met plafond 25 °C (Tado neemt nooit meer aan): koelen is dus preventief, het houdt kamers onder
  de ATG-bovengrens (`on_k` 0,7 K eronder aan, `off_k` 0,2 K eronder weer dicht) in plaats van een al
  oververhit huis redden. Kamers zonder vraag volgen in de zomer het normale weekpatroon.
- **Compressorbescherming**: minimaal `min_run_min` (30 min) aan en `min_idle_min` (30 min) uit, hoogstens
  `max_swaps_per_day` (6) wissels per dag.
- `sensor.mpc_cooling` publiceert het dauwpunt inmiddels ook in de winter en toont de stand ("winter" /
  "verwarmen (hand)" / "zomer (geen vraag)" / "koelt" / "koelt (onder dauwpunt)" / "dauwpunt-blokkade" /
  "wacht op compressor" / "uit (hand)" / "koelen (hand, geen vraag)") met trm, dauwpunt, aanvoerdoel,
  kleppen, `modus`, `modus_bron`, `sub_dew` en `fans_ok` als attributen. Draait de compressor, dan staat
  er ook het gemeten koelvermogen in (`cool_w`, W, absoluut, uit de `capacity`-sensor, alleen bij
  `cool_running` en vanaf 50 W): de sankey op het huisoverzicht tekent dat als eigen "Cooling"-baan,
  buiten het massa-residu zodat de balans sluit. Uitzetten met
  `cooling: {enabled: false}` of `cooling: null`.
- **De warmtepomp wordt via de werkmodus-select geschakeld** (`work_mode`, bijv.
  `select.heat_pump_work_mode`): `work_heat` (bijv. "Hot Water + Heating") in de winter,
  `work_cool` ("Hot Water + Cooling") als er gekoeld moet worden, `work_off` ("Hot Water") als de CV uit is
  (dan alleen tapwater). De climate-entiteit ernaast (hvac_mode heat/cool/off) blijft als fallback
  meeschrijven, maar is vaak unavailable: de select is de echte schakelaar.
- **Hand-CV-modus** via `input_select.mpc_cv_modus` (options Auto / Verwarmen / Koelen / Uit; zonder helper:
  Auto). Verwarmen dwingt ook midden in de zomer het verwarmingsplan af (en de werkmodus op verwarmen);
  Koelen pauzeert de verwarming ook buiten de zomer en zet het koelregime aan (bewust, met notificatie);
  Uit zet alles uit behalve tapwater.
- **Koelen onder het dauwpunt** (sub-dauwpunt, voor als er ventilatoren op de convectoren liggen): zet
  `input_boolean.mpc_koelen_onder_dauwpunt` aan. Dan blokkeert het dauwpunt niet meer en volgt de
  koel-aanvoer de vraag tot `sub_dew_floor` (12 °C). Staat er bij `fans` een entiteit (switch of
  vermogenssensor van de convector-ventilatoren), dan moet die ook echt draaien (aan, of ten minste
  `fans_min_w`), anders valt MPC terug op niet-condenserend koelen. Zonder de helper wordt nooit onder
  het dauwpunt gekoeld.
- **Dashboard**: de kaart "Zomer & koelen" op het Regeling-tabblad (mpc.html) toont de seizoensstatus met
  trm-balk (markers 15/18 °C), dauwpunt, aanvoerdoel, werkmodus, kleppen en wissels, plus de chips voor de
  hand-CV-modus en de schakelaar voor koelen onder het dauwpunt. De twee helpers (`mpc_cv_modus` en
  `mpc_koelen_onder_dauwpunt`) staan in configuration_mpc.yaml: eenmalig aanmaken.

## Apparaten-leermodus en koellast in het model (mpc_appliances.py)
- **Leermodus**: elke 5 minuten worden alle plausibele apparaten (auto-discovery: vermogensensoren,
  deurschakelaars en schakelaars, minus PV/meters/verwarming/planner) samen met de 7 kamertemperatuuren
  gelogd (`<state_dir>/appliances.jsonl`, 30 dagen). De analyse (04:00 + handmatig via event
  `mpc_corr {"cmd": "scan"}`) meet per apparaat en per kamer het contrast van het kamertemperatuur-
  overschot t.o.v. het huisgemiddelde tussen aan en uit, 's nachts eerst (rustig venster), overdag als
  fallback, met een Welch t-toets. BEIDE richtingen tellen: een apparaat kan een kamer verwarmen
  ( ▲) of koelen ( ▼): ventilator, afzuigkap of een open raam.
- **Voorstellen en beslissingen**: een paar wordt een voorstel bij |contrast| ≥ 0,25 K en |t| ≥ 3;
  per apparaat wordt alleen de sterkste richting voorgesteld (het huisgemiddelde is zero-sum). Jij
  accepteert of verwerpt met een HA-event `mpc_corr` (Ontwikkelaarstools > Events):
  `{"cmd": "accept", "appliance": "apollo", "zone": "attic"}` (of reject / reset / scan / list).
  Beslissingen én metadata (richting, contrast, soort) overleven herstarts in
  `<state_dir>/appliances_state.json`. De metingenteller wordt bovendien elk half uur gesampled als
  `n_hist` (lijst [tijd, n]-paren, 4 dagen terug) in dat bestand en in de attributen van
  `sensor.mpc_appliance_correlations`, zodat de UI de voortgang richting de analysedrempel
  (4 x MIN_ON = 160 metingen) als lijntje kan tekenen.
- **Twee publicaties**: geaccepteerde vermogens-apparaten geven live elektrische winst per kamer
  (`sensor.hf_gain_electric_<zone>`, EMA τ = 1 u); alle geaccepteerde koppelingen staan live op
  `sensor.mpc_appliance_links` (richting, delta_k, wattage, aan/uit). Schakelaar-koppelingen zijn
  geen elektrische winst, alleen richting-metadata.
- **Fase 3, in het model**: de engine leest `sensor.mpc_appliance_links` elke cyclus
  (config `appliance_links`, standaard aan) en rekent het geleerde contrast om naar watt per zone via
  de DC-gain van het fitted model (steady-state K per W, `mc.zone_dc_gain`): een koelend apparaat is
  een NEGATIEVE interne winst voor die zone, en de optimalisator weegt die koellast mee tegen de
  warmtepomp. De wattage van power-koppelingen zit al in de huis-totale internal gains (heat_flows
  telt al het binnenlandse elektrische vermogen) en wordt daarvan afgetrokken: geen dubbeltelling.
  Op het netwerk-tabblad staat de gift per kamer als "apparaten". Uitzetten: `appliance_links: null`.
  Bekende beperking: het legerpad (de nachtelijke fit) kent de per-zone gift nog niet; het gemiddelde
  deel van een koppeling zit daarom ook in de bias `b` en deeltjes boven het gemiddelde blijven aan
  de engine zelf.
- **Fan-bandenanalyse**: met `fan` (de Itho-ventilator, een continue regelaar) wordt de fanstand per
  5 min gelogd en per band (`fan_bands`, standaard 20/35/50/75/100 %) geanalyseerd: hoeveel warmer of
  kouder lokt elke kamer tegen de laagste band, 's nachts eerst, Welch t-toets. Een hogere stand kan
  een kamer ook opwarmen (warmere lucht van boven): het teken per zone blijft bewust staan. De
  uitslag staat in de attributen van `sensor.mpc_appliance_links` en op het Leren-tabblad (en per kamer in Detail);
  genoeg data per band duurt enkele dagen (MIN_ON monsters per band, 's nachts).
- **Dashboard**: het Leren-tabblad toont de voorstellen met richting (▲/▼, K warmer of kouder,
  venster, t, wattage of schakelaar) met accepteer/verwerp-knoppen, de geaccepteerde koppelingen met
  richting, live wattage en aan/uit, en (zodra berekend) de fan-banden per kamer. Sinds fase 3 als
  mini-grafiek: één balkje per Itho-stand per kamer, warm (rood) omhoog en koel (blauw) omlaag,
  ±1,5 K = volle balk, hover voor t en n. Vooraan staat het leermodus-voortgangslijntje
  (metingenteller met stippellijn op 160 en groeisnelheid per uur) zodra er `n_hist`-punten zijn.

## Zonwering als actuator
- 's Nachts dicht voor privacy (`night_closed`).
- Op een koude dag de hele dag open: dan is zonnewinst met goede planning altijd gunstig, en binnenzonwering isoleert nauwelijks (`dH_closed: 0`).
- Op een warme dag (verwacht maximum buiten boven `shade_tout`, 15 °C: late lente, zomer en vroege herfst) kiest MPC overdag een stand uit `levels` (0/25/50/75/100), dus ook tussenin.
- Rustig houden: elke beweging kost `w_move_blind` (0,05 €) in het plan, en MPC beweegt hem overdag hoogstens eens per `min_move_minutes` (60 min). Dichtgaan bij zonsondergang en opengaan bij zonsopgang gebeuren meteen.
- Model: zonnewinst × (1 − (1 − `fc_closed`)·dicht).
- Staat `input_boolean.mpc_zonwering_actief` uit, dan doen je zonsopgang- en zonsondergang-automations het weer. Bedien je de zonwering met de hand, dan blijft MPC er `override_hours` lang af.

## Vooruitblik 7 dagen
- Het plan blijft 36 u (verder vooruit beslissen levert weinig op), maar elk uur rekent het model 7 dagen door:
  eerst het MPC-plan, daarna het normale schema van vorige week, plus tapwater als profiel van vorige week.
- De band (p10–p90) komt uit 40 varianten: buitentemperatuur met een fout die groeit met de vooruitkijktijd
  (±0,7 K na 1 dag, ±2,5 K na 7 dagen, breder zonder verwachting), zon tussen Solcast p10 en p90 per dag,
  interne warmte ±15 % per dag, en modelfout (Kalman-onzekerheid plus de spreiding van de daggemiddelde storing
  van vorige week).
- **De band leert van de werkelijkheid**: elke dag wordt het voorspelde verbruik per vooruitkijktijd (1–7 dagen)
  bewaard en, als de dag voorbij is, vergeleken met het gemeten verbruik (zonder tapwater). Vallen de echte
  fouten vaker buiten de band, dan wordt hij voor die vooruitkijktijd breder (factor 0,7–3, na minimaal 3 dagen).
- `sensor.mpc_heat_pump_energy_7d`: verbruik komende 24 u, met attributen `daily` (p10/p50/p90 en kosten per dag)
  en `forecast` (kW per uur, p50; band in `forecast_p10` / `forecast_p90`), bruikbaar als lastverwachting voor HAEO.
- Nodig voor een smalle band: de attributen `t_long` en `daily` in de weer-template (configuration_mpc.yaml) en de
  Solcast-sensoren *forecast day 3* t/m *day 7* (standaard uitgeschakeld in de integratie).

### Wat de 7-daagse vooruitblik nog meer uitrekent
 Naast de energieband rekent de vooruitblik (elk uur, op de achtergrond) de week door voor alles rond de warmtepomp.
 Alles staat op het tabblad **7 dagen** en in de attributen van `sensor.mpc_heat_pump_energy_7d`:
- **Totaallast en netlast**: `forecast_total` / `forecast_total_p90` (warmtepomp + tapwater + EV-plan + `base_load_w`)
  en `forecast_net` (p50 na PV). Handig voor HAEO-batterijplanning en eigen verbruik. `forecast` zelf blijft
  alleen de warmtepomp (het HAEO-contract).
- **EV-laadvensters**: `sensor.mpc_ev_windows_7d` — per dag de goedkoopste uren (prijs + straf voor
  warmtepomp-p90), tot `ev_max_w` per uur. Dagenergie uit het HAEO-plan, of `ev_daily_kwh` als HAEO geen plan heeft.
- **Batterijplan**: `sensor.mpc_battery_plan_7d` — alleen als `battery_capacity_kwh > 0`. Greedy plan op de p50-prijs:
  laden in het goedkoopste kwartiel van de week, ontladen in het duurste tot de belasting, met de verwachte
  besparing in € (`week_saving_eur`).
- **Per profiel**: wat elk profiel deze hele week zou kosten (`profiles` in de JSON; eerste 36 u uit de uurlijkse
  profielvergelijking, daarna het normale schema).
- **Eilandbedrijf per uitvalsdag**: `sensor.mpc_island_week` — als de stroom uitvalt op dag 1 t/m 7: coast-uren
  (p50 en p10) en, met batterij, de autonomie in uren.
- **Comfortrisico's**: `sensor.mpc_comfort_risk_7d` — zones waarvan de p10 meer dan `comfort_alert_margin` onder
  hun setpoint zakt; nieuwe risico's komen ook in Gebeurtenissen.
- **Band per bron**: `sources.week_kwh_sd` — spreiding van de week-kWh per onzekere bron (weer, zon, interne
  warmte, model), zodat je ziet waardoor de band wijd is.
- **Tapwater verschoven**: met `dhw_shift` schuift de vooruitblik het tapwaterprofiel van vorige week naar de
  goedkoopste uren van de dag (max `dhw_max_w`); de besparing staat in `dhw_shift.saving_eur`.
- **Koufront-lookahead**: `cold_snap()` leest de vooruitblik terug in het 36 u-plan. Zakt de p10 binnen
  `snap_window_h` meer dan `snap_delta_k` onder de huidige temperatuur, dan rekent het plan `snap_horizon_h`
  (standaard 72 u) vooruit en telt warmte in het huis aan het eind van de horizon zwaarder (`term_scale` =
  1 + `snap_boost` × sterkte) — oftewel: voorverwarmen vóór het koufront. Zichtbaar als melding op **7 dagen**
  (`snap` in de JSON).

## Eigen waarden bewaren bij een update
Alles wat je in `apps.yaml` zet wint van de standaardwaarden in `mpc_engine.py` en blijft staan als je de
.py-bestanden vervangt. Zet daar dus je eigen schilwaarden (`elements`, `floor_envelope`) en andere correcties.

## Inhoud van de zip (vaste structuur)
```
mpc/
  heat_flows.py  mpc_core.py  mpc_engine.py  mpc_health.py  mpc_actuators.py  mpc_outlook.py  mpc_price.py  mpc_learn.py  mpc_trust.py  house_discovery.py   -> AppDaemon-appsmap
  apps_mpc.yaml  apps_mpc_template.yaml  configuration_mpc.yaml  view_mpc.yaml  LEESMIJ.md    -> naslag / samenvoegen
  automations_mpc.yaml                                                                          -> per automation in de UI plakken
  house_render/ (house_render.py, house_render_v2.py, build_overview.py, installatie-voorbeelden, README)  -> offline generator, niet in HA zelf
  www/house/mpc.html  house_overview.html  house_section.svg                                    -> /homeassistant/www/house/
  view_huisoverzicht.yaml  view_huis.yaml  view_mpc.yaml                                        -> dashboard-views (raw editor)
  update_mpc.sh                                                                                -> bash mpc/update_mpc.sh na het unzippen
  tests/                                                                                       -> niet nodig in HA (offline test van de huisscan en de huistekening)
```
Nieuwe bestanden komen op dezelfde plek erbij; de structuur verandert niet.

## Bediening en leermodus (tabblad Leren)
Sinds `mpc.html` `?v=38` staat alles wat leert op één tabblad: de model-leermodus (knoppen en schuiven hieronder) én de apparaten-leermodus met voorstellen, geaccepteerde koppelingen, fan-banden en het voortgangslijntje van de metingenteller. Sinds `?v=40` staat er bij de geleerde data bovendien een spark achter de Tado-vrijgave en achter elke thermostaat-offset: het verloop over alle fitpogingen (de engine bewaart dit in `learn_hist`). **Gezondheid** houdt alleen het niveau, de controles, de entiteiten en de databronnen over.
- **Fit nu**: een extra fit met dezelfde regels als 's nachts. Hij wordt alleen overgenomen als hij de laatste 2 dagen
  minstens 5 % beter voorspelt, of 10 % in de gesloten lus. Thermostaat-offsets en zonverhouding worden ook bij een
  afgewezen fit bijgewerkt. De laatste poging staat met reden op Leren. **Vorig model terugzetten** wisselt naar het model van vóór de laatste geaccepteerde fit
  (nogmaals drukken wisselt terug). De knoppen sturen een HA-event `mpc_command` (`{cmd: refit | restore |
  learn_on | learn_off, days: 3}`); dat kan ook vanuit een automation of script. Vanuit het dashboard is een
  HA-gebruiker met beheerrechten nodig.
- **Leermodus**: onder normaal gebruik zijn de data weinig "exciterend" (zelfde setpoints elke dag, aanvoer
  staat vast, Tado altijd ver boven zijn temperatuur). Dan kan de fit radiatorvermogen en gebouwcapaciteit
  slecht uit elkaar halen. De leermodus varieert, alleen als MPC stuurt: aanvoer −4/0/+4 K per 2 u, setpoints
  −0,4/0/+0,4 K per zone in een eigen ritme (2, 3 of 4 u, zodat de kamers onafhankelijk variëren) binnen de
  comfortband, en de Tado-offset zolang zijn vrijgavecurve onbekend is. Elke variatie wordt eerst doorgerekend:
  kost hij meer dan 0,5 K·u onder de band, dan wordt hij gehalveerd of overgeslagen. De extra stroom telt als
  leerkosten. Na afloop volgt automatisch een fit.
  Thermostaatproef: zones met minder dan 40 kwartieren waarin de thermostaat schakelt (`learn_probe_target`)
  houdt de leermodus 's nachts per blok van 2 uur vast op ongeveer hun eigen temperatuur. Dan schakelen ze rond
  hun setpoint en kan de fit hun schakelpunt leren. Dat kost wat nachtverlaging, en het stopt per zone zodra de
  fit genoeg kwartieren ziet.
- **Geleerd uit de data** (bij elke fit): per zone hoeveel de thermostaat onder zijn setpoint blijft (mediaan
  tijdens het schakelen, minimaal 40 kwartieren, anders 0,15 K), en bij welke afstand setpoint − eigen
  temperatuur de Tado vrijgeeft (logistische fit op hvac_action). Zodra die bekend is, zet MPC de Tado minimaal
  op eigen temperatuur + x90 + 0,2 K, zodat hij echt vrijgeeft. Met `master_mode: gate` zet MPC hem bovendien
  1 K onder zijn eigen temperatuur als het plan geen warmte nodig heeft (geen bufferverlies); standaard staat
  dat uit.
- **Tado-quotum**: de Tado-cloud heeft een daglimiet op API-calls (gedeeld met het peilen). MPC rondt het
  Tado-setpoint af op 0,5 K naar boven, schrijft verhogen direct, verlagen pas bij ≥ `master_lower_k` (1 K) en
  minimaal een uur na de vorige keer, en nooit meer dan `master_max_writes` (30) keer per dag.

## Parameters-tabblad: het RC-netwerk in tabelvorm
Sinds `mpc.html` `?v=38` staat naast het RC-netwerk een tabblad **Parameters**, sinds `?v=39` met sparklines per rij:
- **Weerstanden (R)**: per verbinding de soort (gevel/ramen, binnenmuur, lucht-massa, vloer tussen massa's, ...), de geleidbaarheid G in W/K, R = 1/G in K/W, de warmtestroom op dit moment en een spark van G over alle fits.
- **Capaciteiten (C)**: per knoop de warmtecapaciteit in MJ/K, de tijdconstante τ in uren (licht < 30 u, middel 30 t/m 80 u, zwaar > 80 u: dezelfde klassen als bij de prestatiebullets) en een spark van C over alle fits. De engine schrijft sinds deze versie de C per knoop in de parametergeschiedenis (`param_summary`); oudere fits van vóór de update hebben die nog niet.
- **Sleutelgetallen**: H_tr (transmissie), H_vent (ventilatie), totale C, τ, gevelfactor k_env, η Carnot, validatiefout, vloeroppervlak en de gemeten referentie-H, sinds `?v=40` met een verloop-spark per rij waar de parametergeschiedenis die biedt (C-som en τ zijn per fit herberekend).
- **Verloop gefitte parameters** (voorheen bij het RC-netwerk): alle parameters uit de nachelijke fits in één tabel met per rij de huidige waarde, een inline spark en het bereik (H_tr, H_floor, Hc, H_slab, Hm, K, k_env, Cz, Cm, g, kI, eta, val). Hover op een spark toont het aantal fits, de eerste en laatste waarde en de stap ertussen.
- **Prestatie: waar staat dit huis?** (voorheen onderaan het RC-netwerk): bullets met referentiebanden per bouwperiode en glassoort.

## Je eigen automations naast MPC (automations_mpc.yaml)
- `House thermostat`: `sensor.supply_setpoint_baseline` is de stooklijn van de warmtepomp (template: T_binnen + 5 +
  (T_binnen − T_buiten)), ondanks de naam. De automation zet de aanvoer alleen nog op die waarde als MPC niet stuurt (en alleen bij
  ≥ 1 K verschil). MPC gebruikt diezelfde sensor als "normaal" (`supply_baseline`). De Tado-offsetkalibratie
  schrijft hooguit eens per 30 min, alleen bij ≥ 0,3 K verschil en pas als de Tado-temperatuur na de vorige
  wijziging opnieuw is binnengekomen. De OpenTherm-gasketel is buiten gebruik: alleen een noodblok bedient hem,
  en alleen als `input_boolean.gas_boiler_on` aan staat.
- `Itho - attic`: zet de ventilator alleen als MPC de ventilatie niet stuurt; de hygrostaat blijft altijd.
  MPC volgt jouw `sensor.calculated_fan_setting` zodra die ≥ 99 % vraagt (`fan.demand`).
- Zonwering: de zonsopgang/-ondergang-automations slaan over als MPC de zonwering stuurt.

## Instellingen op het dashboard
- **Doelen**: met de nachtschakelaar aan verschijnen begin, eind en ondergrens. Bij profiel Eigen verschijnen de
  zes schuiven met uitleg. Een waarschuwing verschijnt als schuiven nog op hun beginwaarde (minimum) staan.
- **Leren → Instellingen die meedoen**: helpers die je zelf schakelt en die de verwarming beïnvloeden
  (`panel_helpers` in apps.yaml; standaard noodketel, bezoekers, vaste energiekosten).
- Aanpassen werkt binnen het HA-dashboard; daarbuiten zie je de waarden alleen.

## Documentatie
`docs/index.html` is de volledige documentatie in één bestand: uitleg per onderdeel met flowcharts, de
configuratiereferentie (uit de code gelezen), de gepubliceerde HA-entiteiten en de API-referentie met alle
docstrings. Opnieuw maken na een wijziging: `python3 docs/build_docs.py` (met `--render` worden eerst de
flowcharts in `docs/flowcharts/*.mmd` opnieuw getekend; daarvoor is de Mermaid CLI `mmdc` nodig).

## Tado als schakelaar en lekafgifte van de convectoren
- `master_mode: gate` (standaard): MPC beslist of de warmtepomp draait. Vraagt het plan de komende 30 min minstens
  `gate_on_w` (400 W) warmte, dan gaat de Tado ruim boven zijn eigen temperatuur (max(Tado, huisgemiddelde) +
  max(x90, 0,5) + 0,3 K) en geeft hij vrij; onder `gate_off_w` (100 W) gaat hij 1 K onder min(Tado,
  huisgemiddelde) en blokkeert hij. Daartussen blijft de laatste stand (hysterese), zodat Tado's eigen algoritme
  niet meebeslist. Het plan weegt de ATG-grenzen, de comfortband en je voorkeuren al mee. Er wordt alleen
  geschreven als de Tado niet duidelijk aan de goede kant van zijn eigen temperatuur staat.
- Buiten actieve regeling (schaduw, terugval, schakelaar uit) krijgt de Tado weer de huistemperatuur, zoals in je
  eigen opzet: gemiddelde van de zone-setpoints met de geleerde vrijgavedrempel (`master_mode: house` doet dat altijd).
- De Tado-integratie peilt 's nachts maar eens per uur: tot HA de Tado opnieuw heeft gepeild, rekent MPC met de
  waarde die hij zelf heeft gestuurd, en hij stuurt die niet opnieuw. Wijzigt iemand de Tado via Home Assistant,
  dan laat MPC hem `master_override_hours` (3 u) met rust. Een andere waarde die alleen bij het peilen opduikt
  (meestal het Tado-schema dat de tijdelijke stand vanuit HA beëindigt) zet MPC terug. Stel in de Tado-app
  handmatige wijzigingen in op "tot ik het wijzig", dan gebeurt dat niet.
- Lekafgifte: zolang de warmtepomp levert, geven convectoren in zones zonder warmtevraag een deel van hun
  vermogen af (ventilator uit, klep niet dicht). Dat deel (`leak`) wordt bij de fit samen met het
  radiatorvermogen in gesloten lus bepaald (te zien in de Modellijst onderaan elk tabblad).

## Geen verrassingen voor de bewoners

MPC mag het niet warmer maken dan de bewoners verwachten. Daarvoor zijn er drie lagen:

- **Setpoint-plafond.** Een thermostaat komt hoogstens `raise_max` boven zijn normale setpoint: 0,5 K, of 1,0 K bij Goedkoop en Zon. In kwartieren met veel verwachte zon op de ramen (`sun_w`, 1000 W) mag dat helemaal niet. De ATG-bovengrens (in de winter ~25 °C) blijft de harde grens voor de zon zelf, maar MPC stookt er niet meer naartoe.
- **"Te warm" kost iets.** Elke graad·uur meer dan `warm_k` (1 K) boven de voorkeur telt mee met `w_warm` (Balans 0,3 €/K·u). Dat is mild genoeg dat een zonnige middag weinig kost, maar stoken terwijl de zon komt kost wel. Dat geldt ook voor de lekafgifte naar kamers die geen warmte vragen.
- **Veto op de Tado-vrijgave.** Dit hangt niet af van het model. De warmtepomp blijft uit, ook als het plan om warmte vraagt, in deze gevallen:
  - het huis staat gemiddeld `gate_warm_k` (0,5 K) boven de voorkeur;
  - een kamer is `gate_hot_k` (0,5 K) warmer dan voorkeur + 1 K;
  - er wordt het komende uur meer dan `gate_sun_w` (1500 W) zon op de ramen verwacht, terwijl het huis niet koud is.

  Een kamer die meer dan `gate_cold_k` (0,5 K) onder zijn ondergrens zit, heft het kamer- en zonveto op. De reden staat op het dashboard bij de Tado-kaart en in het logboek.

De leermodus varieert in zonnige kwartieren alleen naar beneden. Een leerstap wordt ook overgeslagen als hij meer dan 0,25 K·u "te warm" zou geven.

**Zonvoorspelling.** De zonnewinst door de ramen wordt nu per uur van de dag aan de Solcast-PV gekoppeld: de ramen pieken eerder op de dag dan de panelen. De nachtelijke fit gebruikt de hele week en slaat dagen over waarop de sensor ontbrak. Daarnaast vergelijkt MPC de gemeten zonnewinst met de verwachting van dit moment en neemt die factor de komende uren mee (tau 2 uur).

## Bediening op het huisoverzicht en kaarthoogte

Nieuwe bestanden in `www/house/`:
- `house.html`: hetzelfde huis, met een bedieningsbalk erboven.
- `huis_bediening.js`: die balk, met Slim regelen, Stand, Nacht koeler, Bezoek en een zin waarom de warmtepomp aan of uit is.
- `iframe_fit.js`: past de hoogte van de kaarten aan het scherm aan.

Neem `view_huis.yaml` over: daarin `?v=3` en op de telefoon een hogere kaart (210 %) voor de balk. De Regeling-view (`view_mpc.yaml`, `?v=40`) groeit nu mee met de inhoud.


Sinds de koelfase (mpc_cooling.py + mpc_appliances.py) neemt de UI die data overal mee (huis_bediening.js `?v=4`, house.html `?v=3`, house_overview.html `?v=7`, mpc.html `?v=40`):
- De bedieningsbalk krijgt een groep **CV** met de chips Auto / Verwarmen / Koelen / Uit (`input_select.mpc_cv_modus`), dezelfde als Regeling > Doelen; de tooltips verklaren per stand wat MPC doet. De groep staat er alleen als MPC aan staat en de helper bestaat.
- `house.html` toont in de linkerkolom drie pills extra: **cool** (wat het koelmodus nu doet), **dew** (binnensdauwpunt in °C) en **links** (aantal apparaat-koppelingen). Klik opent de popup.
- `house_overview.html` heeft tussen doorsnede en sankey een live **MPC · cooling & appliances**-strip: koelstatus met bron, seizoen, dauwpunt, aanvoerdoel, open kleppen, wissels vandaag, CV-modus en de geaccepteerde apparaat-koppelingen (richting, wattage, aan/uit). Elke waarde opent de HA-popup; zonder de sensoren verbergt de strip zich.
- `mpc.html` krijgt op het Overzicht de kaarten **Zomer & koelen** (dauwpunt als hoofdwaarde) en **Apparaat-koppelingen** (stand van de leermodus of de links; klik door naar Leren). Op de koelkaart staan sinds `?v=37` ook de chips Auto / Verwarmen / Koelen / Uit voor een directe moduswissel (de kaart zelf klikt nog steeds door naar Doelen). Het RC-netwerk toont "apparaten" als extra bron in de zone-balken en de legenda: roze, positief = verwarmt de kamer, negatief = koelt (de engine levert dit als Iz, omgezet via het gefitte model). Het Detail-tabblad toont per kamer een blok **Apparaten & ventilator** met de koppelingen en de fan-bandgrafiek van die ene kamer, naast de warmtegrafieken.
- Sinds `mpc.html` `?v=38` zijn er twee extra tabbladen. **Leren**: alle leermodi bij elkaar (Fit nu, Vorig model terugzetten, Huis scannen, leermodus-start met aantal dagen, autoleermodus-schakelaar en schuiven, en de apparaten-leermodus met voorstellen, koppelingen, fan-banden, voortgangslijntje en de nu-scannen-knop). **Parameters**: het RC-model in tabelvorm (R's, C's, sleutelgetallen) plus de verplaatste prestatiebullets. Sinds `?v=39` tonen de tabellen inline sparks van het parameterverloop, en zegt de kengetal-kaart bovenaan "kosten komende X u" met de werkelijke horizon: 36 u, of 72 u zodra de koufront-lookahead een koufront ziet. Sinds `?v=40` heeft ook het Model-blok onderaan elk tabblad sparks: validatiefout, warmteverlies (H_tr) en η Carnot over de fits, en de Kalman-storing van de gekozen zone over de laatste 48 u (`d_hist` per zone in het dashboard-JSON); de leermodus-voortgangsspark op Leren is compacter geworden (150×60 in plaats van 210×44).
- De doorsnede op het huisoverzicht pakt de interactie van house.html over: slepen pannen, scrollwiel of twee vingers zoomen (geklemd op 250..1600 eenheden breed). Een klik vlak na een sleep opent geen popup; de zoomknoppen zetten een preset terug (Overview/Info/Attic/verdiepingen) en de Sankey-knop blijft gewoon naar de sankey scrollen.

## Voorkeur instellen terwijl MPC stuurt

Op beide pagina's staat dezelfde bedieningsbalk; met de knop rechtsboven ga je naar de andere pagina.

- **Warmer/koeler** (`input_number.mpc_voorkeur_offset`, −2 tot +2 K) verschuift de voorkeur van alle ruimtes tegelijk.
- **Per ruimte** laat elke ruimte zien met de huidige temperatuur en de voorkeur, met − en +. Zodra je + of − gebruikt, krijgt de ruimte een vaste voorkeur (`input_number.mpc_voorkeur_<zone>`). Met "Volg weekpatroon" zet je hem terug op 0, en dan volgt de ruimte weer het patroon van vorige week.
- **Een thermostaat met de hand verstellen** (door een persoon in HA; herladen, herstarts en automations tellen niet en worden direct teruggezet) geldt tijdelijk: tot de volgende wijziging in het patroon (minimaal 1 uur, maximaal 12 uur, en nooit voorbij het begin van de nacht). Het telt niet meer mee voor volgende week. "Terug naar voorkeur" heft de wijziging meteen op.

Zet de nieuwe helpers uit `configuration_mpc.yaml` erbij: `mpc_voorkeur_offset` en de vijf `mpc_voorkeur_<zone>`. Herstart daarna HA, of herlaad Input numbers.

## Handleidingen voor bewoners

De snelste uitleg zit in het dashboard zelf: het vraagteken bovenaan elke pagina start een rondleiding van twee minuten en
beantwoordt vragen als "Waarom doet HeatMind dit nu?", in het Nederlands. Meer daarover in de wiki:
[Diorama en de rondleiding](docs/wiki/Diorama.md) en [HeatMind Lab](docs/wiki/HeatMind-Lab.md) (Engels).

In `docs/handleiding/` staan twee Engelstalige handleidingen:
- de uitgebreide versie: `guide.html`, met `House_Heating_Guide.pdf`;
- de korte versie van twee pagina's: `guide_2pages.html`, met `House_Heating_Guide_2pages.pdf` en de losse pagina's als PNG.

Ze worden bij elke wijziging aan dashboard of gedrag bijgewerkt. Ze staan ook als hoofdstuk in de documentatie.

## Prijsvoorspeller (mpc_price.py, nieuw bestand)

Na de gepubliceerde dagprijzen voorspelt MPC de stroomprijs uit wind, zon, buitentemperatuur, uur en werkdag/weekend. Dat gebeurt met een ridge-regressie op 21 dagen historie van `sensor.energy_price_today` en `sensor.wind_speed`.

De voorspelling wordt gebruikt:
- in het MPC-plan voor de uren na de bekende prijzen;
- in de 7-daagse vooruitblik, met een prijsgrafiek en band;
- op de 7-daagse vooruitblik, met de R² en de geleerde effecten.

De bekende dagprijzen komen van EnergyZero via de nieuwe trigger-template `sensor.mpc_energy_prices` in `configuration_mpc.yaml`. Neem die op onder je `template:`-sleutel en herlaad de template-entiteiten. Zonder die sensor valt MPC terug op de HAEO-verwachting. Zet `wind_speed` in het `daily`-attribuut van de weer-template (staat in `configuration_mpc.yaml`). Anders gebruikt de voorspeller na 48 uur de gemiddelde wind. Andere entiteiten stel je in met een `price_model:`-blok in `apps_mpc.yaml` (`actual`, `wind`, `train_days`).

## Boilertemperatuur (prijsbewust)

MPC publiceert `sensor.mpc_dhw_setpoint`. Dat setpoint hangt af van hoe de prijs nu zich verhoudt tot de komende 24 uur: in de goedkoopste uren 60 °C, in de duurste 45 °C. Er staat ook een plan voor 24 uur bij, en je oude formule ter vergelijking.

Het wordt alleen naar de warmtepomp geschreven als `input_boolean.mpc_boiler_actief` aan staat (helper in `configuration_mpc.yaml`; ook te schakelen op Doelen → "MPC stuurt ook"). Je kunt ook je eigen template laten volgen, met je formule als terugval:

```yaml
state: >-
  {% set mpc = states('sensor.mpc_dhw_setpoint') | float(none) %}
  {% if mpc is not none %}{{ mpc }}{% else %}
  {% set fixed = states('input_number.fixed_costs_energy') | float(0.12) %}
  {% set price = [states('sensor.energy_cost_electricity') | float(0.25), 0.05] | max %}
  {{ [[50 + 10 * fixed / price, 45] | max, 60] | min | round(1) }}{% endif %}
```

Laat niet twee dingen tegelijk naar het boilersetpoint schrijven: kies voor je eigen automation, of voor de MPC-schakelaar.

## Lange taken op de achtergrond

De opstart (week historie inladen), de fit, de prijsvoorspeller, de 7-daagse vooruitblik en de profielvergelijking draaien elk in een eigen thread. AppDaemon blijft zo reageren op thermostaten, knoppen en de bedieningsbalk, en de waarschuwing "Excessive time spent in callback" verdwijnt. Een nieuw model wordt pas tussen twee cycli ingeruild.

## Pendelen en boilerkaart

- **Pendelen:** bovenaan Alle regelingen staat een vijfde kengetal: compressorstarts per dag over 7 dagen, de laatste 24 uur, en dagen met MPC tegenover dagen zonder. Gezondheid en Doelen tonen hetzelfde, plus de korte runs (< 10 min). Minder pendelen stel je in met **Rust** (profiel Eigen), of kies Zuinig.
- **Boilerkaart:** op Alle regelingen. Toont de gemeten boilertemperatuur, het setpoint, het MPC-plan voor 24 uur en de reden van het advies.

## Huisbeschrijving: huis.yaml (stap 1 van het generaliseren)

Nieuw bestand `house_discovery.py` (AppDaemon-appsmap) plus het blok `house_discovery:` uit `apps_mpc.yaml` in je `apps.yaml`.

- **Wat het doet:** loopt de verdiepingen, ruimtes en entiteiten in HA langs en schrijft `huis.yaml` naast de apps. Per ruimte: rol, thermostaat, de beste kamertemperatuursensor (met alle kandidaten erbij), vocht, CO2, ramen, radiatorschakelaar en zonwering.
- **Rollen:** `controlled` (heeft een thermostaat), `uncontrolled` (geen thermostaat, wel een kamertemperatuur: MPC gaat hem voorspellen en meenemen voor de buren), `zolder`, `buiten`, en `overgeslagen` (technische ruimtes zoals Heating en meter).
- **Wanneer:** bij de eerste start als `huis.yaml` ontbreekt, en met **Huis scannen** op Leren. Het resultaat staat bij Gebeurtenissen.
- **Jij beslist:** kijk `huis.yaml` na. Werk vooral `controleer` en `let_op` af, vul `buren` aan (zeker bij ongestuurde ruimtes; één kant noemen is genoeg) en eventueel `oppervlak_m2`. Een volgende scan laat bestaande kamers staan. De lijst `bekend` onthoudt welke ruimtes al gezien zijn: alleen echt nieuwe ruimtes komen erbij met `nieuw: true`, en wat je weghaalt (zoals de zolder) komt niet terug.
- Een voorbeeld van de scanuitkomst voor dit huis staat in `tests/huis_voorbeeld.yaml`.
- Dashboard: `view_mpc.yaml` gebruikt nu `mpc.html?v=25`.

## Ongestuurde kamers in het model (stap 2)

De engine leest `huis.yaml` bij de start (sleutel `house_file`, standaard naast de apps; `null` = alleen de `zones`-config).

- **Nieuw in het RC-netwerk:** elke kamer uit `huis.yaml` is een knoop. Ongestuurde kamers (office resident, Bathroom) hebben geen radiator. Ze worden voorspeld uit hun buren, buiten, zon en interne winst, en die voorspelling telt mee voor de buren. Hun sensoren doen mee in de fit en het Kalman-filter.
- **Buren:** dezelfde verdieping wordt een wand (`K`), een andere verdieping vloer/plafond (nieuwe parameter `Kv`). Eén kant noemen is genoeg.
- **Geen zolder:** staat er geen `zolder` in `huis.yaml`, dan heeft de bovenste verdieping (nu office resident) het dak naar buiten en wordt `t_attic` niet meer gebruikt. Daarmee is de dubbelrol van de sonoff in office resident weg: hij is nu de kamertemperatuur.
- **Overstap:** bij de eerste start met `huis.yaml` neemt de engine het bestaande model over per kamer-id en verdieping, start meteen een fit op de achtergrond (die vervangt het overgezette model zonder 5 %-toets) en meldt dat bij Gebeurtenissen. Tot die fit klaar is (± 1–2 min) rekenen de twee nieuwe kamers met startwaarden.
- **Dashboard:** kaarten voor de ongestuurde kamers op Alle regelingen, gestippelde knoppen bij Per zone, gestippelde knopen in het RC-netwerk, en op Gezondheid hun voorspelfout apart. Kwaliteit, vertrouwen en het vangnet kijken alleen naar de gestuurde kamers.
- **Let op:** de zip bevat geen `huis.yaml` in de hoofdmap, dus je eigen bestand wordt niet overschreven. `tests/huis_voorbeeld.yaml` is een kopie voor de tests.
- Na het aanpassen van `huis.yaml`: AppDaemon herstarten.
- **Opstart op de achtergrond:** het inladen van een week historie bij de start (± 1,5 min) draait nu in een eigen thread; de kwartiercyclus wacht daarop. Logregels van vóór de nieuwe kamers worden overal aangevuld met "onbekend" (gezondheidscheck, 7-daagse vooruitblik, voorspelfout).
- Dashboard: `view_mpc.yaml` gebruikt nu `mpc.html?v=26`.


## Gegenereerd huisoverzicht (house_render/, interface in het Engels)

Nieuwe map `house_render/`: een generator die uit `huis.yaml` + een nieuw `installatie.yaml` + één
`snapshot.json` een verzorgde doorsnede (SVG) én een zelfstandige interactieve pagina (HTML) maakt.
De hele interface is Engels, zodat het in internationaal gezelschap te tonen is.

- **Gebruik:** `python3 build_overview.py huis.yaml installatie.yaml snapshot.json house_overview.html`
  (alleen standaardbibliotheek). Dit schrijft `house_section.svg` + `house_overview.html`.
- **huis.yaml** ligt al vast (stap 1 van het generaliseren); `installatie.yaml` beschrijft de installatie:
  `dak` (punt|plat), `warmtebron` (gasketel|elboiler|combiketel|hybride|warmtepomp), `warmtepomp`
  (tuin|zolder), `boilervat`, `buffer`, `ventilatie` (gebalanceerd|mechanisch|decentraal),
  `keukenafzuig` (buiten|centraal), `pv` (dak|bijgebouw|geen), `batterij` (zolder|bijgebouw|geen),
  `ev`, `ha_url`, `bouwjaar` + `rc_dak`/`rc_vloer`/`rc_muren` (Rc gegeven of geschat), en de
  `ent_*`-sleutels voor de live-update (ent_buiten, ent_prijs, ent_wp, ent_hz, ent_tank,
  ent_aanvoer, ent_pv, ent_ev, ent_vent, ent_zon). Alles optioneel; het bestand beslist.
- **snapshot.json** spiegelt de sensoren die heat_flows.py al publiceert (`sensor.hf_*`/`mpc_*`):
  temperaturen, setpoints, vocht, CO2, radiatorvraag, verliezen per kamer en per categorie, warmtepomp,
  PV, EV, prijs. heat_flows.py schrijft dezelfde getallen naar `/config/www/house/heatflows.json`.
- **Sankey met dezelfde categorieën als heat_flows.py:** bronnen warmtepomp/elektriciteit binnen/zon
  door ramen/personen + massa-ontlading; takken ramen & deuren/ventilatie/dak/dakramen/vloer-kruip/
  infiltratie/muren + massa-opslag; tapwater als aparte baan. De sankey staat **onder de doorsnede,
  onder de legenda**, met een eigen kopregel + scheidingslijn ertussen; de knop **Sankey** in de
  navigatiebalk scrollt ernaartoe en elke vloer-zoom scrollt terug naar de doorsnede. Binnen HA past
  de pagina zelf de kaarthoogte aan (viewport-fit zoals house.html): de kaart is nooit hoger dan het
  scherm, dus het huis en de sankey houden een vaste verhouding en de knop heeft altijd ruimte om
  naartoe te scrollen. Op desktop horizontaal, op mobiel verticaal, met stromingsanimatie; teksten
  blijven leesbaar bij elke zoom.
- **Alles interactief:** elke waarde is een pill of klikbare tekst met `data-entity`
  (dus óók buitentemperatuur, €/kWh, zoninstraling, ventilatie, de Rc's en de watts door
  muren/dak/vloer); klik opent in HA de native
  HA-popup (more-info, net als house.html) en erbuiten de history-pagina via `ha_url`.
  Muurpijlen zijn de enige geschatte tak (prior × gemeten ΔT, alleen
  |ΔT| > 0,5 K), verliezen zijn gemeten.
- **Infoblok linksboven + Info-zoomknop:** balans-samenvatting (in / out / into mass / ΔT /
  model × / CO₂ / € per kWh, alles klikbaar) en per vlak de Rc van dak, vloer en muren: gegeven
  (`rc_dak`/`rc_vloer`/`rc_muren` in installatie.yaml) of geschat uit `bouwjaar` (typologie, `~`);
  `→` = UA in W/K (dak/vloer uit voetafdruk/Rc als `oppervlak_m2` in huis.yaml staat, anders
  gemeten verlies/ΔT, `≈`); daaronder het gemeten verlies per vlak.
- **Live in HA, snapshot erbuiten:** de pagina wordt één keer gegenereerd en werkt daarna als
  house.html: een eigen live-engine zoekt elke 2 s het `hass`-object van de parent-page op en
  vult elke pill met `data-slot` (de SLOTD/ZONES-tabellen staan in de pagina zelf), herkleurt
  kamers op temperatuur, schakelt de radiatorgloed mee met de klep (`data-rad`) en herbouwt de
  sankey uit de gemeten `sensor.hf_*` (massa als bron of tak, naar het teken van de opslag).
  Kamers en sankey lopen op de huis.yaml-entiteiten en `hf_*`; de rest op de `ent_*`-sleutels
  van installatie.yaml. Buiten HA blijft de pagina gewoon de snapshot van het generatiemoment tonen.
- **In HA:** de zip bevat al een gegenereerd exemplaar (`www/house/house_overview.html` +
  `house_section.svg`, voor dit huis met zijn eigen entiteiten); update_mpc.sh kopieert ze
  mee naar `/config/www/house/`. Ton via `/local/house/house_overview.html` — view klaar om
  over te nemen: `view_huisoverzicht.yaml` (naast Huis en Regeling). De generator schrijft
  niets in HA; hergenereren doet update_mpc.sh tegenwoordig zelf (stap 4, uit jouw `huis.yaml`
  in de apps-map) en is verder alleen nodig wanneer je `installation_example.yaml` aanpast
  (bijv. nieuwe kamers uit een huisscan).
- **Bedieningsbalk:** de gegenereerde pagina bevat `<div id="ctl">` + hetzelfde `huis_bediening.js`
  als house.html, dus de volledige MPC-bediening (Slim regelen, warmer/koeler, profiel, nachtverlaging,
  bezoek, per ruimte) staat boven de tekening — buiten HA doet de balk niets (de pagina is dan
  alleen-lezen).
- Documentatie en referentie van alle sleutels: `house_render/README.md` (Engels);
  pipeline: `docs/flowcharts/13_house_render.svg`; offline test: `tests/test_house_render.py`.
- Voorbeelden: `installation_example.yaml` (punt dak, warmtepomp in de tuin, boilervat + buffer,
  mechanische afzuigventilatie met infiltratie-inlaat, PV op de schuur, EV) en
  `installation_apartment.yaml` + `house_apartment.yaml` (etage woning, plat dak, elboiler).

De **MPC · cooling & appliances**-strip onder de doorsnede hoort sinds deze wijziging bij de generator zelf: `build_overview.py` schrijft de strip mee (`#coolstrip` + `coolStrip()`), dus een hergenering houdt hem. Staat `sensor.mpc_cooling` er niet (andere installatie), dan verbergt de strip zichzelf.
