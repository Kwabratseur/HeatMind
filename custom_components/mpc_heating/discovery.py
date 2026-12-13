"""House discovery for the HACS integration (pure port of the AppDaemon house_discovery.py).

Step 1 of generalising: walk the HA floors/areas/entities and propose a reviewable house description
(``propose``), merge it with the existing description keeping manual edits (``merge``). The HA-specific
scan (rendering REGISTRY_TEMPLATE, writing the file) lives in the ``mpc_heating.discover_house``
service; this module is pure python and covered by the offline tests.

- **controlled** room: the area has a ``climate`` entity (MPC sets its setpoint);
- **uncontrolled** room: no thermostat, but a plausible room-temperature sensor;
- **attic**: the unheated buffer above the top floor;
- **outside**: garden, shed, ... (outdoor sensors only);
- **ignore/skipped**: an area without anything useful for the model.
"""
import re
from datetime import datetime

# One template that returns floors -> areas -> relevant entities, in floor order. Rendered by the
# discover_house service via HA's template engine. Entities: climate, cover, and sensors/binary_sensors
# with device_class temperature/humidity/carbon_dioxide/window/door/opening, plus radiator switches.
REGISTRY_TEMPLATE = r"""
{%- set ns = namespace(out=[], seen=[]) -%}
{%- for f in floors() -%}
  {%- for a in floor_areas(f) -%}
    {%- set ns.seen = ns.seen + [a] -%}
    {%- set n2 = namespace(e=[]) -%}
    {%- for e in area_entities(a) -%}
      {%- set d = e.split('.')[0] -%}{%- set dc = state_attr(e, 'device_class') or '' -%}{%- set fn = state_attr(e, 'friendly_name') or '' -%}
      {%- if d in ['climate', 'cover'] or (d in ['sensor', 'binary_sensor'] and dc in ['temperature', 'humidity', 'carbon_dioxide', 'window', 'door', 'opening']) or (d == 'switch' and (e ~ ' ' ~ fn) | lower is search('radiator|valve|klep|heating|verwarming')) -%}
        {%- set n2.e = n2.e + [[e, dc, fn, states(e)]] -%}
      {%- endif -%}
    {%- endfor -%}
    {%- set ns.out = ns.out + [{'floor': f, 'floor_name': floor_name(f), 'area': a, 'name': area_name(a), 'entities': n2.e}] -%}
  {%- endfor -%}
{%- endfor -%}
{%- for a in areas() if a not in ns.seen -%}
  {%- set n2 = namespace(e=[]) -%}
  {%- for e in area_entities(a) -%}
    {%- set d = e.split('.')[0] -%}{%- set dc = state_attr(e, 'device_class') or '' -%}{%- set fn = state_attr(e, 'friendly_name') or '' -%}
    {%- if d in ['climate', 'cover'] or (d in ['sensor', 'binary_sensor'] and dc in ['temperature', 'humidity', 'carbon_dioxide', 'window', 'door', 'opening']) or (d == 'switch' and (e ~ ' ' ~ fn) | lower is search('radiator|valve|klep|heating|verwarming')) -%}
      {%- set n2.e = n2.e + [[e, dc, fn, states(e)]] -%}
    {%- endif -%}
  {%- endfor -%}
  {%- set ns.out = ns.out + [{'floor': none, 'floor_name': none, 'area': a, 'name': area_name(a), 'entities': n2.e}] -%}
{%- endfor -%}
{{ ns.out | tojson }}
"""

OUTSIDE_WORDS = ("garden", "tuin", "shed", "schuur", "bbq", "front door", "front_door", "voordeur", "terras",
                 "terrace", "balkon", "balcony", "garage", "carport", "oprit", "driveway", "outside", "buiten")
ATTIC_WORDS = ("attic", "zolder", "vliering")
TECH_WORDS = ("heating", "verwarming", "meter", "technical", "technische", "installatie", "utility", "server",
              "cv-ruimte", "cv_ruimte")
