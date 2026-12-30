# Troubleshooting (HACS integration)

Start with the **Health checks** on `sensor.mpc_heating_status` (attributes `health` / `level`):
capability level, what the next level needs (`next`), the model in use and last fit attempt, and a
diagnosis list where every check says what was found and what to do. Also check Settings → System →
Logs filtered on `mpc_heating` (errors/warnings; empty = healthy) and the HA **Repairs** issues.

## Right after a (re)start

- Health level can read low (0–2) for the first cycle(s): entities are still coming up — Tuya
  heat-pump sensors in particular can be `unknown` for a few minutes. This recovers by itself;
  don't restart again in a loop.
- The 24 h `flow_hist` ring and the recorder history are rebuilt after a restart ("historie
  aangevuld uit de recorder" in the events); until then those views degrade gracefully.

## The integration will not start / plan

- **Import errors after an update** (`Unexpected exception importing platform ...` in the log):
  broken integration code — reinstall via HACS and restart. `tests/test_hacs_imports.py` covers
  imports offline.
- **Config entry not loaded**: Settings → Devices & services → the `mpc_heating` entry must be
  enabled; changes in the options flow trigger a reload + immediate cycle.
- **Missing entities**: Health `entities: fail` names the role and entity — fix the name in the
  form where you chose it. Levels 0–4 adapt to what exists.
- **No model yet**: the first fit loads ~10 days of recorder history and runs in the background
  (can take minutes). Health shows `fit` / `fit_quality` once it lands.
- **Still no model after a week**: HeatMind gets too little to learn from. Look at `week` and `heat` in the diagnostics
  file: how much of every sensor arrived, and how the heat is known. With a gas boiler or district heating: fill in its
  meter, see [Heat sources](Heat-sources.md#it-does-not-learn).

## Prediction error stays large

- Health shows which zones drive the 1 h / 6 h error (`tracking`, `fit_quality`; worst zone is
  named). A structural disturbance (> 300 W mean over 24 h) shows as `disturbance: warn` — an open
  window, a stove, an unmodelled neighbour room.
- Keep auto-learning on (`switch.mpc_heating_leermodus_auto`) or start a session with
  `mpc_heating.learn_on`; run `mpc_heating.fit_now` after a big change (new room, new radiator).
- A fit is accepted only if it validates clearly better; use *Previous model* to compare directly.

## Reporting a problem

Open **HeatMind → Control → Health** and scroll to the two buttons below the sensors:

| Button | What it copies | For |
|---|---|---|
| **Copy diagnostic report** | the checks and sensors of the page | help with setting up |
| **Copy debug report** (≥ 1.56) | your settings, the state of every sensor, how much arrived last week, and the debug log of the last 24 hours | an [issue on GitHub](https://github.com/Kwabratseur/HeatMind/issues): paste it there |

**Anonymise** is ticked: rooms and entities get a number (`Room 2`, `sensor.e3`), the same number everywhere in one report.
Take the tick away and they keep their own names, which is easier when you look for something yourself. People, places,
addresses and keys are left out either way. The tick starts on again each time you open the page.

The debug log is always on; there is nothing to switch on first. Every quarter of an hour it says:

```text
12-30 04:20 read: outside 4.2 °C, price 0.132; rooms measured/wanted > planned: Room 1 20.6/21.0 > 20.5, ...
12-30 04:20 heat: gas_boiler, known by meter (can use meter, nominal); gives 5200 W, takes 5650 W, runs: True
12-30 04:20 plan: made, 36 h; costs 6.97 (normal 7.55), too cold 0.1 Kh (normal 0.1); supply 36.5
12-30 04:20 devices: battery: power_w 0, reason hold: no price gain after losses
12-30 04:20 health: level 5; nothing to report
12-30 04:20 round took 5.8 s
12-30 04:20 wrote: yes: {"supply": 36.5}
```

Warnings and errors are in it too, with the place in the code where they came from. In the report,
the lines `heat`, `devices`, `battery plan` and `health` are only there when they changed. A long log is cut to what fits in an
issue, oldest lines first. The diagnostics file (**Settings → Devices & services → HeatMind → ⋮ → Download diagnostics**) has
all of it and is always anonymous.

You can also get the report without the page: run the action [`mpc_heating.debug_report`](Actions.md) in the developer tools.
To follow HeatMind live in the log of Home Assistant itself, use **⋮ → Enable debug logging**: since 1.56 that also shows
the lines above.

## Messages in Home Assistant

**Repairs** (Settings → System → Repairs) disappear by themselves when the cause is gone:

| Repair | What to do |
|---|---|
| A critical sensor is unavailable | The outdoor sensor or a room thermostat is gone for an hour. Check the device, or pick another one: **⋮ → Reconfigure** for the outdoor sensor, **Configure → Rooms** for a room. |
| A configured entity no longer exists | It was renamed or removed. Pick the new one in the form where you chose it. |
| Planning keeps failing | The error is in the repair. HeatMind keeps the last plan. Open an issue with the [debug report](#reporting-a-problem). |
| Possible water leak | The water meter keeps running. Check taps, the cistern and the pipes. |

**A form refuses a sensor** (≥ 1.48): the form says why, under the field or at the top. An entity that does not
exist or has no value right now is a warning: submit the form again to use it anyway, for example when the
device is off. A sensor that gives no number, reports °F, or gives a value that cannot be the temperature
that is asked for, is always refused.

**An action stops with a message** (≥ 1.48): see [Actions](Actions.md).

**An entity is unavailable**: HeatMind has no value for it now, for example a forecast before the first
plan. An old number is not shown.

## The disk fills up

`sensor.mpc_heating_status` and `sensor.mpc_heating_plan` carry the plan (together up to about 200 kB) and the first one
changes every minute. Home Assistant's own database leaves those attributes out. The **InfluxDB** integration does
not: it saves every attribute of every change as text, which can be tens of megabytes a day. Other integrations with a
forecast in an attribute do the same. Leave them out in `configuration.yaml`, then restart; the values themselves
are still saved:

```yaml
influxdb:
  component_config_glob:
    sensor.mpc_heating_*:
      ignore_attributes: [plan, outlook, battery, live, health, zones, sensors, layout, presence, wrote, fit_result,
                          house_scan, extras, learning, model, goals, incidents, sources, savings, fit, network, forecast]
```

What InfluxDB saved before stays until you delete it there or give the database a retention time.

## Comfort problems

- A zone back on its normal setpoint: it was **held** (too cold while MPC gave less heat) or its
  authority dropped to 0 after its 1 h error grew; the hold lifts after 2 h. Health says why.
- **Full fallback** (nothing written): no fitted model, validation > 1.5 K, mean 1 h error > 1.5 K
  for 3 cycles, or more than half the zones held. Fix the model, then let trust grow back.
- Manual changes by people are respected as overrides (max 12 h, until the next pattern change);
  `mpc_heating.presence_control` clears one. MPC's own writes never count as overrides.

## Updates and versions

- **No HACS update offered**: HACS compares the installed version with the latest release **tag**;
  a version in the manifest alone does nothing. How releases are made: [Releasing](https://github.com/Kwabratseur/HeatMind/blob/release/docs/RELEASING.md).
- Install with an explicit version if HACS' poll is stale: `update.install` with
  `data: {"version": "vX.Y.Z"}` on `update.heatmind_moprecont_home_heating_mpc`.
- **After every integration update: restart HA** (`homeassistant.restart`). A config-entry reload
  does not reload Python code — without a restart the old code keeps running (tell-tale: Settings → Devices &
  services → HeatMind still shows the old version). During the restart the HA connection briefly 502s.
- Verify after restart: the new version under Settings → Devices & services → HeatMind, health level back to normal after one cycle,
  and nothing from `mpc_heating` in the log.
- Dashboard (frontend-only) needs no restart — a hard browser refresh / cache clear; the badge on
  the page shows the new version.

## Known non-issues (by design / false positives)

- Health `goals` reporting `number.mpc_heating_voorkeur_` as missing: the check tests the bare
  prefix; the real per-zone entities (`number.mpc_heating_voorkeur_<zone>`) exist. Cosmetic.
- Health `outlook` advice "add Solcast day sensors": the advice string is static; if
  `pv.no_solcast_h` is 0, Solcast is fine — the gap is the `weather.*` forecast horizon
  (`T_o.no_forecast_h`), which depends on your weather integration. The band beyond the forecast
  is wider by design.
- Health `plant`: "heat-pump fit not applicable in the HACS integration" — by design; heat is
  estimated as electric power × COP (η × Carnot).
- `cal.factor` empty until ≥ 3 measured days per lead; `battery: null` / empty island hours until
  `battery_capacity_kwh` is set; `ev_windows` empty while HAEO has no charge plan.

## Tests

What is tested, and how: [Module reference](Module-reference.md#tests).
