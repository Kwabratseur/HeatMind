# All settings

Every field of the HeatMind forms with its explanation, in English as Home Assistant shows it
(Dutch is there too). Open them with **Settings → Devices & services → HeatMind → Configure**; the
wizard of a new installation shows the first seven. A form only asks what fits your heat source, so you will
not see every field of this page. Empty fields are fine: HeatMind works with what
you have and says on the Health page what would help.

*Generated from the form texts by `tools/wiki_settings.py`; do not edit this page by hand.* The keys
behind the fields are in the [Configuration reference](Configuration-reference.md), the switches and
sliders for daily use under [Entities](Entities.md).

## Rooms → Add room / Edit room

Controlled rooms have a thermostat that HeatMind sets; other rooms are only predicted, such as a hall or an attic. A climate entity already gives the temperature, so a separate temperature sensor is optional. The starting values may be rough: HeatMind learns them.

| Setting | Explanation |
|---|---|
| Room name | Used on the dashboard and in the names of the room's entities. |
| Floor | 0 is the ground floor. Decides where the room is drawn and which rooms lie above each other. |
| Controlled (has thermostat) | On: HeatMind sets the thermostat of this room. Off: the room is only predicted, for example a hall or an attic. |
| Climate entity (thermostat) | The thermostat HeatMind reads and, while it is active, sets. |
| Temperature sensor (only needed when the climate entity has no current temperature) | In °C. For a controlled room only needed when the thermostat reports no room temperature. A room without a sensor is estimated from its neighbours. |
| Emitter type(s) in this room (tick all that apply) | Floor heating reacts slowly and radiators fast; the plan takes that into account. Tick the split unit for a room with its own airco. *Choices: Radiator; Convector; Floor heating; Airco split unit; Fan coil on the heating water.* |

**Devices in this room**

| Setting | Explanation |
|---|---|
| Blinds / sun screens (covers) in this room | HeatMind closes these on sunny warm days, if you switch blinds on under Devices. |
| Humidity sensor (absolute g/m³ preferred; confirms a shower) | Confirms that somebody took a shower and warns about moisture. Absolute humidity in g/m³ works best. |

**Airco split unit (only when ticked above)**

| Setting | Explanation |
|---|---|
| Cooling capacity (W) | Cooling power of this room's airco. Empty uses the value under Control settings. |
| EER | Cooling delivered per unit of electricity. Empty uses the value under Control settings. |

**Layout and use**

| Setting | Explanation |
|---|---|
| Neighbouring rooms (shared wall/floor/ceiling) | Rooms that share a wall, floor or ceiling with this one; heat flows between them. The other room gets the same link by itself. |
| Radiator without thermostat (follows the heating water; uncontrolled rooms only) | The radiator is always open: the room warms whenever the heating water does. |
| The shower is in this room (hot water drawn warms it) | Hot water used here warms the room, so the plan heats it less. |

**Starting values (learned later)**

| Setting | Explanation |
|---|---|
| Envelope loss (W/K to outdoors) | Heat the room loses to outdoors per degree difference. A rough guess is enough: the nightly fit corrects it. |
| Solar gain share (0-1) | The share of the sun on the house that ends up in this room. More glass on the south side means a higher share. |
| Internal gain share (0-1) | The share of the heat of people and appliances that ends up in this room. |
| Emitter capacity (W/K) | Heat the radiator or floor gives per degree between the water and the room. |

## The building

What kind of house it is. HeatMind starts from this and learns the rest from the measurements. The house picture is drawn from these answers and your rooms.

| Setting | Explanation |
|---|---|
| Dwelling type (for the thermal-mass estimate) | A first guess of how much heat the building holds. *Choices: Terraced (row) house; End-of-terrace house; Semi-detached house; Detached house; Apartment.* |
| Construction year (for the thermal-mass estimate) | A first guess of how much heat the building holds. |
| Roof | Only used to draw the house. *Choices: Pitched; Flat.* |
| Attic temperature sensors (empty = roof sees outdoor air) | With a sensor the top rooms lose heat to the attic instead of to the outdoor air. Several sensors are averaged. |
| Plant room (where tank, buffer and indoor unit stand) | The heat the tank and pipes lose warms this room. |

**Size and insulation (energy label)**

