# Use cases

## 1. Heat pump on a dynamic energy contract
You pay a different price every hour. HeatMind pre-heats the house in the cheap hours (night, sunny
afternoons) and coasts through the expensive evening peak, using the house's own thermal mass as a
battery. Comfort stays inside the band you choose; the Goals page shows what each profile would cost.
In one house this cut the electricity by about 13 % on equally cold days, compared with plain thermostats
(see [Results](Results.md)).

## 2. Heat pump with solar panels
HeatMind reads the PV forecast, learns how much sun each room gets through its windows, and holds
back heating on mornings that will turn sunny. With a home battery or EV, HAEO can plan those, and
HeatMind keeps the heat pump out of the way of their charging windows.

## 3. Gas boiler or district heating
No heat pump needed. HeatMind learns the house from the gas or heat meter, warms rooms only when and as far as it pays, and shows
where the heat goes. What to fill in: [Heat sources](Heat-sources.md).

## 4. Switching from a gas boiler
After the switch you want to know whether the heat pump performs. HeatMind tracks the COP against
the outdoor temperature, the heat delivered per degree day and the hours the house stays warm
without heating, and shows them on the dashboard, so you can compare against your old gas bills.

## 5. Rooms that never get warm, or always too warm
The RC network shows how heat flows between rooms, through the walls and to outside. A room that
loses a lot to a neighbour, or a radiator that is too small, becomes visible. Rooms without a
thermostat are predicted and taken into account for their neighbours.

## 6. Away often, or irregular hours
HeatMind learns when you are usually home, lowers the setpoints when nobody is there, and warms up
in time, at the cheapest moment, before you come back. "I'm away" on the dashboard or in an
[automation](Examples.md) gives a faster, explicit switch.

## 7. Cold snaps, heatwaves and expensive weeks
The 7-day outlook spots a coming cold snap, heatwave or a stretch of expensive power, makes the plan
look further ahead and pre-heats (or pre-cools) in time. How long before it comes is up to you: *How far
ahead* on the Thermal goals tab.

## 8. Deciding what to buy or change
A bigger battery, more panels, better glass, another contract: [HeatMind Lab](HeatMind-Lab.md) copies your
house into a simulation and lives a few days with and without the change, next to each other. Your real
house notices nothing.

## 9. Explaining it to the people you live with
Why is the heating on now, and why not in that room? The [Diorama](Diorama.md) shows it in one picture, and the
question mark on every page answers the usual questions, also on a phone.
