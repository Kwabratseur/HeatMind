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
    assert not any("water" in b[0] for b in d["bronnen"])


def test_sankey_names_the_heat_out_of_the_heating_water():
    d = hrv2.sankey_data({"hf": {"walls": 1000, "gain_heating": 900, "gain_water": 900, "gain_electric": 300, "storage": 200}})
    lanes = {b[0]: b[1] for b in d["bronnen"]}
    assert lanes["Heating water (stored heat)"] == 900 and lanes["Heating (radiators)"] == 0


def test_sankey_tells_storage_from_what_nobody_can_place():
    """moprecont 1.32 splits what the balance leaves over; with an older one everything counts as storage."""
    hf = {"walls": 700, "vent": 200, "gain_heating": 900, "gain_electric": 800, "storage": 800, "stored": 500, "outside": 220, "unexplained": 80}
    lanes = lambda hf: ({b[0]: b[1] for b in hrv2.sankey_data({"hf": hf})["bronnen"]}, {t[0]: t[1] for t in hrv2.sankey_data({"hf": hf})["takken"]})
    into, out = lanes(hf)
    assert out["Thermal mass (stored)"] == 500 and out["Appliances outside the rooms"] == 220 and out["Unexplained"] == 80
    assert sum(into.values()) == sum(out.values())
    into, out = lanes(dict(hf, storage=-300, stored=-260, outside=0, unexplained=-40, gain_heating=0, gain_electric=600))
    assert into["Thermal mass (discharge)"] == 260 and into["Unexplained"] == 40 and "Unexplained" not in out
    assert sum(into.values()) == sum(out.values())
    into, out = lanes({k: v for k, v in hf.items() if k not in ("stored", "outside", "unexplained")})
    assert out["Thermal mass (stored)"] == 800 and "Unexplained" not in out


def test_the_page_draws_the_same_lanes_as_the_snapshot():
    """The page rebuilds the Sankey every minute from the status sensor: every lane has to be known on both sides."""
    import inspect
    import re
    from house_render import build_overview
    js = open(build_overview.__file__, encoding="utf-8").read()
    js = js[js.index("function sankeyLanes(hf)"):js.index("let sankeyWas")]
    py = inspect.getsource(hrv2.sankey_data)
    lane = r"""["']((?:[A-Z])[^"']+)["'], (?:-?n\(|-?hf|water|-?sto|-?un\b|-?opslag|-?onbekend|elders)"""
    assert sorted(re.findall(lane, js)) == sorted(re.findall(lane, py)) and len(re.findall(lane, js)) == 17


def test_render_smoke():
    import types
    pkg = types.ModuleType("mpcpkg")
    pkg.__path__ = [os.path.join(os.path.dirname(hrv2.__file__), "..")]
    sys.modules.setdefault("mpcpkg", pkg)
    from moprecont import house  # moved to the moprecont library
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
    from moprecont import house  # moved to the moprecont library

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


def _render(rooms, T, flows):
    from moprecont import house  # moved to the moprecont library
    huis = house.to_house_yaml({"rooms": rooms, "t_out": "sensor.t"})
    inst = {"dak": "punt", "warmtepomp": "tuin", "boilervat": True, "buffer": True, "ventilatie": "mechanisch"}
    return hrv2.doorsnede(huis, inst, {"T": T, "hf": {"flows": flows}, "wp": {}})


def test_vertical_flow_arrow_on_shared_floor_and_direction():
    import re as _re
    rooms = [{"name": "Kitchen", "floor": 0, "controlled": True, "climate": "climate.k", "neighbours": ["Office"]},
             {"name": "Office", "floor": 1, "controlled": True, "climate": "climate.o"},
             {"name": "Top", "floor": 2, "controlled": False, "sensor": "sensor.t2", "neighbours": ["Office"]}]
    svg = _render(rooms, {"kitchen": 20, "office": 19, "top": 18, "buiten": 5}, {"office>kitchen": -40.0})
    # kitchen (floor 0) -> office (floor 1) heat goes UP across the floor between them (y of the kitchen top)
    paths = _re.findall(r'stroke="#C9A0DC" stroke-width="[\d.]+" stroke-dasharray="0 999" marker-end="url\(#pijl\)"', svg)
    assert paths, "internal flow arrows drawn"
    assert "Ground floor" in [z[0] for z in hrv2.ZOOMS] and "First floor" in [z[0] for z in hrv2.ZOOMS]