| Setting | Explanation |
|---|---|
| Usable floor area (m², for per-m² indicators) | Only for the indicators per m², such as the heat demand. |
| Reference H (W/K) | Heat loss of the house according to a report or label. The nightly fit leans towards it. |
| Label: wall Rc (m²K/W) | From the energy label. Shown next to what HeatMind measures. |
| Label: roof Rc (m²K/W) | From the energy label. Shown next to what HeatMind measures. |
| Label: floor Rc (m²K/W) | From the energy label. Shown next to what HeatMind measures. |
| Label: window U (W/m²K) | From the energy label. Shown next to what HeatMind measures. |

**Starting values**

| Setting | Explanation |
|---|---|
| Floor envelope to crawl space/ground (W/K) | Heat the ground floor loses to the crawl space or the ground per degree. The nightly fit corrects it. |
| Correction on the first heat loss estimate (1.0 = none) | Multiplies all starting values for heat loss. Leave it at 1 unless you know the house loses more or less than you entered. |

## Heating and hot water

What heats the rooms, and what heats the tap water? The next form only asks what fits this.

| Setting | Explanation |
|---|---|
| Heat source | What heats the rooms. Decides how the running costs are computed and what the house picture shows. *Choices: Heat pump, monoblock; Heat pump, split; Gas boiler; Electric boiler; District heating; Ventilation heat pump.* |
| Hot water heated by | Choose another source when the tap water is not heated by the source of the rooms. *Choices: The same source as the rooms; Heat pump; Electric element; Gas boiler; District heating.* |

## Heating and hot water → the heat source

One thing is enough to start: whatever tells how much heat the source gives. HeatMind takes the best one you fill in. Without any of them it goes by the thermostats that ask for heat, which is only a rough guess.

**How much heat it gives**

| Setting | Explanation |
|---|---|
| Electric power of the heat source | What it draws from the socket now, in W or kW. For a heat pump this teaches HeatMind how much heat it makes and what that costs. |
| Heat the source delivers now (kW) | The heat it gives at this moment, as it reports itself. The best source to learn the house from, better than a power or meter reading. |
| Compressor frequency sensor (optional) | Shows that the heat pump runs and how hard. Without it the electric power is used. |
| Heat pump runs above this electric power (W; used when there is no compressor frequency) | Above this electric power the heat pump counts as running. Only used without a compressor sensor. |
| Outdoor unit outside (monoblock / split only) | On: the house picture shows the unit outside. Only for a monoblock or split. |
| Meter of the heat source (gas, heat or electricity) | The meter of your boiler or district heating: a counter (m³, GJ, kWh) or the use of this moment (m³/h, kW). HeatMind reads the unit from the sensor. The gas meter of the whole house works too when only the boiler burns gas. |
| Boiler efficiency (e.g. 0.92) | Share of the gas that becomes heat in the house. Empty means 0.92. |
| Largest heat output (kW) | From the nameplate, for the rooms (not for hot water). The plan never asks more than this. |
| Burner or valve level (%) | How hard it works now, 0 to 100 %. Used when there is no meter; fill in the largest heat output as well. |
| Burner on (heating demand) | On while it burns or delivers heat: a flame or demand signal, or the boiler's own thermostat. Used when there is no meter and no level. |
| Energy in a m³ of gas (kWh, default 9.77) | Dutch natural gas is 9.77 kWh per m³. Your supplier's bill says what yours is. |

**Heating water and thermostat**

| Setting | Explanation |
|---|---|
| Supply temperature sensor | Temperature of the water that goes to the radiators or floor, in °C. |
| Writable supply setpoint (number) | HeatMind writes the water temperature here while it is active. Leave empty to let the heat source choose. |
| Weather-dependent baseline sensor | The water temperature your heating curve asks for now. The plan is written as a difference from it. |
| Master thermostat | A thermostat that switches the heating as a whole. HeatMind sets it high when the plan needs heat and low when it does not. |
| CV water flow (pump on/off or flow rate; optional) | Shows whether water flows through the heating. Without flow the water temperature says nothing about the rooms. |
| Wake entity (heat pump) | Some heat pumps stop answering after a while. HeatMind then changes this number by 1 for a moment to wake it up. |
| Wake also in shadow | Also wake the heat pump while HeatMind is not in control. |

**Hot water**

