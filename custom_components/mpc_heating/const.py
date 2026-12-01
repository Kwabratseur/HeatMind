"""Constants for the Home Heating MPC integration (HACS transition skeleton)."""
from datetime import timedelta

DOMAIN = "mpc_heating"
DEFAULT_NAME = "Home Heating MPC"

SCAN_INTERVAL = timedelta(minutes=15)   # full MPC cycle (later phase; the skeleton only snapshots)
LIVE_INTERVAL = timedelta(seconds=60)    # near-realtime diagnostics, like live.json in the AppDaemon app

CONF_ZONES = "zones"          # list of climate entities, one per controlled zone
CONF_T_OUT = "t_out"          # outdoor temperature sensor (optional)
CONF_HP_POWER = "hp_power"    # heat-pump power sensor (optional)
CONF_PRICE = "price"          # dynamic energy price sensor (optional)

# Marker switch exposed by this integration. While it is ON, the AppDaemon MPC engine
# (hacs_marker in apps.yaml) forces itself into shadow mode. Default OFF, so installing
# this integration next to a running AppDaemon MPC changes nothing until you flip it.
MARKER_SWITCH_NAME = "MPC heating active"   # -> entity switch.mpc_heating_active
