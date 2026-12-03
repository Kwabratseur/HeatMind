# House & rooms (config flow)

In the HACS integration the house is described entirely in the **config-flow wizard / options
flow** — there is no `huis.yaml` and no discovery scan anymore (the AppDaemon-era
`house_discovery.py` is retired).

## Rooms (zones)

Per room in the wizard's rooms step:

| Field | Meaning |
|---|---|
| `id` | short, unique, stable — learned state is keyed on it |
| `name` | display name |
| `climate` | the room's HA `climate` entity (required for controlled rooms) |
| temperature sensor | optional; the thermostat's own sensor is used when omitted |
| `floor` | 0 = ground floor, 1 = first floor, … (the top floor borders the attic/roof) |

**Uncontrolled rooms** (sensor only, no thermostat) can be added as well: MPC predicts their
temperature from neighbours/outside/sun/internal gains and uses that in the fit, but never steers
them.

## House step

Floor envelope (W/K to the ground/crawl space), calibration factor for the stated U·A, and an
optional attic temperature sensor. Rooms, floors, neighbours and the attic drive the RC network
(see [How it works](How-it-works.md)); the dashboard renders the house map from the `layout`
attribute of `sensor.mpc_heating_status`.

## Sensors (advanced step)

All entity roles are listed in the [Configuration reference](Configuration-reference.md#health-roles-sensor-keys-advanced-step);
Health reports which are found and which are still missing for the next capability level.

The generated cross-section + Sankey house page is part of the companion dashboard repo:
[Kwabratseur/heatmind-dashboard](https://github.com/Kwabratseur/heatmind-dashboard) (historical
design doc: [House render](House-render.md)).
