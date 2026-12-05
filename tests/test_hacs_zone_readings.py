"""Regression: _zone_readings must never produce None temps/setpoints.

Live bug (v1.0.7/1.0.8): controlled rooms read the climate entity's *state* ("heat")
instead of its current_temperature attribute -> _num() returned None -> run_cycle()
 crashed with TypeError("type NoneType doesn't define __round__ method") and
sensor.mpc_heating_plan went to 'error'.

Builds minimal stub `homeassistant` modules, loads engine.py as part of the package
(without executing the real __init__.py), and runs a full shadow cycle against a
fake hass whose climate entities have state 'heat'.

Run:  python3 tests/test_hacs_zone_readings.py   (needs numpy)
"""
import importlib
import os
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PKG = os.path.join(ROOT, "custom_components", "mpc_heating")

STUBS = {
    "homeassistant/__init__.py": "",
    "homeassistant/core.py": "class HomeAssistant: pass\nclass ServiceCall: pass\ndef callback(f): return f\n",
    "homeassistant/config_entries.py": "class ConfigEntry: pass\n",
    "homeassistant/helpers/__init__.py": "",
    "homeassistant/helpers/storage.py": "class Store:\n    def __init__(self, *a): pass\n    async def async_load(self): return None\n    async def async_save(self, d): pass\n",
}


def _import_engine():
    tmp = tempfile.mkdtemp()
    for rel, content in STUBS.items():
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
    try:
        return importlib.import_module("custom_components.mpc_heating.engine")
    finally:
        sys.path.remove(tmp)


engine = _import_engine()


class FakeState:
    def __init__(self, state, **attrs):
        self.state = state
        self.attributes = attrs


class FakeStates:
    def __init__(self, table):
        self.table = table

    def get(self, ent):
        return self.table.get(ent)


class FakeHass:
    def __init__(self, table):
        self.states = FakeStates(table)
        self.tasks = []

    def async_create_task(self, coro):
        self.tasks.append(coro)
        coro.close()


class FakeEntry:
    entry_id = "TEST"

    def __init__(self, data):
        self.data = data
        self.options = {}


DATA = {
    "rooms": [
        {"name": "Living room", "floor": 0, "controlled": True, "climate": "climate.livingroom",
         "envelope": 14.8, "solar": 0.30, "internal": 0.32, "emitter": 80},
        {"name": "kitchen", "floor": 0, "controlled": True, "climate": "climate.kitchen",
         "envelope": 11.6, "solar": 0.25, "internal": 0.30, "emitter": 60},
        {"name": "bathroom", "floor": 1, "controlled": False, "sensor": "sensor.bath_temp"},
    ],
    "house": {"floor_envelope": 2.9, "calibration": 1.47},
    "t_out": "sensor.t_out",
    "price": "sensor.price",
}

TABLE = {
    # climate entities: state is the HVAC mode, temperature lives in attributes
    "climate.livingroom": FakeState("heat", current_temperature=21.3, temperature=21.5),
    "climate.kitchen": FakeState("heat", current_temperature=20.1, temperature=21.5),
    "sensor.bath_temp": FakeState("18.2"),
    "sensor.t_out": FakeState("5.4"),
    "sensor.price": FakeState("0.34"),
}


def _make():
    return engine.ShadowEngine(FakeHass(TABLE), FakeEntry(DATA))


def test_zone_readings_use_climate_current_temperature():
    temps, sps, names = _make()._zone_readings()
    assert names == ["Living room", "kitchen", "bathroom"], names
    assert temps[0] == 21.3 and temps[1] == 20.1, temps  # not None, not 20.0-default via crash path
    assert temps[2] == 18.2, temps
    assert sps == [21.5, 21.5], sps
    assert all(t is not None for t in temps) and all(s is not None for s in sps)


def test_zone_readings_survive_unavailable_climate():
    table = dict(TABLE)
    table["climate.livingroom"] = FakeState("unavailable")
    table["climate.kitchen"] = FakeState("heat")  # no attributes at all
    temps, sps, names = engine.ShadowEngine(FakeHass(table), FakeEntry(DATA))._zone_readings()
    assert all(t is not None for t in temps), temps
    assert all(s is not None for s in sps), sps
    assert temps[0] == 20.0 and temps[1] == 20.0  # fallback, geen None
    assert sps[0] == 21.0 and sps[1] == 21.0


