"""Tests for custom_components/mpc_heating/house.py: the wizard's room list must convert
to the same house description house_discovery.load_house() produces (engine format) and
to a huis.yaml-compatible dict for house_render (the generated house picture).
house.py is loaded directly from its file path because the package __init__ imports
homeassistant, which is not installed in CI.

Run:  python3 tests/test_hacs_house.py
"""
import importlib.util
import os

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
HOUSE_PY = os.path.join(ROOT, "custom_components", "mpc_heating", "house.py")

spec = importlib.util.spec_from_file_location("mpc_heating_house", HOUSE_PY)
house = importlib.util.module_from_spec(spec)
spec.loader.exec_module(house)

DATA = {
    "name": "Home Heating MPC",
    "t_out": "sensor.outdoor_temperature",
    "rooms": [
        {"name": "Woonkamer", "floor": 0, "controlled": True, "climate": "climate.livingroom",
         "sensor": "sensor.room_temperature", "envelope": 14.8, "solar": 0.30, "internal": 0.32,
         "emitter": 80.0, "neighbours": ["Keuken"]},
        {"name": "Keuken", "floor": 0, "controlled": True, "climate": "climate.kitchen",
         "sensor": "sensor.kitchen_temp", "envelope": 11.6, "solar": 0.25, "internal": 0.30,
         "emitter": 60.0, "neighbours": ["Woonkamer"]},
        {"name": "Zolder", "floor": 2, "controlled": False, "sensor": "sensor.attic_temperature",
         "envelope": 5.0, "solar": 0.0, "internal": 0.0, "emitter": 0.0, "neighbours": []},
    ],
    "house": {"floor_envelope": 2.9, "calibration": 1.47, "attic": ["sensor.attic_temperature"]},
}


def test_slug():
    assert house.slug("Woonkamer") == "woonkamer"
    assert house.slug("Logeer kamer 2!") == "logeer_kamer_2"
    assert house.slug("") == "room"


def test_build_house_engine_format():
    h = house.build_house(DATA)
    assert [z["id"] for z in h["zones"]] == ["woonkamer", "keuken"], "geregelde kamers eerst, als zones"
    assert [u["id"] for u in h["uncontrolled"]] == ["zolder"]
    assert len(h["rooms"]) == 3
    living = h["rooms"][0]
    assert living["controlled"] is True and living["climate"] == "climate.livingroom"
    assert living["neighbours"] == ["keuken"], "buur-naam wordt naar id vertaeld"
    assert living["envelope"] == 14.8 and living["emitter"] == 80.0
    assert h["zones"][0]["envelope"] == 14.8, "priors ook in de zone (engine-format)"
    assert h["attic_sensors"] == ["sensor.attic_temperature"]
    assert h["uncontrolled"][0]["sensor"] == "sensor.attic_temperature"


def test_build_house_self_neighbour_dropped():
    data = {"rooms": [{"name": "Kamer", "floor": 0, "controlled": True,
                       "climate": "climate.x", "neighbours": ["Kamer", "Bestaat niet"]}]}
    h = house.build_house(data)
    assert h["rooms"][0]["neighbours"] == [], "eigen id en onbekende buren worden weggelaten"


def test_to_house_yaml_shape():
    y = house.to_house_yaml(DATA)
    assert y["versie"] == 1
    assert [v["niveau"] for v in y["verdiepingen"]] == [0, 2]
    ids = {k["id"] for k in y["kamers"]}
    assert ids == {"woonkamer", "keuken", "zolder"}
    zolder = next(k for k in y["kamers"] if k["id"] == "zolder")
    assert zolder["rol"] == "uncontrolled" and zolder["temperatuur"] == "sensor.attic_temperature"
    assert zolder["verdieping"] == "level_2"
    living = next(k for k in y["kamers"] if k["id"] == "woonkamer")
    assert living["rol"] == "controlled" and living["climate"] == "climate.livingroom"
    assert living["buren"] == ["keuken"]
    assert living["envelope"] == 14.8
    assert y["buiten"][0]["temperatuur"] == ["sensor.outdoor_temperature"]


def test_controlled_first_regardless_of_wizard_order():
    data = {"rooms": [
        {"name": "Zolder", "floor": 2, "controlled": False, "sensor": "sensor.attic"},
        {"name": "Woonkamer", "floor": 0, "controlled": True, "climate": "climate.living"},
        {"name": "Badkamer", "floor": 1, "controlled": False, "sensor": "sensor.bath"},
    ]}
    h = house.build_house(data)
    ctrl = [r["controlled"] for r in h["rooms"]]
    assert ctrl == [True, False, False], "geregeld eerst, ook als de wizard ze anders invoerde"
    assert [z["id"] for z in h["zones"]] == ["woonkamer"]
    assert [u["id"] for u in h["uncontrolled"]] == ["zolder", "badkamer"]


def test_empty_rooms_is_valid():
    h = house.build_house({})
    assert h["rooms"] == [] and h["zones"] == [] and h["attic_sensors"] == []
    y = house.to_house_yaml({})
    assert y["kamers"] == [] and y["verdiepingen"] == []


class _Entry:
    def __init__(self, data, options=None):
        self.data = data
        self.options = options or {}


def test_effective_config_options_win():
    e = _Entry({"name": "x", "rooms": [{"name": "A"}], "t_out": "sensor.old"},
               {"rooms": [{"name": "B"}], "t_out": "sensor.new"})
    cfg = house.effective_config(e)
    assert cfg["rooms"] == [{"name": "B"}] and cfg["t_out"] == "sensor.new" and cfg["name"] == "x"
    assert house.effective_config(_Entry(DATA)) == DATA, "zonder options = data ongewijzigd"


if __name__ == "__main__":
    for name, fn in sorted({k: v for k, v in globals().items() if k.startswith("test_")}.items()):
        fn()
        print(f"  ok {name}")
    print("test_hacs_house: alle tests geslaagd")
