"""Tests for the house-discovery port of the HACS integration (discovery.py): propose() turns a
floors/areas/entities registry into a house description (controlled rooms with climate, uncontrolled
rooms with a plausible temperature sensor, attic, outside, technical spaces skipped), rank_temp picks
the thermostat's own sensor over a self-heated box sensor, and merge() keeps manual edits while adding
only new areas.

Run:  python3 tests/test_hacs_discovery.py
"""
import importlib.util
import os

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

spec = importlib.util.spec_from_file_location(
    "mpc_heating_discovery", os.path.join(ROOT, "custom_components", "mpc_heating", "discovery.py"))
d = importlib.util.module_from_spec(spec)
spec.loader.exec_module(d)


def _reg():
    return [
        {"floor": "ground_floor", "floor_name": "Begane grond", "area": "living_room", "name": "Woonkamer", "entities": [
            ["climate.living", "", "Thermostaat woonkamer", "heat"],
            ["sensor.livingroom_thermostat_temperature", "temperature", "Thermostaat temperatuur", "20.4"],
            ["sensor.livingroom_aht_temperature", "temperature", "AHT temperatuur", "21.8"],
            ["sensor.livingroom_humidity", "humidity", "Vocht", "45"],
            ["binary_sensor.livingroom_window", "window", "Raam", "off"],
            ["cover.livingroom_blinds", "", "Zonwering", "open"],
        ]},
        {"floor": "ground_floor", "floor_name": "Begane grond", "area": "kitchen", "name": "Keuken", "entities": [
            ["sensor.kitchen_temperature", "temperature", "Keuken temperatuur", "19.9"],
        ]},
        {"floor": "first_floor", "floor_name": "Eerste verdieping", "area": "attic", "name": "Zolder", "entities": [
            ["sensor.attic_temperature", "temperature", "Zolder temperatuur", "16.2"],
        ]},
        {"floor": None, "floor_name": None, "area": "garden", "name": "Tuin", "entities": [
            ["sensor.garden_temperature", "temperature", "Buitentemperatuur", "7.1"],
        ]},
        {"floor": "ground_floor", "floor_name": "Begane grond", "area": "meter_cabinet", "name": "Meterkast", "entities": [
            ["climate.heat_pump", "", "Warmtepomp", "heat"],
            ["sensor.meter_temperature", "temperature", "Meterkast temperatuur", "24.0"],
        ]},
    ]


def test_propose_classifies_areas():
    desc = d.propose(_reg(), zones=[{"id": "living", "name": "Woonkamer", "climate": "climate.living", "neighbours": []}],
                     attic_sensors=["sensor.attic_temperature"], outdoor_sensor="sensor.garden_temperature",
                     climate_T={"climate.living": 20.4})
    roles = {r["area"]: r["rol"] for r in desc["kamers"]}
    assert roles["living_room"] == "controlled"
    assert roles["kitchen"] == "uncontrolled"
    assert desc["buiten"][0]["area"] == "garden" and desc["buiten"][0]["temperatuur"][0] == "sensor.garden_temperature"
    assert desc["zolder"][0]["temperatuur"] == ["sensor.attic_temperature"]
    assert any(s["area"] == "meter_cabinet" for s in desc["overgeslagen"]), "meterkast is technische ruimte"
    lv = next(r for r in desc["kamers"] if r["area"] == "living_room")
    assert lv["climate"] == "climate.living" and lv["id"] == "living", "engine-zone id/name kept"
    assert lv["temperatuur"] == "sensor.livingroom_thermostat_temperature", "thermostaat-sensor wint van AHT"
    assert lv["zonwering"] == ["cover.livingroom_blinds"] and lv["ramen"] == ["binary_sensor.livingroom_window"]
    assert desc["verdiepingen"][0]["niveau"] == 0 and desc["verdiepingen"][1]["niveau"] == 1


def test_rank_temp_prefers_thermostat_sensor():
    s = d.rank_temp("sensor.livingroom_thermostat_temperature", "Thermostaat", "20.4", climate_T=20.4)
    a = d.rank_temp("sensor.livingroom_aht_temperature", "AHT", "21.8", climate_T=20.4)
    assert s > a, "AHT (self-heated box) mag niet winnen"
    assert d.rank_temp("sensor.x", "x", "unavailable") < 0
    assert d.rank_temp("sensor.x", "x", "55.0") < 0, "ongeloofwaardige kamertemperatuur"


def test_merge_keeps_existing_and_adds_new():
    prop = d.propose(_reg())
    first = d.merge(None, prop)
    assert first["bekend"]
    # a new area appears in HA; the kitchen disappears from HA (e.g. merged into the living room)
    existing = dict(first)
    reg2 = [a for a in _reg() if a["area"] != "kitchen"] + [
        {"floor": "ground_floor", "floor_name": "Begane grond", "area": "office", "name": "Kantoor", "entities": [
            ["sensor.office_temperature", "temperature", "Kantoor temperatuur", "20.1"]]}]
    prop2 = d.propose(reg2)
    merged = d.merge(existing, prop2)
    areas = {r["area"] for r in merged["kamers"]}
    assert "kitchen" in areas, "bestaande kamer blijft staan (handmatige edits blijven)"
    office = next(r for r in merged["kamers"] if r["area"] == "office")
    assert office.get("nieuw") is True, "nieuwe ruimte gemarkeerd"
    assert merged.get("verdwenen") == ["kitchen"], "verdwenen uit HA gemeld"
    # and a second scan does not bring the disappeared area back
    merged2 = d.merge(merged, d.propose([a for a in _reg() if a["area"] != "kitchen"]))
    assert "kitchen" not in {r["area"] for r in merged2["kamers"]} or "kitchen" in merged2.get("verdwenen", [])


def test_dump_is_yaml_with_header():
    desc = d.propose(_reg())
    txt = d.dump(desc)
    assert txt.startswith("# huis.yaml")
    import yaml
    back = yaml.safe_load(txt.split("\n", 8)[-1] if False else "\n".join(txt.splitlines()[8:]))
    assert back["kamers"], "yaml round-trip"


if __name__ == "__main__":
    for name, fn in sorted({k: v for k, v in globals().items() if k.startswith("test_")}.items()):
        fn()
        print(f"  ok {name}")
