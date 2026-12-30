# House picture

HeatMind draws a cross-section of your house from your own settings: every room on its floor, the
heating system, and the heat that flows between rooms and to outdoors. There is nothing to draw or
to keep up to date by hand. Change a room or a device and the next plan (within 15 minutes) draws it
again.

![House picture](https://raw.githubusercontent.com/Kwabratseur/HeatMind/release/docs/images/house.png)

See it with the companion dashboard: a `custom:heatmind-page` card with `page: house`
([Installation](Installation.md)).

## Where every part comes from

| In the picture | Comes from |
|---|---|
| Rooms, side by side when they share a wall | **Rooms**: name, floor, neighbours |
| Radiator, convector, floor heating, airco or fan coil in a room | **Rooms**: emitter types |
| Radiator without a thermostat ("no valve") | **Rooms**: radiator without thermostat |
| Blinds | **Rooms**: blinds in this room |
| Humidity, CO₂ | **Rooms** (humidity) and **Devices → Fan** (CO₂) |
| Roof shape, plant room | **The building** |
| Heat pump and outdoor unit, gas boiler with flue, or the exchanger of district heating | **Heating and hot water**: heat source |
| Hot-water tank and buffer | **Heating and hot water**: tank and heat storage, **Devices → Boiler** |
| Solar panels, home battery, car | **Energy** and **Devices** |
| Ventilation and kitchen hood | **Devices → Fan** |
| Rc of walls, roof and floor, U of the windows | **The building**: size and insulation |

## What the values are

- **Room temperature and setpoint** are measured. A room without a sensor says *no sensor ·
  estimated*: HeatMind computes it from its neighbours.
- **Arrows to outdoors and between rooms** are computed every minute by the fitted model from the
  measured temperatures. They get thicker with more heat, and point the way the heat goes.
- **The info block** at the top left is the heat balance of the whole house: gains, losses, and what
  goes into or comes out of the building itself.
- A value you can click opens the history of its entity. Values without an entity cannot be clicked.
- An unknown value is a dash, never an invented number.

Below the picture a Sankey chart shows the same heat from source to loss, and one for electricity
([Battery and EV](Battery-and-EV.md#where-the-power-goes--140)). It follows the measured heat balance every minute.
What *Thermal mass* and *Unexplained* mean is under [Diorama](Diorama.md#unexplained-heat).

## For developers

`house_page.py` turns the config entry and the live values into the input of
`house_render/house_render_v2.py` (standard library only), and writes `/config/www/house/house_gen.html`
and `house_gen.js` after every plan. The dashboard repository draws its own animated version from the
`layout` attribute of `sensor.mpc_heating_status`.
