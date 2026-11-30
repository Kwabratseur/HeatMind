# House render — a generated house overview

From three small files this module generates a complete, presentation-ready overview of any house:

- **`house_section.svg`** — an architectural cross-section of the house: wall thickness, window frames,
  pitched or flat roof, room colours by temperature, radiators (glowing when they demand heat),
  thermostats, the whole installation (heat pump, tanks, ventilation ducts, PV, EV, sun) and
  animated heat-loss arrows through the façade.
- **`house_overview.html`** — a standalone interactive page: the **Section** on top (with zoom
  buttons per floor), the **thermal Sankey** below it under the legend, and a **Sankey** button in
  the nav bar that scrolls straight to it. Every value — pills *and* plain text (outside
  temperature, €/kWh, sun, Rc's, watts through walls/roof/floor, ventilation) — is clickable:
  inside Home Assistant it opens the native more-info popup (same as `house.html`), outside HA the
  entity's history page. Works on desktop (horizontal Sankey) and mobile
  (vertical Sankey, starts zoomed to the ground floor).

The interface is entirely in **English**, so it can be shown in international settings.
Nothing is drawn by hand: geometry comes from `huis.yaml`, the installation from `installatie.yaml`,
and all values from a `snapshot.json`.

```
python3 build_overview.py huis.yaml installatie.yaml snapshot.json house_overview.html
```

writes both files next to the arguments (Python 3 standard library only, no dependencies).

## Files

| File | Role |
|---|---|
| `house_render.py` | YAML mini-parser (`mini_yaml`) + first-generation section renderer |
| `house_render_v2.py` | Current cross-section generator (`doorsnede()`) + Sankey data (`sankey_data()`) |
| `build_overview.py` | Builds the interactive HTML page from the three inputs (CLI) |
| `installation_example.yaml` | Example installation file: pitched roof, garden heat pump, DHW + buffer tank, extract ventilation, PV on the outbuilding, EV |
| `installation_apartment.yaml` + `house_apartment.yaml` | Single-storey flat-roof test case with an electric boiler |
| `snapshot_example.json` | Example snapshot with realistic values |

Pipeline overview: `../docs/flowcharts/13_house_render.svg`

## Setting up huis.yaml

`huis.yaml` describes the house itself. With `house_discovery.py` (part of the MPC package) it is
generated automatically from your Home Assistant entities; you can also write it by hand.

```yaml
verdiepingen:            # floors, bottom to top (niveau 0 = ground floor)
- id: begane_grond
  naam: Begane grond
  niveau: 0
kamers:
- id: woonkamer           # room id (stable, used in snapshot keys)
  naam: Woonkamer         # display name
  verdieping: begane_grond
  rol: controlled         # controlled | sensor | uncontrolled
  climate: climate.woonkamer      # thermostat entity (rol: controlled)
  temperatuur: sensor.woonkamer_temp
  vocht: sensor.woonkamer_rh      # optional humidity
  co2: sensor.woonkamer_co2       # optional CO2
  klep: switch.radiator_woonkamer  # radiator valve (glow when heating)
  oppervlak_m2: 30        # width of the room in the drawing follows the area
  buren:                  # neighbours; one direction is enough
  - keuken
```

- `rol: controlled` draws a thermostat + radiator; `sensor` draws a sensor dot;
  `uncontrolled` rooms are drawn but get no glyphs.
- Rooms are ordered automatically by walking the `buren` graph, so the drawing
  matches how rooms really connect.
- The number of floors and the roof come from this file: rooms on the top floor
  get the roof, an attic floor is drawn when a floor sits above the bedrooms.

## Setting up installatie.yaml

This file decides which installation elements are drawn. Every key is optional;
the defaults match a common Dutch terraced house with a heat pump.

| Key | Values | Effect |
|---|---|---|
| `dak` | `punt` \| `plat` | Pitched roof with overhang, or flat roof with roof edge |
| `warmtebron` | `warmtepomp` \| `hybride` \| `gasketel` \| `combiketel` \| `elboiler` | Icon and label of the heat source; `elboiler` draws no outdoor unit |
| `warmtepomp` | `tuin` \| `zolder` | Outdoor unit in the garden, or the unit drawn in the attic |
| `boilervat` | `true` \| `false` | Domestic hot water tank in the attic + hot water circuit |
| `buffer` | `true` \| `false` | Heating buffer tank in the attic |
| `ventilatie` | `gebalanceerd` \| `mechanisch` \| `decentraal` | Balanced ventilation draws supply + extract ducts; extract-only draws extract ducts with supply arrows via infiltration through the façade |
| `keukenafzuig` | `buiten` \| `centraal` | Kitchen hood on its own duct through the façade, or connected to the central extract unit |
| `pv` | `dak` \| `bijgebouw` \| `geen` | Solar panels on the roof, on the outbuilding (shed), or none |
| `batterij` | `zolder` \| `bijgebouw` \| `geen` | Home battery; `geen` draws it dashed as "planned" |
| `ev` | `true` \| `false` | EV charger + car on the left |
| `ha_url` | URL | Base URL of Home Assistant; outside HA every pill opens `/history?entity_id=…` (inside HA the native popup opens instead) |
| `bouwjaar` | year | Construction year; sets the Rc estimates for surfaces without a given `rc_*` |
| `rc_dak` / `rc_vloer` / `rc_muren` | m²K/W | Given Rc per surface (roof / floor / walls); overrides the estimate |
| `ent_buiten` / `ent_prijs` | entity id | Outdoor temperature and €/kWh price entities (header, refreshed live) |
| `ent_wp` / `ent_hz` / `ent_tank` / `ent_aanvoer` | entity id | Heat pump power, compressor frequency, DHW tank temperature and flow temperature |
| `ent_pv` / `ent_ev` / `ent_vent` / `ent_zon` | entity id | PV power, EV charge power, ventilation rate and solar radiation |

Supply and return pipes are routed along the ceiling and floor: the manifold feeds a riser per
radiator, every radiator gets its own supply + return, and the heat pump connects underneath
its outdoor unit.

## Snapshot format

`snapshot.json` holds all values at one moment. It mirrors the sensors that `heat_flows.py`
already publishes in Home Assistant (`sensor.hf_*`, `sensor.mpc_*`):

```json
{
 "tijd": "2026-11-26 21:43",       // timestamp shown in the header
 "T": {"living": 22.6, "buiten": -2.6},   // per room + buiten (outside)
 "sp": {"living": 23.6},           // setpoints (rooms without one show "no control")
 "rh": {"living": 37.4}, "co2": {"bedroom": 1443},
 "rad": {"living": true},          // radiator demand (glow)
 "hf_loss": {"living": 729.0},     // measured loss per room (façade arrows)
 "hf": {"walls": 203.6, "windows": 1430.5, "roof": 933.5, "roofwin": 221.0,
        "floor": 440.9, "vent": 1193.8, "infil": 380.7,
        "storage": -1977.5, "gain_heating": 1792.7, "gain_electric": 875.5,
        "gain_solar": 2.5, "gain_people": 155.8, "dhw": 6600.0},
 "zon": {"house": 0.0}, "wp": {"p": 2601.0, "hz": 51.0, "tank": 43.0, "outlet": 49.0},
 "pv": 0.0, "ev": 10599.0, "vent": 189.1, "prijs": 0.471
}
```

The room keys are the room ids from `huis.yaml` (`office_jeroen` → `office`, `bathroom` → `bath`).
`heat_flows.py` writes the same heat-flow numbers to `/config/www/house/heatflows.json`,
so a snapshot is easy to assemble with one template or a small script.

## The info block (top left)

The section carries an info block in the top-left sky area, with an **Info** zoom button in the
page toolbar that zooms straight to it. Left column is the live heat balance: `in` (total gains),
`out` (total losses), `into mass` (storage, negative = discharging), `ΔT` (mean indoor − outside,
or the `delta_t` snapshot key), `model ×` (the `model_x` snapshot key, calibration factor),
`CO₂` (average of the room sensors) and `€/kWh` — every row clickable to its history.

Right column shows **Rc per surface: roof, floor, walls** — given (`rc_dak`, `rc_vloer`, `rc_muren`)
or estimated from `bouwjaar` with a construction-year typology (marked `~`; a given Rc always wins).
The `→` value is the heat loss coefficient UA in W/K: for roof and floor designed as
**A / Rc** with A the ground-floor footprint from `huis.yaml` (`oppervlak_m2`), and for walls
(mark `≈`) measured from the snapshot: `hf.walls / ΔT`. Without room areas, roof and floor fall
back to the measured value too. The grey line under each Rc shows the currently measured loss
through that surface (`hf.roof`, `hf.floor`, `hf.walls`).

## The thermal Sankey

The Sankey uses exactly the categories of `heat_flows.py`, the measured heat balance of the house:

- **Sources (left):** Heat pump, Internal electricity, Sun through windows, Persons,
  plus Thermal mass (discharge) when the house is cooling down.
- **Sinks (right):** Windows & doors, Ventilation, Roof, Floor / crawl space, Infiltration,
  Roof windows, Walls, plus Thermal mass (stored) when the house is heating up.
- **Hot water** (`dhw`) runs on its own lane below the balance, with its own scale when it
  dwarfs the heating flows.
- The ribbons are filled with a gradient and carry an animated dotted line that shows the
  flow direction. The layout is horizontal on desktop and vertical on mobile, and redraws
  on rotation or resize. Text sizes are constant, independent of zoom.

Thermal mass is the residual of the measured balance (gains − losses), not a separate sensor:
negative means the house is discharging into the rooms, positive means heat is being stored.

## What is measured and what is estimated

- **Loss arrows through the façade**: measured (`hf_loss` per room), drawn animated outward.
- **Wall arrows between rooms**: the only estimated flow — UA priority × measured ΔT,
  drawn only when |ΔT| > 0.5 K. Direction and presence are always measured;
  only the magnitude is an estimate.
- Everything else is a direct sensor value.

## The MPC control bar

The page includes the same resident control bar as `house.html`: `<div id="ctl"></div>` plus
`huis_bediening.js` (copied unchanged from `www/house/`). The script builds the bar itself —
Slim regelen, warmer/koeler, profile, night setback, visitors, per-room overrides — and talks to
Home Assistant through its parent page. Outside HA (e.g. a plain browser tab) the bar does
nothing, so the page stays a safe read-only view. The generated page and the bar are
independent: removing the two lines removes the bar without affecting the drawing.

## Live updates inside Home Assistant

The generated page is **generated once, then live** — exactly like the static `house.html`.

- Every refreshing label in the SVG carries a `data-slot="n"` attribute; the page ships the
  matching slot table (`SLOTD`) and room table (`ZONES`) inside its own script. The engine
  looks up `parent`'s `hass` object every 2 seconds and rewrites the pills (resizing them to the
  new text), recolours each room by its temperature, toggles the radiator glow on the valve
  (`klep`) state and rebuilds the Sankey from the measured `sensor.hf_*` sensors
  (thermal mass appears as source or sink depending on the sign of `storage`).
