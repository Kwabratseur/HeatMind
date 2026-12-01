"""Tests for the near-realtime live.json published by mpc_engine.publish_live (60 s timer):
tiny snapshot with measured values, mode and countdown to the next 15-min cycle, written atomically.
The full mpc.json still changes only once per cycle.

Run:  python3 tests/test_live_json.py   (needs numpy)
"""
import json
import os
import sys
import tempfile
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ad = types.ModuleType("appdaemon")
plugs = types.ModuleType("appdaemon.plugins")
hassm = types.ModuleType("appdaemon.plugins.hass")
apim = types.ModuleType("appdaemon.plugins.hass.hassapi")


class _Hass:
    pass


apim.Hass = _Hass
ad.plugins = plugs
plugs.hass = hassm
hassm.hassapi = apim
for name, mod in (("appdaemon", ad), ("appdaemon.plugins", plugs),
                  ("appdaemon.plugins.hass", hassm), ("appdaemon.plugins.hass.hassapi", apim)):
    sys.modules.setdefault(name, mod)
yaml_stub = types.ModuleType("yaml")          # house_discovery imports it; unused in these tests
sys.modules.setdefault("yaml", yaml_stub)

import time

import mpc_core as mc
import mpc_engine as me

NOW = int(time.time())
T0 = NOW - 300                                 # last cycle 5 min ago


class FS:
    """Minimal stand-in for MPCEngine: cfg, state ring, last_plan, live sensor states."""

    def __init__(self, states, live_path):
        self.cfg = {"live_path": live_path, "live_interval_s": 60,
                    "ev_soc": "sensor.ev_soc", "ventilation_fan": "fan.x",
                    "dhw_tank": "sensor.tank", "dhw_setpoint": "number.tank_sp",
                    "t_out": "sensor.out", "hp_outlet": "sensor.outlet",
                    "hp_power": "sensor.power", "price": "sensor.price"}
        self.st = {"ring": {T0: {"T": [20.0] * mc.NZ, "sp": [21.0] * mc.NC, "sup": 33.0, "P": 800.0,
                                 "Qv": 80.0, "tank": 55.0, "tank_sp": 60.0, "To": 5.0, "price": 0.2}}}
        self.last_plan = {"t0": T0}
        self._states = states
        self.logs = []

    def get_state(self, entity, attribute=None):
        s = self._states.get(entity)
        if s is None:
            return None
        return s[1] if attribute else s[0]

    def mode(self):
        return "active"

    def hacs_active(self):
        return False

    def now_values(self):
        return me.MPCEngine.now_values(self)

    def log(self, text, **kw):
        self.logs.append(text)


def test_publish_live_writes_atomic_snapshot():
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "house", "live.json")
        fs = FS({"sensor.tank": ("57.3", None), "sensor.price": ("0.25", None)}, path)
        me.MPCEngine.publish_live(fs, {})
        assert not os.path.exists(path + ".tmp"), "tmp-bestand moet na os.replace weg zijn"
        data = json.load(open(path))
        assert data["mode"] == "active"
        assert data["cycle"]["t0"] == T0 and data["cycle"]["dt"] == me.DT
        # next cycle = t0 + DT, counted down from the publish moment
        assert 0 <= data["cycle"]["next_in_s"] <= me.DT, data["cycle"]
        nv = data["now_values"]
        assert nv["tank"] == 57.3, nv                     # live sensor wins over the ring row (55.0)
        assert nv["price_live"] == 0.25, nv
        assert nv["sup"] == 33.0 and nv["P"] == 800.0     # ring fallback for keys without a live sensor
        assert nv["tank_sp"] == 60.0, nv                  # ring fallback (number.tank_sp not in states)


def test_now_values_survives_first_cycle():
    fs = FS({}, "/nonexistent/live.json")
    fs.last_plan = None                               # before the first cycle there is no ring row yet
    nv = me.MPCEngine.now_values(fs)
    assert nv["sup"] is None and nv["tank"] is None, nv


def test_publish_live_disabled_without_path():
    fs = FS({}, None)
    fs.cfg["live_path"] = None
    me.MPCEngine.publish_live(fs, {})                 # must not raise, must not write
    assert not fs.logs, fs.logs


def test_publish_live_logs_on_error():
    fs = FS({}, "/proc/cannot/write/live.json")       # os.makedirs/open fails
    me.MPCEngine.publish_live(fs, {})
    assert any("live.json" in l for l in fs.logs), fs.logs


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    failed = 0
    for fn in fns:
        try:
            fn()
            print(f"PASS {fn.__name__}")
        except AssertionError as err:
            failed += 1
            print(f"FAIL {fn.__name__}: {err}")
    print(f"{len(fns) - failed}/{len(fns)} geslaagd")
    sys.exit(1 if failed else 0)
