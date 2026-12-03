# Generated house overview — historical design doc

> **Moved & retired:** the house generator, the generated page and its test live in
> [Kwabratseur/heatmind-dashboard](https://github.com/Kwabratseur/heatmind-dashboard), where the
> house map is rendered dynamically in JS from the integration's `layout` attribute (no
> `huis.yaml`, no `house_render/` run on update). The AppDaemon-era `house_render/` code in this
> repo is retired. This page is kept as historical design documentation only.

Step 3 of the generalisation: generate the house drawing instead of drawing it. The
`house_render/` folder turns `huis.yaml` (step 1) plus a new `installation.yaml` into a tidy SVG
cross-section and a self-contained interactive page with the thermal Sankey below it (the Sankey
button scrolls to it). The interface is English, for international presentations.

```
python3 house_render/build_overview.py huis.yaml installatie.yaml snapshot.json house_overview.html
```

Standard library only. `update_mpc.sh` runs this on every update (step 4), so the drawing always
follows your `huis.yaml`. Full key reference and deployment notes: `house_render/README.md`;
offline test: `tests/test_house_render.py` (the full test suite runs in CI).

## installation.yaml

One small file decides which installation elements are drawn; every key is optional:

| Key | Values | Effect |
|---|---|---|
| `dak` | `punt` \| `plat` | roof shape of the cross-section |
| `warmtebron` | `warmtepomp` \| `hybride` \| `gasketel` \| `combiketel` \| `elboiler` | icon and place of the heat source (elboiler without outdoor unit) |
| `warmtepomp` | `tuin` \| `zolder` | where the unit stands (garden, as in this house) |
| `boilervat` / `buffer` | `true` \| `false` | DHW tank and heating buffer in the attic |
| `ventilatie` | `gebalanceerd` \| `mechanisch` \| `decentraal` | supply+exhaust ducts, or exhaust only with infiltration supply |
| `keukenafzuig` | `buiten` \| `centraal` | kitchen hood on its own façade duct or on the exhaust unit |
| `pv` / `batterij` | `dak` \| `bijgebouw` \| `geen` / `zolder` \| `bijgebouw` \| `geen` | panels and battery on roof, shed or not |
| `ev` | `true` \| `false` | charge point and car left of the house |
| `ha_url` | URL | clicking a pill opens the history in Home Assistant |
| `bouwjaar` / `rc_dak` / `rc_vloer` / `rc_muren` | year / m²K/W | Rc given or estimated from the build year (info block) |
| `ent_buiten` / `ent_prijs` / `ent_wp` / ... | entity id | entities for the live update in Home Assistant |

## Live in Home Assistant

The page is generated once and then works like `house.html`: its own live engine looks up the parent
page's `hass` object every 2 seconds and fills every clickable value with a `data-slot` (outdoor
temperature, €/kWh, sun, Rc values, watts through walls/roof/floor), recolours rooms by temperature,
switches the radiator glow with the valve state (`data-rad`) and rebuilds the Sankey from the
measured `sensor.hf_*` (mass as source or branch, by the sign of storage). Rooms and Sankey run on
the huis.yaml entities and `hf_*`; the rest on the `ent_*` keys. Outside Home Assistant the page
keeps showing the generation-time snapshot — no polling, no errors, no degradation.

## Snapshot

All values come from `snapshot.json`: the sensors `heat_flows.py` already publishes
(`sensor.hf_*`, `mpc_*`), including the heat flows for the Sankey with the same categories as the
heat balance. The Sankey draws sources (heat pump, indoor electricity, sun, people, mass
discharge) into the house and losses (windows & doors, ventilation, roof, roof windows,
floor/crawl space, infiltration, walls, mass storage) out; tap water gets its own lane.
Horizontal on desktop, vertical on mobile.

## What is measured and what is estimated

- Loss arrows through the façade: measured (`hf_loss` per room).
- Wall arrows between rooms: the only estimated branch, priority × measured ΔT, only when
  |ΔT| > 0.5 K; direction and presence are measurements.
- Everything else is a direct sensor value, and every value is clickable through to the history.

Top left of the cross-section sits an info block (with its own **Info** zoom button): the heat
balance summary (in / out / into mass / ΔT / model × / CO2 / price, clickable) next to the Rc of
roof, floor and walls — given via `rc_dak`/`rc_vloer`/`rc_muren` or estimated from `bouwjaar`,
with UA (W/K) from area/Rc or measured.
