# Removing HeatMind

## 1. Hand control back first
Switch **`switch.mpc_heating_active` off** (the "Smart control" toggle on the dashboard). HeatMind
then stops writing (it only keeps planning in shadow mode). It does **not** reset anything: every
thermostat and the heat pump's supply setpoint keep the **last value HeatMind wrote**. Set your
thermostats (and, if HeatMind steered it, the supply setpoint or heating curve) back to the values
or schedule you want, and check them, before you continue.

## 2. Remove the integration
**Settings → Devices & services → HeatMind → ⋮ → Delete.** This removes the config entry and all
HeatMind entities (`sensor.mpc_heating_*`, `switch.mpc_heating_*`, `select.mpc_heating_*`,
`number.mpc_heating_*`, `time.mpc_heating_*`). The learned model and history are stored with the
entry and are removed with it.

## 3. Remove the files
- **HACS → Integrations → HeatMind → ⋮ → Remove**, then restart Home Assistant.
- If you used the dashboard: **HACS → Frontend → HeatMind Dashboard → Remove**, and delete the
  dashboard (or its cards) that used `custom:heatmind-*` / `strategy: type: custom:heatmind`.
- Files HeatMind wrote for the pages: the folder **`/config/www/house/`** (`mpc.json`, `live.json`,
  the generated house page). Delete it by hand, for example with the File editor or Samba add-on.

## 4. Optional clean-up
- Helpers you created for HeatMind (for example a presence override `input_boolean`) are yours; remove
  them under **Settings → Devices & services → Helpers** if you no longer need them.
- Long-term statistics of the removed sensors can be deleted under **Developer tools → Statistics**.
