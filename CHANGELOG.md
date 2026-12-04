# Changelog

Per minor version; patch releases (v1.x.y) are fixes within that line. Numbers are pull requests.
The data format the dashboard reads has its own version (`API_VERSION` in `const.py`, published as
`api` on `sensor.mpc_heating_status` and in mpc.json); heatmind-dashboard warns when it does not match.

## Unreleased
- Rooms without a thermostat are logged every cycle (they only came from the 6-hourly backfill) (#49)
- Health: **stale rooms** check (no temperature for > 30 min) and **price timing** check
  (price paid per kWh vs the average, 24 h and 48 h)
- `api` version on the status sensor and in mpc.json (API_VERSION 2)

## v1.21 (4 Dec 2026)
- 7-day outlook: expected COP per hour; distribution pipes follow the CV flow, optional `cv_flow` entity (#48)

## v1.20 (4 Dec 2026)
- HAFO pairing, suggestions step, working "Scan the house" in the options (#47)

## v1.17 – v1.19 (4 Dec 2026)
- Config flow: menu-based options, entity pickers, room editing, device forms (#41)
- Control loop could stall for hours: bounded cycle, watchdog, live tick (#42)
- House picture integrity: radiators, tanks, clickable pills, arrows, Sankey lanes, more floors (#43, #46)
- Multi-entity presence/fallbacks, flat roof, CV-buffer heat accounting, README for HA users (#44)
- HAEO/HAFO: heat-pump power forecast for HAEO, forecast internal gains (#45)
- Retired AppDaemon code and PII fixtures removed (#40)

## v1.9 – v1.16 (3 Dec 2026)
- RC network, 7-day ensemble outlook, health checks at AppDaemon parity (#27, #28, #32)
- Nightly fit parity, internal-gains guard, heat source from real data (#29, #30)
- Learning modes, appliance learning, fan bands (#31, #34)
- AppDaemon parity: goals in the plan, fan/blinds optimiser, gate veto, disturbance, warm start,
  cycles, heat flows, cooling (#35, #36); hotfix for the gate veto at night (#37)
- Preferences follow last week's pattern; extras JSON settings (#33, #38)

## v1.6 – v1.8 (3 Dec 2026)
- All MPC controls as native entities under the HeatMind device (#21)
- Runtime fixes, history/tracking parity, week dataset from long-term statistics (#23 – #26)

## v1.0 – v1.5 (1 – 2 Dec 2026)
- HACS integration next to the AppDaemon app, parity layer (price ridge, health, outlook, house scan, live) (#7, #10)
- Config flow with health roles; presence-aware comfort and "I'm away" (#11 – #16)
- House page generated from the config entry (#18, #20)