def test_many_floors_stay_on_canvas():
    import re as _re
    rooms = [{"name": f"R{i}", "floor": i, "controlled": True, "climate": f"climate.r{i}"} for i in range(6)]
    svg = _render(rooms, {f"r{i}": 20 for i in range(6)} | {"buiten": 5}, {})
    ys = [float(v) for v in _re.findall(r' y="(-?[\d.]+)"', svg)]
    assert min(ys) > -1, min(ys)
    assert len(hrv2.ZOOMS) == 3 + 6


def test_distribution_pipes_follow_flow_not_heat_pump():
    rooms = [{"name": "Kitchen", "floor": 0, "controlled": True, "climate": "climate.k"}]
    from moprecont import house  # moved to the moprecont library
    huis = house.to_house_yaml({"rooms": rooms, "t_out": "sensor.t"})
    inst = {"dak": "punt", "warmtepomp": "tuin", "boilervat": True, "buffer": True, "ventilatie": "mechanisch"}
    base = {"T": {"kitchen": 19, "buiten": 5}, "hf": {}}
    # heat pump off, radiator asks for heat: the distribution runs (from the buffer)
    on = hrv2.doorsnede(huis, inst, {**base, "wp": {"p": 0}, "rad": {"kitchen": True}})
    off = hrv2.doorsnede(huis, inst, {**base, "wp": {"p": 0}, "rad": {"kitchen": False}})
    assert on.count('class="pipe aan"') > off.count('class="pipe aan"') > -1
    # a configured flow entity wins
    noflow = hrv2.doorsnede(huis, inst, {**base, "wp": {"p": 0}, "rad": {"kitchen": True}, "cv_flow": False})
    assert noflow.count('class="pipe aan"') < on.count('class="pipe aan"')


def test_info_panel_only_real_entities_and_passive_radiator():
    from moprecont import house
    cfg = {"rooms": [{"name": "Living", "floor": 0, "controlled": True, "climate": "climate.l", "neighbours": ["Hal"]},
                     {"name": "Hal", "floor": 0, "controlled": False, "passive": True, "emitter": 20,
                      "neighbours": ["Living"]}], "t_out": "sensor.t"}
    huis = house.to_house_yaml(cfg)
    for k in huis["kamers"]:
        k["passief"] = k["naam"] == "Hal"
    inst = {"dak": "punt", "warmtebron": "warmtepomp", "warmtepomp": "tuin", "boilervat": True, "buffer": False,
            "ventilatie": "mechanisch", "pv": "geen", "batterij": "geen", "ev": False, "rc_muren": 6.3}
    snap = {"T": {"living": 20.1, "buiten": 5}, "sp": {"living": 21}, "rad": {"living": True},
            "hf": {"gains": 900, "losses": 1700, "storage": -400, "walls": 700}, "vent": 120}
    hrv2.EXISTING.clear()
    hrv2.EXISTING.update({"climate.l", "sensor.t", hrv2.STATUS_ENT})
    svg = hrv2.doorsnede(huis, inst, snap)
    hrv2.EXISTING.clear()
    assert "sensor.hf_" not in svg                       # no AppDaemon-era entities anywhere
    assert f'data-entity="{hrv2.STATUS_ENT}"' in svg      # balance rows open HeatMind's status
    assert "no valve" in svg and "no sensor · estimated" in svg
    assert "Rc 6.3" in svg and "house.yaml" not in svg


