# Changelog

Per minor version; patch releases (v1.x.y) are fixes within that line. Numbers are pull requests.
The data format the dashboard reads has its own version (`API_VERSION` in `const.py`, published as
`api` on `sensor.mpc_heating_status` and in mpc.json); heatmind-dashboard warns when it does not match.

## v1.58
Engine: moprecont 1.38.0. Goes with heatmind-dashboard 1.31.0.

New
- **Measure what HeatMind really saves**: the switch *Usual control (to compare)* heats the house as it would be without the optimiser, and the action `mpc_heating.usual_days` does that on days you draw beforehand. At most 6 days a month, and it ends by itself when a room stays too cold. See [Measuring what it saves](docs/wiki/How-it-works.md#measuring-what-it-saves).

Changed
- The page [Results](docs/wiki/Results.md) has the figures of a whole month: about 13 % less electricity on equally cold days, with a range from nothing to 26 %. It also shows the result of all 18 standard tests, losses included. The charts per hour and per room are gone, for privacy.

## v1.57
Engine: moprecont 1.37.0. Goes with heatmind-dashboard 1.30.0.

New
- **What the electricity cost**: heat pump, car, household and all of them together, each against the average price, over 24 and 48 hours. On the Electric tab and with the check on the Health tab. See [What each use paid](docs/wiki/Battery-and-EV.md#what-each-use-paid--157).
- **Trial: which way does every room look?** With solar panels or Solcast, HeatMind now learns the facing and tilt of the glass of every room, and keeps score of whether that would predict better than what it uses now. It steers nothing. The result is in the debug report (Health tab), under *Sun per room*; it says *learning* until there are 30 judged days. See [Which way a room looks](docs/wiki/How-it-works.md#which-way-a-room-looks--157).

Fixed
- The health check *Electricity bought at …× the average price* only looked at the heat pump, at the price of the hour it ran. With a battery or solar panels that was wrong: cheap electricity from the battery counted as expensive. It now judges what the whole house really paid, and its advice is about the use that paid the most above the average. Without a grid meter it still looks at the heat pump alone.

## v1.56
Engine: moprecont 1.35.1. Goes with heatmind-dashboard 1.29.0.

New
- **A debug log.** Every round HeatMind writes down what it read, how it knew the heat, what it planned, what it sent to your devices, what it left alone and how long it took. Warnings and errors come along, with the place where they came from. The last 24 hours are kept, also over a restart; there is nothing to switch on.
- **Copy debug report**, on the Health tab below *Copy diagnostic report*: your settings, the state of every sensor and the debug log as one text to paste in an issue. With **Anonymise** ticked, both reports number your rooms and entities; without the tick they keep their names. People, places, addresses and keys are never in them. Also as the action `mpc_heating.debug_report`. See [Reporting a problem](docs/wiki/Troubleshooting.md#reporting-a-problem).
- The diagnostics file holds the debug log too, and the versions of HeatMind, moprecont and Home Assistant.

Fixed
- v1.56.1: the debug report is shorter and tells more. Long lines are no longer cut off, so every health message and everything that was sent is in it. An entity is one line with its state and its use, what stayed the same since the round before is not repeated, and numbers that only the learning itself needs are left out. The plan of the battery has its own line in the log.
- *Enable debug logging* in Home Assistant showed almost nothing, and nothing of the engine. Now it shows every round.
- The titles of the health checks were blanked in the diagnostics file.
- With a water meter: the energy for hot water stayed empty, because every measurement was taken for a gap.

## v1.55
Engine: moprecont 1.34.0. Goes with heatmind-dashboard 1.28.0.

**After the update** there is nothing to fill in again. Have a look at *Configure → Heating and hot water* if you do not have a heat pump: that is where HeatMind now asks how it can tell the heat.

New
- **Gas boiler, district heating and electric boiler really work.** HeatMind learns the house from the gas or heat meter, the burner level, burner on or off, or delivered heat; whatever you have. Counters and rates, in m³, GJ, kWh, W and more: the unit of the sensor decides. Until now only the electric power of a heat pump counted, so a house on gas never got a model ([#181](https://github.com/Kwabratseur/HeatMind/issues/181)). See the new page [Heat sources](docs/wiki/Heat-sources.md).
- Health asks what heats your house when HeatMind assumes a heat pump but none of its sensors is set.
- **The price of gas or district heat**: a sensor, a fixed amount per m³ or GJ, or a part of the electricity price.
- The House page draws a boiler with its flue, or the exchanger of district heating, and names what stands there. Control, Diorama and the cards do the same.
- **Diagnostics you can share.** Rooms and entities are numbered; persons, places, addresses and keys are left out. New in it: how the heat is known, how much of every sensor arrived in the last week, and the unit of each entity.

Changed
- **Settings by subject.** *Sensors* and *Extra entities* are gone. In their place: *The building*, *Heating and hot water*, *Energy*, *Weather and ventilation*, *Presence*, and *Power failure and storm*. Every field has one place, and the forms only ask what fits your heat source.
- **One price for feeding in.** *Export price* and *Feed-in price* were two fields for the same thing. The heating plan, the hot water, the car and the battery now all count with one: the price sensor, or else the fixed amount.
- When you change the heat source, the fields of the old one are cleared.

Fixed
- A gas meter or a counter among the appliances that warm the house counted as watts of heat, and a sensor in kW as a thousandth. The first is refused now, the second is converted.
- Emptying a field in a form really empties it.

## v1.54
Engine: moprecont 1.32.0. Goes with heatmind-dashboard 1.26.1. The control uses the same rules; the model of the house behind it is better.

**Right after the update** HeatMind fits the house model once more with the new method, and takes that model without comparing it with the old one. The heat loss it shows (W/K) can be a lot higher than before: the old figure was too low.

Fixed
- **Hundreds of watts of "unexplained" heat.** The fit and the live model were told too little heat, for example none from radiators whose valve said "idle", so the model learned a house that loses less than it really does. They now get the heat the heat pump really makes. On ten days of recorded data of a real house the average left over went from 1128 W to about 20 W, and the error of the rooms 24 hours ahead from 0.75 to 0.56 K.
- An appliance linked to a room counted twice in the plan.
- Without an attic sensor the plan took the attic 5 °C warmer than the fit did. The outdoor temperature of the plan now starts at your own thermometer.
- A temperature that cannot be, such as a hot-water tank of 97280 °C, is no longer believed.
- **What learning costs.** Heating that auto-learning left out for a quarter counted as money saved, although the same heat is made later. The daily learning budget therefore never ran out. A quarter now costs the difference between the price now and the mean price of the coming day.

Changed
- The heat Sankey of the House page and the Diorama tell apart: heat going in and out of floors, walls and furniture, appliances outside the rooms, and what the house has over for a whole day (*Unexplained*). See the [wiki](docs/wiki/Diorama.md#unexplained-heat).
- `sensor.mpc_heating_status` is about half the size, because it changes every minute. The hourly series of `outlook` are no longer in it, nor a second copy of `battery` under `plan`. The pages read them from `mpc.json`. A template of your own that reads `outlook` → `P`, `load`, `cop`, `T_o`, `pv`, `price` or `zones` from this sensor needs a change.

## v1.53
Engine: moprecont 1.31.0. Goes with heatmind-dashboard 1.25.0. The heating is controlled as in 1.52, except for who counts as home.

New
- **Every field explains itself.** Behind the question mark of Control, House and Diorama, on every dashboard card and in HeatMind Lab: *Explain every field*. Point at something, or tap it on a phone, and read what it is, what it changes and what a good value is. Buttons do nothing meanwhile. Type a word there to find a setting. In Dutch and English. See the [wiki](docs/wiki/Diorama.md#explain-every-field).
- **Somebody is home when a person or device says so, or when the switch is on.** The switch *Presence override* is now called *Somebody is home* (`switch.mpc_heating_presence_override`, the id stays) and counts as one more resident: turn it on for visitors, or when nobody shares a phone with Home Assistant. Off no longer means that nobody is home: your phones and sensors then decide. Only in a home without any of those does off still mean that nobody is there. *I'm away* and a holiday in the calendar go before all of this.
- When somebody comes home to a house that was planned as empty, or turns the switch, HeatMind plans again at once instead of at the next quarter.

Fixed
- With the switch off, HeatMind lowered the rooms by up to 2 °C even when phones showed somebody at home. In a new installation the switch was off, so the house was always treated as empty. It now starts on where nothing else can tell who is home.
- A person or phone at another place that Home Assistant knows, such as work, counted as home when it was chosen under *Presence entities*.

- v1.53.1: *Battery control* switched itself off although the battery did what it was asked (seen on an inverter with time slots). A slot that had ended, or had reached its target charge, before HeatMind looked again counted as "does not follow". HeatMind now looks every minute what the battery does, and only counts a miss when it never followed since the order. Misses hours apart no longer add up to "3 in a row". A battery that really does nothing is still switched off after 3 cycles.
- v1.53.2: an inverter can lose a setting when it gets many at once: it then charged with an old current, much too slowly, until the next quarter. HeatMind now compares every minute, and sends a setting that is back at its old value again, at most 3 times per cycle. A value you set yourself is not seen as lost. How often it happened: `battery_resent` under `battery_rails` of `sensor.mpc_heating_status`.
- v1.53.3: the heat Sankey on the House page follows the heat balance every minute; it stood still until the page was made again. It has lanes for heat nobody can place and for appliances that do not warm the rooms, filled from moprecont 1.32 on. Needs heatmind-dashboard 1.26.0 for the explanations and for the Diorama, which now counts heat that comes back within a day as heat in floors and walls. New in the wiki: how to keep an InfluxDB from filling the disk.

Check after updating
- **Switch on?** Then the house always counts as home, as before. Turn it off to let your phones and sensors decide.
- **No phones or sensors in Home Assistant?** Leave the switch on while somebody is home.

## v1.52
Engine: moprecont 1.29.0. Goes with heatmind-dashboard 1.23.0. In winter a house is controlled as in 1.51; nearly all corrections are for summer.

New
- **HeatMind Lab can control your real house**, when you switch that on: off by default, only with an access token, only HeatMind's own controls and actions, every change read back and listed. AI assistants cannot use it.
- In a test in HeatMind Lab, hot water, ventilation, cooling and blinds do what HeatMind asks, next to a house with a simple control. A test can begin in any month, with a cold snap or a heatwave.
- The simulated house of HeatMind Lab can have a hot water tank, a fan, cooling and blinds, and begins in the month you choose, also in a July with a heatwave.
- In HeatMind Lab a test opens in HeatMind's own pages, for up to 40 moments, and has every control of HeatMind, a time programme per room, a heating curve and learning at night. The simulated house learns as well. See the [wiki](docs/wiki/HeatMind-Lab.md#research-look-inside-a-test).

Fixed
- **Cooling never started by itself.** The wait of 12 hours before the switch to summer began again at every cycle. It now switches when the average outdoor temperature of the last days has been above the limit for that long, and back again.
- **Heating mode** (Auto, Heat, Cool, Off) only had an effect when you had made a helper of your own for it. HeatMind's own choice, `select.mpc_heating_cv_modus`, now works; with both, the one that is not on Auto counts.
- **Cooling waited until about 28 °C.** The upper limit that rises with the weather is meant for homes without cooling. A home with cooling or an air conditioner now has the fixed limits of the same standard: 25.5, 26 or 27 °C for comfort class I, II or III.
- **The valve of a room warmer than 25 °C closed** instead of opened when that room had to be cooled.
- On nearly every muggy day the dew point blocked cooling, because the water could be 20 °C at most. That is now 22 °C (*Max. cooling supply*), always 3 °C above the dew point and never above the maximum of the heat pump. The water temperature is now set before the heat pump starts to cool; if the heat pump refuses it, cooling does not start.
- Cooling turned on and off at nearly the same temperature; a room now stops asking half a degree lower.
- **On cool summer nights** the plan can turn the fan up, to 75 % at most. In winter the fan follows the air quality only, as before.
- In a warm night, learning asked for heat in a room that was already too warm. HeatMind learns when a thermostat switches by holding it at the temperature of the room; it no longer does so when the room is warmer than anyone asks for all day.
- **Warm water in the pipes** was not learned when the hot-water signal of the heat pump is on while the pump stands still. The temperatures of the water and the tank now go first, and the signal only counts where they do not tell.
- *Scan house* on the dashboard did nothing; with heatmind-dashboard 1.22.0 it shows which areas are not in HeatMind yet.
- When the plan looks further ahead for a cold spell, the comparison of the profiles now counts the same hours for each of them.

## v1.51
Engine: moprecont 1.26.0. Goes with heatmind-dashboard 1.21.0.

New
- **Anticipation time** (`number.mpc_heating_anticipation_hours`, 0 to 120 hours): how long before it comes HeatMind reacts to cold, heat and expensive days in its 7-day outlook. On the dashboard it is the slider *How far ahead* under *Anticipation* on the Thermal goals tab, and in the panel of the Diorama. It starts at 120, as far as HeatMind looked until now. HeatMind Lab has it too: ask *What if* with 12, 24 and 120 hours on a copy of your own house.
- The battery keeps extra charge for a cold snap only from that time before the cold until it is over. Until now it did so for the whole week as soon as the outlook saw the cold, up to five days ahead, and left cheap and expensive hours in between unused.

Changed
- *Anticipate a cold snap* off now also holds for the battery.
- A night that is no colder than the night before no longer makes the battery keep extra charge.

Fixed
- Some price sensors, EnergyZero among them, pass on the new hour a few minutes late. A plan made just after the hour then had a sell price that was off by the step between the two hours, for the hours without a published price. With the same sensor for buying and selling the two are now always equal.

## v1.50
- v1.50.1: moprecont 1.25.1. For the hours with published prices the battery plan took the bare market price as what you get for a delivered kWh, also when your *Sell / feed-in price entity* says otherwise. Where feed-in is set off against use (net metering) that was the energy tax too low, about 11 cents in the Netherlands, so the battery sold too little. That entity now tells how far the sell price is from the market. It also counts when it has a forecast of its own. Without that entity nothing changes.
Engine: moprecont 1.25.0; how the house is controlled is the same as in 1.19.1, except for the hot-water signal under *Fixed*. Goes with heatmind-dashboard 1.20.1.

New
- The wiki has a page about [Diorama](docs/wiki/Diorama.md), with its tour and what every view answers, and one about [HeatMind Lab](docs/wiki/HeatMind-Lab.md), with worked examples: a bigger battery, another contract, panels or insulation, a degree lower.
- HeatMind Lab, which comes with this version of moprecont, has a guide with examples that start with one click and a tab *Settings*: Home Assistant with its access token, and access for AI assistants such as Claude. That access is off until you switch it on, and nothing in it can change your house.

Fixed
- Some heat pumps report *making hot water* the other way round: on all day, off while they warm the tank. HeatMind then never learned how much heat the heating water holds (v1.49), left the heat pump out of the heat balance while it warmed the rooms, and missed showers it could only see from the tank. It now compares the signal with the temperatures, and turns it round by itself after a run for the rooms and one for the tank. There is nothing to set.
- HeatMind made its device in a way that Home Assistant 2027.12 no longer takes, and the log warned about it. It now uses the new way.

## v1.49
Engine: moprecont 1.24.0; what controls the house is the same as in 1.19.1. Goes with heatmind-dashboard 1.19.0.

New
- HeatMind writes its complete learned model to `www/house/model.json`, next to mpc.json. The HeatMind Lab app uses it to copy your house exactly and to go on from it in a simulation, on its page What if. It is for reading only: nothing in it can change your house.
- Heat out of the heating water has a name. When the heat pump stands still, the pump goes on bringing warm water round; the heat balance showed that as unexplained. HeatMind learns from warming up and cooling down how much heat the water holds and gives off. It takes one or two heating periods and needs the temperature of the water leaving the heat pump.

## v1.48
- v1.48.2: moprecont 1.22.0, which adds the library of tests to the HeatMind Lab app. The engine that controls the house is the same as in 1.19.1.
- v1.48.1: moprecont 1.21.0, the version of the HeatMind Lab app. The engine that controls the house is the same as in 1.19.1; what is new there is the app and its research tools.
Engine: moprecont 1.19.1, as before. The plan itself is the same; what changed in the control is under *Fixed*. Entity ids and settings stay the same.

Fixed
- *Charge now* and a jump of the energy price are acted on at once. Since v1.41.2 they were meant to be, but the plan only followed at the next quarter of an hour.
- Two or more covers in one room made every planning cycle fail, so HeatMind controlled nothing. All covers of the room now move together; a setting stored by an older version is repaired at the start.
- Choosing covers in the *Blinds* form and changing its other fields at the same time lost those fields.
- The nightly fit and the search for appliances run at the time you set, in local time. They used that hour in UTC.
- Heat-flow sensors of some room pairs were always unknown.
- A dashboard never reads half a file any more: mpc.json, live.json and the house picture are replaced in one go.
- Who was home is read again from the history when that failed at the start.

New
- Names, forms, messages and icons in English and Dutch, following Home Assistant. Every field has an explanation.
- The forms check your choice: a sensor that gives no number, reports °F or gives an impossible temperature is refused with the reason. One that does not exist or has no value now gives a warning first; submit again to use it anyway.
- *Reconfigure* in the menu of the integration: pick another outdoor, power or price sensor without going through all forms.
- Actions answer with a clear message when something is wrong instead of only writing to the log, and work on one entry when you pick it.
- Sensors without data are *unavailable* instead of keeping an old value. New installations start with the heat loss per room switched off.
- Wiki: [all settings](https://github.com/Kwabratseur/HeatMind/wiki/Settings) (made from the forms) and [all entities](https://github.com/Kwabratseur/HeatMind/wiki/Entities).

Behind the scenes
- Every module is tested for more than 95 % (72 % before), in a real Home Assistant 2025.1, 2026.2 and 2026.10. All rules of Home Assistant's quality scale up to and including Gold are met; strict typing (Platinum) is open.

## v1.47
- v1.47.1: moprecont 1.19.1. With this hour's price in the price field and the day-ahead prices on the market sensor of the price model, the health page no longer says "no price forecast" and the house keeps its level. The optimiser and the hot-water plan calculate faster; the plans are the same.
Engine: moprecont 1.19.0.
- New sensors `sensor.mpc_heating_buy_price_forecast` and `sensor.mpc_heating_sell_price_forecast`: the prices HeatMind plans with, 7 days ahead, in the format HAEO reads. For reading only. They are unavailable while HeatMind takes its price from HAEO, which would otherwise get its own price back.

## v1.46
Engine: moprecont 1.19.0.
- Nightly fit: the temperature of floors and walls at the start of every fitted day follows from the hours before it instead of a guess, and the old and the new model are compared with the days before the test days as a run-up. A parameter that reached its limit could stop the whole fit; it no longer does. The mass of the house stays within a factor three of what its size and age suggest.
- Setpoint limits use the thermostat offset measured for that room, where there is one, instead of the common 0.15 K.
- Gas: the heat of passive radiators counts in the cost of a plan. Water storage: plans continue from the water temperature of that moment. A planned cost can be higher than before for the same heating, because heat that was left out is now included.

## v1.45
Engine: moprecont 1.18.
- Time-slot batteries: grid charging planned after midnight is no longer lost. An earlier start time is only kept while its slot still does the same. What a battery must support, and how that is tested, is on the new wiki page [Battery control requirements](https://github.com/Kwabratseur/HeatMind/wiki/Battery-control-requirements).
- The battery limits (charge, discharge) are what the inverter takes or gives on the AC side; the efficiency counts in each direction. The form says so.

## v1.44
Engine: moprecont 1.14 (v1.44.1: no change, a repeated release).
- Price model: an optional sensor with day-ahead market prices (*Day-ahead market sensor*). Its published hours replace a flat price when the price sensor only gives the current hour, and are used directly for the selling price.
- The battery's savings are calculated correctly.

## v1.43
- Home battery: an optional switch for the inverter's own peak shaving. HeatMind turns it off while selling and on again afterwards, because it can block the export (Deye).

## v1.42
Engine: moprecont 1.13.
- Home battery: the learned efficiency is at most 97 % and needs five measurements, so one lucky measurement no longer makes the plan too optimistic. The trade-off chart has more points.

## v1.41
- v1.41.6: a battery that is full or empty is no longer blamed for not following an order it cannot follow; *Battery control* stays on.
- v1.41.5: the dashboard's overlay of battery slots no longer fails on older history.
- v1.41.4: the battery form opens again (it failed on the work-mode values). The main-fuse guard also works for time-slot batteries, with a separate limit while the car charges. A car with only a power sensor is kept.
- v1.41.3: while selling, the inverter is put in a work mode that allows export, and back afterwards. Limits of the inverter are no longer counted as "not following".
- v1.41.2: the main fuse is watched every minute instead of every quarter of an hour.
- v1.41.1: time-slot batteries: while HeatMind runs, the grid-charge current follows the plan's current step (fuse-clamped) instead of the slot's average power, and the follow check compares with what the running slot told the inverter. A slot merging several plan steps no longer reads as "not following" and switches battery control off.
Engine: moprecont 1.12.2. Dashboard: heatmind-dashboard with live energy flows and the EV card controls.
- "Charge now" is a one-off: choosing EV mode *now* remembers the mode it came from (attribute `previous`), and HeatMind switches back to it once the car reaches its target, or is unplugged after it was plugged in during *now*.
- live.json carries `energy` (the flows of that minute and today's kWh), so the dashboard's "now" Sankey follows a car or heat pump within a minute instead of per 15-minute cycle; today's kWh are integrated per minute too.
- House page: an electricity Sankey next to the thermal one (now / today), fed by live.json.

## v1.40
Engine: moprecont 1.12. Dashboard: heatmind-dashboard with the energy-flow view.
- v1.40.3: moprecont 1.12.1: after a restart the outlook's band calibration ("How reliable is the band?") no longer goes blank until the next day; it is kept and redone once the measured week has loaded.
- v1.40.2: time-slot batteries: the grid-charge current of the running slot follows the main fuse every cycle (the heat pump or car starting lowers it), instead of the slot's planned power.
- v1.40.1: the house rest sensor always gets the id `sensor.mpc_heating_house_rest_power` (it could get the device name in front).
- Where the power goes: every cycle the grid, own solar, battery, car and heat pump are split into flows from a source to a use (rest of the house, heat pump, car, battery, export); `energy` in mpc.json has the flows now, today's kWh per flow and 48 h of 15-minute history with the battery command and the planned charge next to what the battery did.
- New sensor `sensor.mpc_heating_house_rest_power`: the rest of the house (grid − battery + solar − heat pump − car). Point *Internal gains* at it instead of a hand-made template; a template that subtracts only some meters picks up battery and car flows and makes the internal heat implausible.

## v1.39
Engine: moprecont 1.11.
- Battery plan: the house's own electric use is measured (grid meter − battery + own solar) and the rest after the heat pump and the car is learned per hour of the day. After about a day it replaces the fixed 400 W base load, so evening discharges are planned for what the house really uses. The measured use also starts every 15-minute re-plan. Shown as `house_load` in the status sensor.

## v1.38
Engine: moprecont 1.10 (v1.38.1: 1.10.1, v1.38.2: 1.10.2, v1.38.3: 1.10.3, v1.38.4: 1.10.4).
- v1.38.4: a discharging time slot is no longer capped at the predicted house load; its target charge bounds the energy, so the battery covers what the house really uses instead of leaving the rest to the grid.
- v1.38.3: the sell price follows the buy prices the plan actually uses (HeatMind's own price forecast when the price entity has none), so it is no longer flat when both price entities only have a current value.
- v1.38.2: a feed-in price entity with only a current price (EnergyZero current-hour price) now follows the buy price forecast instead of staying flat in the battery plan.
- v1.38.1: a time slot that discharges through the evening reserve now targets the charge the plan ends at, not the reserve on the way.
- Home battery: three kinds of battery behind one plan. *How the battery takes commands* picks a power setpoint (Victron, Huawei, SMA, Sungrow, GoodWe, SolarEdge, …), time slots (Deye, Sunsynk, Growatt, Fox ESS) or a reserve % (Tesla Powerwall, Enphase).
- Time slots: with slot 1's start time HeatMind plans all slots of the next 24 h (start times, target charge, discharge limit, grid-charge option), writes only what changed, and the battery keeps following the plan when Home Assistant is down. Slots 2..N are found from slot 1's entity ids.
- Reserve batteries: the reserve goes up to the plan's target to charge or hold and down to the floor to discharge.

## v1.37
Engine: moprecont 1.9.3.
- Home battery: a time-of-use driver for inverters without a power setpoint (Deye). HeatMind sets one day-long slot's target charge, charge option (Grid/Disabled), discharge limit and grid-charge current from the plan's current step, writes only what changed, and shows the targets as a dry run while Battery control is off. The follow check judges direction there, since a discharge only covers the house.

## v1.36
Engine: moprecont 1.9 (v1.36.1: 1.9.1, v1.36.2: 1.9.2).
- v1.36.2: the lowest supply may go above the heating curve when a room needs it, by at most *may go above the heating curve by* (Control settings, default 0 K = never) and never above the supply limit
- v1.36.1: the plan no longer aims at the safety net. Per room the comfort band stays clear of the safety-net line by the room's own prediction error, the comfort slider (own weights) now also prices being under the preferred temperature, and auto-learning may not make the plan colder or add heat pump starts. The hourly cycle is shorter: the profile comparison is re-optimised every 4 h and the battery trade-off every 6 h
- **Lowest supply temperature**: HeatMind learns per room which water temperature it needs (from the open-valve, at-setpoint quarters of the last 8 days) and makes the water the most demanding heated room needs the supply baseline, never above the heating curve. Switch: Lowest supply temperature; margin and floor in Control settings
- **Felt comfort**: a slider (0 = air temperature, 1 = felt) corrects each room's air setpoint for cold outer walls and windows and for humidity
- **Solar into heat competes with the battery**: surplus the battery is storing costs the heat plan what the battery would make of it, so the buffer, hot water and floor only take it when that is worth more
- **Comfort versus cost**: what ±0.5…1.5 K costs per week (whole day and evenings), from the fitted heat loss, COP and price
- **Savings ledger**: per day, week and month - heating (plan vs normal), battery (measured) and car (vs charging at once)
- Health flags an energy counter (kWh) configured as grid power
- Dashboard: car charging card, phone card, quick settings and savings on the overview, health links to the settings

## v1.35
Engine: moprecont 1.8.
- Battery decides every 15 minutes on quarter-hour prices; the 7-day plan stays hourly
- Export cap at negative sell prices: an inverter export-limit number or zero-export switch, with its own switch (off = shadow) and the normal value back afterwards
- Main fuse: battery and car charging stay under 95 % of the house connection, measured every cycle
- Forecast margin: extra reserve for the next 3 h of forecast uncertainty (0..1, default 0.5)
- Learns the battery's real efficiency and usable capacity from the measured power

## v1.34
Engine: moprecont 1.7.
- **EV smart charging**: HeatMind sets the wallbox current itself. Done by the ready-by time on the chosen days, in the cheapest quarters and with solar surplus first, at once below a minimum, topped up in cheap quarters, never above the car's own limit; the charging speed is learned from the charger's power and the car's charge level. New entities: EV charging control (off = shadow), mode (cheapest / solar first / now / off), ready by + a switch per weekday, target, minimum, cheap top-up level and price. Written also while the heating is in shadow; switching control off hands the current back to the maximum. Dashboard: EV section on the Electric goals tab with the 36 h plan
- Incident timeline: power cut (backup), doubtful power cut, comfort safety net, no optimised plan, rejected model fits, failed writes and a battery that stopped following, with start, end and cause. Shown as a banner above the dashboard tabs and as a list on the Health tab (14 days)
- An incident that lasts an hour creates a persistent notification, and a message to the optional notify entity (Extra entities → Power failure); it is dismissed when the incident ends
- Not a power cut while the grid meter still imports (default 150 W): a battery inverter in island mode or not wired to the house no longer drops the rooms to the backup temperature
- Scan the house: the humidity sensor and blinds it finds come along with the room; its notes follow the UI language; `discover_house` returns the proposal as a service response and stores nothing
- Service translations for discover_house, outlook_now and import_state; untranslated-text checks in the tests
- Battery: no broken plan when the backup reserve is out of reach; heating uses the battery's prices only while battery control is on

## v1.33
Engine: moprecont 1.6.
- Grid import can be several sensors (one per tariff), summed; separate export sensors are subtracted; kW is converted
- Compressor frequency is optional: the heat pump counts as running above `hp_running_w` electric power (default 300 W)
- Read-only comparison with HAEO (battery charge plan, expected cost) and HAFO (load forecast)
- Health: electric sanity checks (charge sensor range, capacity units, sell vs buy price, grid-meter sign, missing actual sensor, comparison entities without forecast)
- Translations: English config texts cleaned of Dutch leftovers; tested both ways
- Docs: new step-by-step [Setup guide](https://github.com/Kwabratseur/HeatMind/wiki/Setup-guide), new hero and feature images

## v1.32
Engine: moprecont 1.5.
- Joint heat + battery planning (the heat plan uses the battery's marginal price per hour)
- Battery re-planned every cycle (12 h) from the measured charge, use and solar; power tapers near full/empty and when cold
- Safety rails: no direction flip within 10 min; the measured power is checked against the setpoint and control switches off (with a notification) after 3 misses
- Power cut: configured loads switched off and back on; storm warning raises the safety target
- Grid meter tells solar from grid charging; stored energy valued at the planned hours; today's savings
- House picture: battery charge, direction and ON BACKUP

## v1.31
Engine: moprecont 1.4.
- **Home battery** (#126): optimised 7-day schedule on buy *and* sell price, the house load (heat pump,
  hot water, EV) and solar; a **trading** slider from own use (0) over lower bill (0.5) to arbitrage
  (1); **safety target** (%) or **backup hours** (that many hours of the house's p90 use), raised before
  a cold snap; **reserves** for the EV and for flexible loads; optional **peak shaving** cap; the value
  of the stored energy (cost basis by source, worth sold now, worth at the next peak); a reason per hour.
- **Battery control** (Options → Devices → Home battery): power setpoint, minimum charge, grid-charge
  switch; written only with *Battery control* on (default off = shadow), never in fallback or backup.
- **Dynamic feed-in price** entity (Options → Energy), with forecast attributes like the buy price.
- **Power failure**: a grid-status entity puts HeatMind in backup mode: rooms to the backup
  temperature, the boiler at its minimum, nothing written to the battery, hours left shown.
- **Level 5** (all electric): heat pump + PV + controllable battery + EV charger.

## v1.27 – v1.30
Engine: moprecont 0.15 → 1.2.0.
- **Heat storage** (House step): water volume, kind (system water / buffer / combi tank), sensor,
  solar collector; the optimiser charges it in cheap hours (moprecont #54) (#124)
- **House picture shows the configured plant**: emitters and blinds per room, tank/buffer/solar/
  battery/EV/ventilation only when configured, a *Plant (from the config flow)* card; width follows
  the rooms per floor, flow pills off the labels, PV on the roof slope, one outside temperature (#122, #123)
- **Room form in collapsible sections**; blinds picked per room (#121)
- **Anticipation switches** (pre-heat, pre-cool, cold snap, heatwave) and the solar surplus policy as
  `select.mpc_heating_pv_policy` (#120)
- Heat source per end-use (`dhw_source`, boiler efficiency) (#119); solar surplus policy, feed-in
  price and holiday calendar options (#118); split-unit capacity/EER per room (#117)

## v1.26.x
- Tests: the integration in a real Home Assistant (tests/ha, own CI job), the drop-one matrix in its
  own job, daylight-saving and midnight runs nightly
- Depends on the recorder (history is read from it; HeatMind could start before it)
- The Goals page's 'lower when away' -/+ and the prediction toggle no longer reload the whole
  integration on every click; the 'lower when away' and "I'm away" duration numbers now count
  (they were ignored in favour of the config option) (moprecont 0.11.1)

## v1.26 (unreleased)
Engine: moprecont 0.11.
- **Hot water ready for the showers** (Goals page, opt-in switch *Warm water klaar voor het douchen*):
  ready-by / until times (weekday and weekend), the boiler is preloaded in the cheapest hours before
  ready-by and reheated in the window as far as the family's showers need; the heat pump's boost
  ('powerful', a switch or select set in the boiler form) only when the normal reheat cannot keep up,
  and HeatMind only switches off a boost it turned on itself. Showers are learned from minute samples
  (bathroom humidity times them, the tank sensor measures the drop, a water meter adds litres);
  showers per evening and minutes per shower can be set instead. `sensor.mpc_heating_tapwater`.
- Boiler: no longer set back to the 45 °C band fallback on every cycle the plan held its value (this
  undid the price plan an hour at a time); `water_heater` boilers are set with their own service;
  writes stay inside the entity's limits; the plan never goes above the boiler entity's max.
- The switch *MPC stuurt boilertemperatuur* is now honoured. It starts on when a boiler is configured
  (a saved 'off' from before this version is not restored).
- Plan without a weather entity: the horizon follows the outdoor sensor (was a flat 10 °C).
- Actuators: a master thermostat without a reading no longer stops every write after it; thermostat and
  supply writes are clamped to the entity's min/max (the clamp never applied); no writes to entities that
  are missing or unavailable.
- Health: 'geen getal' for a sensor reporting text; level 4 names a missing price forecast.
- Tests: a fixture harness (tests/harness) runs the whole cycle for every level, installation type and
  sensor failure mode, plus decision tests on what the controller does.

## v1.25 (5 – 6 Dec 2026)
Engine: the [moprecont](https://pypi.org/project/moprecont/) library (0.2 → 0.7).
- Passive radiators (uncontrolled room, *Radiator without thermostat*) and rooms without a sensor,
  estimated from their neighbours (#66, moprecont 0.7)
- The Kalman filter gets the known heat inputs again (radiators, sun, internal gains, ventilation);
  since the HACS port it stepped with none, so the per-room disturbance absorbed them and the plan
  counted them twice in its first hours (moprecont 0.7)
- Learning: clipped internal-gain readings down-weighted in the fit, thermostat probes and the master
  sweep in auto mode at night, price-aware amplitude, targeted excitation from the fit's uncertainty,
  a slow daily channel for the thermal mass, a 7-day learning log, a boost when almost nothing gets
  applied, learned/learning status per part; learning leaves zones on the safety net alone
  (#65, moprecont 0.4 – 0.6.1)
- Water meter: draws, hot-water share, leak detection with a repair, measured hot-water COP (#64)
- Floor area and label values in the control settings: the standards-based performance indicators
  are back (#63)
- Engine moved to the moprecont library; HeatMind is the Home Assistant host (#61, #62)
- Diagnostics download, repairs only for lasting problems, quality-scale documentation

## Earlier unreleased
- Rooms without a thermostat are logged every cycle (they only came from the 6-hourly backfill) (#49)
- Health: **stale rooms** check (no temperature for > 30 min) and **price timing** check
  (price paid per kWh vs the average, 24 h and 48 h)
- `api` version on the status sensor and in mpc.json (API_VERSION 2)

## v1.21 (4 Dec 2026)
- 7-day outlook: expected COP per hour; distribution pipes follow the CV flow, optional `cv_flow` entity (#48)

## v1.20 (4 Dec 2026)
- HAFO pairing, suggestions step, working "Scan the house" in the options (#47)

## v1.17 – v1.19 (4 Dec 2026)
- Config flow: menu-based options, entity pickers, room editing, device forms (#41)
- Control loop could stall for hours: bounded cycle, watchdog, live tick (#42)
- House picture integrity: radiators, tanks, clickable pills, arrows, Sankey lanes, more floors (#43, #46)
- Multi-entity presence/fallbacks, flat roof, CV-buffer heat accounting, README for HA users (#44)
- HAEO/HAFO: heat-pump power forecast for HAEO, forecast internal gains (#45)
- Retired AppDaemon code and PII fixtures removed (#40)

## v1.9 – v1.16 (3 Dec 2026)
- RC network, 7-day ensemble outlook, health checks at AppDaemon parity (#27, #28, #32)
- Nightly fit parity, internal-gains guard, heat source from real data (#29, #30)
- Learning modes, appliance learning, fan bands (#31, #34)
- AppDaemon parity: goals in the plan, fan/blinds optimiser, gate veto, disturbance, warm start,
  cycles, heat flows, cooling (#35, #36); hotfix for the gate veto at night (#37)
- Preferences follow last week's pattern; extras JSON settings (#33, #38)

## v1.6 – v1.8 (3 Dec 2026)
- All MPC controls as native entities under the HeatMind device (#21)
- Runtime fixes, history/tracking parity, week dataset from long-term statistics (#23 – #26)

## v1.0 – v1.5 (1 – 2 Dec 2026)
- HACS integration next to the AppDaemon app, parity layer (price ridge, health, outlook, house scan, live) (#7, #10)
- Config flow with health roles; presence-aware comfort and "I'm away" (#11 – #16)
- House page generated from the config entry (#18, #20)
