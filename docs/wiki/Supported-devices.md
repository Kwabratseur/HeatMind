# Supported devices

HeatMind works with **entities**, not with brands: anything that shows up in Home Assistant as the
right kind of entity can be used. This page lists what is known to work and what does not.

## Known to work

| Role | Tested with | Notes |
|---|---|---|
| Room thermostats (`climate`) | Tado, Z-Wave/Zigbee TRVs, `generic_thermostat`, heat pump zone thermostats | Must accept `set_temperature`; current temperature from the entity or a separate sensor |
| Heat pump | Tuya Local (air-to-water), Modbus / ESPHome integrations | Electrical power, thermal power, supply temperature, compressor frequency, writable supply setpoint (`number`) |
| Gas boiler | Any gas meter (smart meter, pulse counter), OpenTherm or eBUS gateways, a flame `binary_sensor` | m³, kWh or MJ, as counter or rate. See [Heat sources](Heat-sources.md) |
| District heating | The heat meter as a sensor | GJ or kWh, as counter or rate |
| Electric boiler | A power sensor or kWh meter | |
| Master thermostat | Any `climate` that releases the heat source | Optional; HeatMind steers it as the "house thermostat" |
| Energy prices | EnergyZero, Nord Pool, Tibber, Frank Energie, ENTSO-e | Needs today's (and preferably tomorrow's) prices as attributes |
| Weather forecast | Open-Meteo, Met.no, KNMI, Buienradar | Hourly forecast; daily forecast extends the 7-day outlook |
| PV forecast | Solcast (`power_now` + day sensors with `detailedForecast`), Forecast.Solar | p10/p90 bands from Solcast day sensors |
| Ventilation | Itho Daalderop (WiFi add-on), any `fan` with percentage | Airflow sensor optional |
| Temperature sensors | Sonoff SNZB-02D, Aqara, any `sensor` with °C | For rooms without a thermostat |
| Energy optimiser | HAEO, HAFO | Battery/EV plan and load forecasts |

## Not supported (or not useful)

- **Valves without a `climate` entity** (plain switches/relays): HeatMind writes setpoints, not
  valve positions.
- **On/off thermostats with a fixed schedule only** (no setpoint over Home Assistant).
- **Hybrid systems** as a whole: HeatMind models one source for the rooms.
- **Cloud integrations with slow polling** (more than ~15 minutes between updates) for room
  temperatures: the model then sees stale values.
- **Air-to-air heat pumps / split units** are not modelled (no water circuit).

Something that works for you and is missing here? Open an issue or a pull request on
[the repository](https://github.com/Kwabratseur/HeatMind).