def test_plant_room_moves_the_equipment_into_that_room():
    """With a plant room the tank, buffer and manifold are drawn (scaled) inside that room, the attic
    label drops "plant", and without an outdoor unit no garden heat pump is drawn."""
    from moprecont import house
    cfg = {"rooms": [{"name": "Living", "floor": 0, "controlled": True, "climate": "climate.l", "neighbours": ["Bed"]},
                     {"name": "Bed", "floor": 1, "controlled": True, "climate": "climate.b", "neighbours": ["Corridor"]},
                     {"name": "Corridor", "floor": 1, "controlled": False}], "t_out": "sensor.t"}
    huis = house.to_house_yaml(cfg)
    pid = next(k["id"] for k in huis["kamers"] if k["naam"] == "Corridor")
    snap = {"T": {"living": 20.1, "bed": 19.0, "buiten": 7}, "sp": {"living": 21}, "rad": {"living": True},
            "hf_loss": {}, "wp": {"p": 2000, "hz": 50, "tank": 50, "outlet": 35},
            "hf": {"walls": 500, "vent": 100, "storage": 10, "gain_heating": 600}}
    base = {"dak": "punt", "boilervat": True, "buffer": True, "ventilatie": "mechanisch", "pv": "geen", "ev": False}
    svg = hrv2.doorsnede(huis, dict(base, warmtebron="cv", warmtepomp="zolder", buitendeel=False, plant_room=pid), snap)
    assert '<g class="plant" transform=' in svg and "gas boiler" in svg
    assert "attic / plant" not in svg and "heat pump (garden)" not in svg
    svg2 = hrv2.doorsnede(huis, dict(base, warmtebron="warmtepomp", warmtepomp="tuin", buitendeel=True, plant_room=pid), snap)
    assert "heat pump (garden)" in svg2 and '<g class="plant"' in svg2
    # the attic is the roof space: no strip, a lower roof, so the picture is shorter
    h = lambda sv: float(sv.split('viewBox="0 0 1600 ', 1)[1].split('"', 1)[0])
    assert h(svg2) < h(hrv2.doorsnede(huis, dict(base, warmtebron="warmtepomp", warmtepomp="tuin"), snap)) - 150
    svg3 = hrv2.doorsnede(huis, dict(base, warmtebron="warmtepomp", warmtepomp="tuin"), snap)
    assert "attic / plant" in svg3 and '<g class="plant"' not in svg3


def test_unknown_values_do_not_break_the_house_picture():
    """Right after setup sensors can be without state: None values must fall back, not crash the render."""
    from moprecont import house
    huis = house.to_house_yaml({"rooms": [{"name": "Living", "floor": 0, "controlled": True, "climate": "climate.l"}],
                                "t_out": "sensor.loft"})
    snap = {"T": {"living": None, "buiten": None}, "sp": {"living": None},
            "wp": {"p": None, "hz": None, "tank": None, "outlet": None}, "hf": {"walls": None}}
    svg = hrv2.doorsnede(huis, {"dak": "punt", "warmtebron": "warmtepomp", "warmtepomp": "tuin"}, snap)
    assert "<svg" in svg


def test_plant_follows_config():
    import types
    R = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    for n, p in (("custom_components", R + "/custom_components"),
                 ("custom_components.mpc_heating", R + "/custom_components/mpc_heating")):
        m = types.ModuleType(n); m.__path__ = [p]; sys.modules.setdefault(n, m)
    from custom_components.mpc_heating import house_page as hp
    from moprecont import house
    cfg = {"rooms": [{"name": "Living", "floor": 0, "controlled": True, "climate": "climate.l",
                      "emitter_types": ["floor", "hvac_split"], "blinds": ["cover.a"]}],
           "house": {"heat_source": "gas_boiler", "dhw_source": "same", "outdoor_unit": False}}
    huis = house.to_house_yaml(cfg)
    inst = {}
    hp._plant_from_config(cfg, huis, inst)
    rows = dict((r[0], r[1]) for r in inst["plant_rows"])
    assert rows["heating"] == "gas boiler" and rows["hot water"] == "gas boiler"     # combi: no tank
    assert inst["boilervat"] is False and inst["buffer"] is False and inst["pv"] == "geen"
    assert "underfloor" in rows["emitters"] and rows["cooling"] == "airco split" and rows["blinds"] == "1 room(s)"
    assert huis["kamers"][0]["blinds"] == ["cover.a"]
    svg = hrv2.doorsnede(huis, {**inst, "dak": "punt"}, {})
    assert "underfloor heating" in svg and "split unit" in svg and "<title>blinds</title>" in svg