| Setting | Explanation |
|---|---|
| Tap-water signal | On while the source heats tap water; the rooms then get no heat. |
| Hot-water tank temperature sensor | Temperature in the hot-water tank, in °C. Needed to learn the showers and to plan the tank. |
| Hot-water tank volume (L) | Used to compute the energy in the tank. Empty means 200 litres. |
| Inlet water temperature (°C, default 10) | Temperature of the water that fills the tank. Empty means 10 °C. |
| Whole-house water meter (m³/L total or L/min flow) | Tells when and how long somebody showers, and warns about a leak. |
| Boiler efficiency (e.g. 0.92) | Share of the gas that becomes heat in the house. Empty means 0.92. |
| Energy in a m³ of gas (kWh, default 9.77) | Dutch natural gas is 9.77 kWh per m³. Your supplier's bill says what yours is. |

**Heat storage**

| Setting | Explanation |
|---|---|
| Heat storage: water volume (buffer + pipes + emitters, litres; empty = none) | Extra water the plan can use to store heat in cheap hours. |
| Heat storage type | With a combi tank the tap water comes from the same tank as the heating. *Choices: Water in the heating system; Buffer tank; Combi tank (heating + tap water).* |
| Heat storage temperature sensor (optional) | In °C. Without it the temperature of the storage is estimated. |
| Solar collector area charging the storage (m², optional) | Thermal collectors that heat the storage. Leave empty for solar panels that make electricity. |

## Energy

What energy costs, what you make yourself and where it goes. Every part of HeatMind uses these same prices.

| Setting | Explanation |
|---|---|
| Electricity price (current price per kWh) | The price per kWh of this moment, all in. If the entity also has the coming prices, the plan shifts use to cheap hours. Not a sensor with the costs of a day. |
| Price fallbacks (several: the first that works is used) | Used when the price entity gives no value. The first one that works is taken. |

**Feeding in**

| Setting | Explanation |
|---|---|
| Feed-in price (sensor) | What you get per kWh you deliver, if that changes during the day. Goes before the fixed amount. |
| Feed-in price (fixed amount per kWh) | What you get per kWh you deliver. Empty means € 0.05. The heating plan, the battery and the car all count with this one price. |
| Solar surplus: how to use own PV | The starting choice; you can change it later with the entity Solar surplus. *Choices: Use it myself when exporting earns less (recommended); Always use it myself first; Plan on the grid price only.* |

**Solar panels**

| Setting | Explanation |
|---|---|
| PV forecast sensor (e.g. solcast) | Expected solar power, with a forecast. Used for the sun on the windows and for your own electricity. |
| Solcast day sensors with p10/p90 (today, tomorrow, day 3 … — 7-day outlook) | One sensor per day, today first. Extends the solar forecast to 7 days. |

**Grid connection**

| Setting | Explanation |
|---|---|
| Grid import power (one or more sensors, e.g. one per tariff; summed) | Power from the grid; import counts as positive. Several sensors are added up. |
| Grid export power (one or more sensors; subtracted) | Only for meters that report delivery separately. Subtracted from the import. |
| Main fuse (A per phase; 0 = not set) - charging the battery and the car stays under it | Charging of the home battery and the car is lowered before this fuse is overloaded. |
| Phases of the house connection | 1 or 3. Together with the main fuse this gives the largest power. |

**Home battery**

| Setting | Explanation |
|---|---|
| Battery SoC sensor | How full the home battery is, in %. |
| Battery capacity (kWh) | Usable capacity. 0 or empty means no home battery, and no battery entities. |

**Heat from appliances**

| Setting | Explanation |
|---|---|
| Appliances that warm the house (W, several are added up) | Power of appliances whose heat stays in the house. Leave out the heat source, the car, meters of the whole house and gas: those are not appliance heat, and HeatMind leaves them out if you pick them. |
| Internal gains cap (W; higher readings are clipped, default 2000) | Peaks above this value are cut off, so an oven or kettle does not disturb the plan. |

**Compare with HAEO / HAFO (read-only)**

| Setting | Explanation |
|---|---|
| HAEO planned battery charge (sensor with a forecast) | Drawn next to HeatMind's own battery plan. Nothing is controlled with it. |
| HAFO load forecasts (one or more; summed) | Drawn next to HeatMind's own forecast of the house. Several forecasts are added up. |
| HAEO expected cost (sensor) | Shown next to the costs HeatMind expects. |

**Gas or district heat**

