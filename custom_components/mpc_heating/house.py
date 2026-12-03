"""Pure-python conversion between the config-entry data (wizard rooms) and the house
description formats used by the AppDaemon side:

- ``build_house(data)``   -> the dict ``house_discovery.load_house()`` returns
  (rooms for ``mpc_core.configure``, zones, uncontrolled, attic_sensors, notes)
- ``to_house_yaml(data)`` -> a huis.yaml-compatible dict for ``house_render``
  (the generated house picture / cross-section)

No Home Assistant imports on purpose: the offline tests load this file directly.
"""
import re

ROOM_PRIORS = ("envelope", "solar", "internal", "emitter")


def slug(name):
    """Room id from a display name: lowercase, non-alphanumerics become underscores."""
    return re.sub(r"[^a-z0-9]+", "_", str(name).lower()).strip("_") or "room"


def effective_config(entry):
    """entry.data merged with entry.options (options win).

    The options flow edits rooms/house/sensors without re-running the wizard; upgrades
    only re-ask when the entry version changes (async_migrate_entry), never on a plain
    HACS update of the code.
    """
    return {**(entry.data or {}), **(entry.options or {})}


def build_house(data):
    """Config-entry data -> house dict in the shape house_discovery.load_house() returns.

    Controlled rooms come first (they are the engine zones), then uncontrolled rooms.
    """
    rooms_in = data.get("rooms") or []
    ids = {slug(r.get("name") or r.get("id")) for r in rooms_in}
    rooms, zones, uncontrolled = [], [], []
    for r in rooms_in:
        rid = slug(r.get("name") or r.get("id"))
        ctrl = bool(r.get("controlled", True))
        room = {"id": rid, "name": r.get("name") or rid, "floor": int(r.get("floor") or 0),
                "controlled": ctrl,
                "neighbours": [slug(n) for n in (r.get("neighbours") or []) if slug(n) in ids and slug(n) != rid]}
        for k in ROOM_PRIORS:
            if r.get(k) is not None:
                room[k] = float(r[k])
        if ctrl:
            room["climate"] = r.get("climate")
            zone = {"id": rid, "name": room["name"], "climate": r.get("climate"),
                    "floor": room["floor"]}
            zone.update({k: room[k] for k in ROOM_PRIORS if k in room})
            zones.append(zone)
        else:
            uncontrolled.append({"id": rid, "name": room["name"], "sensor": r.get("sensor"),
                                 "floor": room["floor"]})
        rooms.append(room)
    # mpc_core.configure requires controlled zones first — keep the wizard order within each group
    rooms = [r for r in rooms if r["controlled"]] + [r for r in rooms if not r["controlled"]]
    house = data.get("house") or {}
    return {"rooms": rooms, "zones": zones, "uncontrolled": uncontrolled,
            "attic_sensors": list(house.get("attic") or []), "notes": []}


def to_house_yaml(data):
    """Config-entry data -> huis.yaml-compatible dict (input for house_render: the house picture)."""
    h = build_house(data)
    floors = sorted({r["floor"] for r in h["rooms"]})
    level_id = {f: f"level_{f}" for f in floors}
    verdiepingen = [{"id": level_id[f], "naam": f"niveau {f}", "niveau": f} for f in floors]
    sensor_of = {u["id"]: u.get("sensor") for u in h["uncontrolled"]}
    kamers = []
    for r in h["rooms"]:
        k = {"id": r["id"], "naam": r["name"], "verdieping": level_id.get(r["floor"], "level_0"),
             "rol": "controlled" if r["controlled"] else "uncontrolled",
             "buren": [n for n in r["neighbours"] if any(x["id"] == n for x in h["rooms"])]}
        if r["controlled"]:
            k["climate"] = r.get("climate")
        else:
            k["temperatuur"] = sensor_of.get(r["id"])
        for f in ROOM_PRIORS:
            if f in r:
                k[f] = r[f]
        kamers.append(k)
    buiten = [{"area": "garden", "naam": "garden",
               "temperatuur": [data["t_out"]] if data.get("t_out") else []}]
    return {"versie": 1, "verdiepingen": verdiepingen, "kamers": kamers, "buiten": buiten}


class StatesView:
    """Read-only view over een states-snapshot (dict entity_id -> State), gemaakt op de event
    loop. De engine draait in een executor-thread; hass.states is daar niet thread-safe
    (HA 2026.x geeft dan None terug), dus leest de engine via deze view uit de snapshot."""

    def __init__(self, snap):
        self._snap = snap or {}

    def get(self, entity_id):
        return self._snap.get(entity_id)

    def async_all(self, domain=None):
        return [s for s in self._snap.values()
                if domain is None or s.entity_id.startswith(domain + ".")]


def _available(st):
    return st is not None and st.state not in ("unavailable", "unknown", "")


def entities_ready(cfg, house, snap):
    """(ready, missing): ready when the outdoor sensor (if configured) and at least half of the
    zone thermostats have a real state with a current temperature. Pure, so it is testable."""
    missing = []
    t_out = cfg.get("t_out")
    if t_out and not _available(snap.get(t_out)):
        missing.append(t_out)
    zones = [z.get("climate") for z in house.get("zones", []) if z.get("climate")]
    bad = [e for e in zones if not _available(snap.get(e))
           or snap[e].attributes.get("current_temperature") is None]
    missing.extend(bad)
    ok_zones = len(zones) - len(bad)
    ready = not (t_out and t_out in missing) and (not zones or ok_zones * 2 >= len(zones))
    return ready, missing
