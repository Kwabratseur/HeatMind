# Home battery & EV (level 5)

Health **level 5** ("all electric") unlocks when the house has a heat pump + PV + a **controllable
battery** + an **EV charger**: heat and electricity are planned together — the battery's marginal
price per hour feeds the heat plan, and the EV's charging plan feeds the battery plan. The level shows in
the `health` attribute of `sensor.mpc_heating_status`.

This page collects everything battery/EV: the config forms, the three battery *drivers*, the control
entities, safety rails, backup mode and the savings ledger. The generic and device-specific acceptance
criteria are in [Battery control requirements](Battery-control-requirements.md). Step-by-step setup is
in the [Setup guide](Setup-guide.md) (Step 8 → *Electric car form* and *Home battery form*); the exact
config keys are in the [Configuration reference](Configuration-reference.md).

## The battery plan

- A **7-day, hour-by-hour schedule** on buy *and* sell price (with net metering both are the same: choose your buy-price sensor as *Sell / feed-in price entity* too), the house load (heat pump, hot water,
  EV) and the solar forecast. Since 1.5 the next 12 h are **re-planned every 15-minute cycle** from
  the measured charge, use and solar (since 1.8 on quarter-hour prices).
- **Trading slider** `number.mpc_heating_battery_trading` (0 = own use … 0.5 = lower bill …
  1 = arbitrage, continuous). The **trade-off chart** on the Electric goals tab sweeps trading ×
  safety (savings vs energy kept for a power cut); click a point to apply it.
- **Safety target** `number.mpc_heating_battery_safety` (%) or **backup hours**
  `number.mpc_heating_battery_backup_hours` (>0: that many hours of the house's p90 use) — raised
  on a storm warning and before a cold snap, from *Anticipation time* (`number.mpc_heating_anticipation_hours`)
  before the cold comes until it is over. A night that is as cold as the night before is no cold snap. With
  *Anticipate a cold snap* off the battery keeps nothing extra for it.
- **Reserves**: `number.mpc_heating_battery_reserve_ev` and `..._reserve_flex` (kWh) kept until the EV
  charges / flexible loads run.
- Every hour gets a **reason** ("charge: 0.28 €/kWh now, up to 0.49 later"). The plan is published as
  `battery` on `sensor.mpc_heating_plan` / `sensor.mpc_heating_status` (`next` actions, `today`'s
  money, `backup_hours_now`, the trade-off points).
- **Joint planning**: while *Battery control* is on, the heat plan uses the battery's marginal price
  per hour (`heat_price_h`). Solar surplus the battery is storing is charged to the heat plan at what
  the battery would make of it, so buffer/hot water/floor only take surplus when that is worth more.
- **Savings ledger** (`savings` on the plan sensor): per day / week / month — heating (plan vs normal),
  battery (measured) and car (vs charging at once). Shown on the dashboard overview.

### AC inverter limits and efficiency (moprecont ≥ 1.15)

`max_w` and `max_discharge_w` are **AC limits at the inverter**, not DC power inside the battery.
`eta` is the one-way **AC/DC efficiency per direction**. While charging, HeatMind converts AC grid
power to stored DC energy with `eta`; while discharging, it converts stored DC energy back to AC
output with the same efficiency. Temperature derating and taper still apply on top of these limits.

Example with 5000 W and `eta = 0.95`, before taper/derating: charging draws at most 5000 W AC and
stores at most 4750 W DC; discharging can deliver 5000 W AC by removing about 5263 W DC from the
battery. Limits below one 0.1 kWh planning step may produce zero power instead of being rounded up.
Moprecont 1.18 also vectorises this optimisation; that is intended to preserve plan choices and ties.

### The house's own use (≥ 1.39)

The plan needs the house's electric use per hour. The heat pump, hot water and the car are planned
separately; the rest (lights, cooking, appliances) is measured: house = grid meter (import − export)
− battery (+ = charging) + own solar, minus the heat pump and the car. HeatMind learns it per hour of
the day and uses that profile instead of the fixed 400 W once every hour has a few samples (about a
day). The measured house use also starts each 15-minute re-plan. Needs the grid meter (Energy
section) and the battery's measured power; `house_power` overrides the sum when you have a house
meter. The profile shows as `house_load` in the status sensor.

Since 1.40 the same rest is a sensor, `sensor.mpc_heating_house_rest_power` (W). Use it as
*Internal gains* (Energy section) when you have no better measurement of the appliances inside the
heated rooms: it is what the house uses apart from the heat pump, the car and the battery, so it
never jumps with a battery or car charging. Its history starts when you install 1.40; the fits use
the days that have it.

### Where the power goes (≥ 1.40)

The dashboard's overview has a *Power now* card and the Electric tab a Sankey from the sources (grid,
solar, battery) to the uses (rest of the house, heat pump, car, battery, export), now or today in
kWh. A net meter only shows the balance, so each source is shown feeding every use in proportion.
Below it: the last 48 h per quarter-hour, with the power the battery plan asked for against what
the battery did, and the charge the hourly plan expected against the measured charge.

### What each use paid (≥ 1.57)

Below the Sankey, and with the check *Electricity bought at …× the average price* on the Health tab, a table compares what
the heat pump, the car, the household and all of them together paid with the average price of the last 24 or 48 hours:

