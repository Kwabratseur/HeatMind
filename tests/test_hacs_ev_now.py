"""'Charge now' is a one-off (v1.41): back to the previous mode once the car reaches its target or
is unplugged after charging in 'now'.

Run: python3 tests/test_hacs_ev_now.py
"""
import asyncio
import importlib.util
import os
import types

HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location("rg_ev_now", os.path.join(HERE, "test_hacs_runtime_guards.py"))
rg = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rg)
actuators, S, FakeStates, FakeServices = rg.actuators, rg.S, rg.FakeStates, rg.FakeServices

MODE = "select.mpc_heating_ev_mode"


def _run(mode, ev, act, previous="solar"):
    table = {MODE: S(mode, previous=previous, options=["cheapest", "solar", "now", "off"])}
    hass = types.SimpleNamespace(states=FakeStates(table))
    hass.services = FakeServices(hass, lambda e, v, c: None)
    out = asyncio.run(actuators._ev_now_done(hass, ev, act))
    sel = [c for c in hass.services.calls if c[2].get("entity_id") == MODE]
    return out, sel


def test_now_stays_while_charging():
    act = {}
    out, sel = _run("now", {"connected": True, "charge": {"reason": "charge now (mode now)"}}, act)
    assert out == {} and sel == [] and act["ev_now_seen"]


def test_back_to_previous_at_target():
    out, sel = _run("now", {"connected": True, "charge": {"reason": "at target"}}, {})
    assert out == {"ev_mode_back": "solar"} and sel[-1][2]["option"] == "solar"


def test_back_after_unplug_only_when_it_was_plugged_in():
    act = {}
    out, sel = _run("now", {"connected": False, "charge": {"reason": "not connected"}}, act)
    assert out == {} and sel == []                     # chosen before plugging in: wait for the car
    act["ev_now_seen"] = True
    out, sel = _run("now", {"connected": False, "charge": {"reason": "not connected"}}, act, previous="now")
    assert out == {"ev_mode_back": "cheapest"} and "ev_now_seen" not in act


def test_other_modes_untouched():
    act = {"ev_now_seen": True}
    out, sel = _run("cheapest", {"connected": True, "charge": {"reason": "at target"}}, act)
    assert out == {} and sel == [] and "ev_now_seen" not in act


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
