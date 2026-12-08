"""Minimal stand-ins for the Home Assistant modules the integration imports, and a fake hass.

Only what the engine, publish, house page and actuator code touch: a states registry
(get/async_all), a service registry that records calls, config (location, path) and an entry.
"""
import datetime as _dt
import importlib
import os
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
PKG = os.path.join(ROOT, "custom_components", "mpc_heating")

_STUBS = {
    "homeassistant/__init__.py": "",
    "homeassistant/core.py": (
        "class HomeAssistant: pass\n"
        "class ServiceCall: pass\n"
        "class Context:\n"
        "    _n = 0\n"
        "    def __init__(self, *a, **k):\n"
        "        Context._n += 1\n"
        "        self.id = f'ctx{Context._n}'\n"
        "def callback(f): return f\n"),
    "homeassistant/config_entries.py": "class ConfigEntry: pass\n",
    "homeassistant/helpers/__init__.py": "",
    "homeassistant/helpers/storage.py": (
        "class Store:\n"
        "    def __init__(self, *a): pass\n"
        "    async def async_load(self): return None\n"
        "    async def async_save(self, d): pass\n"),
}

_mods = None


def install():
    """Install the stubs and import the integration modules once. Returns a namespace with
    engine, publish, house_page, actuators."""
    global _mods
    if _mods is not None:
        return _mods
    tmp = tempfile.mkdtemp(prefix="hm_stubs_")
    for rel, content in _STUBS.items():
        path = os.path.join(tmp, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(content)
    for mod in [m for m in list(sys.modules) if m == "homeassistant" or m.startswith("homeassistant.")
                or m == "custom_components" or m.startswith("custom_components.")]:
        del sys.modules[mod]
    sys.path.insert(0, tmp)
    cc = types.ModuleType("custom_components")
    cc.__path__ = [os.path.join(ROOT, "custom_components")]
    pkg = types.ModuleType("custom_components.mpc_heating")
    pkg.__path__ = [PKG]
    sys.modules["custom_components"] = cc
    sys.modules["custom_components.mpc_heating"] = pkg
    imp = lambda n: importlib.import_module("custom_components.mpc_heating." + n)
    _mods = types.SimpleNamespace(engine=imp("engine"), publish=imp("publish"),
                                  house_page=imp("house_page"), actuators=imp("actuators"))
    return _mods


class FakeState:
    """A Home Assistant State: entity_id, state (always a string in HA), attributes, timestamps."""

    def __init__(self, entity_id, state, attributes=None, updated=None):
        self.entity_id = entity_id
        self.state = state
        self.attributes = dict(attributes or {})
        t = updated or _dt.datetime.now(_dt.timezone.utc)
        self.last_updated = t
        self.last_changed = t
        self.last_reported = t

    def __repr__(self):
        return f"<FakeState {self.entity_id}={self.state!r} {self.attributes}>"


class FakeStates:
    def __init__(self, table):
        self.table = table

    def get(self, entity_id):
        return self.table.get(entity_id)

    def async_all(self, domain=None):
        return [s for s in self.table.values() if domain is None or s.entity_id.startswith(domain + ".")]


class FakeServices:
    """Records every service call; climate/number writes also update the fake state so the
    next cycle sees them (like Home Assistant would)."""

    def __init__(self, states):
        self.states = states
        self.calls = []

    async def async_call(self, domain, service, data, blocking=False, context=None):
        self.calls.append((domain, service, dict(data)))
        ent = data.get("entity_id")
        st = self.states.table.get(ent) if isinstance(ent, str) else None
        if st is None:
            return
        if domain == "climate" and service == "set_temperature":
            st.attributes["temperature"] = data.get("temperature")
        elif domain in ("number", "input_number") and service == "set_value":
            st.state = str(data.get("value"))
        elif domain == "water_heater" and service == "set_temperature":
            st.attributes["temperature"] = data.get("temperature")
        elif domain == "select" and service == "select_option":
            st.state = str(data.get("option"))
        elif service in ("turn_on", "turn_off"):
            st.state = "on" if service == "turn_on" else "off"


class FakeConfig:
    def __init__(self, base):
        self.latitude = 52.2
        self.longitude = 6.9
        self.time_zone = "Europe/Amsterdam"
        self._base = base

    def path(self, *parts):
        return os.path.join(self._base, *parts)


class FakeHass:
    def __init__(self, table, base=None):
        self.states = FakeStates(table)
        self.services = FakeServices(self.states)
        self.config = FakeConfig(base or tempfile.mkdtemp(prefix="hm_cfg_"))
        self.data = {}
        self.tasks = []

    def async_create_task(self, coro, *a, **k):
        self.tasks.append(coro)
        coro.close()

    async_create_background_task = async_create_task

    async def async_add_executor_job(self, fn, *args):
        return fn(*args)


class FakeEntry:
    entry_id = "HARNESS"

    def __init__(self, data, options=None):
        self.data = data
        self.options = options or {}