def _house(rooms, inst, snap):
    from moprecont import house
    huis = house.to_house_yaml({"rooms": rooms, "t_out": "sensor.t"})
    for k in huis["kamers"]:
        src = next(r for r in rooms if r["name"] == k["naam"])
        k.update({q: src[q] for q in ("emitter_types", "vocht", "co2") if q in src})
    base = {"dak": "punt", "warmtepomp": "tuin", "boilervat": True, "buffer": True, "ventilatie": "mechanisch"}
    return hrv2.doorsnede(huis, {**base, **inst}, {"wp": {}, **snap})


def test_air_quality_emitters_and_estimated_flows():
    """Humidity and CO2 of a room, every emitter type, and the flow between rooms without a value."""
    rooms = [{"name": "Kitchen", "floor": 0, "controlled": True, "climate": "climate.k", "neighbours": ["Living", "Bed"],
              "emitter_types": ["convector", "hvac_water"], "vocht": "sensor.rh", "co2": "sensor.co2"},
             {"name": "Living", "floor": 0, "controlled": True, "climate": "climate.l",
              "emitter_types": ["radiator", "convector"]},
             {"name": "Bed", "floor": 1, "controlled": True, "climate": "climate.b"}]
    snap = {"T": {"kitchen": 20, "living": 22, "bed": 17, "buiten": 5},
            "rh": {"kitchen": 55}, "co2": {"kitchen": 900}}
    svg = _house(rooms, {}, {**snap, "hf": {}})
    assert "fan coil" in svg and "RH 55%" in svg and "900 ppm" in svg
    up = _house(rooms, {}, {**snap, "hf": {"flows": {"kitchen>living": -80.0, "bed>kitchen": -60.0}}})
    down = _house(rooms, {}, {**snap, "hf": {"flows": {"kitchen>living": 80.0, "bed>kitchen": 60.0}}})
    assert len({svg, up, down}) == 3, "the direction of a flow shows"


def test_kitchen_hood_panels_and_hot_water():
    rooms = [{"name": "Kitchen", "floor": 0, "controlled": True, "climate": "climate.k", "neighbours": ["Living"]},
             {"name": "Living", "floor": 0, "controlled": True, "climate": "climate.l"}]
    snap = {"T": {"kitchen": 20, "living": 20, "buiten": 5}, "hf": {"dhw": 1800}}
    pitched = _house(rooms, {"keukenafzuig": "buiten", "pv": "dak"}, snap)
    flat = _house(rooms, {"keukenafzuig": "buiten", "pv": "dak", "dak": "plat"}, snap)
    for svg in (pitched, flat):
        assert "kitchen hood" in svg and "hot water 1800 W" in svg and "solar panels" in svg
    assert "kitchen hood" not in _house(rooms, {}, snap)


def test_pill_opens_the_entity_of_its_live_value():
    assert 'data-entity="sensor.a"' in hrv2.pill(0, 0, "1", live={"e": "sensor.a"})
    assert "data-entity" not in hrv2.pill(0, 0, "1", live={"e": "sensor.a", "m": "x"})


def test_order_of_the_rooms_on_a_floor():
    """Neighbours get a shared wall where that is possible; no room is lost where it is not."""
    from house_render.house_render import ordenen
    rooms = lambda *ids: [{"id": i} for i in ids]
    assert ordenen([], {}) == []
    row = ordenen(rooms("a", "b", "c"), {"a": ["b"], "b": ["a", "c"], "c": ["b"]})
    assert row in (["a", "b", "c"], ["c", "b", "a"]), row
    # b touches three rooms and has only two sides: the third one stands at the end
    star = ordenen(rooms("a", "b", "c", "d"), {"b": ["a", "c", "d"], "a": ["b"], "c": ["b"], "d": ["b"]})
    assert sorted(star) == ["a", "b", "c", "d"], star
    assert abs(star.index("a") - star.index("b")) == 1 and star[-1] != "b", star
    # a room that touches nothing is still drawn
    assert sorted(ordenen(rooms("a", "b", "c"), {"a": ["b"], "b": ["a"]})) == ["a", "b", "c"]


if __name__ == "__main__":
    for name, fn in sorted({k: v for k, v in globals().items() if k.startswith("test_")}.items()):
        fn()
        print(f"  ok {name}")
