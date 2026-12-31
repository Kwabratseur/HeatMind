# How it works

This page explains the whole system: the thermal model, the 15-minute cycle, how the model is
fitted and validated, what the optimiser minimises, and the safety layers around it.

![Measure, learn, plan, act](https://raw.githubusercontent.com/Kwabratseur/HeatMind/release/docs/images/how-it-works.png)

![The learned RC network with live heat flows](https://raw.githubusercontent.com/Kwabratseur/HeatMind/release/docs/images/rc-network-flow.gif)

## The quarter cycle

Every 15 minutes the coordinator cycle (`engine.py`) runs:

1. **Kalman update** of the RC model (temperatures + per-zone heat disturbance) → offset-free predictions.
2. **Baseline**: what the user wants — setpoints from last week at the same time (or a recent manual change).
3. **Optimise a 36 h plan**: common setpoint shift (pre-heat / coast / night setback), supply setpoint,
   fan level and blind position, against one cost in euro whose weights come from the chosen profile.
4. **Write or log**: `switch.mpc_heating_active` on → the first step goes to the thermostats and the
   heat pump; off → shadow mode, the plan is computed and shown but nothing is written.
5. **Track prediction errors**; refit nightly (and at most once a day extra if errors stay large).
6. **Publish**: `mpc.json` for the dashboard and `sensor.mpc_*` entities.

Long jobs (fit, profile comparison, 7-day outlook) run in their own threads, so a cycle stays a few
seconds. A manual setpoint change is an override: that zone is left alone for 3 hours.

![Quarter cycle](../flowcharts/03_kwartiercyclus.svg)

![Fit](../flowcharts/04_fit.svg)

![Optimiser](../flowcharts/05_optimaliseren.svg)

## The thermal model (mpc_core.py)

Every room is a node with a heat capacity; every floor has a mass node. Edges are conductances to
outside, to the attic (or roof), to the crawl space, and between rooms. Step size 15 minutes,
discretised exactly (matrix exponential). `mpc_core` is pure numpy, no Home Assistant code, so it
is testable offline.

Which rooms exist, on which floor, who is whose neighbour, and whether there is an attic comes from
the config-flow rooms/house steps (see [House & rooms](House-description.md)). Two kinds of rooms:

- **Controlled** (index 0…NC−1): thermostat + emitter. MPC chooses the setpoint; the heat comes from
  the delivery model below.
- **Uncontrolled** (index NC…NZ−1): only a temperature sensor. Same equation, no emitter
  (`Q_rad = 0`). It is predicted from its neighbours, outside, sun and internal gains, and that
  prediction feeds back into the heat exchange with controlled rooms. Its sensor joins the fit and
  the Kalman filter, so the whole floor estimate improves. Comfort, setpoints and the safety net
  concern controlled rooms only.

```
C_z dT_z/dt = k_env·H_z (T_o − T_z) + Hm (T_m − T_z) + Σ K (T_j − T_z) + Σ Kv (T_j' − T_z)
              + Hc (T_att − T_z) + q_z                                (T_att = attic, or T_o)
C_m dT_m/dt = Σ Hm (T_z − T_m) + H_floor (T_o − T_m) + H_slab (T_m' − T_m)
q_z         = Q_rad + ρc·Qv·(T_o − T_z)/NZ + g·S·F_sun + kI·share·I + b + d_z
```

Fitted parameters (from the config-flow house start values + the fit): `Cz` air+inventory capacity per room,
`Cm` mass per floor, `Hm` air↔mass, `k_env` calibration of the stated U·A, `H_floor` ground,
`Hc` to attic/roof, `H_slab` mass↔mass, `K` between rooms on a floor, `Kv` between floors, `g` solar
share per room, `kI` internal-gain factor, `b` constant extra heat per room.
![RC network](../flowcharts/10_rc_netwerk.svg)

### Heat delivery

```
T_water = c0 + c1·supply_setpoint + c2·T_o        (heating curve as realised, fitted, c2 ≤ 0)
Q_max   = UA_z · max(0, T_water − T_z)             (emitter capacity per zone, fitted in closed loop)
thermostat: heat to hold T_z at setpoint − offset, clipped to [0, Q_max]   (offset learned per zone)
passive:    Q_p = UA_p · max(0, T_water − T_z) while the heating water flows   (uncontrolled rooms with
            "radiator without thermostat"; UA_p fitted in closed loop like UA)
P_el    = (Σ Q + buffer/pipe loss) / COP + P_standby,   COP = η·(T_w + 273.15)/(T_w − T_o + lift)
```

### Other heat sources

`moprecont.sources` is the one place that knows the difference between a heat pump, a gas boiler, district heating and an
electric boiler. The heat into the house comes from the best thing that is measured, in this order: delivered heat, the
meter × efficiency (or electric power × COP), the burner level × the largest output, burner on/off, and else the
thermostats that ask for heat. The fit, the live balance, the filter and the pages use the same order, so they always
speak of the same heat. Everything but a heat pump has COP 1 in the plan; fuel is priced per kWh of heat over its efficiency.
What electricity it uses goes through the electric plan, so that own solar counts. See [Heat sources](Heat-sources.md).

### State estimation

A Kalman filter estimates temperatures, mass, and per zone a heat disturbance `d` (W), so
predictions are offset-free. Each step it is told the heat it can know about — radiator heat per
calling zone (UA · (T_water − T_z)), passive radiators while the water flows, sun, internal gains and
ventilation — so `d` only holds what the model really misses. A room without a sensor is estimated
from its neighbours; its `d` stays 0 (it cannot be observed). In the forecast 80 % of the 24 h mean of `d` persists; only the
deviation from it decays (τ = 6 h).

### Tap water (boiler first)

The heat pump prioritises the boiler: when it drops a few degrees below its setpoint, space
heating stops. No reliable signal exists for this, so `dhw_series` recognises it per 5 minutes from
two features (one is enough): boiler temperature rising faster than 5 °C/h, or the outlet running
more than 8 K above the heating setpoint with the compressor on. The quarter-hour average is the
DHW fraction, used in three places: measurement/fit (heat pump power counts only (1−fraction) as
space heating), prediction (`dhw_availability` reserves the usual boiler runs, so MPC knows when it
cannot heat and pre-heats around it), and resident status text.

## Fitting and validation (nightly, engine + moprecont core)

The building model is fitted on the 24 h free-run error with measured heat as input
(Levenberg–Marquardt with priors and ±3σ bounds, anchored to the measured heat-loss coefficient).
Because the measured heat is the input, MPC's own steering does not bias the estimate as in classic
closed-loop identification. Also learned: the fan curve, the master-thermostat release curve
(logistic fit of the release against setpoint − own temperature; MPC then keeps the master at least
at own temperature + x90 + 0.2 K), the per-zone thermostat switching offset, and the CO2 source
strength.

A fit is only **accepted** when it predicts the last 2 days clearly better: at least 5 % lower
open-loop validation error, or at least 10 % better closed-loop while the open loop is at most
10 % worse. Noise in a 2-day validation is a few percent, so 0.49 vs 0.51 K is not a real
improvement. The previous model is kept and can be restored with one button. Directly measured
values (thermostat offsets, solar ratio) update even when a fit is rejected. Every attempt is
stored and shown on Health with the reason it was or was not accepted.

### Learning

Under normal operation the data are poorly exciting: the same setpoints every day, a supply
setpoint that hardly moves, a master thermostat always far above its own temperature. Identification
needs inputs that vary independently, so the integration has **two learning modes** (`learn.py`,
a port of the AppDaemon learning module):

- a **session** — `mpc_heating.learn_on` with 0.5–14 days (the dashboard's *Start leermodus*
  button; `mpc_heating.learn_off` stops early): full amplitude, only while MPC is active and always
  inside the comfort band. Supply setpoint −4/0/+4 K per 2 h block (heating curve, emitter capacity,
  COP), zone setpoints −0.4/0/+0.4 K each on their own 2–4 h rhythm (capacities, couplings), master
  offset 0.3–1.5 K per block until the release curve is learned, and a "thermostat probe" that parks
  zones with too few switching quarters near their own temperature in quiet hours so the switching
  point can be learned. At the end a refit runs automatically.
- **auto-learning** — `switch.mpc_heating_leermodus_auto` (default on): the same pattern at low
  amplitude (`number.mpc_heating_leermodus_schaal`, default 0.25×), continuously while MPC steers,
  until the daily budget (`number.mpc_heating_leermodus_budget`, default € 0.15) is spent.

What changes the amplitude:

- **price** — auto-learning scales each step by the rank of its price in the horizon (1.6× the
  cheapest, 0.2× the dearest, 1.6× at a negative price);
- **uncertainty** — after each fit, posterior ÷ prior spread per parameter group (1 = the data told
  nothing). Each channel gets a weight from the groups it informs: supply ← mass and heat path,
  setpoints ← room capacities and couplings, slow ← mass and envelope; a learned channel keeps 15 %;
- **slow channel** — −0.3/0/+0.3 K per zone, one level per day, for the heavy mass (time constants of
  days) that 2–4 h blocks hardly reach;
- **night** — thermostat probes and the master sweep run in auto mode too, between 01:00 and 06:00;
- **boost** — ×1.5 when 2 days were logged but the applied setpoint variation stayed under 0.03 K;
- zones with a manual override, without a reading, or put back on normal by the safety net are left
  alone.

Every quarter is logged for 7 days (planned and applied variation, result, cost); the Learning tab
draws it as one timeline with the fits.

The fit down-weights (×0.3) the quarters where the internal-gains sensor was above its cap and the
2 h after: the true input is unknown there.

Every variation is simulated first: if it would cost comfort (more than 0.5 K·h below the band over
36 h, or 0.25 K·h "too warm") it is halved, then reduced to setpoints only, then skipped. The extra
electricity is counted and shown as the price of learning. The learned results (master release curve
x90, per-zone thermostat offsets, solar ratio, fan curve) are shown on the Health tab and in
`mpc.json` (`learning`).
![Learning mode](../flowcharts/07_leermodus.svg)

### Which way a room looks (≥ 1.57)

**A trial: it watches and steers nothing.** Now every room gets the sun in the shape of the solar panels, times one learned factor
`g`. But a room with its window on the east warms up in the morning, when panels on the south do little yet. So HeatMind tries for
every room 49 planes (facing and tilt), and learns which one explains the measured temperatures best. The sun on each plane
comes from [surface-solar-load-statistics](https://github.com/Kwabratseur/Surface_Solar_Load_Statistics).

Once a day it takes the days that are complete. It first predicts such a day and only then learns from it, so the score is always about days it
had not seen. The debug report (Health tab → *Copy debug report*) has a line per room under *Sun per room*:

| In the line | Meaning |
|---|---|
| **looks SW (225°), tilt 90°** | the plane that fits best; 90° is upright. Curtains, shade and open doors are in it, so it can differ from the drawing |
| **sure** | how much the good planes agree; in winter this stays low |
| **error** | how far a day ahead was off: with what HeatMind uses *now*, *without sun*, *like the panels*, and *like this* plane |
| **learning / better / same / worse** | the verdict, from 30 judged days with at least 12 sunny ones |

It needs the power of your solar panels or of Solcast (*PV forecast sensor* in the energy settings). The facing and size of the panels come from the
Solcast sensors; without them HeatMind takes one roof towards the equator. Days with the blind of a room down do not count for that room.

## Water meter (optional, `water.py`)

A whole-house meter on the cold inlet, cumulative (m³, L) or flow (L/min, m³/h), detected from the
unit. Consecutive quarters with flow form a draw; the tank drop within 15 min of it gives the hot
litres: `V_hot ≈ V_tank · ΔT_tank / (T_tank − T_cold)`, capped at the draw. Hot litres × ρc × (T_tank −
T_cold) plus the tank's standing loss is the heat to put back; divided by the heat pump's electricity
while it loads the tank this is the measured hot-water COP (kept only between 0.8 and 6). Leaks:
flow in every quarter for 2 h (continuous) or a non-zero quietest night hour (02–05) on 3 nights
(drip). A leak gives an event, a notification and the repair `water_leak`.

## The optimiser

One total amount in euro is minimised. Every weight says what something is worth to you; a profile
is a set of weights.

| Term | Measure | Weight |
|---|---|---|
| Energy | kWh × effective price (heat pump + fan) | the currency |
| Comfort | K²·h below the band (`w_under`), above the ATG limit (`w_over`); K·h below your setpoint inside the band (`w_track`); K·h more than `warm_k` above your preference (`w_warm`) | € per K²·h / K·h |
| Air | ppm·h above the CO2 target (`w_iaq`), quadratic above the maximum | € per 100 ppm·h |
| Quiet | heat-pump starts (`w_cycle`); changes of setpoint, supply, fan, blinds | € per start / change |
| End value | heat left in the building at horizon end, at 70 % of its later cost | € |

Decisions per 2 h block: common setpoint shift, supply setpoint, fan level and blind position, plus
per zone one fixed extra offset over the whole horizon. Coordinate descent with global steps first;
a trial change in block b is re-simulated only from that block on. One optimisation takes about a
second. Every hour all profiles are computed for the comparison on the Goals tab.

### Comfort band

Per zone and quarter: preference (see below), lower bound = preference − band, but a room you keep
warm never drops below the ATG lower limit (NEN-EN 16798-1, from the running mean outdoor
temperature); upper bound = the ATG limit of your comfort class. In the night window the lower bound
drops to the night bound. A setpoint is at most `raise_max` above normal, and in quarters with more
than 1000 W expected sun on the windows not at all: the ATG upper limit (~25 °C in winter) is
allowed but not something to heat towards.

### Preference

The preference is what everything is built around. Per room, in order: a manual change still
running; a fixed preference (`number.mpc_heating_voorkeur_<zone>`, 0 = unused); the week pattern. The
house-wide shift `number.mpc_heating_offset` (−2…+2 K) adds to 2 and 3. The week pattern is
what applied last week in the same quarter, logged separately (`sp_pat`) without manual changes, so
a one-time change does not return next week. In shadow mode the thermostats' own setpoints are the
pattern: MPC learns your schedule before it takes over. A manual change (only changes with an HA
user in the context count) runs until the next change in the pattern, at least 1 h, at most 12 h,
never past the start of the night window. MPC's own writes do not count as manual.
![Preference](../flowcharts/11_voorkeur.svg)

## Trust and safety (graded authority in the engine)

MPC does not stop because one zone or one prediction goes wrong. Every zone gets an authority
between 0 and 1 from its own 1 h prediction error (last 48 h): 1 up to 0.4 K, falling to 0 at 1.0 K.
A zone that got too cold while MPC gave it less heat than normal, or whose authority reached 0,
returns to its normal setpoint for `zone_hold_hours` (2 h); the other zones continue. An overall
factor `g` comes from the 6 h validation error. The applied plan is

```
setpoint = normal + g · alpha_z · (MPC − normal)   per zone
```

and the blended plan is simulated again, so logged predictions match what is really sent.
![Trust](../flowcharts/06_vertrouwen.svg)

A **full fallback** (MPC writes nothing, normal schedule back) is left for real trouble only: no
fitted model, validation error above 1.5 K, the mean 1 h error above 1.5 K for 3 cycles in a row, or
more than half the zones held.

### No surprises for residents

Next to "too cold" MPC also guards "unexpectedly warm":

- a **ceiling** on setpoints (`raise_max`), and no raising into expected sun;
- a **cost term** `w_warm` for degree-hours above preference + `warm_k`, including leakage heat to
  rooms that did not ask for heat;
- a **veto on the master release**, independent of the model: no release when the house averages
  more than 0.5 K above preference, a room is more than 0.5 K above preference + 1 K, or the coming
  hour has more than 1500 W of expected sun on the windows while the house is not cold. A room more
  than 0.5 K below its lower bound lifts the veto. The reason is shown on the master card and in the log.

## Measuring what it saves

A calculated saving compares with a simulation. To measure it, let the house run a few days as it would without
HeatMind, on days that chance has picked, and compare those with the other days.

While `switch.mpc_heating_usual_control` is on:

- every room gets its normal setpoint, with the night, away and presence settings you use;
- the water follows the weather curve, not the lowest supply temperature;
- there is no pre-heating, no shifting to cheap hours and no learning variation;
- hot water, battery, car, ventilation boost and cooling work as always.

Draw the days beforehand and set them with the action `mpc_heating.usual_days`. The switch then turns on at the start
of such a day and off after the last one. You can turn it off at any moment; that block then stays off.

Two limits always hold, also when you turn the switch on yourself: at most 6 days per calendar month, and HeatMind takes
over again when a room is more than 1 K below its normal setpoint for 3 hours. You get a notification when that happens.

Compare the electricity of the heat pump per day after correcting for the outdoor temperature, and look at the room
temperatures as well: a colder house is no saving.

## Ventilation, blinds, sun (actuator layer in the engine)

**Sun on the windows**: predicted solar gain comes from the Solcast PV forecast times an
hour-of-day ratio (`sol_ratio_h`): windows and panels face the sun differently. The nightly fit
uses the whole week; every cycle compares measured solar gain with the expectation and lets that
factor (0.3–3) decay with τ = 2 h.

**Ventilation**: a CO2 balance of the house (one well-mixed space, the exhaust air):
`V·dC/dt = E − (Qv + infiltration)(C − 420)`. Ventilation loss counts fully (exhaust without
recirculation). Summer night ventilation is not a separate rule: when overheating threatens and it
is cooler outside, "fan high" simply wins the trade-off.

**Blinds**: closed at night for privacy; on a cold day fully open all day (sun on the windows is
always a gain with good planning, and interior blinds insulate barely); on a warm day (expected
maximum above 15 °C) the optimiser chooses a level (0/25/50/75/100) during the day. A movement
costs a little (0.05 €) and is at most once per hour during the day.

**Fast guards** outside the optimiser always win: CO2 above the guard limit, bathroom humidity, and
anything a person or automation changed by hand.
![Ventilation and blinds](../flowcharts/08_ventilatie_zonwering.svg)

## 7-day outlook, prices, boiler (`ensemble.py` / `outlook.py` / price predictor)

The optimiser plans 36 h; beyond that decisions matter little but the energy does (battery, EV,
grid planning). So once an hour the model runs 7 days ahead: the MPC plan for the first 36 h, the
normal schedule after that. The uncertainty band comes from an ensemble (default 40 members) with
correlated outdoor-temperature error growing with lead time, sun p10–p90, internal gains ±15 %, and
the Kalman disturbance at its posterior spread. The band is **calibrated on reality**: every day
the forecast daily kWh per lead (1–7 days) is compared with the measured space-heating kWh, and the
band per lead is widened or narrowed until the stated p10–p90 matches the real errors.
In HACS the same data is published in `mpc.json` under `outlook` (per day p10/p50/p90 + costs,
hourly bands). The outlook also prices load, EV charge windows, a greedy 7-day battery plan,
per-profile week simulations, island autonomy per start day, and comfort alerts.
![Outlook](../flowcharts/09_vooruitblik.svg)

**Price predictor**: day-ahead prices are known until the end of today (tomorrow after ~13:00).
Beyond that a ridge regression predicts the all-in price from what is forecast further ahead:

```
price ≈ hour-of-day profile (weekday / weekend) + a·wind + b·wind² + c·sun + d·T_out
```

trained on the last 21 days of hourly data, refitted nightly. More wind → lower price; own PV as a
proxy for national solar (the midday dip); colder → more demand. Where an input is missing the
training mean is used, so that day falls back on the hour profile. The prediction is shifted to the
marginal price with the mean difference over the last known 24 h. Health shows R² and the learned
effects.

**Boiler setpoint**: the boiler loads as soon as it sits about 1 K (learned) below its setpoint,
and the heat pump then does not heat the house — so the boiler setpoint decides *when* DHW is
made. MPC chooses it from the rank of the current price against the coming 24 h (known prices,
then the predictor): <15 % cheaper hours ahead → 60 °C, <35 % → 55 °C, <65 % → 50 %, <85 % →
47 °C, else 45 °C; at ≤ 0.05 €/kWh always maximum. The advice is always published
(`future.dhw_sp` in `mpc.json`); written to the heat pump only when
`switch.mpc_heating_boiler_actief` is on and MPC is steering, at most once per hour.

## Summer cooling (extras block `cooling`)

Three layers, all veto-first:

- **Season switch** — robust summer/winter detection: the EN 16798-1 running mean of the daily
  mean outdoor temperature with hysteresis (summer on at `summer_trm_on` = 18 °C, off at
  `summer_trm_off` = 15 °C), a `persist_h` (12 h) confirmation window before either flip, and a
  calendar window (`months`, default May–September). A single warm December day can never
  trigger cooling.
- **Non-condensing only** — the cooling supply temperature follows the indoor dew point plus
  `dew_margin_k` (3 K). No dew-point reading, or a dew point that would push the supply above
  `supply_max` (22 °C, or the maximum of the heat pump's own setting when that is lower), blocks
  cooling completely — and stops it at once while running.
- **When a room is too warm** — a home with cooling has the fixed upper limits of EN 16798-1:
  25.5, 26 or 27 °C for comfort class I, II or III. (The limit that rises with the weather outside,
  28 °C and more in a heatwave, is meant for homes without cooling.) A room asks for cooling from
  `on_k` (0.7 K) below that limit until `off_k` (1.2 K) below it: with class II from 25.3 to 24.8 °C.
- **Valves** — per zone, a zone valve opens by writing the zone setpoint `valve_sp_k` (1.5 K)
  above the room temperature, at most the maximum of the thermostat, with compressor protection
  (min run / min idle / max swaps per day). Cooling is preventive: it keeps rooms under the band
  rather than rescuing an overheated house.
- **By hand** — *Heating mode* (`select.mpc_heating_cv_modus`) on Heat, Cool or Off goes before
  the season. An own helper in the cooling settings (`cv_modus`) works as well: the one of the two
  that is not on Auto counts.

In summer the heating plan is vetoed (no heating setpoints, no supply setpoint); the hand mode
*Verwarmen* does the opposite. Night cooling runs through the fan: in summer the plan may turn
it up above what the CO₂ needs, to `cool_max_pct` (75 %) at most, when the air outside is cooler
than the rooms. In winter the fan only follows the air quality. The blinds stay closed on hot days
once HeatMind has learned how much sun comes in: heat left at the end of the plan has no value in summer.

## Appliance learning (ported; `appliances.py`)

The engine normally splits measured internal gains over the zones with fixed shares. Appliance
learning makes that attribution measurable: per appliance and per zone it computes the room's excess
temperature (vs the house mean) with the appliance on vs off (Welch t-statistic, night window
23:00–07:00 preferred) and the correlation between appliance power and the room's temperature
change. A pair becomes a **proposal** only at |contrast| ≥ 0.25 K, |t| ≥ 3 with enough samples —
and is applied only after you accept it, because correlation is not attribution (a desk lamp
"correlates" with the bedroom via the sun). Accepted pairs make per-zone electric gains measurable,
which the engine then credits to the right room. The same scan also learns the **fan bands** (which
ventilation level actually cools which room at night). Progress and decisions are published in
`sensor.mpc_appliance_correlations` / `sensor.mpc_appliance_links` and on the dashboard's learning
tab; commands go over the HA event `mpc_corr` (`scan` / `accept` / `reject` / `reset`), or the
*Huisscan* button (`mpc_heating.discover_house`). Logs: `appliances.jsonl` (~30 days).

## Packaging: the HACS integration (`custom_components/mpc_heating`)

Same core, native packaging: `config_flow`/`options_flow` wizard (name → rooms → house →
sensors → advanced → extras), a `DataUpdateCoordinator` (15 min), `engine.py` (live states →
forecast inputs → vendored core in `core/`), `sensor.py`/`switch.py`/`number.py`/… for the
`mpc_heating.*` entities incl. the marker switch `switch.mpc_heating_active`, and services
`mpc_heating.refresh` / `fit_now` / `presence_control` / `import_appdaemon_config`. The legacy
AppDaemon line is retired (2026-12-03) — see [HACS integration](HACS-integration.md).