| Column | What it says |
|---|---|
| **against average** | what one bought kWh cost, divided by the average price. Below 1× is cheaper than average |
| **without battery and sun** | the same if everything had come straight from the grid: only *when* it was used counts |
| **paid per kWh** | the price of a bought kWh |

Electricity from the battery costs what you paid when it was charged, with the losses added. What was in the battery before the
last 48 hours counts at the average price. Own solar power is not bought, so it stays out of the price. You need a grid meter
(`grid_power`); without one the check only looks at the heat pump, at the price of the hour it ran.

## How the battery takes commands — the three drivers (≥ 1.37/1.38)

HeatMind plans the battery as a **power per step**. The option *How the battery takes commands*
(`driver`: auto / power / slots / reserve) picks the shape your inverter understands. `auto` derives
it from the fields you filled in.

| Driver | Brands | HeatMind writes |
|---|---|---|
| **power** | Victron, Huawei, SMA, Sungrow, GoodWe, SolarEdge, Solax, Alpha ESS, Sigenergy, Marstek | the step's power (W), every cycle |
| **slots** | Deye, Sunsynk, Growatt, Fox ESS, older Solis | **all slots of the next 24 h** (start times, target charge, discharge limit, grid-charge option) — the battery keeps following the plan even when Home Assistant is down. Slots 2..N are found by replacing the `1` in slot 1's entity ids |
| **reserve** | Tesla Powerwall, Enphase | the backup reserve %: up to the plan's target to charge/hold, down to the floor to discharge |

Slot drivers: fill in slot 1's start time (`tou_time`), target charge (`tou_soc`), charge option
(`tou_charge`) and power (= discharge limit); with `tou_count` (default 6) HeatMind plans that many
slots. Without a start time, slot 1 alone is driven and must span the whole day. Only changed values
are written; while *Battery control* is off the slots show as a dry run. With the optional
`peak_shaving` switch configured, HeatMind turns Grid Peak Shaving **off during a sell step** and **back
on otherwise**; Deye can otherwise block the scheduled export. See the Setup guide for a full
Deye/Solarman entity mapping.

## Safety rails and realism

- **No direction flip within 10 min**; the measured power (`actual`) is checked against the setpoint —
  after 3 misses *Battery control* switches **off** with a notification (`battery_follow` /
  `battery_disabled` rails and an incident).
- **Main fuse** (`main_fuse_a` × `main_phases` × volt): battery and EV charging stay under 95 % of the
  house connection, measured every cycle (live clamp, ≥ 1.35).
- **Forecast margin** (`margin`, 0..1): extra floor for the next 3 h of forecast uncertainty.
- **Export cap at negative sell prices** (`export_limit` entity + its own switch, ≥ 1.35): the
  inverter's export limit is capped while the sell price is negative and restored afterwards.
- **Export cap entity:** `switch.mpc_heating_export_cap`. Off (default): HeatMind only shows when it would cap.
  For a number, fill in both values (capped and normal), otherwise the normal value cannot be put back.
- **Prices with a forecast** (≥ 1.47): `sensor.mpc_heating_buy_price_forecast` and
  `sensor.mpc_heating_sell_price_forecast` show the prices this plan uses, 7 days ahead, for HAEO or your
  own cards. See [Entities](Entities.md#prices-for-other-integrations--147).
- Power **tapers** near full/empty (`taper_pct`) and when the battery is cold (`temp`); efficiency and
  usable capacity are **learned** from the measured power.

## Backup mode (power cut)

A `grid_status` entity that reads as down (`grid_down_state`) puts HeatMind in **backup mode**: rooms
to `backup_setpoint` (default 18 °C), boiler at its minimum, nothing written to the battery, hours of
backup left shown. `backup_shed` switches are turned off during the cut and back on after. A "down"
reading while the grid meter still imports ≥ `grid_doubt_w` (150 W) is **not** treated as a power cut
(≥ 1.34) — an inverter in island mode no longer drops the rooms. See [Incidents](Incidents.md) for
how incidents and notifications work.

## EV smart charging (≥ 1.34)

With a charger-current entity configured (Devices → Electric car), HeatMind sets the **wallbox
current itself**:

- `switch.mpc_heating_ev_control` — off (default) = the plan is shown but never written (shadow).
- `select.mpc_heating_ev_mode` — cheapest / solar first / now / off.
- `time.mpc_heating_ev_ready` + `switch.mpc_heating_ev_day_<weekday>` — ready-by time on the chosen
  days: charging finishes in the cheapest quarters, solar surplus first; at once below a minimum,
  opportunistic top-ups below `number.mpc_heating_ev_cheap_price`, never above the car's own limit.
- `number.mpc_heating_ev_target` / `number.mpc_heating_ev_min` — target % and minimum.
- The charging speed is **learned** from the charger's power and the car's charge level. Switching
  control off hands the current back to the maximum. *Charge now* starts at once (up to 1.47 it waited for
  the next quarter of an hour). The 36 h charge plan shows on the Electric goals
  tab of the dashboard (works without a battery too).

## Control entities (summary)

`switch.mpc_heating_battery_control`, `number.mpc_heating_battery_trading`,
`select.mpc_heating_battery_mode`, `number.mpc_heating_battery_safety`,
`number.mpc_heating_battery_backup_hours`, `number.mpc_heating_battery_reserve_ev`,
`number.mpc_heating_battery_reserve_flex`, and the EV entities listed above. Full list with defaults:
[Entities](Entities.md).
