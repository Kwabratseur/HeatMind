"""Regression test for issue #89: 'Scan the house' (mpc_heating.discover_house and the options
flow's scan step) crashed with ``TypeError: 'str' object can't be awaited`` when
``Template.async_render()`` returned an already-resolved ``str`` instead of a coroutine
(HA-version dependent). ``discovery.async_scan`` must accept both.

Run:  python3 tests/test_hacs_scan_await.py
"""
import asyncio
import importlib.util
import json
import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

spec = importlib.util.spec_from_file_location(
    "mpc_heating_discovery", os.path.join(ROOT, "custom_components", "mpc_heating", "discovery.py"))
d = importlib.util.module_from_spec(spec)
spec.loader.exec_module(d)

REGISTRY = json.dumps([
    {"floor": "ground_floor", "floor_name": "Begane grond", "area": "living_room", "name": "Woonkamer",
     "entities": [["climate.living", "", "Thermostaat", "heat"],
                  ["sensor.living_temp", "temperature", "Kamer temperatuur", "20.1"]]},
    {"floor": None, "floor_name": None, "area": "garden", "name": "Tuin",
     "entities": [["sensor.outdoor", "temperature", "Buiten", "6.5"]]},
])


class _TemplateStr:
    """HA variant where async_render() returns a plain str (the crashing case)."""
    def __init__(self, template, hass):
        self.template, self.hass = template, hass

    def async_render(self):
        return REGISTRY


class _TemplateCoro:
    """The classic HA variant: async_render() returns a coroutine."""
    def __init__(self, template, hass):
        self.template, self.hass = template, hass

    async def async_render(self):
        return REGISTRY


class _State:
    def __init__(self, attrs):
        self.attributes = attrs


class _States:
    def get(self, eid):
        return {"climate.living": _State({"current_temperature": 20.1})}.get(eid)


class _Hass:
    states = _States()


def _install_template(cls):
    ha = types.ModuleType("homeassistant")
    helpers = types.ModuleType("homeassistant.helpers")
    template = types.ModuleType("homeassistant.helpers.template")
    template.Template = cls
    helpers.template = template
    ha.helpers = helpers
    saved = {k: sys.modules.get(k) for k in ("homeassistant", "homeassistant.helpers", "homeassistant.helpers.template")}
    sys.modules["homeassistant"] = ha
    sys.modules["homeassistant.helpers"] = helpers
    sys.modules["homeassistant.helpers.template"] = template
    return saved


def _restore(saved):
    for k, v in saved.items():
        if v is None:
            sys.modules.pop(k, None)
        else:
            sys.modules[k] = v


CFG = {"t_out": "sensor.outdoor", "rooms": [], "house": {"attic": []}}


def test_scan_with_str_returning_template():
    saved = _install_template(_TemplateStr)
    try:
        desc = asyncio.run(d.async_scan(_Hass(), CFG))
    finally:
        _restore(saved)
    assert desc["kamers"], "scan must return the proposed rooms"
    assert desc["buiten"][0]["temperatuur"][0] == "sensor.outdoor"


def test_scan_with_coroutine_returning_template():
    saved = _install_template(_TemplateCoro)
    try:
        desc = asyncio.run(d.async_scan(_Hass(), CFG))
    finally:
        _restore(saved)
    assert desc["kamers"]
    lv = next(r for r in desc["kamers"] if r["area"] == "living_room")
    assert lv["climate"] == "climate.living"


if __name__ == "__main__":
    test_scan_with_str_returning_template()
    test_scan_with_coroutine_returning_template()
    print("OK")
