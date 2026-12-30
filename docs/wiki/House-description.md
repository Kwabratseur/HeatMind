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

## The building

Dwelling type, year and roof are first guesses and the picture. Folded away: floor area and label values, the floor
envelope (W/K to the ground or crawl space) and a correction on the first heat loss. Rooms, floors, neighbours and the attic drive
the RC network (see [How it works](How-it-works.md)); the dashboard draws the house from what HeatMind
publishes, so every page shows the same house.

## Sensors

Every sensor has one place, by subject: *Heating and hot water*, *Energy*, *Weather and ventilation*, *Presence*
([All settings](Settings.md)). The keys behind them are in the
[Configuration reference](Configuration-reference.md#health-roles-sensor-keys); Health reports which are found and which are still missing
for the next level.

The generated cross-section + Sankey house page is part of the companion dashboard repo:
[Kwabratseur/heatmind-dashboard](https://github.com/Kwabratseur/heatmind-dashboard) (historical
design doc: [House render](House-render.md)).
