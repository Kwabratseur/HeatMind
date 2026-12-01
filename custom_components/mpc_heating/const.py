"""Constants for the Home Heating MPC integration (HACS transition skeleton)."""
from datetime import timedelta

DOMAIN = "mpc_heating"
DEFAULT_NAME = "HeatMind"   # config-entry default name; domain stays mpc_heating (switch.mpc_heating_active is the AppDaemon hacs_marker)

SCAN_INTERVAL = timedelta(minutes=15)   # full MPC cycle (later phase; the skeleton only snapshots)
LIVE_INTERVAL = timedelta(seconds=60)    # near-realtime diagnostics, like live.json in the AppDaemon app

# top-level config-entry keys
CONF_ROOMS = "rooms"            # list of room dicts from the per-room wizard steps
CONF_HOUSE = "house"            # {floor_envelope, calibration, attic: [sensor, ...]}
CONF_T_OUT = "t_out"            # outdoor temperature sensor (optional)
CONF_HP_POWER = "hp_power"      # heat-pump power sensor (optional)
CONF_PRICE = "price"            # dynamic energy price sensor (optional)

# per-room keys (wizard step "room")
ROOM_NAME = "name"
ROOM_FLOOR = "floor"
ROOM_CONTROLLED = "controlled"
ROOM_CLIMATE = "climate"
ROOM_SENSOR = "sensor"
ROOM_ENVELOPE = "envelope"
ROOM_SOLAR = "solar"
ROOM_INTERNAL = "internal"
ROOM_EMITTER = "emitter"
ROOM_NEIGHBOURS = "neighbours"

CONF_FLOOR_ENVELOPE = "floor_envelope"
CONF_CALIBRATION = "calibration"
CONF_ATTIC = "attic"

# Marker switch exposed by this integration. While it is ON, the AppDaemon MPC engine
# (hacs_marker in apps.yaml) forces itself into shadow mode. Default OFF, so installing
# this integration next to a running AppDaemon MPC changes nothing until you flip it.
MARKER_SWITCH_NAME = "MPC heating active"   # -> entity switch.mpc_heating_active (must stay: AppDaemon hacs_marker default)
