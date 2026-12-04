"""Generated house picture: no invented tank temperature, real radiator demand, pills only clickable
for entities that exist, Sankey without the categories the RC model does not separate."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                "custom_components", "mpc_heating"))
from house_render import house_render_v2 as hrv2  # noqa: E402


def test_real_filters_missing_entities():
    hrv2.EXISTING.clear()
    assert hrv2._real("sensor.x") == "sensor.x"            # nothing known: no filtering
    hrv2.EXISTING.update({"sensor.a"})
    assert hrv2._real("sensor.a") == "sensor.a" and hrv2._real("sensor.hf_loss_x") is None
    assert 'data-entity' not in hrv2.pill(0, 0, "1 W", entity="sensor.hf_loss_x")
    assert 'data-entity="sensor.a"' in hrv2.pill(0, 0, "1 W", entity="sensor.a")
    hrv2.EXISTING.clear()


def test_sankey_drops_unmodelled_lanes():
    d = hrv2.sankey_data({"hf": {"walls": 1033, "roof": 313, "floor": 85, "vent": 246, "windows": 0,
                                 "infil": 0, "roofwin": 0, "gain_heating": 8500, "gain_solar": 6,
                                 "gain_electric": 1573, "gain_people": 160, "storage": 8562}})
    names = [t[0] for t in d["takken"]]
    assert "Windows & doors" not in names and "Roof windows" not in names and "Infiltration" not in names
    assert names[0].startswith("Facade")


def test_render_smoke():
    import importlib.util
    import types
    pkg = types.ModuleType("mpcpkg")
    pkg.__path__ = [os.path.join(os.path.dirname(hrv2.__file__), "..")]
    sys.modules.setdefault("mpcpkg", pkg)
    spec = importlib.util.spec_from_file_location("mpcpkg.house", os.path.join(pkg.__path__[0], "house.py"))
    house = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(house)
    cfg = {"rooms": [{"name": "Living", "floor": 0, "controlled": True, "climate": "climate.l", "neighbours": ["Bed"]},
                     {"name": "Bed", "floor": 1, "controlled": True, "climate": "climate.b"}], "t_out": "sensor.t"}
    huis = house.to_house_yaml(cfg)
    inst = {"dak": "punt", "warmtebron": "warmtepomp", "warmtepomp": "tuin", "boilervat": True, "buffer": True,
            "ventilatie": "mechanisch", "pv": "bijgebouw", "batterij": "geen", "ev": False}
    snap = {"T": {"living": 20.1, "bed": 19.0, "buiten": 7}, "sp": {"living": 21}, "rad": {"living": True},
            "hf_loss": {"living": 400}, "wp": {"p": 2000, "hz": 50, "tank": None, "outlet": 35},
            "hf": {"walls": 500, "vent": 100, "storage": 10, "gain_heating": 600}}
    svg = hrv2.doorsnede(huis, inst, snap)
    assert "<svg" in svg and "–" in svg       # unknown DHW tank: a dash, not 40°


def test_first_available_fallback():
    import importlib.util
    spec = importlib.util.spec_from_file_location("mpcpkg.house2", os.path.join(os.path.dirname(hrv2.__file__), "..", "house.py"))
    house = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(house)

    class S:
        def __init__(self, s): self.state = s
    house.set_snapshot({"sensor.a": S("unavailable"), "sensor.b": S("7.1")})
    assert house.first_available(["sensor.a", "sensor.b"]) == "sensor.b"
    house.set_snapshot({})
    assert house.first_available(["sensor.a", "sensor.b"]) == "sensor.a"

    class E:
        data = {"t_out_fallback": ["sensor.a", "sensor.b"], "presence": ["person.x", "person.y"]}
        options = {}
    house.set_snapshot({"sensor.a": S("unknown"), "sensor.b": S("3")})
    cfg = house.effective_config(E())
    assert cfg["t_out_fallback"] == "sensor.b" and cfg["presence"] == ["person.x", "person.y"]
