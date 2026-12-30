# Heat sources

HeatMind works with a heat pump, a gas boiler, district heating, an electric boiler, a ventilation heat pump and a
split unit. Pick yours under **Settings → Devices & services → HeatMind → Configure → Heating and hot water**. The form
after it only asks what fits, and every page draws and names what really stands in your house.

| Heat source | What it uses | Heat it gives | What the plan can save |
|---|---|---|---|
| Heat pump: monoblock, split, ventilation | electricity | electricity × COP, learned every night | cheap hours, cooler water, mild hours |
| Gas boiler | gas | gas × efficiency | heat you do not need: when, where and how long rooms are warmed |
| District heating | heat | what the heat meter counts | the same |
| Electric boiler | electricity | the same amount | cheap hours and own solar |

A gas price is the same all day in most contracts. Then there is no cheap hour to shift to, and HeatMind saves by not
heating rooms longer or warmer than you want. With an hourly gas or electricity price it shifts as well.

## What to fill in

**One field is enough to start.** HeatMind uses the best one you have, for the past and for now:

| | Field | Example | How good |
|---|---|---|---|
| 1 | Heat the source delivers now (kW) | a heat meter, a thermal power sensor | measured |
| 2 | Meter of the heat source | gas meter (m³), heat meter (GJ), kWh meter | measured, times the efficiency |
| 2 | Electric power of a heat pump | W or kW | measured, times the learned COP |
| 3 | Burner or valve level (%) | modulation level from OpenTherm or eBUS | the level × the largest heat output |
| 4 | Burner on | `binary_sensor.…flame` | on or off × the largest heat output |
| 5 | nothing | | an estimate from the thermostats that ask for heat |

For 3 and 4 also fill in **Largest heat output (kW)**; it is on the type plate. Row 5 works, but only roughly: the
Health page then says so and names the sensor that helps most.

**Any meter unit works.** HeatMind reads the unit from the sensor: a counter in m³, L, ft³, kWh, Wh, MJ or GJ, or a
rate in m³/h, L/min, W or kW. A counter that only reports once in five minutes or once an hour is fine. A sensor whose unit
is not energy is refused in the form.

**The meter also counts showering and cooking?** What a boiler without a tank burns while no room asks for heat counts as hot
water. With a *Tap-water signal* or a tank temperature HeatMind knows it better. Cooking on gas is small enough to leave in.

**Efficiency.** 0.92 for a modern gas boiler if you leave it empty (of the upper heating value, as on a gas bill), 1.0 for
district heat and an electric boiler. **Energy in a m³ of gas** is 9.77 kWh in the Netherlands; other countries can
fill in the figure of their bill.

**Hot water** may have a source of its own: *Hot water heated by*, for example an electric tank next to a gas boiler. Each is
counted at its own price and efficiency.

## What it costs

**Configure → Energy → Gas or district heat** holds the price of the fuel. One of three is enough:

1. **a price sensor**, per m³, per GJ or per kWh; the unit of the sensor decides;
2. **a fixed amount**: euros per m³ of gas, or per GJ of district heat;
3. **a part of the electricity price**, if that suits your contract.

Empty means an ordinary Dutch contract: €1.35 per m³ or €42 per GJ. The pump and electronics of a boiler (some tens of
watts) are electricity and stay with the electricity of the house.

## What you see

- The **House** page and the **Diorama** draw a boiler with its flame and flue, or the exchanger of district heating, instead
  of a heat pump. The outdoor unit is only there for a monoblock or split.
- **Fuel** is a flow of its own in the energy pictures. It never counts as electricity from the grid, solar or battery.
- The **Control** page shows gas or heat use where a heat pump house shows its electric power, burner starts instead
  of compressor starts, and no COP.
- The **explanations** behind the question mark use the right names too.

## Examples

**Gas boiler, gas meter in the smart meter.** Heat source: *Gas boiler*. Meter of the heat source: the gas sensor of the
smart meter (m³). Gas price: the fixed amount of your contract. HeatMind learns the house within a few days.

**Gas boiler with OpenTherm, no gas meter.** *Burner or valve level* is the modulation sensor, *Burner on* the flame,
*Largest heat output* e.g. 24. Add *Supply temperature* for the heating curve, and a writable supply setpoint if
your gateway has one: cooler water condenses better.

**District heating.** Meter of the heat source: the GJ counter. Price: per GJ.

**Electric boiler.** *Electric power* or its kWh meter. With solar panels, also the PV forecast under *Energy*.

**From gas to a heat pump.** Change *Heat source* on the day of the switch and fill in the new sensors. Fields of the old
source are cleared by themselves. The house stays the same, so what HeatMind learned about walls and rooms stays useful.

## It does not learn

The Health page says what is missing. The usual causes:

- no field of the table above is filled in, or the sensor is *unavailable*;
- the sensor has been in Home Assistant for less than about four days;
- the meter is a counter of the whole house while something else uses a lot of gas.

Still stuck? Copy the debug report (**Control → Health → Copy debug report**) and paste it in an
[issue](https://github.com/Kwabratseur/HeatMind/issues). With *Anonymise* ticked it has no names of rooms or entities,
and people, addresses and keys are never in it. It does say which of the ways above are used, and how much of every sensor arrived
in the last week.
