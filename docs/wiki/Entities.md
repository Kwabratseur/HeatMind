# Entities

Everything HeatMind adds to Home Assistant, on one device. The names follow the language of Home
Assistant (English and Dutch); the entity ids below are the same in every language, so automations
and dashboards keep working. Entities you already had keep their id after an update.

Entities for a battery, a car or a pump only exist when the device is set up under **Configure**.
A sensor without a value is *unavailable*, not an old number.

## Switches

| Name | Entity id | What it does |
|---|---|---|
| Active | `switch.mpc_heating_active` | **The main switch.** Off (default): HeatMind plans and learns, nothing is written. On: it controls the heating. |
| Night setback | `switch.mpc_heating_nachtverlaging` | Cooler at night, between *Night start* and *Night end*. |
| Somebody is home | `switch.mpc_heating_presence_override` | On: somebody is home, whatever the phones and sensors say. Off: the phones and sensors decide; without those, off means nobody is home. |
| Boiler control | `switch.mpc_heating_boiler_actief` | HeatMind sets the temperature of the hot-water tank. |
| Hot water plan | `switch.mpc_heating_tapwater_plan` | Hot water ready for the evening showers, heated in the cheapest hours before it. |
| Automatic learning | `switch.mpc_heating_leermodus_auto` | Small variations within the comfort band and a daily budget, so the model keeps improving. |
| Preheat before cold or expensive hours | `switch.mpc_heating_preheat` | Lets the plan store heat in the building beforehand. |
| Precool before a heatwave | `switch.mpc_heating_precool` | Lets the plan cool beforehand. |
| Anticipate a cold snap | `switch.mpc_heating_anticipate_cold_snap` | Looks further ahead when a cold snap is coming. |
| Anticipate a heatwave | `switch.mpc_heating_anticipate_heatwave` | Looks further ahead when a heatwave is coming. |
| Lowest supply temperature | `switch.mpc_heating_lowest_supply` | The coolest water that still heats the most demanding room. |
| Usual control (to compare) | `switch.mpc_heating_usual_control` | On: the house is heated as without the optimiser. For measuring what it saves; at most 6 days a month. |
| Battery control | `switch.mpc_heating_battery_control` | On: the battery follows the plan. Off (default): the plan is only shown. |
| Export cap at negative prices | `switch.mpc_heating_export_cap` | On: stops delivering to the grid while that costs money, and puts the normal limit back afterwards. Needs an export-limit entity. |
| EV charging control | `switch.mpc_heating_ev_control` | On: HeatMind sets the current of the car charger. Off (default): the plan is only shown. |
| EV ready on Monday … Sunday | `switch.mpc_heating_ev_day_mon` … `switch.mpc_heating_ev_day_sun` | The days on which the car has to be ready at *EV ready by*. |

## Choices

| Name | Entity id | Choices |
|---|---|---|
| Profile | `select.mpc_heating_profiel` | Comfort, Balans (balance), Zuinig (economical), Goedkoop (cheap), Gezonde lucht (healthy air), Zon (solar) or Eigen (your own weights below). |
| Heating mode | `select.mpc_heating_cv_modus` | Auto (by season), Verwarmen (heat), Koelen (cool: also outside the summer, when a room is too warm), Uit (off: only hot water). |
| Air quality | `select.mpc_heating_lucht` | How much fresh air: Ruim (generous), Normaal, Zuinig (economical). |
| Comfort class | `select.mpc_heating_comfortklasse` | I, II or III of the comfort standard EN 16798-1: how wide the band around your preference is. |
| Battery mode | `select.mpc_heating_battery_mode` | Own use, lowest bill or trading; sets *Battery trading*. |
| EV charging mode | `select.mpc_heating_ev_mode` | Cheapest hours, solar first, charge now, off. *Charge now* starts at once and goes back to the previous mode when the car is full. |
| Solar surplus | `select.mpc_heating_pv_policy` | Automatic, use it myself first, or grid price only. |

The choices of the first four are Dutch words, because automations and the dashboard use them.

## Numbers

