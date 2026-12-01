"""Tests for the HACS-coexistence check in mpc_engine: while the marker entity of a parallel
HACS integration (default ``switch.mpc_heating_active``) is "on", mode() must report "shadow"
even when the main toggle is on, so AppDaemon-MPC and the HACS integration never write at once.
An empty ``hacs_marker`` disables the check.

Run:  python3 tests/test_hacs_aware.py   (needs numpy)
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

import mpc_engine as me


class FS:
    """Minimal stand-in for MPCEngine: cfg + state + entity states."""

    def __init__(self, states, hacs_marker="switch.mpc_heating_active", fallback=None):
        self.cfg = {"toggle": "input_boolean.mpc_active", "hacs_marker": hacs_marker}
        self.st = {"fallback": fallback}
        self._states = states

    def get_state(self, entity, attribute=None):
        s = self._states.get(entity)
        if s is None:
            return None
        return s[1] if attribute else s[0]

    def mode(self):
        return me.MPCEngine.mode(self)

    def hacs_active(self):
        return me.MPCEngine.hacs_active(self)


def test_marker_on_forces_shadow():
    fs = FS({"input_boolean.mpc_active": ("on", None), "switch.mpc_heating_active": ("on", None)})
    assert fs.hacs_active() is True
    assert fs.mode() == "shadow", "HACS-marker aan moet shadow forceren, ook met toggle aan"


def test_marker_off_keeps_active():
    fs = FS({"input_boolean.mpc_active": ("on", None), "switch.mpc_heating_active": ("off", None)})
    assert fs.hacs_active() is False
    assert fs.mode() == "active"


def test_marker_unavailable_means_inactive():
    fs = FS({"input_boolean.mpc_active": ("on", None)})
    assert fs.hacs_active() is False, "onbekende marker-entiteit = niet actief (geen crash)"
    assert fs.mode() == "active"


def test_toggle_off_still_shadow():
    fs = FS({"input_boolean.mpc_active": ("off", None), "switch.mpc_heating_active": ("off", None)})
    assert fs.mode() == "shadow"


def test_fallback_preserved_without_marker():
    fs = FS({"input_boolean.mpc_active": ("on", None), "switch.mpc_heating_active": ("off", None)}, fallback=123.0)
    assert fs.mode() == "fallback"


def test_empty_marker_disables_check():
    fs = FS({"input_boolean.mpc_active": ("on", None)}, hacs_marker="")
    assert fs.hacs_active() is False
    assert fs.mode() == "active"


def test_marker_on_beats_fallback():
    fs = FS({"input_boolean.mpc_active": ("on", None), "switch.mpc_heating_active": ("on", None)}, fallback=123.0)
    assert fs.mode() == "shadow"


if __name__ == "__main__":
    for name, fn in sorted({k: v for k, v in globals().items() if k.startswith("test_")}.items()):
        fn()
        print(f"  ok {name}")
    print("test_hacs_aware: alle tests geslaagd")