NOT_ROOM_CLIMATE = ("heat_pump", "heatpump", "warmtepomp", "boiler", "tado_home", "_dhw", "water_heater")
BAD_TEMP = ("aht", "mh_z19", "mh-z19", "co2_temperature", "co2 temperature", "processor", "cpu", "octoprint",
            "plant", "inverter", "exhaust", "fan", "boiler", "tank", "water", "printer", "3dp", "target", "battery")
GOOD_TEMP = ("thermostat", "sonoff", "snzb", "ruuvi", "tp357", "air quality", "air_quality", "aqara")
FLOOR_ORDER = (("basement", -1), ("kelder", -1), ("ground", 0), ("begane", 0), ("parterre", 0),
               ("first", 1), ("eerste", 1), ("second", 2), ("tweede", 2), ("third", 3), ("derde", 3),
               ("attic", 9), ("zolder", 9))


def _num(v):
    """Float of a state, or None when it is not a number (unknown, unavailable)."""
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def floor_level(fid, name):
    """Order of a floor from its id/name (ground = 0, first = 1, ...); unknown floors go last."""
    s = f"{fid} {name}".lower()
    for w, lvl in FLOOR_ORDER:
        if w in s:
            return lvl
    m = re.search(r"(-?\d+)", s)
    return int(m.group(1)) if m else 5


def rank_temp(eid, name, state, climate_T=None):
    """Score of a temperature sensor as room temperature (higher is better; < 0 = not usable)."""
    v = _num(state)
    if v is None:
        return -10
    s = f"{eid} {name}".lower()
    score = 0.0
    if any(w in s for w in BAD_TEMP):
        score -= 5
    if any(w in s for w in GOOD_TEMP):
        score += 3
    if "thermostat" in s:
        score += 5                        # the sensor a thermostat regulates on is the room temperature
    if not 5 <= v <= 32:                  # implausible for a room
        score -= 5
    if climate_T is not None and abs(v - climate_T) < 0.15:
        score += 4                        # this is (almost certainly) the thermostat's own sensor
    return score


def slug(s):
    """Lower-case id from a name."""
    return re.sub(r"[^a-z0-9]+", "_", str(s).lower()).strip("_") or "ruimte"


def _room_entities(room, ents, cT, good):
    """Fill temperature/humidity/CO2/windows/valve/blinds of a room dict from the area's entities."""
    hums = [e for e in ents if e[0].startswith("sensor.") and e[1] == "humidity"]
    co2s = [e for e in ents if e[0].startswith("sensor.") and e[1] == "carbon_dioxide"]
    wins = [e[0] for e in ents if e[0].startswith("binary_sensor.") and e[1] in ("window", "door", "opening")]
    valves = [e[0] for e in ents if e[0].startswith("switch.")]
    covers = [e[0] for e in ents if e[0].startswith("cover.")]
    if good:
        room["temperatuur"] = good[0][0]
        vals = [_num(e[3]) for e in good[:3]]
        if len(good) > 1 and max(vals) - min(vals) > 1.0:
            room["controleer"] = "sensoren verschillen meer dan 1 K; kies de juiste kamertemperatuur"
    if hums:
        twin = [e for e in hums if good and e[0].replace("humidity", "temperature") == good[0][0]]
        room["vocht"] = (twin or sorted(hums, key=lambda e: -rank_temp(e[0], e[2], 20.0)))[0][0]
    if co2s:
        ok = [e for e in co2s if _num(e[3]) is not None and _num(e[3]) < 1999]
        room["co2"] = (ok or co2s)[0][0]
        if not ok:
            room.setdefault("controleer", "CO2-sensor staat op zijn maximum of is niet beschikbaar")
    if wins:
        room["ramen"] = wins
    if valves:
        room["klep"] = valves[0]
    if covers:
        room["zonwering"] = covers


