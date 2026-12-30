# Setup guide — step by step

![Set up HeatMind in 8 steps](https://raw.githubusercontent.com/Kwabratseur/HeatMind/release/docs/images/setup.png)

HeatMind does a lot: room-by-room heating plans, hot water, cooling, ventilation, blinds, an electric
car, a home battery and a 7-day outlook. You do **not** need all of that on day one. This guide walks
through every screen of the setup wizard and the options menu, field by field, and tells you which
fields matter at which stage.

**Golden rules**

1. **Everything except the rooms can be left empty** and filled in later via *Settings → Devices &
   services → HeatMind → Configure*.
2. **Nothing is written to your heating** until you switch `switch.mpc_heating_active` on. Until then
   HeatMind runs in *shadow mode*: it learns and plans, and you can watch.
3. **The Health page tells you what to add next.** Each sensor you add unlocks a higher level (0 → 5).

![Levels 0 to 5](https://raw.githubusercontent.com/Kwabratseur/HeatMind/release/docs/images/levels.png)

---

## Step 0 — Before you start (5 minutes)

Make a short list in Home Assistant (*Settings → Entities*) of what you have. Tick what applies:

| You need | Example entity | Needed for |
|---|---|---|
| A thermostat per heated room | `climate.living_room` | level 0 — **required** |
| An outdoor temperature | `sensor.outdoor_temperature`, or a `weather.*` entity | level 0 — **required** |
| What tells how much heat the source gives: the electric power of a heat pump, the gas or heat meter of a boiler or district heating | `sensor.heat_pump_power` (W or kW), `sensor.gas_meter` (m³), `sensor.heat_meter` (GJ) | level 1 |
| Dynamic energy price | Nord Pool, ENTSO-e, Tibber, Frank, … `sensor.*price*` | level 1 (cost-aware planning) |
| Supply (flow) temperature | `sensor.heating_supply_temperature` | level 3 |
| Weather forecast, PV forecast (Solcast / Forecast.Solar) | `weather.home`, `sensor.solcast_*` | level 4 |
| Home battery charge %, capacity, writable power setpoint | `sensor.battery_soc`, `number.battery_power` | level 5 |
| Grid meter (import/export power) | `sensor.power_consumed_t1`, `sensor.power_consumed_t2`, `sensor.power_produced` | level 5 (battery ledger) |

> **Compressor frequency is optional.** Older guides listed it as required. Since 1.33 HeatMind
> detects that the heat pump runs from its electric power (above 300 W by default, see
> `hp_running_w`). If your heat pump exposes a frequency, add it — it is a bit more precise.

## Step 1 — Install

1. **HACS → ⋮ → Custom repositories** → `https://github.com/Kwabratseur/HeatMind`, category
   **Integration** → *Add*. Install **HeatMind (MoPreCont)**. The engine (`moprecont`, from PyPI)
   is installed automatically.
2. **HACS → ⋮ → Custom repositories** → `https://github.com/Kwabratseur/heatmind-dashboard`,
   category **Dashboard** → install **HeatMind dashboard**.
3. **Restart Home Assistant.**
4. *Settings → Devices & services → Add integration* → search **HeatMind** (or "Home Heating MPC").

## Step 2 — Name

One field: **Name**. Keep the default unless you run two houses. Then *Submit*.

## Step 3 — Rooms (repeat per room)

A menu appears: **Add / edit a room** or **Done with rooms, continue**. Add every room you heat
*and* the important unheated ones (attic, bathroom without thermostat, hallway): HeatMind models the
heat that flows between them.

Tip: after setup, *Configure → Rooms → Scan the house* proposes rooms from your Home Assistant areas
and floors.

**Main fields**

| Field | What to enter |
|---|---|
| **Room name** | e.g. `Living room`. Re-adding a room with the same name *edits* it. |
| **Floor** | ground / first / second / attic … — used for the house picture and stacking. |
| **Controlled (has thermostat)** | On if HeatMind may drive this room's thermostat. Off = only predicted. |
| **Climate entity (thermostat)** | The `climate.*` of this room (controlled rooms). |
| **Temperature sensor** | Only if the thermostat has no current temperature, or for uncontrolled rooms. |
| **Emitter type(s)** | Radiator, floor heating, fan coil, air-to-air split … tick all that apply. |

**Section "Starting values (learned later)"** — leave the defaults. The nightly fit replaces them
after a few days of history. Only change if you know better: *Envelope loss* (W/K to outdoors),
*Solar gain share* and *Internal gain share* (0–1), *Emitter capacity* (W/K).

**Section "Devices in this room"** — *Blinds / sun screens* (covers in this room) and a *Humidity
sensor* (absolute g/m³ is best; confirms a shower).

**Section "Airco split unit"** — only with emitter type *Hvac split*: cooling capacity (W) and EER.

**Section "Layout and use"**

- **Neighbouring rooms** — rooms that share a wall, floor or ceiling. This builds the coupled network
  (level 2). Add the room first, then come back to set neighbours once the other rooms exist.
- **Radiator without thermostat** — for uncontrolled rooms whose radiator follows the heating water.
- **The shower is in this room** — hot-water draws then warm this room.

Choose **Done with rooms, continue** when all rooms are in.

## Step 4 — The building

What kind of house it is. HeatMind starts from this and learns the rest.

| Field | What to enter |
|---|---|
| Dwelling type, Construction year | A first guess of how slowly the house cools. |
| Roof | Pitched or flat, for the picture. |
| Attic temperature sensors | If you measure the attic; empty = the roof sees outdoor air. |
| Plant room | Where the tank, buffer or boiler stands: its losses warm that room. |

*Size and insulation* (floor area, label values) and *Starting values* are folded away. Both may stay as they are.

## Step 5 — Heating and hot water

**What heats the rooms, and what heats the tap water?** Heat pump (monoblock, split, ventilation), gas boiler, district
heating or electric boiler. The next form only asks what fits your answer:

| Section | What it is for |
|---|---|
| **How much heat it gives** | One field is enough to start, such as the electric power of a heat pump or the gas meter of a boiler. This unlocks level 1. |
| **Heating water and thermostat** | Supply temperature (level 3), a writable supply setpoint, the master thermostat, the wake entity. |
| **Hot water** | The tank and its volume, the tap-water signal, the water meter. |
| **Heat storage** | A buffer or solar collector, if you have one. |

Which field is best for which source: [Heat sources](Heat-sources.md).

## Step 6 — Energy

What energy costs, what you make yourself and where it goes. All parts of HeatMind use these same prices.
Pre-filled from HAEO, HAFO, price and solar integrations if found: check them.

- **Electricity price** — the current price per kWh, all in. Coming prices in its attributes (`raw_today`, `forecast`,
  `prices` …) are read automatically. *Price fallbacks*: the first that works is used.
- **Gas or district heat** (only with such a source) — a price sensor, a fixed amount per m³ or GJ, or a part of the
  electricity price.
- **Feeding in** — a price sensor or a fixed amount, and what to do with your own surplus. The heating plan, the hot water, the
  car and the home battery all count with this one price.
- **Solar panels** — the PV forecast and the Solcast day sensors (today, tomorrow, … for the 7-day outlook).
- **Grid connection** — *Grid import power*: one *or more* sensors. Smart meters often split import per tariff (T1/T2) or
  per phase: **select all of them, they are summed**. *Grid export power*: also one or more, subtracted; leave
  it empty if your import sensor is already signed (negative = export). *Main fuse and phases*: e.g. 25 A, 3 phases = 17.25 kW.
  Charging the battery and the car stays under 95 % of it. 0 = not set.
- **Home battery** — charge level and capacity (level 5). How to control it is under *Devices*.
- **Heat from appliances** — the power of appliances that warm the house, summed. Sensors in W or kW: the form
  refuses a gas meter or a counter. Leave out the heat source, the car and a meter of the whole house.
- **Compare with HAEO / HAFO (read-only)** — if you also run [HAEO](https://github.com/hass-energy/haeo) or HAFO: its planned
  battery charge (a sensor with a `forecast` attribute), load forecasts and expected cost. HeatMind draws them next to its own
  plan on the Electricity page and in the battery card. It never controls through them.

## Step 7 — Weather, ventilation and presence

**Weather** — the *outdoor temperature* is the one sensor HeatMind cannot do without. Fallbacks are used when it gives no
value. The *weather entity* gives the hourly forecast. *Measured solar gain* and *ventilation airflow* if you have them.

**Presence** — *Presence entities* (empty = all `person.*`), *Switch 'somebody is home'* (empty = HeatMind's own),
*Setpoint drop when away*, *Away duration*, *Follow presence prediction*, *Holiday calendar*.

Somebody is home when **any** person or device says so, **or** when the switch is on. The switch is for
visitors, and for homes where nobody shares a phone with Home Assistant. The rooms cool down only when
everybody is out *and* the switch is off. *I'm away* and an event in the holiday calendar go before all
of this. When no phone or sensor gives a value, HeatMind follows your usual pattern.

*Submit* — the integration is created. The first fit runs right away; the first plan follows within
15 minutes.

## Step 8 — Dashboard

Add a card to any dashboard:

```yaml
type: custom:heatmind-page
page: mpc        # control: overview, health, electricity, plans
```

and a second one with `page: house` for the house picture. Smaller cards (`custom:heatmind-status`,
battery card, …) are listed in the [dashboard README](https://github.com/Kwabratseur/heatmind-dashboard).

## Step 9 — Change it later

*Settings → Devices & services → HeatMind → Configure* opens a menu. Changes are kept until you
choose **Save**. Every field has one place.

| Menu item | Contents |
|---|---|
| Rooms | Add / edit / remove a room, **Scan the house**. |
| The building | Same as step 4. |
| Heating and hot water | Same as step 5. |
| Energy | Same as step 6. |
| Weather and ventilation, Presence | Same as step 7. |
| Power failure and storm | *Grid status entity* and its *state while down*, *room temperature on backup power*, *loads to switch off during a power cut*, *storm warning entity*, *storm wind (km/h)*, *notify entity* for incidents over an hour. |
| Devices | One form per device: **Fan / ventilation**, **Blinds**, **Cooling**, **Boiler (DHW)**, **Electric car**, **Price model**, **Home battery**. Leave the main entity empty to switch a device off. |
| Control settings | Fine-tuning: master offset and writes per day, gate margins (warm / hot / cold / sun), nominal heat power, tap-water detection, lowest supply, nightly fit time. Empty = default. |
| 7-day outlook | Ensemble members, base load, tap-water shift, EV power and kWh/day, battery inverter limit and reserve, essential load in a power cut, island minimum temperature, comfort alert, cold-snap settings. |
| Suggestions from HAEO / HAFO / price & PV | Proposes measured appliance sensors as heat from appliances, the price, presence, weather and Solcast. |

**Coming from HeatMind 1.54 or older?** Nothing to fill in again. *Sensors*, *Extra entities* and part of *House* and *Control
settings* are spread over these forms by subject. *Export price* and *Feed-in price* were two fields for one thing and are now
one.

### Electric car form (Devices → Electric car)

HeatMind charges the car itself when you fill in the charger's **current limit** entity. It
replaces a separate smart-charging integration: switch that integration (and any automation that sets
the charger current) off when you switch HeatMind's control on.

| Field | Meaning |
|---|---|
| Charger current limit (number, A) | What HeatMind writes: 0 A = pause, otherwise between the minimum and maximum current. |
| Car charge level (sensor, %) | From the car's integration (e.g. `sensor.polestar_…_battery_charge_level`). |
| Plug / cable state | A sensor or binary sensor. `on`, `connected`, `vehicle_connected`, `vehicle_locked`, `charging` … count as plugged in; `cable_only` (cable in the wallbox, no car) does not. Use *States that mean plugged in* for other names. |
| Charger power (sensor) | Teaches the charging speed: kWh per % (losses included) and watts per ampere. |
| The car's own charge limit | Optional; HeatMind's target never goes above it. |
| Car battery, phases, voltage, min/max current | 75 kWh, 3 phases, 230 V, 6–16 A by default. |
| Never charge optionally above | A price cap for the optional (cheap) charging; the ready-by time always wins. |

After saving, these entities appear:

| Entity | Use |
|---|---|
| `switch.mpc_heating_ev_control` | Off (default) = plan only. On = HeatMind sets the charger current every cycle, also while the heating is still in shadow mode. Switching it off hands the current back to the maximum once. |
| `select.mpc_heating_ev_mode` | **Cheapest** (default), **Solar first** (only surplus until the latest start, then the grid), **Charge now**, **Off**. |
| `time.mpc_heating_ev_ready` + `switch.mpc_heating_ev_day_mon … _sun` | Ready by, on the days that are on (Mon–Fri by default). |
| `number.mpc_heating_ev_target` | Charge level at the ready-by time (90 %). |
| `number.mpc_heating_ev_min` | Below this the car charges at full current at once (30 %). |
| `number.mpc_heating_ev_opportunistic` + `_cheap_price` | Top up in every quarter below the cheap price, up to this level (70 %, €0.16). |

How the plan works: the energy to the target (learned kWh per %) goes into the cheapest quarters
before *ready by − 30 min*, solar surplus first. When the cheap quarters are not enough, the latest
start wins, so the car is always done in time. The plan is also the EV load the battery plans with.
The dashboard's Electric goals tab shows the status, the reason for this quarter and the 36 h plan.

> **Wallbox failsafe:** many wallboxes fall back to a *failsafe current* when they hear nothing for a
> while (e.g. 16 A after 20 s). That is the charger's own safety and stays as it is: if Home Assistant
> stops, the car charges at that current.

### Home battery form (Devices → Home battery)

| Field | Meaning |
|---|---|
| Power setpoint (number, W) | What HeatMind writes each hour. **Positive = charging** unless you untick *Positive value = charging*. |
| Minimum charge (number, %) | HeatMind writes its safety target here. |
| Grid charging switch | Allowed only when the plan charges from the grid. |
| Max charge / discharge power (W) | **AC inverter limits**, not DC battery power. HeatMind converts them to stored energy with the efficiency below; grid import while charging and AC output while discharging stay within these limits. Use the inverter rating-plate values. |
| One-way efficiency (0–1) | **AC/DC efficiency per direction**: AC → DC while charging and DC → AC while discharging. Default 0.95. |
| Wear cost per kWh | Euro per kWh cycled; higher = fewer small cycles. |
| Peak shaving (W) | Max grid import; 0 = off. |
| Measured battery power | Safety check: if the battery doesn't follow at any moment of 3 cycles in a row, control is turned off with a notification. |
| Battery temperature | A cold battery gets less power. |
| EV may be charged from the battery | |
| Power taper (%) | Charge power tapers over the top and bottom of the range. |
| Forecast margin (0..1) | Extra reserve on top of the safety target for the next 3 hours of forecast uncertainty (house use p90 − p50, solar p50 − p10). 0.5 by default; 0 switches it off. |
| Export limit entity | The inverter's export-limit number (W or %), or a zero-export switch. With *Export cap at negative prices* on, HeatMind sets it to the capping value while the sell price is below zero, and back to the normal value afterwards. |
| Value while capping / normal value | e.g. 0 and the inverter's maximum. |
| Time-of-use slot: target charge / charge option | For inverters without a power setpoint (Deye). See below. |
| Grid-charge current (A) / battery voltage | The charge power is written as current = power ÷ voltage. |

**Three kinds of battery (HeatMind ≥ 1.38).** HeatMind plans the battery as a power per step and
hands that to the battery in the shape it takes commands. *How the battery takes commands* picks
one (auto = from the fields you fill in):

| Kind | Brands | What to fill in | What HeatMind writes |
|---|---|---|---|
| Power setpoint | Victron, Huawei, SMA, Sungrow, GoodWe, SolarEdge, Solax, Alpha ESS, Sigenergy, Marstek | Power setpoint | The step's power, every 15 min |
| Time slots | Deye, Sunsynk, Growatt, Fox ESS, older Solis | Slot 1's start time, target charge, grid-charge option and power (= discharge limit); the number of slots; grid-charge current and battery voltage | All slots of the next 24 h: start times, targets, discharge limits, grid-charge options |
| Reserve % | Tesla Powerwall, Enphase | Backup reserve | The reserve: up to the target to charge or hold, down to the floor to discharge |

**Time slots.** Fill in slot 1's entities; HeatMind finds slots 2..N by replacing the 1 in their
ids (`program_1_soc` → `program_2_soc`). Every 15 minutes it compiles the plan's next 24 hours into
the device's slots: consecutive steps with the same action form one slot (charge from the grid,
charge from the sun, hold, discharge), the shortest are merged when there are more than slots,
and the slots are sorted by start time. It writes only what changed, so a plan that holds
steady writes nothing. Because the whole day is in the device, the battery keeps following the
plan when Home Assistant is down. With a grid meter, set the inverter's work mode to *zero export
to CT* (Deye) so a discharge covers the whole house. Deye example:

| Field | Deye entity (Solarman) |
|---|---|
| Time slot 1: start time | `time.<inverter>_program_1_time` |
| Time slot 1: target charge | `number.<inverter>_program_1_soc` |
| Time slot 1: grid-charge option | `select.<inverter>_program_1_charging` |
| Power setpoint (= slot discharge limit) | `number.<inverter>_program_1_power` |
| Grid charging switch | `switch.<inverter>_battery_grid_charging` |
| Grid-charge current / battery voltage | `number.<inverter>_battery_grid_charging_current`, `sensor.<inverter>_battery_voltage` |
| Measured battery power | `sensor.<inverter>_battery_power`, *Positive value = charging* **unticked** |

Without slot 1's start time HeatMind drives slot 1 alone (it must then span the whole day).
While Battery control is off the slots it would write show as a dry run (`battery_preview` in the
status sensor's `wrote`). Switching control off leaves the last slots in the device.

Nothing is written while `switch.mpc_heating_battery_control` is **off**. Tune behaviour with
`number.mpc_heating_battery_trading` (0 own use · 0.5 lower bill · 1 arbitrage) and look at the
trade-off chart on the Electricity page first.

![Electricity page](https://raw.githubusercontent.com/Kwabratseur/HeatMind/release/docs/images/electric.png)

### Heating extras (HeatMind ≥ 1.36)

- **Lowest supply temperature** (`switch.mpc_heating_lowest_supply`, on by default with a writable
  supply setpoint): after a few days HeatMind knows per room which water temperature holds its
  setpoint at a given outdoor temperature. The supply then follows the room that needs the most,
  plus a margin (Control settings: *Lowest supply: margin*, default 1.5 K; *never below*, default
  22 °C). By default it never goes above your heating curve; *may go above the heating curve by*
  (default 0 K) lets a room that needs warmer water get it, up to that many degrees above the curve
  and never above the supply limit. Every degree lower is roughly 2–3 % better COP.
- **Felt comfort** (`number.mpc_heating_felt_weight`, 0–1, default 0): rooms with big cold windows or
  dry air feel colder than the thermometer says. At 1 HeatMind raises the air setpoint by what the
  cold surfaces and humidity take away (at most 1.5 K). The label values in Control settings (wall Rc,
  window U) make it more accurate.

### Dashboard cards

Besides the full pages, these cards can go on any dashboard (Edit → Add card → search "HeatMind"):
`heatmind-ev-card` (car charging: level to target, ready by, mode and days, the 36 h plan) and
`heatmind-phone-card` (one glance: inside, outside, battery or car, the next hours, one warning).
The overview page has quick sliders (comfort ↔ cost, trading, safety target, car target) and the
savings per week and month.

## Step 9 — Watch, then switch on

1. Open the dashboard **Health** tab. It shows the level (0–5), what passed, and *what the next level needs*.
2. Wait 2–3 days in shadow mode. Check the prediction error per room (green below ~0.5 K) and that the
   plan looks sane against the price.
3. Turn on `switch.mpc_heating_active`. HeatMind now writes the room setpoints (and supply setpoint,
   boiler, blinds, … for the devices you configured).
4. Only after that, if you have a battery: watch the battery plan for a few days, then turn on
   `switch.mpc_heating_battery_control`.

To stop: switch it off. Thermostats keep their last setpoint; nothing else changes.

## Checklist per level

| Level | Add | You get |
|---|---|---|
| 0 | Thermostats + outdoor temperature | RC model, preheat time, cool-down in a power cut |
| 1 | Heat-pump power + price | Cost-aware preheating |
| 2 | Neighbours, ≥ 2 rooms with valves | Coupled network, error per room |
| 3 | Supply temperature (frequency optional) | Heating curve, COP fit, hot water, supply control |
| 4 | Weather forecast, PV forecast, ventilation | Full model, island operation, 7-day outlook |
| 5 | Battery SoC + capacity, grid meter(s), PV | Heat and electricity planned together, battery control with rails |

## Troubleshooting the setup

| Symptom | Fix |
|---|---|
| Health check "grid meter shows export while…" / wrong sign | Your import sensor is negative for import. Swap import/export, or use separate import and export sensors. |
| Battery plan empty | Battery capacity is not set, or the SoC sensor is not 0–100 %. Health → Electricity checks tell you which. |
| "Comparison entity has no forecast" | The HAEO/HAFO sensor has no `forecast` attribute; pick the forecast sensor, not the actual one. |
| Level stuck at 2 | Health shows *Next level needs …*; usually the supply temperature. |
| Room error stays high | Check neighbours, the temperature sensor, and whether a stove/fireplace is not in internal gains. |

More in [Troubleshooting](Troubleshooting.md) and the [Configuration reference](Configuration-reference.md).