def test_run_cycle_no_round_none_crash():
    eng = _make()
    summary = eng.run_cycle()
    assert "error" not in summary, summary.get("error")
    assert summary["measured"]["Living room"] == 21.3, summary["measured"]
    assert summary["setpoints"]["Living room"] == 21.5, summary["setpoints"]
    assert summary["optimised"] in (True, False)  # baseline mag, crash niet


def test_run_cycle_never_touches_event_loop_api():
    # live bug (v1.0.9): run_cycle runs in an executor thread; calling
    # hass.async_create_task from there raised RuntimeError and killed the plan
    import asyncio
    hass = FakeHass(TABLE)
    eng = engine.ShadowEngine(hass, FakeEntry(DATA))
    eng.run_cycle()
    assert hass.tasks == [], "run_cycle must not call hass.async_create_task from a worker thread"
    assert eng._dirty, "trust update should mark the store dirty"
    asyncio.run(eng.async_save_if_dirty())
    assert not eng._dirty


EXTRAS_DATA = {
    **DATA,
    "extras": {
        "fan": {"entity": "fan.vent", "co2": "sensor.co2", "co2_guard": ["sensor.co2_room"],
                "levels": [20, 50, 100], "qv_per_pct": 2.0},
        "blinds": {"entity": "cover.blinds"},
        "cooling": {"climate": "climate.hp", "t_indoor": "sensor.t_in", "rh_indoor": "sensor.rh_in"},
        "boiler": {"entity": "number.dhw_sp", "tank": "sensor.tank"},
        "ev": {"plan": "sensor.ev_plan"},
    },
}

EXTRAS_TABLE = {
    **TABLE,
    "fan.vent": FakeState("on", percentage=35),
    "sensor.co2": FakeState("800"),
    "sensor.co2_room": FakeState("750"),
    "cover.blinds": FakeState("open", current_position=100),
    "sensor.t_in": FakeState("21.0"),
    "sensor.rh_in": FakeState("45"),
    "number.dhw_sp": FakeState("48"),
    "sensor.tank": FakeState("52"),
    "sensor.ev_plan": FakeState("unknown", forecast=[
        {"time": "2026-12-01T22:00:00+01:00", "value": 3.7},
        {"time": "2026-12-01T23:00:00+01:00", "value": 0.0}]),
}


def test_run_cycle_with_extras():
    eng = engine.ShadowEngine(FakeHass(EXTRAS_TABLE), FakeEntry(EXTRAS_DATA))
    summary = eng.run_cycle()
    assert "error" not in summary, summary.get("error")
    ex = summary["extras"]
    assert set(("fan", "blinds", "cooling", "boiler", "ev")) <= set(ex), list(ex)
    assert ex["fan"]["level"] in (20.0, 50.0, 100.0), ex["fan"]
    assert ex["fan"]["current"] == 35.0
    # blinds: a position, or explicitly left where they are (the plan's blinds model now runs here
    # too: FakeHass used to lack .config, which silently disabled the fan/blinds models)
    assert ex["blinds"]["position"] is not None or ex["blinds"].get("fixed"), ex["blinds"]
    assert ex["cooling"]["active"] is False, ex["cooling"]   # december: geen zomer
    assert ex["boiler"]["sp"] is not None and 45.0 <= ex["boiler"]["sp"] <= 60.0, ex["boiler"]
    assert ex["boiler"]["tank"] == 52.0
    assert isinstance(ex["ev"]["plan"], list) and ex["ev"]["plan"], ex["ev"]
    assert eng._act["dhw_comfort_until"] == 0.0   # tank stabiel, geen comfortvloer


if __name__ == "__main__":
    for name, fn in sorted(list(globals().items())):
        if name.startswith("test_") and callable(fn):
            fn()
            print(f"  ok {name}")
    print("test_hacs_zone_readings: alle tests geslaagd")
