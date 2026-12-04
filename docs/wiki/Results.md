# Results from a real house

> **Disclaimer.** One house in the Netherlands, one heating season, shared as an example and not a
> guarantee. The MPC (AppDaemon) period is about 10 days and the HeatMind (HACS) period a few days;
> the weather differed between periods (the MPC period was the coldest). Gas is converted with an
> assumed boiler efficiency of 90 %, at 9.77 kWh/m³; tariffs: gas €2.28/m³ (incl. fixed costs),
> electricity €0.40/kWh flat for comparisons or the EnergyZero monthly mean. Your savings depend on
> your house, heat pump, tariff and comfort settings.

![Cost per winter day](https://raw.githubusercontent.com/Kwabratseur/HeatMind/release/docs/images/results.png)

## From gas boiler to heat pump to MPC, zoomed in three steps

Left: the long run (since Oct 2025), normalised per heating degree day, € per month and cumulative
savings. Middle: the last 30 days, day by day. Right: the last week, hour by hour (when the heat
pump runs vs the price).

[![Three-page zoom: long run, 30 days, one week](https://raw.githubusercontent.com/Kwabratseur/HeatMind/release/docs/images/results-triptych.png)](https://raw.githubusercontent.com/Kwabratseur/HeatMind/release/docs/images/results-triptych.png)

How it is computed: heating degree days (base 18 °C) from the daily mean outdoor temperature;
per-period fits of energy = a + b·HDD; gas hot water split off with the summer baseline;
heat pump COP from thermal output ÷ electricity; "price paid ÷ average price" from hourly
power and prices.