| Setting | Explanation |
|---|---|
| Gas or heat price (sensor) | The price of this moment per m³, GJ or kWh; HeatMind reads the unit from the sensor. |
| Gas or heat price (fixed amount) | What you pay all in: € per m³ of gas, or € per GJ of district heat. Used without a sensor. Empty means an ordinary contract (€ 1.35 per m³, € 42 per GJ). |
| Gas or heat price as part of the electricity price | Only without a sensor and a fixed amount: 0.5 means that a kWh of gas costs half a kWh of electricity. |

## Weather and ventilation

The outdoor temperature is the one sensor HeatMind cannot do without.

| Setting | Explanation |
|---|---|
| Outdoor temperature sensor | In °C, preferably out of the sun. Without it HeatMind cannot plan. |
| Outdoor temperature fallbacks (several: the first that works is used) | Used when the outdoor sensor gives no value. The first one that works is taken. |
| Weather entity (hourly forecast) | Its hourly forecast lets the plan look ahead 24 hours and the outlook 7 days. |
| Measured solar gain through the windows (W, optional; heat-flow view) | Heat of the sun through the windows, in W, if you measure or compute it yourself. |
| Ventilation airflow sensor (m³/h) | How much air the ventilation moves, in m³/h. Used for the heat lost with the air. |

## Presence

Who is home, and how far the rooms may cool down when nobody is.

