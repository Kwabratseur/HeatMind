"""Offline test of house_discovery on a snapshot of the HA registry (tests/registry_fixture.json)."""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import house_discovery as hd  # noqa: E402

ZONES = [
    {"id": "living", "name": "Woonkamer", "climate": "climate.livingroom", "neighbours": ["kitchen"]},
    {"id": "kitchen", "name": "Keuken", "climate": "climate.kitchen"},
    {"id": "bedroom", "name": "Slaapkamer", "climate": "climate.bedroom", "neighbours": ["moira", "guest"]},
    {"id": "moira", "name": "Moira", "climate": "climate.laima_office", "neighbours": ["guest"]},
    {"id": "guest", "name": "Logeerkamer", "climate": "climate.guest_room"},
]
ATTIC = ["sensor.sonoff_snzb_02d_temperature_3", "sensor.ruuvitag_92a2_temperature"]


def run():
    reg = json.load(open(os.path.join(HERE, "registry_fixture.json")))
    d = hd.propose(reg, ZONES, ATTIC, "sensor.garden_temperature")
    rooms = {r["id"]: r for r in d["kamers"]}
    assert {k for k, r in rooms.items() if r["rol"] == "controlled"} == {"living", "kitchen", "bedroom", "moira", "guest"}
    assert rooms["living"]["temperatuur"] == "sensor.sonoff_snzb_02d_temperature"
    assert rooms["bedroom"]["temperatuur"] == "sensor.bedroom_thermostat_temperature_temperature"
    assert rooms["moira"]["temperatuur"] == "sensor.sonoff_snzb_02d_temperature_2"
    assert rooms["living"]["zonwering"] == ["cover.blinds_cover"]
    assert rooms["kitchen"]["klep"] == "switch.kitchen_radiator"
    unc = {k for k, r in rooms.items() if r["rol"] == "uncontrolled"}
    assert unc == {"office_jeroen", "bathroom"}, unc
    assert rooms["office_jeroen"]["temperatuur"] == "sensor.sonoff_snzb_02d_temperature_3"
    assert "zoldersensor" in rooms["office_jeroen"]["let_op"]
    assert rooms["bathroom"]["temperatuur"] == "sensor.guest_room_bathroom_temperature"
    assert sorted(rooms["guest"]["buren"]) == ["bedroom", "moira"]
    assert [a["area"] for a in d["zolder"]] == ["corridor_attic"]
    assert d["zolder"][0]["temperatuur"] == ATTIC
    assert {o["area"] for o in d["buiten"]} == {"front_door", "garden", "shed", "bbq"}
    assert {s["area"] for s in d["overgeslagen"]} == {"meter", "heating"}
    assert [f["id"] for f in d["verdiepingen"]] == ["ground_level", "first", "second_floor"]
    example = hd.dump(d)
    assert d["buiten"][2]["temperatuur"][0] == "sensor.garden_temperature"
    # merge: user edits survive, a new area is added as nieuw
    d["kamers"][0]["naam"] = "Aangepast"
    reg2 = reg + [{"floor": "first", "floor_name": "first", "area": "hall", "name": "Overloop",
                   "entities": [["sensor.hall_temperature", "temperature", "Hall Temperature", "18.0"]]}]
    m = hd.merge(d, hd.propose(reg2, ZONES, ATTIC, "sensor.garden_temperature"))
    assert m["kamers"][0]["naam"] == "Aangepast"
    assert m["kamers"][-1]["id"] == "overloop" and m["kamers"][-1]["nieuw"]
    assert len(m["kamers"]) == len(d["kamers"]) + 1
    assert "hall" in m["bekend"]
    hd.yaml.safe_load(hd.dump(m))
    # an area the user deleted (here the attic) does not come back on the next scan
    first = hd.merge(None, hd.propose(reg, ZONES, ATTIC, "sensor.garden_temperature"))
    first["zolder"] = []
    again = hd.merge(first, hd.propose(reg, ZONES, ATTIC, "sensor.garden_temperature"))
    assert again["zolder"] == [] and not any(r.get("nieuw") for r in again["kamers"])
    return example


if __name__ == "__main__":
    text = run()
    print("ok")
    with open(os.path.join(HERE, "huis_voorbeeld.yaml"), "w") as fh:
        fh.write(text)
