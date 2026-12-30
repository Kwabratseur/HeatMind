# Incidents & notifications (≥ 1.34)

HeatMind keeps an **incident timeline** (engine `moprecont.incidents`, ≥ 1.7): every notable event
with a start, an end and a cause, kept for **14 days**. It is published as `incidents` on
`sensor.mpc_heating_plan` (`open` + `recent` lists).

## What counts as an incident

| Kind | Meaning |
|---|---|
| `backup` | power cut: grid status says down — rooms drop to the backup temperature |
| `grid_doubt` | "down" while the grid meter still imports ≥ `grid_doubt_w` (default 150 W) — *not* acted on as a cut |
| `safety_net` | a room went colder than the safety line and was put back on normal control |
| `fallback` | no optimised plan this cycle (the fallback runs; cause `no_plan`) |
| `fit_rejected` | a model refit was not taken over because validation got worse |
| `write_failed` | a write to an actuator failed (step and error are recorded) |
| `battery_disabled` | the battery did not follow at any moment of 3 cycles in a row — *Battery control* was switched off |

## Where you see them

- **Dashboard**: a banner above the tabs for every *open* incident (kind + how long it has lasted),
  and the full 14-day list on the **Health** tab.
- **Attributes**: `incidents` on `sensor.mpc_heating_plan` (`{"open": [...], "recent": [...],
  "notify": [...]}`).

## Notifications

An incident that stays **open for an hour** creates a **persistent notification**
(one per incident) and, if you configured `notify_entity` (Configure → Power failure and storm,
≥ 1.34), a message to that `notify.*` target — e.g. to get a phone alert on a real power cut. The
notification is **dismissed automatically** when the incident ends. Failed writes and a battery that
stopped following are fed into the timeline after every cycle, so they notify through the same path.

## Tips

- One-off `fit_rejected` entries are normal (the gate only accepts refits that validate better); a
  *series* of them points at a sensor problem — check the Health checks.
- Recurring `safety_net` in the same zone: look at the sensor placement or the radiator capacity in
  that room (the trust check on the status sensor names the zone).
- `battery_disabled` means the follow check gave up — check the inverter's actual power entity and
  sign (`charge_positive`) before switching control back on. Before v1.53.1 it could also be a false
  alarm on inverters with time slots: a slot that had ended, or reached its target charge, counted as a miss.
  Before v1.53.2 a setting that the inverter lost stayed wrong until the next quarter, which also counts
  as a miss; `battery_resent` (attribute `battery_rails` of `sensor.mpc_heating_status`) shows how often
  HeatMind had to send one again.