- Slot data comes from two sources: the room entities in `huis.yaml` (`temperatuur`, `vocht`,
  `co2`, `climate`, `klep`) and the `ent_*` keys in `installatie.yaml` for everything outside
  the rooms (heat pump, PV, EV, price, ventilation, sun). Rooms and Sankey need no `ent_*`
  keys at all: they read the `sensor.hf_*` and per-room entities directly.
- When the MPC sensors are present, a live **MPC · cooling & appliances** strip appears
  between the section and the Sankey: cooling state (and its source), season, indoor dew point,
  supply target, open valves, mode switches today, the hand CV mode and the accepted appliance
  links (direction, watts, on/off). Every value opens the HA popup; without `sensor.mpc_cooling`
  the strip hides itself.
- While the heat pump actually cools (`cool_w` attribute on `sensor.mpc_cooling`, W, abs), the
  Sankey draws a separate blue **Cooling (floor water)** lane: the measured cooling power is
  taken out of the thermal-mass residual so the in/out balance keeps closing.
- Outside Home Assistant (plain browser tab, exported HTML) there is no `hass` object: the
  page then simply keeps showing the snapshot values it was generated with. No polling, no
  errors, no degradation.
- The slot table uses the same fields for every entry: `e` (entity), `a` (attribute, e.g. the
  climate setpoint), `p`/`s` (prefix/suffix), `u` (unit), `d` (decimals), `k` (multiplier,
  e.g. W→kW) and `m` (composed slot, e.g. "2601 W · 51 Hz").

