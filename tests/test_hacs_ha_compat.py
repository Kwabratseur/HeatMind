"""HA-version compat guard: the integration package must import even on HA versions where
homeassistant.helpers.event no longer has async_track_time (removed in HA 2026.x — that
removal caused 'Config flow could not be loaded: Invalid handler specified' on the host).

Builds a minimal stub `homeassistant` package in a temp dir (with and without
async_track_time) and imports custom_components.mpc_heating against it.

Run:  python3 tests/test_hacs_ha_compat.py   (needs numpy, voluptuous)
"""
import importlib
import os
import sys
import tempfile
import textwrap

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

STUBS = {
    "homeassistant/__init__.py": "",
    "homeassistant/core.py": "def callback(f): return f\nclass HomeAssistant: pass\nclass ServiceCall: pass\n",
    "homeassistant/config_entries.py": (
        "class ConfigEntry: pass\n"
        "class _Flow:\n"
        "    def __init_subclass__(cls, **kw): super().__init_subclass__(); cls.handler = kw.get('domain')\n"
        "class ConfigFlow(_Flow): pass\nclass OptionsFlow(_Flow): pass\n"),
    "homeassistant/util/__init__.py": "",
    "homeassistant/util/dt.py": (
        "import datetime\n"
        "def utc_from_timestamp(ts): return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc)\n"
        "def utcnow(): return datetime.datetime.now(datetime.timezone.utc)\n"),
    "homeassistant/helpers/__init__.py": "",
    "homeassistant/helpers/selector.py": (
        "class SelectOptionDict(dict):\n    def __init__(self, **kw): super().__init__(**kw)\n"
        "class SelectSelectorConfig(dict):\n    def __init__(self, **kw): super().__init__(**kw)\n"
        "class SelectSelector:\n    def __init__(self, cfg): self.cfg = cfg\n"),
    "homeassistant/helpers/event.py": (
        "def async_track_point_in_utc_time(*a, **k): return lambda: None\n"
        "def async_track_state_change_event(*a, **k): return lambda: None\n"
        "{track_time}"),  # {track_time} filled per variant
    "homeassistant/helpers/storage.py": "class Store:\n    def __init__(self, *a): pass\n",
    "homeassistant/helpers/update_coordinator.py": (
        "class DataUpdateCoordinator:\n    def __init__(self, *a, **k): pass\n"
        "class CoordinatorEntity:\n    def __init__(self, *a, **k): pass\n"
        "class UpdateFailed(Exception): pass\n"),
    "homeassistant/helpers/entity_platform.py": "class AddEntitiesCallback: pass\n",
    "homeassistant/helpers/restore_state.py": "class RestoreEntity: pass\n",
    "homeassistant/components/__init__.py": "",
    "homeassistant/components/sensor.py": "class SensorEntity: pass\n",
    "homeassistant/components/switch.py": "class SwitchEntity: pass\n",
    "homeassistant/components/recorder/__init__.py": "def get_instance(hass): raise RuntimeError('stub')\n",
    "homeassistant/components/recorder/history.py": "def state_changes_during_period(*a, **k): return {}\n",
}


def _import_with_stubs(with_track_time):
    tmp = tempfile.mkdtemp()
    for rel, content in STUBS.items():
        path = os.path.join(tmp, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(content.replace("{track_time}",
                                     "def async_track_time(*a, **k): return lambda: None\n" if with_track_time else ""))
    for mod in [m for m in list(sys.modules) if m == "homeassistant" or m.startswith("homeassistant.")
                or m == "custom_components.mpc_heating" or m.startswith("custom_components.mpc_heating.")]:
        del sys.modules[mod]
    sys.path.insert(0, tmp)
    sys.path.insert(0, ROOT)
    try:
        importlib.import_module("custom_components.mpc_heating")
        return True, None
    except Exception as err:
        return False, repr(err)
    finally:
        sys.path.remove(tmp)
        sys.path.remove(ROOT)
        for mod in [m for m in list(sys.modules) if m.startswith("homeassistant") or m.startswith("custom_components")]:
            del sys.modules[mod]


def test_import_with_async_track_time():
    ok, err = _import_with_stubs(True)
    assert ok, f"import met async_track_time faalde: {err}"


def test_import_without_async_track_time_ha2026():
    ok, err = _import_with_stubs(False)
    assert ok, f"import zonder async_track_time (HA 2026.x) faalde: {err}"


if __name__ == "__main__":
    for name, fn in sorted({k: v for k, v in globals().items() if k.startswith("test_")}.items()):
        fn()
        print(f"  ok {name}")
    print("test_hacs_ha_compat: alle tests geslaagd")