def propose(registry, zones=None, attic_sensors=(), outdoor_sensor=None, climate_T=None):
    """Turn the registry into a house description (plain dict, ready for YAML/JSON storage).

    Args:
        registry: list of {floor, floor_name, area, name, entities: [[entity_id, device_class, name, state]]}.
        zones: the engine's current zones (id, name, climate, neighbours); ids, names and neighbours are kept.
        attic_sensors: the engine's current attic sensors.
        outdoor_sensor: the engine's outdoor sensor (marks its area as outside).
        climate_T: {climate entity: current_temperature}, to recognise a thermostat's own sensor.

    Returns:
        dict with floors, rooms (controlled + uncontrolled), attic, outside, skipped areas and review notes.
    """
    zones = zones or []
    attic_sensors = list(attic_sensors or [])
    climate_T = climate_T or {}
    by_climate = {z["climate"]: z for z in zones}
    floors, rooms, attic, outside, skipped, notes = {}, [], [], [], [], []
    used_ids = set()
    sensor_area = {}
    for a in registry:
        for e in a.get("entities") or []:
            sensor_area[e[0]] = a.get("name") or a.get("area")
    for a in registry:
        ents = a.get("entities") or []
        name = a.get("name") or a.get("area")
        lname = f"{a.get('area')} {name}".lower()
        fid = a.get("floor")
        if fid and fid not in floors:
            floors[fid] = {"id": fid, "naam": a.get("floor_name") or fid, "niveau": floor_level(fid, a.get("floor_name"))}
        climates = [e for e in ents if e[0].startswith("climate.")]
        equip = [e for e in climates if any(w in e[0] for w in NOT_ROOM_CLIMATE) or e[3] == "unavailable"]
        climates = [e for e in climates if e not in equip]
        temps = [e for e in ents if e[0].startswith("sensor.") and e[1] == "temperature"]
        cT = climate_T.get(climates[0][0]) if climates else None
        ranked = sorted(temps, key=lambda e: -rank_temp(e[0], e[2], e[3], cT))
        good = [e for e in ranked if rank_temp(e[0], e[2], e[3], cT) >= 0]
        cand = [f"{e[0]} ({e[3]})" for e in ranked]
        here_attic = [e[0] for e in temps if e[0] in attic_sensors]
        if any(w in lname for w in OUTSIDE_WORDS) or (outdoor_sensor and any(e[0] == outdoor_sensor for e in temps)):
            ok = [e for e in temps if _num(e[3]) is not None and -35 <= _num(e[3]) <= 50
                  and not any(w in f"{e[0]} {e[2]}".lower() for w in BAD_TEMP)]
            ok.sort(key=lambda e: e[0] != outdoor_sensor)          # the engine's outdoor sensor first
            outside.append({"area": a["area"], "naam": name, "temperatuur": [e[0] for e in ok][:3]})
            continue
        if any(w in lname for w in ATTIC_WORDS) and not climates:
            attic.append({"area": a["area"], "naam": name, "verdieping": fid,
                          "temperatuur": [e[0] for e in good][:2], "kandidaten": cand})
            continue
        if not climates and any(w in lname for w in TECH_WORDS):
            skipped.append({"area": a["area"], "naam": name, "reden": "technische ruimte"
                            + (f" (o.a. {equip[0][0]})" if equip else "")})
            if here_attic:
                notes.append(f"{name}: {', '.join(here_attic)} hangt hier, maar de engine gebruikt hem als zoldersensor")
            continue
        if climates:
            cl = climates[0][0]
            z = by_climate.get(cl)
            room = {"id": z["id"] if z else slug(a["area"]), "naam": z["name"] if z else name, "area": a["area"],
                    "verdieping": fid, "rol": "controlled", "climate": cl}
            if len(climates) > 1:
                notes.append(f"{name}: meer dan één thermostaat ({', '.join(c[0] for c in climates)}); de eerste is gekozen")
        elif good:
            room = {"id": slug(name), "naam": name, "area": a["area"], "verdieping": fid, "rol": "uncontrolled"}
        else:
            skipped.append({"area": a["area"], "naam": name, "reden": "geen thermostaat en geen bruikbare temperatuursensor"})
            continue
        while room["id"] in used_ids:
            room["id"] += "_2"
        used_ids.add(room["id"])
        _room_entities(room, ents, cT, good)
        if here_attic:
            room["let_op"] = (f"{', '.join(here_attic)} is nu de zoldersensor van de engine, maar hangt in deze kamer; "
                              "kies voor de zolder een andere sensor of zet deze kamer op rol: ignore")
        own = slug(name).split("_") + slug(a["area"]).split("_")
        chosen = [room.get(k) for k in ("temperatuur", "vocht", "co2") if room.get(k)]
        foreign = sorted({e for e in chosen
                          if any(w in e for w in ("guest_room", "bedroom", "living", "kitchen", "office", "babyroom"))
                          and not any(w in e for w in own)})
        if foreign:
            room["let_op"] = ((room.get("let_op", "") + "; ") if room.get("let_op") else "") + \
                             "gekozen sensoren dragen de naam van een andere kamer (klopt de toewijzing in HA?): " + ", ".join(foreign)
        room["oppervlak_m2"] = None
        room["buren"] = []
        room["kandidaten"] = cand
        rooms.append(room)
    if attic_sensors:
        if not attic:
            attic.append({"area": None, "naam": "Zolder", "verdieping": None, "temperatuur": []})
        for at in attic:
            if not at["temperatuur"]:
                at["temperatuur"] = list(attic_sensors)
                at["controleer"] = "sensoren overgenomen uit de engine-config; ze hangen in HA in: " + \
                    ", ".join(f"{s} -> {sensor_area.get(s, '?')}" for s in attic_sensors)
    found = {r.get("climate") for r in rooms}
    for z in zones:
        if z["climate"] not in found:
            notes.append(f"Zone {z['name']} ({z['climate']}) hangt in HA niet in een ruimte; voeg hem met de hand toe")
    ids = {r["id"] for r in rooms}
    byid = {r["id"]: r for r in rooms}
    for z in zones:
        for n in z.get("neighbours", []) or []:
            if z["id"] in ids and n in ids:
                if n not in byid[z["id"]]["buren"]:
                    byid[z["id"]]["buren"].append(n)
                if z["id"] not in byid[n]["buren"]:
                    byid[n]["buren"].append(z["id"])
    for r in rooms:
        if r["rol"] == "uncontrolled" and not r["buren"]:
            r["controleer"] = (r.get("controleer", "") + "; " if r.get("controleer") else "") + \
                              "vul buren in: met welke kamers deelt deze ruimte een wand of vloer?"
    fl = sorted(floors.values(), key=lambda f: f["niveau"])
    if not any(r["rol"] == "uncontrolled" for r in rooms):
        notes.append("Geen ongestuurde ruimtes gevonden")
    return {"versie": 1, "gescand": datetime.now().isoformat(timespec="minutes"),
            "verdiepingen": fl, "kamers": rooms, "zolder": attic, "buiten": outside,
            "overgeslagen": skipped, "opmerkingen": notes}


