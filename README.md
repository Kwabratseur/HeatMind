# HeatMind — MoPreCont

![HeatMind: model predictive heating for Home Assistant](docs/images/hero.png)

> 📖 **New here? Follow the [step-by-step Setup guide](https://github.com/Kwabratseur/HeatMind/wiki/Setup-guide)** — every wizard screen and field explained, from install to battery control.

**Model-predictive heating control for Home Assistant.** HeatMind learns how your house heats up
and cools down, looks ahead at the weather and the energy price, and plans the thermostat
setpoints of every room so the house is warm when you need it — while heating when it is cheap,
sunny or mild, and not when it is expensive.

- **Learns your house:** every night it fits a thermal model of your rooms (walls, roof, floor,
  radiators, sun, internal heat) from your Home Assistant history. No U-values or floor plans needed.
- **Any heat source:** heat pump, gas boiler, district heating or electric boiler, and another one for the tap water if you
  like. One sensor is enough: see [Heat sources](docs/wiki/Heat-sources.md).
- **Plans ahead:** every 15 minutes it plans the next 36 h per room against the price and weather
  forecast, and a 7-day outlook for cold snaps and expensive days.
- **Acts only when it trusts itself:** it starts in *shadow mode* (it plans but writes nothing),
  tracks its own prediction error, and only takes over when you switch it on.
- **Shows its work:** a generated picture of your house with live heat flows, a heat-balance
  Sankey, plans, prices and model quality, in the companion dashboard.

![Heat and electricity planned together](docs/images/electric.png)

![Levels 0 to 5](docs/images/levels.png)

![How HeatMind works: measure, learn, plan, act, every 15 minutes](docs/images/how-it-works.png)

### What it did in a real house

![Cost of a typical winter day: gas boiler €15.87, heat pump €9.75, heat pump with HeatMind €8.33](docs/images/results.png)

[More: the three-page zoom from gas boiler to heat pump to MPC](docs/wiki/Results.md) · 
<sub>One house in the Netherlands, measured in Home Assistant and compared per heating degree day. The MPC
period is still short (about 10 days), so treat these as early figures; your house will differ.</sub>

### What you get to see

| | |
|---|---|
| ![Overview: cost, savings and plan per room](docs/images/screen-overview.png) | ![The learned RC network of the house with live heat flows](docs/images/rc-network-flow.gif) |
| **Overview:** cost and kWh for the next 36 h with and without MPC, every room's measured, planned and predicted temperature | **RC network:** the thermal model HeatMind learned of your house, with the heat flowing through it right now |
| ![Per zone: temperature, supply, power and COP history and plan](docs/images/screen-per-zone.png) | ![7 days: expected heat pump electricity per day with an uncertainty band](docs/images/screen-7-days.png) |
| **Per zone:** 48 h back and 36 h ahead for temperature, supply temperature, power, COP and ventilation | **7 days:** expected kWh and € per day from a 40-member weather ensemble, with cold-snap detection |
| ![Diorama: the house taken apart, with the heat between the rooms](https://raw.githubusercontent.com/Kwabratseur/heatmind-dashboard/main/docs/images/diorama-house.jpg) | ![Diorama: power and heat in one diagram](https://raw.githubusercontent.com/Kwabratseur/heatmind-dashboard/main/docs/images/diorama-energy.jpg) |
| **[Diorama](docs/wiki/Diorama.md):** your house in 3D, 48 hours on every back wall, with a guided tour | **Energy:** from grid, sun and battery through the heat pump (or gas through the boiler) to the heat in each room |

> Licensed under **MIT**. AI assistance in development is disclosed in [AI_USAGE.md](AI_USAGE.md).
> Issues and questions: <https://github.com/Kwabratseur/HeatMind/issues>. For a problem, add the
> [debug report](docs/wiki/Troubleshooting.md#reporting-a-problem): Control → Health → *Copy debug report*.

---

## Current release combination

The versions of the three components that belong together (regenerated automatically on every
release by `.github/workflows/version-card.yml` from `tools/version_card_spec.json`):

![version card](docs/images/version_card.png)

## 1. What you need

**Required**

| What | Why | Typical source |
|---|---|---|
| A `climate` entity per heated room | HeatMind writes the room setpoint here; the room temperature comes from it too | tado, Netatmo, Z-Wave/Zigbee TRVs, Shelly TRV, `generic_thermostat` |
| An outdoor temperature sensor | Heat loss is driven by inside − outside | your own sensor, a weather station, or a weather integration's temperature |
| Home Assistant recorder history (a few days) | The nightly fit learns the house from it | the default recorder; keep ≥ 7 days for the best fit |

**Strongly recommended** (each one makes the plans better)

| What | Why | Typical source |
|---|---|---|
| Energy price sensor (with today/tomorrow prices) | Shift heating to cheap hours | **EnergyZero**, **Nord Pool**, Tibber, Frank Energie, ENTSO-e |
| Weather entity with an hourly forecast | Plan for the coming cold/mild hours | **Open-Meteo**, Met.no, KNMI, Buienradar |
| What your heat source uses: electric power of a heat pump, gas or heat meter of a boiler | Learns the house, the COP and the real cost of heat | a kWh meter or the heat pump's own integration; the smart meter, OpenTherm or eBUS for a boiler |
| Supply (flow) temperature sensor | Separates "the house is cold" from "the water is cold"; needed for radiator capacity and buffer accounting | heat-pump integration (e.g. Tuya Local, ESPHome, Modbus), or a pipe sensor |
| PV forecast | Solar heat through the windows and cheap own power | **Solcast**, Forecast.Solar |

**Optional** (add what you have)

- Writable supply setpoint (`number`) — lets HeatMind lower or raise the flow temperature.
- Compressor frequency, DHW (tap water) signal — keeps tap-water runs out of the room model.
- Ventilation airflow (m³/h) and CO₂/humidity sensors — ventilation losses, fan control.
- Internal gains: power sensors of appliances that heat the house (computers, servers, cooking).
  Several can be added; they are summed and capped.
- Presence: one or more `person` / `device_tracker` / `binary_sensor` entities — lower the setpoints
  when nobody is home. Without any, HeatMind uses all `person.*` automatically. The switch *Somebody is
  home* counts as one more resident, for visitors and for homes without phones in Home Assistant.
- Blinds (`cover`), ventilation unit (`fan`), DHW boiler setpoint, EV charger, home battery.

**Useful companions**

- **EnergyZero / Nord Pool** — hourly prices for today and tomorrow, ready to use as the price sensor.
- **HAEO** (Home Assistant Energy Optimizer, [docs](https://haeo.io)) — optimises battery, PV, EV and
  grid; see "Working together with HAEO" below.
- **HAFO** (Home Assistant Forecaster, [docs](https://hafo.haeo.io)) — creates forecast helper sensors
  from a sensor's own recorder history ("historical shift"), for sensors without a native forecast.
  Useful for loads such as appliances or a server rack that heat the house: you get a forecast of
  that internal heat and power next to the live value. HeatMind itself reads the live
  internal-gains sensors; HAFO pairs with HAEO (Home Assistant Energy Optimizer) for whole-home
  energy planning.
- **Solcast** — PV forecast with p10/p90 per day; the 7-day outlook uses the day sensors.
- **Open-Meteo** — free hourly weather forecast without an API key.
- **Powercalc** — estimated power sensors for appliances without a meter (internal gains).

---

## 2. Install

[![Open your Home Assistant instance and add this repository inside HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Kwabratseur&repository=HeatMind&category=integration)

1. HACS → ⋮ → **Custom repositories** → `https://github.com/Kwabratseur/HeatMind`, category
   **Integration** → Add. (Or click the button above.)
2. Install **HeatMind — MoPreCont** and restart Home Assistant.
3. Install the dashboard too: HACS → Custom repositories →
   `https://github.com/Kwabratseur/heatmind-dashboard`, category **Dashboard** → Install.
4. Settings → Devices & services → **Add integration** → **HeatMind (MoPreCont)**.

Manual install: copy `custom_components/mpc_heating/` to `/config/custom_components/` and restart.

---

## 3. Set it up (the config flow)

The wizard asks for the minimum; everything else is in **Configure** (the options menu) and can be
changed any time. Every step comes back to the menu; nothing is stored until **Save**.

### Rooms
Add every room that matters for heat, also the ones without a thermostat:

- **Controlled room** — has a `climate` entity. HeatMind plans and writes its setpoint.
- **Uncontrolled room** — only a temperature sensor (bathroom, hall, attic office). It is part of
  the model (heat flows through it) but HeatMind does not write anything there.
- **Radiator without thermostat** — tick it on an uncontrolled room whose radiator simply follows
  the heating water (plain CV circulation, no valve). Its heat is then counted whenever the water
  flows: in the plan (a higher supply also heats that room, and costs that), in the fit (it takes its
  share of the measured heat instead of inflating the other radiators) and in the filter. The
  radiator size is learned at night; a rough starting value is enough.
- **Room without a sensor** — an uncontrolled room may have no temperature sensor at all (a hall,
  a corridor). Give it at least one neighbour: the model estimates its temperature from them, and
  fits its walls and radiator through how the neighbours behave.
- **Floor** and **neighbours** — which rooms share a wall or floor. This is how heat moves between
  rooms in the model. Neighbours are always two-way; you only need to tick them once.
- **Starting values** (collapsed) — rough guesses for envelope, sun, internal gains and radiator
  size. The nightly fit replaces them; the defaults are fine.

Tip: if a thermostat reports no temperature of its own, add a separate room sensor.

### The building
Dwelling type, year and roof: first guesses and the house picture. *Attic sensors* for the roof losses. Floor area and label values
(Rc, U) are optional: with them the Parameters tab shows the heat loss per m², and per building element the label
value next to what the fitted model says it really does.

### Heating and hot water
Pick what heats the rooms and what heats the tap water: **heat pump, gas boiler, district heating or electric boiler**. The next
form only asks what fits. One field is enough to start: the electric power of a heat pump, the gas or heat
meter of a boiler, or its burner signal. Then, if you have them: supply temperature, a writable supply setpoint, master thermostat, the
hot-water tank and heat storage. See [Heat sources](docs/wiki/Heat-sources.md).

### Energy
What energy costs, what you make and where it goes: electricity price, gas or heat price, feeding in, solar panels, grid
connection, home battery, and appliances that warm the house. All parts of HeatMind count with these same prices.

### Weather and ventilation, presence, power failure
The outdoor temperature (with fallbacks) and the hourly forecast; who is home and how far the rooms may cool down; what to do when
the power goes out.

### Control settings
Fine-tuning with sensible defaults: master-thermostat offset, the "gate" that keeps the heat pump
off when the house is warm or the sun is strong, nightly fit time. Only changed
values are stored.

### Devices
Blinds, ventilation unit, cooling, DHW boiler, EV and the price model each have their own form.
Leave the main entity empty to switch a device off. **Raw JSON** holds anything without a field.

---

## 4. Going live

1. **Shadow first.** `switch.mpc_heating_active` starts **off**: HeatMind plans every 15 minutes
   but writes nothing. Watch the dashboard for a day or two.
2. **Check the health level** (`sensor.mpc_heating_status`, 0–4): it tells you which inputs are
   missing and what that costs.
3. **Wait for a nightly fit** (default 03:20). The model page shows its prediction error per room
   (RMSE 1 h / 6 h); below ~0.5 K is good.
4. **Turn the marker on.** From then on HeatMind writes the setpoints. Turn it off and it stops
   writing; the thermostats keep the last setpoint until you or your own schedule change it.

---

## 5. Things worth knowing

**Buffers and "the heat pump doesn't start".** Many heat pumps and boilers with a buffer (an inline
vessel or just a lot of CV water) heat the water first and then only circulate it: when the water
is still warm enough the compressor stays off and only the pump runs. So a heat request does not
guarantee the heat pump runs — it depends on the stored water temperature and the *heating* supply
setpoint (not the DHW setpoint). HeatMind therefore counts room heat from the radiator side
(radiator capacity × (water − room temperature) for the rooms that call for heat), and shows what
the heat pump puts into or takes out of the CV water separately. A supply temperature sensor
makes this work; without one the heat-pump output is used as an approximation.

**Learning.** Normal operation repeats the same setpoints every day, which hides what the model
needs to know. Auto-learning (on by default) adds small, comfort-checked variations within a daily
budget: bigger in cheap hours, smaller in expensive ones, thermostat probes and the master sweep
only at night, and a slow daily variation for the heavy thermal mass. After each nightly fit it
knows per part of the model how certain it is, and spends the budget where it is still uncertain,
so learning gets cheaper as the model settles. The Learning tab shows it all on one timeline:
planned and applied variations per room, what the comfort check let through, and each fit.

**Water meter (optional).** One meter on the cold-water inlet sees every litre, the hot water too
(the tank refills from it). HeatMind matches each draw with the drop in tank temperature to tell
hot from cold, which gives the energy to reheat the tank and so a measured hot-water COP, and keeps
the space-heating figures clean. It also watches for leaks — water running without a pause for
2 hours, or flow in the quietest night hour on 3 nights running — and raises a repair when it sees
one.

**Thermostats keep control of safety.** HeatMind changes setpoints (and, if configured, the supply
setpoint); frost protection, valve logic and the heat pump's own limits stay with your devices.

**After a restart** it waits until the thermostats report again before planning, so it never plans
on default values.

**Working together with HAEO (electricity) and HAFO (load forecasts).** HeatMind plans heat,
[HAEO](https://haeo.io) plans electricity (battery, PV, EV, grid). They meet at the heat pump:

- *HeatMind → HAEO:* `sensor.mpc_heating_heat_pump_power_forecast` is the planned electrical power
  of the heat pump (kW) with a `forecast` attribute in the format HAEO reads. Add it to HAEO as a
  **Load** so it knows when the heat pump will run instead of guessing from history.
  `sensor.mpc_heating_buy_price_forecast` and `sensor.mpc_heating_sell_price_forecast` are the prices
  HeatMind plans with, 7 days ahead: the published day-ahead prices, then its own prediction. Use them
  as import and export price of HAEO's **Grid** when your price sensor only knows the current price;
  HAEO repeats such a price for the whole week.
- *HAEO → HeatMind (optional):* use HAEO's `…_power_balance_shadow_price` as HeatMind's **price**
  sensor. That is what a kWh really costs in your house at each moment, with the battery and PV taken
  into account — so heat is planned when power is cheap *for you*, not just on the market. HAEO needs a
  price with a forecast of its own for this: with only the current price, HeatMind sees one flat price
  and no longer knows tomorrow's. Leave it out when HAEO should only advise; the two price sensors
  above are unavailable while HeatMind takes its price from HAEO.
- *Internal gains with a forecast:* HAEO load outputs (e.g. `sensor.desktop_power`) and HAFO forecast
  sensors carry a `forecast` attribute. Added as internal-gain sensors, HeatMind plans with their
  forecast instead of a constant.
- *Setup help:* when HAEO, HAFO, Nord Pool/EnergyZero, Solcast or `person.*` entities exist, the
  forms are pre-filled with suggestions (you can keep, change or clear
  them).

Both optimisers react to each other every cycle (HeatMind every 15 min, HAEO when its inputs
change); the shadow price moves when the heat-pump load moves. In practice this settles, but if
you see the plan flip-flopping between cycles, use the market price for HeatMind instead.

---

## 6. Dashboard

The companion [heatmind-dashboard](https://github.com/Kwabratseur/heatmind-dashboard) adds:

- `custom:heatmind-page` with `page: mpc` — plans, prices, preferences, model quality, learning;
  with `page: house` — the generated house picture with live heat flows and the Sankey;
  with `page: diorama` — your house, the plan and the choices in 3D
  ([what you see and how to move](docs/wiki/Diorama.md)).
- A **guided tour** and a list of questions behind the question mark on each of those pages.
- Small cards (`custom:heatmind-*`) for your own dashboards.

The interface follows your Home Assistant language (English or Dutch); there is an NL/EN switch.

![Goals: compare comfort profiles by cost and comfort, set your own weights](docs/images/screen-goals.png)

**Try it without Home Assistant:** the app [HeatMind Lab](docs/wiki/HeatMind-Lab.md) (Linux, Windows, macOS) simulates a
house on your own computer with the same engine. It answers questions such as *Is a bigger battery worth it?* with one
click, on an example house or on a copy of yours.

---

## 7. Migrating from the AppDaemon version

Put your `apps.yaml` at `/config/apps_mpc.yaml` and call `mpc_heating.import_appdaemon_config`.
The options are filled in and a cycle runs immediately.

---

## 8. Documentation and development

- [Actions (services)](docs/wiki/Actions.md), [Automation examples](docs/wiki/Examples.md),
  [Use cases](docs/wiki/Use-cases.md), [Supported devices](docs/wiki/Supported-devices.md),
  [Known limitations](docs/wiki/Known-limitations.md), [Removing HeatMind](docs/wiki/Removal.md)
- [Heat sources: heat pump, gas, district heating, electric](docs/wiki/Heat-sources.md)
- [Installation](docs/wiki/Installation.md), [User guide](docs/wiki/User-guide.md),
  [How it works](docs/wiki/How-it-works.md), [Troubleshooting](docs/wiki/Troubleshooting.md)
- [Module reference](docs/wiki/Module-reference.md), [Roadmap](docs/ROADMAP.md),
  [Releasing](docs/RELEASING.md)

| Folder | Role |
|---|---|
| `custom_components/mpc_heating/` | The integration: config flow, 15-min cycle (`engine.py`, `plan.py`), nightly fit (`fitdata.py`, `fitpipe.py`), learning, 7-day outlook, health, heat flows, actuators |
| `custom_components/mpc_heating/core/` | The thermal model: state space, Kalman estimator, optimiser |
| `tests/` | Offline tests, run in CI (`python3 -m pytest`; needs `numpy`) |
