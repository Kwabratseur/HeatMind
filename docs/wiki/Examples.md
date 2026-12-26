# Automation examples

Ready-to-use automations around HeatMind. Paste them in **Settings → Automations → ⋮ → Edit in YAML**
and change the entity ids to yours.

## Away mode from your phone's location

When everyone leaves the home zone, start "I'm away" for at most 12 h; when someone comes back, stop it.
(HeatMind also does this by itself from `person.*`, as long as the switch *Somebody is home* is off. This
example goes before that switch.)

```yaml
alias: HeatMind – away when everyone left
triggers:
  - trigger: numeric_state
    entity_id: zone.home
    below: 1
    for: "00:10:00"
  - trigger: numeric_state
    entity_id: zone.home
    above: 0
actions:
  - action: mpc_heating.presence_control
    data:
      away: "{{ trigger.to_state.state | int(0) == 0 }}"
      away_hours: 12
```

## Notify when a room falls back to normal control

HeatMind's safety net hands a room back to its normal setpoint when it gets too cold while the plan
gave less heat. A notification helps you find a badly placed sensor or a small radiator.

```yaml
alias: HeatMind – safety net notification
triggers:
  - trigger: template
    value_template: "{{ (state_attr('sensor.mpc_heating_plan', 'fallback') or {}) | length > 0 }}"
    for: "00:05:00"
actions:
  - action: notify.notify
    data:
      title: HeatMind
      message: >-
        Back to normal control:
        {{ (state_attr('sensor.mpc_heating_plan', 'fallback') or {}).keys() | join(', ') }}
```

## Holiday: hand control back and pause

For a long holiday you may prefer your thermostats' own schedule. Switching the marker off makes
HeatMind stop writing (it keeps planning in shadow mode); switching it on again resumes. Note that
the thermostats keep HeatMind's last setpoint, so set your holiday temperature in the same automation.

```yaml
alias: HeatMind – pause during holiday
triggers:
  - trigger: state
    entity_id: input_boolean.holiday
actions:
  - action: switch.turn_{{ 'off' if trigger.to_state.state == 'on' else 'on' }}
    target:
      entity_id: switch.mpc_heating_active
```

## Refit after a change to the house

```yaml
alias: HeatMind – refit when the house changed
triggers:
  - trigger: state
    entity_id: input_button.house_changed
actions:
  - action: mpc_heating.fit_now
```

## Cheaper profile while you're at work

Use the cheap profile on weekdays during working hours, and your own profile otherwise.

```yaml
alias: HeatMind – cheap profile during work hours
triggers:
  - trigger: time
    at: "08:30:00"
  - trigger: time
    at: "17:00:00"
conditions:
  - condition: time
    weekday: [mon, tue, wed, thu, fri]
actions:
  - action: select.select_option
    target:
      entity_id: select.mpc_heating_profiel
    data:
      option: "{{ 'Goedkoop' if now().hour < 12 else 'Eigen' }}"
```

> Profile option names are the integration's own (`Comfort`, `Balans`, `Zuinig`, `Goedkoop`,
> `Gezonde lucht`, `Zon`, `Eigen`); the dashboard shows them translated.