def _areas(desc):
    """All HA areas a description mentions (rooms, attic, outside, skipped)."""
    return {r.get("area") for k in ("kamers", "zolder", "buiten", "overgeslagen") for r in desc.get(k) or []} - {None}


def merge(existing, proposal):
    """Keep ``existing`` as it is and add only areas that were never seen before (marked nieuw).

    ``bekend`` remembers every area a scan has seen. An area you deleted from the description stays in
    ``bekend`` and therefore does not come back on the next scan. Areas that are no longer in HA are
    listed under ``verdwenen``.
    """
    if not existing:
        return dict(proposal, bekend=sorted(_areas(proposal)))
    known = set(existing.get("bekend") or []) | _areas(existing)
    out = dict(existing)
    out["gescand"] = proposal["gescand"]
    out["opmerkingen"] = proposal["opmerkingen"]
    used = _areas({k: existing.get(k) for k in ("kamers", "zolder", "buiten")})
    out["overgeslagen"] = [r for r in proposal.get("overgeslagen", []) if r.get("area") not in used]
    for key in ("kamers", "zolder", "buiten"):
        out[key] = list(existing.get(key) or []) + \
                   [dict(r, nieuw=True) for r in proposal[key] if r.get("area") not in known]
    seen = _areas(proposal)
    out["verdwenen"] = sorted(r.get("area") for r in existing.get("kamers", []) if r.get("area") and r.get("area") not in seen)
    if not out["verdwenen"]:
        out.pop("verdwenen")
    out["bekend"] = sorted(known | seen)
    fl_known = {f["id"] for f in existing.get("verdiepingen", [])}
    out["verdiepingen"] = list(existing.get("verdiepingen", [])) + [f for f in proposal["verdiepingen"] if f["id"] not in fl_known]
    return out


