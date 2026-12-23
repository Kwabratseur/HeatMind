# House & rooms (config flow)

You describe the house in the wizard, or later with **Configure → Rooms** and **House**. **Rooms → Scan
the house** proposes rooms from your Home Assistant floors and areas. What every field means:
[All settings](Settings.md).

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

- **Radiator without thermostat** (`passive`) — an uncontrolled room whose radiator follows the
  heating water (bathroom on plain CV circulation). Its emitter capacity becomes a passive
  radiator: heat whenever the water flows, in the plan, the fit and the filter; fitted at night.
- **No sensor** — an uncontrolled room may have no temperature sensor (hall, corridor). It needs at
  least one neighbour; the filter estimates it from them and the fit judges its walls, coupling and
  radiator through them. It never triggers the stale-rooms check.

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