| Setting | Explanation |
|---|---|
| Presence entities (person / device_tracker / binary_sensor; several = anyone home counts as home; empty = auto person.*) | Somebody is home when at least one is home, or when the switch 'somebody is home' is on. Empty uses all persons in Home Assistant. |
| Switch 'somebody is home' (input_boolean/switch; empty = HeatMind's own switch) | Somebody is home when a presence entity says so, or when this switch is on. Useful with visitors, or without phones in Home Assistant. |
| Holiday calendar (optional: an event = away) | An event that is running now counts as nobody home. |
| Setpoint drop when away (K; heavy thermal mass scales it down automatically) | How far the rooms may cool down while nobody is home. Less in a house with heavy floors. |
| Away duration (h) | How long 'I am away' lasts if you give no time. |
| Follow presence prediction | Uses your usual pattern while the presence entities give no value. |

## Power failure and storm

What to do when the power goes out, and when to keep more in the home battery.

| Setting | Explanation |
|---|---|
| Grid status entity (shows a power failure) | Shows that the power is out. HeatMind then saves energy with the home battery. |
| Its state while the grid is down (default off) | The state of that entity during a power cut. |
| Not a power cut while the grid meter imports more than (W, default 150) | The grid meter proves that there is power: above this import a reported power cut is ignored. |
| Room temperature on backup power (°C) | All rooms are kept at this temperature during a power cut. Empty means 18 °C. |
| Loads to switch off during a power cut | Switched off when the power fails and on again afterwards. |
| Storm warning entity (raises the battery's safety target) | While this is on, the home battery keeps more in reserve. |
| Storm from forecast wind (km/h) | The same, when the forecast expects this much wind within 48 hours. Empty means 75 km/h. |
| Notify entity for incidents lasting over 1 h (optional; a persistent notification is always made) | Gets a message about an incident that lasts longer than an hour, besides the notice in Home Assistant. |

## Devices → Fan / ventilation

HeatMind sets the ventilation: enough for the air quality you want, and more when a room gets stuffy or damp.

| Setting | Explanation |
|---|---|
| Fan entity | The ventilation HeatMind sets. Leave empty to switch this device off. |
| On/off helper | While this is off, HeatMind leaves the device alone. Empty means always on. |
| CO₂ sensor | The plan sets the fan so that this value stays under the target of your air quality goal. |
| CO₂ guard sensors | Rooms that are watched: the fan goes to 100 % when one of them passes the limit. |
| Ventilation demand sensor | The level your own ventilation control asks for, in %. When it asks for 100 %, HeatMind follows. |
| Humidity guard sensor | Humidity in the bathroom minus the humidity in the house, in %. |
| CO₂ guard limit (ppm) | Above this value the fan goes to 100 %, whatever the plan says. |
| Humidity guard rise (%) | Above this difference the fan goes to 100 %, whatever the plan says. |
| Ventilated volume (m³) | The air in the rooms the fan serves. Used to predict CO₂. |
| Infiltration (m³/h) | Fresh air that comes in through cracks, without the fan. |

## Devices → Blinds

The blinds themselves are chosen per room. HeatMind closes them on warm sunny days and at night.

| Setting | Explanation |
|---|---|
| On/off helper | While this is off, HeatMind leaves the device alone. Empty means always on. |
| Shade above outdoor temperature (°C) | Shading is only used on days that get warmer than this; on other days the sun may help to heat. |
| Minimum minutes between moves | Prevents the blinds from moving up and down all the time. |
| Closed at night | Closed from sunset to sunrise. |

## Devices → Cooling

HeatMind cools with a heat pump that can also make cold water. The water stays above the dew point, so floors stay dry.

| Setting | Explanation |
|---|---|
| Heat pump climate entity | The heat pump that also cools. Leave empty to switch this device off. |
| Work-mode select | The select that switches the heat pump between heating and cooling. |
| Cooling supply setpoint | HeatMind writes the temperature of the cooling water here. |
| Indoor temperature sensor | In °C. Together with the humidity it gives the dew point: colder water would make the floor wet. |
| Indoor humidity sensor | In %. Together with the temperature it gives the dew point. |
| Fan-coil switch or sensor | Fan coils that drain water. The water may only be colder than the dew point while they run. |
| Below-dew-point helper | Only while this is on may the water be colder than the dew point. |
| Work mode: heating | The option of the work mode for heating, exactly as Home Assistant shows it. |
| Work mode: cooling | The option of the work mode for cooling, exactly as Home Assistant shows it. |
| Work mode: off | The option of the work mode without heating or cooling. |
| Min. cooling supply (°C) | The cooling water never gets colder than this. |
| Max. cooling supply (°C) | When water of this temperature would still make the floor wet, cooling stops. |

## Devices → Boiler (DHW)

HeatMind heats the tank in the cheapest hours and has it warm when the showers start.

| Setting | Explanation |
|---|---|
| Boiler setpoint entity | HeatMind writes the tank temperature here. Leave empty to switch this device off. |
| Tank temperature sensor | The temperature in the tank, in °C. |
| On/off helper | While this is off, HeatMind leaves the device alone. Empty means always on. |
| Minimum setpoint (°C) | The tank is kept at least this warm. |
| Maximum setpoint (°C) | The plan never heats the tank above this. |
| Comfort floor (°C) | Below this temperature the tank is heated to at least this value, whatever the price is. |
| Very cheap price (€/kWh) | At or below this price the tank is heated to the maximum. |
| Planning window (h) | The price of now is compared with this many hours ahead. |
| Hottest tank without the electric element (°C) | Above this temperature the electric element takes over, which costs more. |
| Boost / 'powerful' mode (optional) | Heats the tank faster when the hot water would be late. |
| Boost option to select (select entities) | Only for a select: the option that starts the boost. |
| Normal option to select (select entities) | Only for a select: the option for normal use. |

## Devices → Home battery

Battery control: HeatMind writes the power setpoint of the plan's current hour (positive = charge unless unticked), the safety target as minimum charge, and the grid-charge switch. Nothing is written while 'Battery control' is off. Time-slot batteries (Deye, Sunsynk, Growatt, Fox): fill in slot 1's entities and its start time, and HeatMind plans all slots of the day, so the battery follows the plan even when Home Assistant is down; 'power' is then each slot's discharge limit. Reserve batteries (Powerwall, Enphase): fill in the backup reserve.

| Setting | Explanation |
|---|---|
| How the battery takes commands (auto = from the fields below) | Automatic picks the way from the fields you fill in below. *Choices: Automatic; Power setpoint (Victron, Huawei, SMA, Sungrow, GoodWe, SolarEdge, …); Time slots (Deye, Sunsynk, Growatt, Fox ESS); Reserve % (Tesla Powerwall, Enphase).* |
| Power setpoint (number, W) | HeatMind writes the charging and discharging power here. |
| Positive value = charging | Off when your inverter uses a negative number for charging. |
| Minimum charge (number, %) | The battery is not discharged below this. HeatMind writes the safety target here. |
| Grid charging switch | Switched on in the hours in which the plan charges from the grid. |
| Max AC charge power (W, inverter side) | The largest charging power the plan may ask. |
| Max AC discharge power (W, inverter side) | The largest discharging power the plan may ask. |
| One-way AC/DC efficiency (0-1, each direction) | 0.95 means that 5 % is lost while charging, and again while discharging. |
| Wear cost per kWh | The plan only uses the battery when it earns more than this. |
| Peak shaving: max grid import (W, 0 = off) | The battery helps when the house would take more than this from the grid. |
| Measured battery power (sensor; safety check that it follows) | If the battery does not follow its orders, HeatMind stops controlling it and tells you. |
| Battery temperature (cold = less power) | In °C. A cold battery charges slower; the plan takes that into account. |
| The EV may be charged from the battery | Off: the home battery waits while the car charges. |
| Power tapers over the top/bottom (%) | Nearly full or empty, batteries charge and discharge slower. |
| Forecast margin 0..1 (extra reserve for the next 3 h of forecast uncertainty; 0 = off) | A higher value keeps more in the battery in case the forecast is wrong. |
| Cap battery grid charging while the EV charges (W, 0 = off) | Prevents the battery and the car from loading the main fuse together. |
| EV power above which that cap applies (W) | Above this power the car counts as charging. |
| Export limit entity (inverter export limit number, or a zero-export switch) | Lets HeatMind stop delivering to the grid while the selling price is negative. |
| Its value while the sell price is negative (e.g. 0 W or 0 %) | Only for a number: what is written while delivering costs money. |
| Its normal value (e.g. the inverter's maximum) | Only for a number: what is written the rest of the time. |
| Time slot 1: target charge (number, %) | The charge level of the first time slot of the inverter. HeatMind finds the other slots by itself. |
| Time slot 1: grid-charge option (select or switch) | Allows charging from the grid in the first time slot. |
| Grid-charge current (number, A) | Sets how fast the battery charges from the grid. |
| Battery voltage (sensor, for W → A) | Needed to turn the planned power into a current. |
| Work-mode select (inverter export mode, e.g. Deye Sell First / Zero Export To CT) | Only needed when the inverter must be switched to another mode before it can sell. |
| Work-mode value while a sell slot runs (e.g. Sell First) | Exactly as Home Assistant shows the option. |
| Work-mode value with zero export (e.g. Zero Export To CT) | Exactly as Home Assistant shows the option. |
| Grid peak-shaving switch (off while selling, on otherwise) | Switched off while selling, because peak shaving would limit it. |
| Time slot 1: start time (time) — HeatMind then plans all slots of the day | When the first time slot starts. Fill this in to plan all slots of the day. |
| Number of time slots | How many time slots the inverter has. |
| Backup reserve (number, %) — Powerwall, Enphase | HeatMind raises this to charge or keep energy, and lowers it to use the battery. |

## Devices → Electric car

HeatMind charges the car itself when you set the charger's current entity: done by the ready-by time (EV ready by, on the chosen days), in the cheapest quarters and with solar surplus first, at once below the minimum charge. Nothing is written until 'EV charging control' is on. Without a current entity, only a charge plan (e.g. HAEO) is read.

| Setting | Explanation |
|---|---|
| Charger current limit (number, A) - HeatMind writes it | Fill this in to let HeatMind charge the car. It writes this current; 0 stops the charging. |
| Car charge level (sensor, %) | How full the car is. Without it HeatMind cannot tell when the car is ready. |
| Plug / cable state (sensor or binary sensor) | Charging is only planned while the car is plugged in. |
| States that mean the car is plugged in (comma separated; empty = the usual ones) | Only needed when your charger uses unusual words. |
| Charger power (sensor; teaches the charging speed) | What the car takes now, in W or kW. Also kept out of the use of the house. |
| The car's own charge limit (optional; the target never goes above it) | The limit set in the car itself, in %. |
| Car battery, usable (kWh) | Used to compute how many hours of charging are needed. |
| Phases | How many phases the car uses: 1, 2 or 3. |
| Voltage (V) | Voltage per phase, to turn power into current. |
| Minimum current (A) | Below this current most cars stop charging. |
| Maximum current (A) | The largest current the charger or the cable allows. |
| Never charge optionally above (€/kWh; 0 = no cap; the ready-by time always wins) | Charging that is not needed for the ready-by time waits while the price is higher. |
| Charge plan sensor (only without a current entity, e.g. HAEO) | A sensor with a forecast of the charging power. Only read, for the outlook. |
| Charger power sensor or switch (only without a current entity) | Shows whether the car is charging. Only used without a current entity. |

## Devices → Price model

Energy prices are known one day ahead. HeatMind predicts the days after that from wind, sun and temperature.

| Setting | Explanation |
|---|---|
| Actual price sensor | The price you pay, to learn from. Empty uses the energy price sensor. |
| Day-ahead market sensor (prices attribute, excl. taxes) | Prices of the coming day without taxes. HeatMind adds the taxes itself. |
| Wind forecast sensor | Expected wind. Much wind usually means low prices. |
| Training days | How many days of history the prediction learns from. |
| Ridge (regularisation) | A higher value makes the prediction more careful. |
| Flat tail (h) | Prices that stay exactly the same for this many hours are seen as filler and not as real prices. |

## Devices → Raw JSON (all settings)

All device settings in one JSON block, for settings that have no form field yet. The forms under Devices are easier. Leave it empty to switch all devices off. HeatMind only controls them while HeatMind Active is on.

| Setting | Explanation |
|---|---|
| Extras JSON (fan / blinds / cooling / boiler / ev) | One JSON object with a block per device, for example `{"fan": {"entity": "fan.ventilation"}}`. Only needed for settings without a field. |

## Control settings

Empty fields use the default.

| Setting | Explanation |
|---|---|
| Master thermostat offset (K) | How far above its own temperature the master thermostat is set to start the heating. Used until HeatMind has learned it. |
| Master thermostat max writes per day | Protects thermostats whose cloud service allows a limited number of calls per day. |
| Gate: warm margin (K) | The heat pump stays off while the house is on average this far above your preference. |
| Gate: hot margin (K) | The heat pump also stays off while one room is this far above its upper limit. |
| Gate: cold margin (K) | A room this far below its lower limit counts as really cold: it gets heat, also when another room is too warm. |
| Gate: sun threshold (W) | With this much sun on the windows in the coming hour the heat pump waits, unless a room is cold. |
| Nominal heating power (W) | The heat HeatMind assumes while a thermostat asks for heat, when nothing measures the heat source. |
| DHW detection threshold (K/h) | A tank that warms faster than this is being heated. Needs the tank temperature. |
| DHW supply jump (K) | A jump of the supply temperature this large means that the heat pump switched to tap water. |
| Split-unit cooling capacity per room (W) | For rooms with an airco that have no value of their own. |
| Split-unit EER (per room) | For rooms with an airco that have no value of their own. |
| Lowest supply: margin over the most demanding room (K) | Extra degrees on top of the water temperature that the most demanding room needs. |
| Lowest supply: never below (°C) | The water never gets colder than this while heating. |
| Lowest supply: may go above the heating curve by (K, 0 = never) | Lets HeatMind go above your heating curve when a room stays too cold. |
| Nightly fit time | Every night HeatMind learns from the last 8 days at this time. |

## 7-day outlook

Settings for the 7-day outlook (energy band, EV windows, battery plan, island operation, comfort alerts). The defaults are filled in; change only what differs for your home.

| Setting | Explanation |
|---|---|
| Ensemble members | How many variants of the weather are computed. More gives a smoother band and takes longer. |
| Household base load (W) | What the house always uses. Only used until HeatMind has learned the use from a grid meter. |
| Max tap-water power (W) | Largest electric power for hot water in the outlook. |
| EV charger max power (W) | Largest power of the car charger in the outlook. |
| EV energy per day without a plan (kWh) | What the car uses on an average day, when there is no charge plan. |
| EV window: penalty per kW heat-pump load (EUR) | A higher value keeps charging the car away from hours in which the heat pump works hard. |
| Battery AC charge limit (W, inverter side) | Largest charging power of the home battery in the outlook. |
| Battery reserve (share 0-1) | The share of the battery that the outlook keeps for a power cut. |
| Essential load during a power cut (W) | What has to stay on during a power cut. Decides how long the battery lasts. |
| Island: minimum zone temperature (°C) | Below this temperature the house counts as too cold during a power cut. |
| Comfort alert below setpoint (K) | Warns when a room is expected to get this far below its setpoint. |
| Cold snap: K colder than now | A drop of the outdoor temperature this large counts as a cold snap. |
| Cold snap: extra terminal weight | A higher value stores more heat ahead of a cold snap. |
| Cold snap: plan horizon (h) | How far ahead the plan looks when a cold snap is coming. |
| Shift tap water to the cheapest hours | The outlook then plans the hot water in the cheapest hours. |