HEADER = """# huis.yaml - beschrijving van het huis voor MPC (stap 1 van het generaliseren)
# Gemaakt door de mpc_heating.discover_house-service uit de verdiepingen, ruimtes en entiteiten in HA.
# Dit bestand beslist; een nieuwe scan voegt alleen nieuwe ruimtes toe (nieuw: true) en laat jouw wijzigingen staan.
#
# rol:          controlled   = thermostaat, MPC stuurt
#               uncontrolled = geen thermostaat, MPC voorspelt de temperatuur en rekent ermee voor de buren
# bekend:       alle ruimtes die een scan heeft gezien; wat je weghaalt komt daardoor niet terug bij een nieuwe scan
# temperatuur:  de sensor die de kamertemperatuur is (kandidaten staat erbij, beste eerst, met de waarde bij de scan)
# buren:        kamers die direct warmte uitwisselen (wand, vloer of plafond); een kant noemen is genoeg
# controleer / let_op: punten om na te kijken; haal ze weg als het klopt
"""


def dump(desc):
    """YAML text with the explanatory header."""
    import yaml
    return HEADER + "\n" + yaml.safe_dump(desc, allow_unicode=True, sort_keys=False, width=120)


async def async_scan(hass, cfg):
    """Render the registry template and propose a house description (no storage). Used by the
    discover_house service and the options flow's "Scan house" step."""
    import inspect
    import json
    from homeassistant.helpers.template import Template
    from moprecont.house import build_house
    rendered = Template(REGISTRY_TEMPLATE, hass).async_render()
    raw = await rendered if inspect.isawaitable(rendered) else rendered
    registry = json.loads(raw) if isinstance(raw, str) else raw
    climate_T = {}
    for a in registry:
        for e in a.get("entities") or []:
            if e[0].startswith("climate."):
                st = hass.states.get(e[0])
                climate_T[e[0]] = st.attributes.get("current_temperature") if st else None
    zones = build_house(cfg).get("zones", [])
    attic = (cfg.get("house") or {}).get("attic") or []
    return propose(registry, zones, attic, cfg.get("t_out"), climate_T)


