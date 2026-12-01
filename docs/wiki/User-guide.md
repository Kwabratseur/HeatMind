# User guide

The deep manual for daily use. A rendered example of the generated house overview is
[`www/house/house_section.svg`](https://github.com/Kwabratseur/HeatMind/blob/release/www/house/house_section.svg)
in the repository; the live pages are the dashboards below.

## Native entities (HACS integration)

If you installed the integration ([HACS integration](HACS-integration.md)), you also get:

- `switch.mpc_heating_active` — marker switch: **on** hands control from the AppDaemon line to
  the integration (the AppDaemon engine goes to shadow via `hacs_marker`), **off** hands it
  back. Default off = safe.
- `sensor.mpc_heating_status` — the 15-minute diagnostic snapshot (zones, sensors, rooms, marker
  state) as attributes; render it in any Lovelace card.
- Services `mpc_heating.refresh` (force a new plan cycle) and `mpc_heating.fit_now` (fit the
  model now). Call them from Developer tools → Services or an automation.
- `custom:heatmind-card` via `view_mpc_hacs.yaml` for a native Lovelace view next to the iframes.

## Two pages, one product

The **house page** (Huis, the generated cross-section + Sankey) and the **controls page**
(Regeling, `www/house/mpc.html` embedded in HA) are one product. Both carry the same control bar
at the top (`huis_bediening.js`), with the same state and a button to the other page.

## The control bar

The bar contains only what a resident wants to set:

- **Why the heat pump is on/off** — one plain sentence (the `uitleg` attribute of
  `sensor.mpc_status`, built by `resident_text`). For example: "blocked by sun" or "making hot
  water".
- **Smart control** (`input_boolean.mpc_active`) — the master switch. Off = shadow mode: MPC
  computes and shows the plan but writes nothing.
- **Warmer / Cooler** — the house-wide shift (`input_number.mpc_voorkeur_offset`, −2…+2 K).
- **Mode** — Comfort, Balance, Frugal; the rest under "More…".
- **Night cooler** (`input_boolean.mpc_nachtverlaging`).
- **Visitors** (`input_number.visitors`) — extra internal gains, so the house stays comfortable
  with more people.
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
2. a fixed preference (`input_number.mpc_voorkeur_<zone>`, 0 = unused);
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

### Health

- **Level** and what the next level needs (see [Installation](Installation.md#capability-levels)).
- **Buttons**: *Fit now* (`refit`), *Previous model* (`restore`, again = swap back), *Learning mode*
  on/off (`learn_on` with days 1–14, default 3; `learn_off`, a fit follows automatically).
- **Settings that participate**: which entities were found and are being used.
- **Learned behaviour**: thermostat switching offsets, solar ratio, fan curve, master release curve,
  price predictor R² and effects.
- **Checks and report**: the diagnosis list, each with what was found and what to do about it.

## Learning mode — when and how long

Run the learning mode when the fit cannot separate the parameters (Health shows parameters at
their bounds) or after big changes (new rooms, new radiator). Defaults: 3 days. It only varies
while MPC is active and always inside the comfort band; the extra electricity is counted and shown
as the price of learning. After it finishes, a refit runs automatically and is accepted only when
it validates better (see [How it works](How-it-works.md)).

## The house page

The generated cross-section with the Sankey below it: see
[House render](House-render.md). Rooms are clickable (per-room temperature, preference, history);
the info block top-left summarises the heat balance and the Rc values. The iframe height is fitted
from inside the page (`iframe_fit.js`): the controls page grows with its content (you scroll with
the dashboard), the house page takes its natural height on desktop, capped to the screen, and the
YAML aspect ratio on a phone.

## Recommended first weeks

1. **Shadow mode** for at least a few days: watch the 1 h / 6 h prediction error per zone on
   Health and whether the plan looks sensible on All controls.
2. Switch on `input_boolean.mpc_active`, keep Comfort.
3. If Health shows parameters at their bounds, run the **learning mode** for 2–3 days.
4. Try the profiles on Goals; check cycling on All controls.
5. Leave the boiler advice writing off (`input_boolean.mpc_boiler_actief`) until you trust the
   price ranking, then switch it on.

## For residents (short version)

- **Too cold?** Use Warmer/Cooler or the room's −/+; the change holds until the next schedule
  change.
- **Heat pump off while it is cold?** Read the sentence in the bar: usually sun on the windows
  (expected) or hot water being made; the house plan anticipated it.
- **No surprises**: MPC never heats above preference + `warm_k`, does not raise into expected sun,
  and gives every zone its normal setpoint back as soon as its own prediction error grows.
