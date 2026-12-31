# Actions (services)

All actions live under the `mpc_heating` domain. Call them from **Developer tools → Actions**, from a
script or automation, or from the buttons on the dashboard pages. Every action takes an optional
`entry_id` (a list of your HeatMind entries in the interface); left empty, it applies to all of them.

An action that cannot do its work stops with a message that says why, for example *A fit is already
running* or *The file … does not exist*. An automation stops there too; add `continue_on_error: true`
when the rest must go on (≥ 1.48; before that failures only appeared in the log).

| Action | What it does | Fields |
|---|---|---|
| `mpc_heating.refresh` | Runs a full cycle now (measure → plan → write), the same as the 15-minute timer. | – |
| `mpc_heating.fit_now` | Fits the house model (and the price model) on the recorder history now, instead of waiting for the nightly fit. The new model is only adopted if it predicts the last two days better. | – |
| `mpc_heating.restore_model` | Puts back the model from before the last adopted fit. Calling it again undoes the restore. | – |
| `mpc_heating.learn_on` | Starts the learning mode: for a few days HeatMind varies setpoints, supply temperature and the master thermostat within the comfort band, so the fit learns the house and heat pump better. Only while HeatMind is in control. | `days` (0.5–14, default 3) |
| `mpc_heating.learn_off` | Stops the learning mode; a fit follows. | – |
| `mpc_heating.usual_days` | Sets the days on which the house is heated as without the optimiser, to measure what HeatMind saves. The list replaces the previous one; an empty list clears it. See [Measuring what it saves](How-it-works.md#measuring-what-it-saves). | `days` (list of dates, required) |
| `mpc_heating.outlook_now` | Computes the 7-day outlook now (cold snap, heatwave, expensive stretch, EV windows, battery plan, power-cut hours, comfort risks) instead of on the hour. | – |
| `mpc_heating.discover_house` | Scans floors, areas and entities and stores a proposal for the house description in `sensor.mpc_heating_status` → `house_scan`. Manual edits are kept; new rooms are marked. Returns the rooms that are not set up yet, the areas that were skipped and remarks. | – |
| `mpc_heating.debug_report` | The settings, the state of every sensor HeatMind uses and the debug log of the last 24 hours, as one text to paste in an issue. Changes nothing. See [Reporting a problem](Troubleshooting.md#reporting-a-problem). | `anonymise` (bool, default on: rooms and entities get a number) |
| `mpc_heating.presence_control` | Presence from the dashboard: start/stop "I'm away", change the setback when nobody is home, switch the learned presence prediction on/off. `away_k` and `predict` are stored as options. | `away` (bool), `away_hours` (0.5–720), `away_k` (0–10 K), `predict` (bool) |
| `mpc_heating.import_state` | Migration: reads the AppDaemon app's `state.json` (fit, trust) so HeatMind continues where the AppDaemon version stopped. | `path` (required) |
| `mpc_heating.import_appdaemon_config` | Migration: reads the `mpc_engine` block of AppDaemon's `apps.yaml` and fills in the options. A reload and a cycle follow. | `path` (default `appdaemon/apps/apps.yaml`) |

## Examples

```yaml
# refit after you changed the house (new radiator, insulation)
action: mpc_heating.fit_now
```

```yaml
# leaving for the weekend: setback for 60 hours
action: mpc_heating.presence_control
data:
  away: true
  away_hours: 60
```

```yaml
# a week of learning mode after the first install
action: mpc_heating.learn_on
data:
  days: 7
```

```yaml
# which rooms of Home Assistant are not in HeatMind yet?
action: mpc_heating.discover_house
response_variable: scan
```

`discover_house`, `import_appdaemon_config` and `presence_control` can return an answer
(`response_variable`); `debug_report` always does; the others do not.

More complete automations are on [Examples](Examples.md).