# the scan's review texts are written in Dutch (the description's language); English for every other
# UI language. Ordered: longer patterns first.
_NL_EN = [
    (r"sensoren verschillen meer dan 1 K; kies de juiste kamertemperatuur",
     "sensors differ by more than 1 K; pick the right room temperature"),
    (r"CO2-sensor staat op zijn maximum of is niet beschikbaar", "CO2 sensor is at its maximum or unavailable"),
    (r"technische ruimte \(o\.a\. (.+)\)", r"technical space (e.g. \1)"),
    (r"technische ruimte", "technical space"),
    (r"(.+): (.+) hangt hier, maar de engine gebruikt hem als zoldersensor",
     r"\1: \2 is in this area, but the engine uses it as the attic sensor"),
    (r"(.+): meer dan één thermostaat \((.+)\); de eerste is gekozen",
     r"\1: more than one thermostat (\2); the first one was chosen"),
    (r"geen thermostaat en geen bruikbare temperatuursensor", "no thermostat and no usable temperature sensor"),
    (r"(.+) is nu de zoldersensor van de engine, maar hangt in deze kamer; kies voor de zolder een andere sensor of zet deze kamer op rol: ignore",
     r"\1 is the engine's attic sensor but sits in this room; pick another attic sensor or leave this room out"),
    (r"gekozen sensoren dragen de naam van een andere kamer \(klopt de toewijzing in HA\?\): (.+)",
     r"chosen sensors carry another room's name (is the area right in HA?): \1"),
    (r"sensoren overgenomen uit de engine-config; ze hangen in HA in: (.+)",
     r"sensors taken from the engine config; in HA they are in: \1"),
    (r"Zone (.+) \((.+)\) hangt in HA niet in een ruimte; voeg hem met de hand toe",
     r"Zone \1 (\2) is not in an area in HA; add it by hand"),
    (r"vul buren in: met welke kamers deelt deze ruimte een wand of vloer\?",
     "fill in neighbours: which rooms share a wall or floor with this space?"),
    (r"Geen ongestuurde ruimtes gevonden", "No rooms without a thermostat found"),
]


def translate(text, lang="en"):
    """A scan note in the UI language: Dutch as written, English for anything else. Notes joined
    with '; ' are translated part by part."""
    if not text or str(lang).lower().startswith("nl"):
        return text
    import re
    parts = str(text).split("; ")
    out, i = [], 0
    while i < len(parts):
        for j in range(len(parts), i, -1):          # the longest run of parts that is one note
            chunk = "; ".join(parts[i:j])
            hit = next((re.sub(f"^{pat}$", rep, chunk) for pat, rep in _NL_EN if re.fullmatch(pat, chunk)), None)
            if hit is not None:
                out.append(hit)
                i = j
                break
        else:
            out.append(parts[i])
            i += 1
    return "; ".join(out)


def rooms_from_scan(desc, existing_rooms, lang="nl"):
    """Scan rooms that are not in the config yet, in config-flow room format:
    [{"name", "floor", "controlled", "climate"?, "sensor"?, "humidity"?, "blinds"?, "neighbours": [],
    "area", "note"?}] - the humidity sensor and blinds the scan found in the area come along.
    A room counts as known when its name (slug) or its climate entity is already configured."""
    known_names = {slug(r.get("name")) for r in existing_rooms or []}
    known_climate = {r.get("climate") for r in existing_rooms or [] if r.get("climate")}
    levels = {f["id"]: f.get("niveau", 0) for f in desc.get("verdiepingen") or []}
    out = []
    for k in desc.get("kamers") or []:
        if slug(k.get("naam")) in known_names or (k.get("climate") and k.get("climate") in known_climate):
            continue
        lvl = levels.get(k.get("verdieping"), 0)
        room = {"name": k.get("naam"), "floor": max(0, min(6, int(lvl if lvl is not None else 0))),
                "controlled": k.get("rol") == "controlled", "neighbours": [], "area": k.get("area")}
        if k.get("climate"):
            room["climate"] = k["climate"]
        if k.get("temperatuur"):
            room["sensor"] = k["temperatuur"]
        if k.get("vocht"):
            room["humidity"] = k["vocht"]
        if k.get("zonwering"):
            room["blinds"] = list(k["zonwering"])
        note = "; ".join(x for x in (k.get("controleer"), k.get("let_op")) if x)
        if note:
            room["note"] = translate(note, lang)
        out.append(room)
    return out
