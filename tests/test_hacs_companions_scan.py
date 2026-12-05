"""House scan -> rooms (the integration's discovery module)."""
import os

def test_rooms_from_scan():
    import importlib.util
    import types
    base = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "custom_components", "mpc_heating")
    spec = importlib.util.spec_from_file_location("disc_t", os.path.join(base, "discovery.py"))
    disc = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(disc)
    desc = {"verdiepingen": [{"id": "first", "niveau": 1}],
            "kamers": [{"naam": "Bedroom", "verdieping": "first", "rol": "controlled", "climate": "climate.bed",
                        "temperatuur": "sensor.bed_t", "area": "bed"},
                       {"naam": "Hall", "verdieping": "first", "rol": "uncontrolled", "temperatuur": "sensor.hall",
                        "area": "hall", "controleer": "vul buren in"},
                       {"naam": "Kitchen", "verdieping": "first", "rol": "controlled", "climate": "climate.k", "area": "k"}]}
    rooms = disc.rooms_from_scan(desc, [{"name": "Keuken", "climate": "climate.k"}])
    assert [r["name"] for r in rooms] == ["Bedroom", "Hall"]
    assert rooms[0] == {"name": "Bedroom", "floor": 1, "controlled": True, "neighbours": [], "area": "bed",
                        "climate": "climate.bed", "sensor": "sensor.bed_t"}
    assert rooms[1]["controlled"] is False and rooms[1]["note"] == "vul buren in"


if __name__ == "__main__":
    test_rooms_from_scan()
    print("  ok test_rooms_from_scan")