| Name | Entity id | What it does |
|---|---|---|
| Offset | `number.mpc_heating_offset` | Shifts the wanted temperature of the whole house, −2 to +2 K. |
| *Room* preference | `number.mpc_heating_voorkeur_<room>` | The temperature you like in this room; 0 follows its week pattern. |
| Comfort band | `number.mpc_heating_band` | How far the plan may move around your preference. |
| Night minimum | `number.mpc_heating_nacht_min` | The rooms stay above this at night. |
| Visitors | `number.mpc_heating_bezoekers` | Extra people in the house: more heat and more fresh air. |
| Away setback, Away duration | `number.mpc_heating_away_k`, `number.mpc_heating_away_hours` | How far the rooms cool down while nobody is home, and how long an absence lasts. |
| Comfort, air quality, price, calm and solar weight | `number.mpc_heating_w_comfort`, `number.mpc_heating_w_air`, `number.mpc_heating_w_price`, `number.mpc_heating_w_calm`, `number.mpc_heating_w_sun` | Your own balance, used with the profile *Eigen*. |
| Felt temperature weight | `number.mpc_heating_felt_weight` | 0: air temperature only. 1: cold walls and windows and humidity count fully. |
| Learning amplitude, Learning budget per day | `number.mpc_heating_leermodus_schaal`, `number.mpc_heating_leermodus_budget` | How large the variations of *Automatic learning* are and what they may cost. |
| Anticipation time | `number.mpc_heating_anticipation_hours` | How many hours before it comes HeatMind reacts to cold, heat and expensive days in the 7-day outlook, 0 to 120. The plan itself always looks at least 36 hours ahead. |
| Showers per evening, Minutes per shower | `number.mpc_heating_tapwater_douches`, `number.mpc_heating_tapwater_minuten` | 0: learned from the showers that were measured. |
| Hottest tank, Lukewarm limit | `number.mpc_heating_tapwater_max`, `number.mpc_heating_tapwater_grens` | The tank is never heated above the first; below the second a shower is too cold. |
| Battery safety target | `number.mpc_heating_battery_safety` | Charge kept for a power cut, in %. |
| Battery backup hours | `number.mpc_heating_battery_backup_hours` | Above 0: that many hours of the house's use, instead of the %. |
| Battery trading | `number.mpc_heating_battery_trading` | 0 = only own solar, 0.5 = also charge cheaply from the grid, 1 = also sell back. |
| Battery reserve for the car / for flexible loads | `number.mpc_heating_battery_reserve_ev`, `number.mpc_heating_battery_reserve_flex` | Energy kept in the battery for these, in kWh. |
| EV target charge, EV minimum charge | `number.mpc_heating_ev_target`, `number.mpc_heating_ev_min` | Full enough at the ready-by time; below the minimum the car charges at once. |
| EV cheap charge level, EV cheap price | `number.mpc_heating_ev_opportunistic`, `number.mpc_heating_ev_cheap_price` | Charge up to this level whenever the price is below this. |

## Times

| Name | Entity id |
|---|---|
| Night start, Night end | `time.mpc_heating_nacht_start`, `time.mpc_heating_nacht_end` |
| Hot water ready, Hot water until | `time.mpc_heating_tapwater_klaar`, `time.mpc_heating_tapwater_tot` |
| The same in the weekend | `time.mpc_heating_tapwater_klaar_weekend`, `time.mpc_heating_tapwater_tot_weekend` |
| EV ready by | `time.mpc_heating_ev_ready` |

## Sensors

| Name | Entity id | What it shows |
|---|---|---|
| Status | `sensor.mpc_heating_status` | Shadow or active; the attributes hold health, level, rooms, live values and the scan of the house. |
| Plan | `sensor.mpc_heating_plan` | OK, baseline, fallback, waiting for entities or error; the attributes hold the plan. |
| Heat pump power forecast | `sensor.mpc_heating_heat_pump_power_forecast` | What the heat pump is planned to use now (W); attribute `forecast` for the coming days. |
| Rest of the house | `sensor.mpc_heating_house_rest_power` | What the house uses apart from the heat pump, the car and the battery. Usable as *Internal gains*. |
| Buying price forecast | `sensor.mpc_heating_buy_price_forecast` | The price HeatMind plans with now; attribute `forecast` for 7 days (≥ 1.47). |
| Selling price forecast | `sensor.mpc_heating_sell_price_forecast` | The same for what you get for delivering to the grid (≥ 1.47). |
| Hot water | `sensor.mpc_heating_tapwater` | State of the tank and the plan for the showers. |
| Total heat gains, Total heat loss | `sensor.hf_total_gains`, `sensor.hf_total_losses` | Heat coming into and leaving the house now (W). |
| *Room* heat loss | `sensor.hf_loss_<room>` | Heat this room loses to outdoors (W). Off in new installations; switch it on under the device. |
| Heat flow from *room* to *room* | `sensor.mpc_heating_hf_flow_<room>_<room>` | Heat between two neighbouring rooms (W); negative means the other way. |
| Heat flow data quality | `sensor.hf_data_quality` | How many of the inputs of the heat-flow sensors are measured. |
| Appliance links, Appliance correlations | `sensor.mpc_appliance_links`, `sensor.mpc_appliance_correlations` | Which appliances warm which room. |

### Prices for other integrations (≥ 1.47)

*Buying price forecast* and *Selling price forecast* give the prices HeatMind plans with: the
published prices of today and tomorrow, then its own prediction up to 7 days ahead. The attribute
`forecast` is a list of `{"time", "value"}` in €/kWh, the format [HAEO](https://github.com/hass-energy/haeo)
reads, so you can pick them there as the prices of the grid connection. Two things to know:

- They are for reading. HeatMind does not change them for HAEO and HAEO does not change HeatMind.
- When HeatMind itself takes its price from HAEO, they are *unavailable*: HAEO would otherwise get
  its own price back.
