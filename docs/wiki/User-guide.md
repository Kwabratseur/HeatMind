# User guide

The deep manual for daily use. The live pages are the dashboard cards from the companion repo
[Kwabratseur/heatmind-dashboard](https://github.com/Kwabratseur/heatmind-dashboard)
(`custom:heatmind-page`, `page: mpc` / `page: house` / `page: diorama`).

> New here? Click the **question mark** at the top of a page: a tour of about two minutes points at the
> real controls, a list of questions takes you to the answers, and **Explain every field** tells you what
> anything you point at is. See [the guided tour](Diorama.md#start-with-the-tour) and [Explain every field](Diorama.md#explain-every-field).

## Native entities (HACS integration)

The integration ([HACS integration](HACS-integration.md)) exposes:

- `switch.mpc_heating_active` — marker switch: **on** = MPC steers (writes setpoints/supply/fan/
  blinds/boiler), **off** (default, restored after restart) = shadow mode: plan is computed and
  shown but nothing is written.
- `sensor.mpc_heating_status` — the 15-minute diagnostic snapshot (zones, sensors, rooms, health,
  level, marker state) as attributes; render it in any Lovelace card.
- Services `mpc_heating.refresh` (force a new plan cycle), `mpc_heating.fit_now` (fit the model
  now), `mpc_heating.presence_control`. Call them from Developer tools → Actions or an automation.
- Control entities under the `mpc_heating` device (see
  [Entities](Entities.md)).

## Three pages, one product

The **house page** (Huis, the generated cross-section + Sankey) and the **controls page**
(Regelstrategie, `mpc.html`) are one product, both served by the dashboard repo as
`custom:heatmind-page` cards. Both carry the same control bar at the top, with the same state and
a button to the other page. **[Diorama](Diorama.md)** is the third page: the same data and controls
around a 3D model of your house.

## The control bar

The bar contains only what a resident wants to set:

- **Why the heat pump is on/off** — one plain sentence on `sensor.mpc_heating_status`. For
  example: "blocked by sun" or "making hot water".
- **Smart control** (`switch.mpc_heating_active`) — the master switch. Off = shadow mode: MPC
  computes and shows the plan but writes nothing.
- **Warmer / Cooler** — the house-wide shift (`number.mpc_heating_offset`, −2…+2 K).
- **Mode** — the profile select (`select.mpc_heating_profiel`): Comfort, Balans, Zuinig, …
- **Night cooler** (`switch.mpc_heating_nachtverlaging` + the night window times).
- **Visitors** (`number.mpc_heating_bezoekers`) — extra internal gains, so the house stays
  comfortable with more people.
- **Per room** — opens the current temperature and preference per room: − and + to change it,
  whether the room follows the week pattern or has a fixed preference, and a running manual change
  with the "Back to preference" button.

Rapid clicks accumulate: 350 ms after the last click a single `input_number.set_value` goes to HA,
and the engine re-plans 4 s after the last change (debounced), not on every click. The dot colour:
orange = heat pump released, green = blocked (by sun, for example). Everything except Smart control
and Visitors only shows when MPC is on.

## Manual changes and preferences

Per room, in order, the preference is:

1. a manual change still running;
2. a fixed preference (`number.mpc_heating_voorkeur_<zone>`, 0 = unused);
3. the week pattern — what applied last week in the same quarter, logged without manual changes or
   fixed values, so a one-time change does not return next week.

In shadow mode the thermostats' own setpoints are the pattern: MPC learns your schedule before it
takes over. A manual change (only changes with an HA **user** in the context count: dashboard, app,
home page — not automations, not reloads, not MPC's own writes) runs until the next change in the
pattern, at least 1 h, at most 12 h, and never past the start of the night window. When a non-user
change jumps a setpoint, MPC immediately puts its own value back. "Back to preference" sends
`clear_override`.

## The tabs (controls page)

| Tab | Contents |
|---|---|
| **All controls** | every control loop in one overview: measured, set, planned; authority per zone; the boiler (DHW) card |
| **Goals** | profile, air quality, comfort class, night, ventilation/blinds switches, sliders for "Custom", the profile comparison and the cost breakdown |
| **7 days** | daily energy with band, hourly power, outdoor temperature, sun, temperature per zone, band calibration |
| **Per zone in detail** | temperature with comfort band, supply, power, COP, ventilation, CO2, blinds, price |
| **RC network** | fitted conductances and heat flows, zoomable; performance bands per construction period |
| **Health** | level, buttons (fit, previous model, learning mode), participating settings, learned behaviour, checks, report |

Adjusting works inside the HA dashboard; outside it you see the values only.

### All controls

One row per controlled zone: the measured temperature, the setpoint now, the planned setpoint, and
the authority (how far MPC may move this zone, see [How it works](How-it-works.md)). The **boiler card**
shows the measured boiler temperature and its setpoint (logged per quarter as `tank`/`tank_sp`),
the planned setpoint for the next 24 h (`dhw_sp` from the DHW plan), the advice with its reason, how
often the boiler loaded in the shown period, and the old formula for comparison.

The fifth KPI at the top is **cycling**: hourly, in the background, compressor starts per day over
the last week are counted from raw frequency-state changes (a start is a transition from ≤5 to >5 Hz;
a short run lasts under 10 minutes). Days with ≥80 % MPC time are compared with days ≤20 %: the
difference is what MPC's "quiet" weight really achieved. A warning appears above 24 starts per day
or more than 7 short runs per week.

### Goals

The **profile** (Comfort, Balans, Zuinig, or Custom) sets the weights of one euro-cost: energy,
comfort, air, quiet, end value. The comparison at the bottom recomputes the current quarter for
every profile hourly, so you can see what each profile would do (including starts). "Custom" takes
the weights from the sliders.

**Anticipation** (four switches, all on by default): *pre-heat* stores heat ahead of a cold or
expensive spell, *pre-cool* cools ahead of a heatwave in cheap hours, and the two *anticipate*
switches let the controller react to a cold snap or heatwave in the 7-day forecast. Off = only react
at the moment itself. The slider **How far ahead** (`number.mpc_heating_anticipation_hours`, 0–120 h)
says how many hours before it comes that starts: with 24 the house does not pre-heat for cold that is
three days away, and the battery keeps extra charge for it only in the last day before. The plan itself
always looks at least 36 hours ahead, so below 36 the heating reacts only to what that plan sees. The page says
which cold is coming and from when the battery keeps something back. **Solar surplus**: *Automatic* uses your own solar power when exporting pays
less, *Use it yourself* always first, *Grid price* plans as if there were no sun; the surplus per day
(own use, battery, export) is under **7 days** and in the outlook card.

### Electric goals (home battery)

Since 1.32 the heat plan and the battery plan work together: the heat pump sees the battery's
marginal price per hour, so it pre-heats when energy is cheap counting the battery (e.g. on solar at
noon, keeping the battery for the evening). The battery's next 12 hours are re-planned every 15
minutes from the measured charge, use and solar. The overview starts with a battery card.


Shown when a battery capacity is configured. **Battery control** off = HeatMind only plans; on = it
writes the current hour's power setpoint, minimum charge and grid-charge switch. **Trading** is a
slider: 0 stores only your own solar, 0.5 also charges cheaply from the grid, 1 also sells back; in
between the hurdle for grid charging or exporting falls gradually (the three chips are presets). The
**safety target** is kept for power cuts; **backup hours** instead keeps that many hours of the house's
use in cold weather (heat, hot water, base load). **Reserves** keep kWh for the car until it charges and
for flexible loads until they run. The page shows what the battery does now and why, what the stored
energy cost and is worth, the 7-day charge with its floor, the plan against the grid, buy and sell
price, the next 24 h of decisions, the cheapest start for washer/dryer/dishwasher, and a
**trade-off chart**: every point is a full plan with another mix of trading and safety; click one to
use it. During a power cut (grid-status entity) the house goes to the backup temperature and the page
shows the hours left. Cards: `custom:heatmind-battery-card`, `custom:heatmind-electric-goals-card`.

### Health

- **Level** and what the next level needs (see [Installation](Installation.md#capability-levels)).
- **Buttons/actions**: *Fit now* (`mpc_heating.fit_now`), *Previous model* (`restore_model`),
  *Start/stop leermodus* (`mpc_heating.learn_on`/`learn_off`, 1/3/7 days), *Huisscan*
  (`discover_house`) for appliance learning.
- **Settings that participate**: which entities were found and are being used.
- **Learned behaviour**: thermostat switching offsets, solar ratio, fan curve, master release curve,
  price predictor R² and effects.
- **Checks**: the diagnosis list, each with what was found and what to do about it.
- **Reports to copy**: *Copy diagnostic report* for help with setting up, *Copy debug report* (≥ 1.56) for an issue. With
  *Anonymise* ticked, rooms and entities get a number in both. See [Reporting a problem](Troubleshooting.md#reporting-a-problem).

## Dynamic tariffs, EV and hot water

- **Variable electricity price:** point the *electricity price* (Configure → Energy) at a sensor that
  gives the **current price per kWh**, ideally with a `forecast` attribute of hourly prices (e.g.
  EnergyZero / Tibber / Nord Pool / HAEO shadow price). The MPC plans against the forecast and
  shifts flexible loads into the cheap hours. A cumulative daily-cost sensor is not suitable.
- **EV charging:** with a charger-current entity in Devices → Electric car (HeatMind ≥ 1.34) HeatMind
  sets the wallbox current itself — see [Battery & EV (level 5)](Battery-and-EV.md#ev-smart-charging--134).
  Without `current`, only a read-only HAEO charge plan is read and the MPC plans around it.
- **Hot water ready on time:** `time.mpc_heating_tapwater_klaar` ("hot water ready by") sets a
  deadline: the tank is heated to its target **by that time**, preloading in the cheapest hours
  before it — e.g. set it to the end of the overnight cheap window so the tank is warm when the
  cheap hours end, not during the expensive peak.
- **Gas boiler, district heating, electric boiler:** Configure → Heating and hot water. The tap water may have a
  source of its own, e.g. an electric tank next to a gas boiler. See [Heat sources](Heat-sources.md).
- **Incidents:** the timeline (power cut, safety net, rejected fits, failed writes, battery not
  following) is on the Health tab and in the dashboard banner, with notifications after an hour —
  see [Incidents & notifications](Incidents.md).
- **Heating extras (≥ 1.36):** lowest supply temperature, felt-comfort slider, comfort-vs-cost and the
  savings ledger — see [Setup guide → Heating extras](Setup-guide.md#heating-extras-heatmind--136).

## Learning — what the integration has

The model refits automatically (nightly and when errors stay large); `mpc_heating.fit_now`
forces one. For parameter separation there are two modes (details in
[How it works](How-it-works.md#learning)):

- **auto-learning** — `switch.mpc_heating_leermodus_auto` (default on): small excitations while MPC
  steers, amplitude `number.mpc_heating_leermodus_schaal`, within the daily budget
  `number.mpc_heating_leermodus_budget`;
- **learning session** — *Start leermodus* on the Health tab (`mpc_heating.learn_on`, 1/3/7 days):
  full-amplitude excitation, refit at the end.

The **Learning tab** shows both on one **learning timeline**: past 7 days and the planned hours,
one row each for price, supply, every room, master offset and thermostat probe. Blue = below the
plan, orange = above, brighter = larger; hatched = planned. The bottom row shows whether the comfort
check let the variation through (green), halved it (yellow) or skipped it (red); each nightly fit is
a vertical line (green accepted, red rejected; hover for the validation error). Next to it: **what
the model already knows** (learned / learning / unknown per part and per thermostat) and the
**applied variation** (quarters, size and cost per day and week, price factor, channel weights).

**Appliance learning** (*Huisscan* / the learning tab): finds which appliance actually warms which
room (and which fan level cools it), shows proposals, and applies them only after you accept them
(`mpc_corr` events; results in `sensor.mpc_appliance_links`).

## The house page

The generated cross-section with the Sankey below it lives in the dashboard repo (see
[Kwabratseur/heatmind-dashboard](https://github.com/Kwabratseur/heatmind-dashboard)). Rooms are
clickable (per-room temperature, preference, history);
the info block top-left summarises the heat balance and the Rc values
(what *Heating water (stored heat)* and *unexplained* mean is under
[Heat that comes from the water](Diorama.md#heat-that-comes-from-the-water)), and the **Plant (from the
config flow)** card lists what is configured: heating and tap-water source, outdoor unit, heat
storage, emitters, cooling, ventilation, blinds, solar/battery and EV. The picture draws only that:
per room its emitters (radiator, convector, underfloor, airco split, fan coil) and blinds, a tank
only with a tank, solar on the roof or a shed with a battery. Something missing or extra there means
a setting to check (Options → House / Rooms / Devices). The house widens with the number of rooms
per floor. The iframe height is fitted
from inside the page (`iframe_fit.js`): the controls page (`data-fit="fill"`) always fills the whole
card — content longer than the screen scrolls *inside* the page, so the card height never jumps —
and the house page takes its natural height on desktop, capped to the screen, and the YAML aspect
ratio on a phone.

## Recommended first weeks

1. **Shadow mode** for at least a few days: watch the 1 h / 6 h prediction error per zone on
   Health and whether the plan looks sensible on All controls.
2. Switch on `switch.mpc_heating_active`, keep the current profile.
3. If you want faster parameter learning, leave auto-learning on
   (`switch.mpc_heating_leermodus_auto`) or start a multi-day learning session on Health.
4. Try the profiles on Goals; check cycling on All controls.
5. Leave the boiler advice writing off (`switch.mpc_heating_boiler_actief`) until you trust the
   price ranking, then switch it on.

## For residents (short version)

- **Too cold?** Use Warmer/Cooler or the room's −/+; the change holds until the next schedule
  change.
- **Heat pump off while it is cold?** Read the sentence in the bar: usually sun on the windows
  (expected) or hot water being made; the house plan anticipated it.
- **No surprises**: MPC never heats above preference + `warm_k`, does not raise into expected sun,
  and gives every zone its normal setpoint back as soon as its own prediction error grows.

## Comparing with HAEO / HAFO (1.33)

If you run HAEO or HAFO next to HeatMind, set the three entities under *Energy → Compare with HAEO / HAFO*. The Electricity page then overlays HAEO's battery-charge plan and HAFO's load forecast on HeatMind's own, and the battery card shows the mean difference in charge (kWh), how often both plan the same direction, and the 24 h load of each. This is read-only: HeatMind controls, HAEO/HAFO are a second opinion. Comparison entities without a `forecast` attribute are flagged on the Health page.