## Deploying in Home Assistant

1. The zip already ships a generated copy for this house in `www/house/`
   (`house_overview.html` + `house_section.svg`); `update_mpc.sh` copies them to
   `/config/www/house/` together with the rest. `huis_bediening.js` already lives there,
   so the control bar works out of the box.
2. It is then served at `/local/house/house_overview.html`; add it to a dashboard with a
   Web Page card or an iframe, or open it directly. Inside Home Assistant the page sizes its own
   card (viewport fit, like `house.html`): never taller than the screen, so the section and the
   sankey below it keep a stable proportion and the **Sankey** button always has somewhere to
   scroll; `aspect_ratio` in the view is only the initial height.
3. Set `ha_url` in `installatie.yaml` so every pill opens the entity's history.
4. Inside Home Assistant the page updates itself every 2 s (see *Live updates*); the snapshot
   it was generated from only remains visible outside HA. Regenerate only when you change
   `huis.yaml` or `installatie.yaml` — `update_mpc.sh` does that for you (step 4: it redraws
   `house_overview.html` from *your* `huis.yaml` in the AppDaemon apps dir; `--no-regen` skips it). Nothing in Home Assistant is changed by the generator;
   it only reads YAML, JSON and writes SVG/HTML.

## Design notes

- The generator never overwrites a hand-made drawing; it always writes its own output files.
- `installatie.yaml` decides: missing keys fall back to sensible defaults, so a minimal file
  with three lines already draws a complete house.
- All labels are "pills" with a `data-entity` attribute (click → native HA popup inside Home
  Assistant, HA history outside it) and, when they refresh live, a `data-slot` attribute wired
  to the page's own live engine. Plain live text values (header, Rc's, info block) carry the
  same `class="klik" data-entity` attributes, so *every* live value is clickable.
- The section pans and zooms exactly like the static house.html: drag to pan, mouse wheel or
  two-finger pinch to zoom (clamped to 250..1600 units wide). A click right after a drag is
  ignored, so panning never opens the more-info popup; the zoom buttons remain as presets
  that reset the view.
