# Incidents & notifications (≥ 1.34)

HeatMind keeps an **incident timeline** (engine `moprecont.incidents`, ≥ 1.7): every notable event
with a start, an end and a cause, kept for **14 days**. It is published as `incidents` on
`sensor.mpc_heating_plan` (`open` + `recent` lists).

## What counts as an incident

| Kind | Meaning |
|---|---|
| `power_cut` / backup mode | grid status says down — rooms drop to the backup temperature |
| `doubtful_power_cut` | "down" while the grid meter still imports ≥ `grid_doubt_w` (default 150 W) — *not* acted on as a cut |
| `safety_net` | a zone went colder than the safety line and was put on normal control (catchment) |
| `no_plan` | no optimised plan this cycle (fallback running) |
| `fit_rejected` | a model refit was rejected because validation got worse |
| `write_failed` | a write to an actuator failed (step and error are recorded) |
| `battery_not_following` / `battery_disabled` | the battery missed its setpoint 3 cycles in a row — *Battery control* was switched off |

## Where you see them

- **Dashboard**: a banner above the tabs for every *open* incident (kind + how long it has lasted),
  and the full 14-day list on the **Health** tab.
- **Attributes**: `incidents` on `sensor.mpc_heating_plan` (`{"open": [...], "recent": [...],
  "notify": [...]}`).

## Notifications

An incident that stays **open for an hour** creates a **persistent notification**
(`heatmind_incident_<kind>`) and, if you configured `notify_entity` (Extra entities → Power failure,
≥ 1.34), a message to that `notify.*` target — e.g. to get a phone alert on a real power cut. The
notification is **dismissed automatically** when the incident ends. Failed writes and a battery that
stopped following are fed into the timeline after every cycle, so they notify through the same path.

## Tips

- One-off `fit_rejected` entries are normal (the gate only accepts refits that validate better); a
  *series* of them points at a sensor problem — check the Health checks.
- Recurring `safety_net` in the same zone: look at the sensor placement or the radiator capacity in
  that room (the trust check on the status sensor names the zone).
- `battery_disabled` means the follow check gave up — check the inverter's actual power entity and
  sign (`charge_positive`) before switching control back on.
