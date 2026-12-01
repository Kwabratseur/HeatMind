"""Fase 2 (generalisatie): a "bare" demo-config must work in CI — the engine's capability
detection and network setup run with only zones + outdoor temperature, no optional sensors.
Also guards the demo fallback: DEFAULTS always ships zones, and startup validation flags
an empty zone list.

Run:  python3 tests/test_minimal_config.py   (needs numpy)
"""
import os
import sys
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
yaml_stub = types.ModuleType("yaml")
sys.modules.setdefault("yaml", yaml_stub)

import mpc_core as mc
import mpc_engine as me
import mpc_health as mh

TWO_ZONES = [
    {"id": "living", "name": "Woonkamer", "climate": "climate.living", "floor": 0, "envelope": 15.0,
     "solar": 0.4, "internal": 0.6, "emitter": 80},
    {"id": "bedroom", "name": "Slaapkamer", "climate": "climate.bedroom", "floor": 1, "envelope": 8.0,
     "solar": 0.2, "internal": 0.4, "emitter": 45, "neighbours": ["living"]},
]


class BareApp:
    """Minimal stand-in: only the two climate entities and the outdoor sensor exist."""

    def __init__(self):
        self.cfg = {"t_out": "sensor.out", "t_out_fallback": None,
                    "supply_setpoint": None, "fit_time": "03:20:00"}
        self.st = {"fit": {}}
        self.week = None
        self.zones = TWO_ZONES
        self.uncontrolled = []
        self.attic_outdoor = False
        self._states = {"climate.living": "heat", "climate.bedroom": "heat", "sensor.out": "6.5"}

    def get_state(self, entity, attribute=None):
        if entity is None:
            return None
        if attribute is not None:
            return {"climate.living": {"hvac_action": "heating"},
                    "climate.bedroom": {"hvac_action": "heating"}}.get(entity, {}).get(attribute)
        return self._states.get(entity)


def test_defaults_ship_a_demo_house():
    assert me.DEFAULTS.get("zones"), "DEFAULTS moet een demo-huis als fallback shippen"
    assert all(z.get("climate") for z in me.DEFAULTS["zones"])


def test_network_configures_with_two_bare_zones():
    rooms = [dict(z, controlled=True) for z in TWO_ZONES]
    mc.configure({"zones": rooms, "floor_envelope": 3.0, "calibration": 1.0, "attic": False})
    assert mc.NC == 2 and mc.NZ == 2
    assert "living" in mc.ZONES and "bedroom" in mc.ZONES


def test_detect_level0_without_optional_sensors():
    lv = mh.detect(BareApp())
    assert lv["level"] == 0, f"met alleen zones + t_out moet level 0 haalbaar zijn, kreeg {lv['level']}"
    assert lv["caps"]["zones"] == 2
    assert lv["caps"]["outdoor"] is True
    assert lv["caps"]["hp_electric"] is False
    assert lv["caps"]["price"] is False


def test_detect_level_minus1_when_nothing_exists():
    app = BareApp()
    app._states = {}
    lv = mh.detect(app)
    assert lv["level"] == -1
    fail = [c for c in mh.checks(app, lv) if c["status"] == "fail"]
    assert any(c["id"] == "level" for c in fail), "bij level -1 moet de health-check 'level' fail geven"


if __name__ == "__main__":
    for name, fn in sorted({k: v for k, v in globals().items() if k.startswith("test_")}.items()):
        fn()
        print(f"  ok {name}")
    print("test_minimal_config: alle tests geslaagd")
