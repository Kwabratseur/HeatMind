# Results

What HeatMind has shown so far, in a real house and in standard tests, and what it has not shown yet.

## In a real house

![Cost on equally cold days: gas boiler 100, heat pump with thermostats 61, heat pump with HeatMind 53](https://raw.githubusercontent.com/Kwabratseur/HeatMind/release/docs/images/results.png)

One house in the Netherlands, heated in turn by a gas boiler, by a heat pump with its own thermostats (about 3 weeks)
and by the same heat pump with HeatMind (4 weeks).

- **Electricity:** about **13 % less** than with thermostats on equally cold days. The 95 % range runs from nothing to 26 %.
- **Cost against the old gas boiler:** about 45 % less, most of it because of the heat pump itself.
- **Cheap hours:** no gain yet. The heat pump paid the average price of the day. The saving is in using less, not in
  buying cheaper.
- **Forecast of the room temperature:** wrong by 0.26 °C one hour ahead and 0.35 °C six hours ahead.

An earlier version of this page said 15 %, and 12 % from cheap hours. Those figures came from about ten days and from a
few days; a longer period does not confirm the second one.

### Why the range is so wide

The two periods followed each other, so more than the control changed. The weeks with HeatMind were milder, which is
corrected for, but sun, visitors and hot water are not. There is also too little indoor data from the weeks with
thermostats to rule out that the house was a little warmer then. A comparison like this cannot give a better answer.

The better way is to switch between both controls on days that chance has picked, in the same winter. HeatMind can do
that from version 1.58: see [Measuring what it saves](How-it-works.md#measuring-what-it-saves). A trial like that is
planned for this winter and its result will be added here, whatever it is.

### How it is computed

- Electricity of the heat pump per day, hot water included, against the mean outdoor temperature of that day, with one
  common slope for both periods. The range comes from redrawing blocks of three days. A second outdoor sensor gives 14 %.
- Gas: fuel per degree day (base 18 °C) over the season before. Prices: gas €2.28/m³ including fixed costs, electricity
  €0.40/kWh for every hour.
- Published on purpose as totals only. Figures per hour or per room show when people are at home.

## In standard tests

[BOPTEST](https://ibpsa.github.io/project1-boptest/) is a set of simulated buildings on which researchers compare
controllers, each with its own controller as the yardstick. We ran all 18 heating tests with one version and without
tuning anything per building (moprecont 1.31).

| Against the building's own controller | Tests |
|---|---|
| not more expensive | 10 of 18 |
| not less comfortable | 10 of 18 |
| both | 3 of 18 |

So in most buildings it buys comfort with money or money with comfort, and in 15 of the 18 it is worse on at least one of
the two. In the two homes with a heat pump the cost fell by 10 to 24 %, while the rooms were too cold somewhat more
often. In the home with a gas boiler it was 3 to 5 % dearer, and the rooms were far less often too cold. You can repeat any of these tests in
[HeatMind Lab](HeatMind-Lab.md).

> Your savings depend on your house, heat pump, tariff and comfort settings. None of this is a guarantee.
