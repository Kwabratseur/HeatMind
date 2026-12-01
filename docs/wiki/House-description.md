# House description (huis.yaml)

Step 1 of generalising the MPC: a description of the house that comes from Home Assistant instead
of from the code. `house_discovery.py` walks the HA floors, areas and entities and writes a
**proposal** to `huis.yaml` next to the apps. Then the file decides: you review and adjust, and a
later scan leaves your rooms alone.

## When it runs

- On the first AppDaemon start while `huis.yaml` does not exist.
- With the **Scan house** button on the Health tab (event `mpc_command` with `cmd: discover`);
  the result appears under Events.

## Roles

| Role | Recognised by | What MPC does with it |
|---|---|---|
| controlled | area has a `climate` entity | MPC predicts and steers its setpoint |
| uncontrolled | no thermostat, but a usable room-temperature sensor | MPC predicts the temperature and uses it for the neighbours; steers nothing |
| attic | name contains attic/zolder/vliering | unheated buffer above the top floor; without its own sensor it takes the attic sensors from the engine |
| outside | garden, shed, front door, ... | outdoor sensors only; the engine's outdoor sensor comes first |
| skipped | technical room or nothing usable | listed so you can see it was considered |

Thermostats that are equipment (heat pump, boiler, the master) or `unavailable` do not make a room
controlled. Existing zones keep their id, name and neighbours from the engine config, matched by
their `climate` entity; neighbours are filled in both directions.

## Which sensor is the room temperature

Every temperature sensor in an area gets a score; the highest becomes `temperatuur`, the rest stay
in order in `kandidaten` with their value at scan time:

| Score | Reason |
|---|---|
| +5 | name contains "thermostat": the sensor a thermostat controls |
| +4 | value within 0.15 K of the thermostat's `current_temperature` in that area |
| +3 | known standalone type: sonoff/snzb, ruuvi, tp357, aqara, air quality |
| −5 | inside a warm box or measuring something else: AHT, MH-Z19, CO2 module, processor, printer, plant, inverter, exhaust fan, tank |
| −5 | value outside 5–32 °C |
| out | `unavailable` / `unknown` (kept in `kandidaten`) |

Humidity preferably comes from the same device as the chosen temperature. A CO2 sensor at its
maximum (2000 ppm) or unavailable gets a `controleer` flag.

## Reviewing

The scan cannot know which rooms share a wall or how big they are, so it puts hints in the file:

- `controleer`: sensors in one area differ more than 1 K; an uncontrolled room has no neighbours
  yet; the CO2 sensor is unusable.
- `let_op`: a sensor the engine currently uses as attic sensor hangs in this room; or the chosen
  sensor carries another room's name (usually an HA assignment that is wrong).
- `opmerkingen` at the top, and `verdwenen` (areas no longer found in HA) on a repeat scan.

**Merging**: rooms already in `huis.yaml` stay unchanged; the `bekend` list remembers every area a
scan has seen; only genuinely new areas are added, with `nieuw: true`. What you remove from the
file (the attic, say) does not come back. You only need to name `buren` (neighbours) on one side:
the model couples two rooms when either names the other. Manual-editing caveat: a line starting
with spaces without a `key:` is silently folded into the value above by YAML.

## How the engine uses it

On start the engine reads `huis.yaml` (config key `house_file`, default next to the apps; `null` =
`zones` config only). `load_house` builds the room list:

- controlled rooms first, in the order of `zones` (so stored per-zone values keep their place),
  then new controlled rooms, then the uncontrolled ones;
- start values (envelope, solar, internal, emitter) from the matching zone in the config; new rooms
  get defaults, envelope from `oppervlak_m2` when filled in;
- floor = the HA floor's `niveau`; neighbours on the same floor become a wall (`K`), on another
  floor a floor/ceiling (`Kv`);
- no attic in the file: the top-floor rooms get the roof to outside (`T_att = T_o`).

**Model changes**: the engine remembers in `state.json` which rooms and floors the model belongs
to. When that changes it carries over learned values where it can (per room id: `Cz`, `g`, `b`,
radiator, thermostat offset; per floor level: `Cm`, `Hm`, `K`), starts a background fit (replacing
the carried model without the usual 5 % test, because the old model does not know the new rooms)
and reports it under Events. Log rows from before the change have fewer rooms; the dashboard fills
them with "unknown", and the new rooms' history is backfilled from Home Assistant.

## Where you see it

- **All controls**: a card per uncontrolled room (measured, predicted 6 h ago, expectation).
- **Per zone in detail**: uncontrolled rooms as dotted buttons after the zones.
- **RC network**: uncontrolled rooms have a dotted border and no radiator in their bar; without
  an attic the top edge reads "Roof (outside)".
- **Health**: the uncontrolled rooms' prediction error separately, and their sensors in the entity
  list. Model quality, trust and the safety net look at controlled rooms only.

## Offline testing

`python3 tests/test_house_discovery.py` runs the scan on a registry snapshot
(`tests/registry_fixture.json`) and writes a sample house file; `python3 tests/test_network.py`
builds the network from a house file, fits on 8 days of simulated data and checks simulation,
optimisation, Kalman filter and parameter carry-over.
