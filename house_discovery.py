"""House discovery: from the Home Assistant floors, areas and entities to a reviewable house description.

Step 1 of generalising the MPC (see the documentation, chapter "Huisbeschrijving"). The script walks over the HA
floor and area registry and proposes, per area, what it is and which entities belong to it:

- **controlled** room: the area has a ``climate`` entity (MPC sets its setpoint);
- **uncontrolled** room: no thermostat, but a plausible room-temperature sensor. MPC cannot heat it, but it can
  predict it and use that prediction for its neighbours (step 2);
- **attic**: the unheated buffer above the top floor (name contains attic/zolder, or its sensor is the engine's
  current attic sensor);
- **outside**: garden, shed, front door, ... (outdoor sensors only);
- **ignore**: an area without anything useful for the model.

Per room the best room-temperature sensor is chosen by rank (a thermostat's own sensor first; sensors inside a
heated box such as AHT/MH-Z19/CO2-module temperatures, processors, printers, plants and inverters last), and all
candidates are kept in ``kandidaten`` so you can see the choice and change it.

The result goes to ``huis.yaml`` next to the apps. The file decides, the script only proposes:

- a first run writes ``huis.yaml``;
- a later run keeps every room that is already in it as it is (your corrections stay) and only adds new areas,
  marked ``nieuw: true``, and lists anything that disappeared under ``verdwenen``.

Run: on AppDaemon start when ``huis.yaml`` is missing, and on the HA event ``mpc_command`` with ``cmd: discover``
(the button "Huis scannen" on the health page).
"""
import json
import os
import re
from datetime import datetime

try:
    import hassapi as hass               # AppDaemon
except ImportError:                      # offline tests and docs
    try:
        import appdaemon.plugins.hass.hassapi as hass
    except ImportError:
        hass = None

import yaml

# One template that returns floors -> areas -> relevant entities, in floor order. Entities: climate, temperature,
# humidity, CO2, window/door contacts, radiator switches/valves and covers (blinds).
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
    {%- set d = e.split('.')[0] -%}{%- set dc = state_attr(e, 'device_class') or '' -%}
    {%- if d == 'climate' or (d in ['sensor', 'binary_sensor'] and dc in ['temperature', 'humidity', 'carbon_dioxide', 'window', 'door', 'opening']) -%}
      {%- set n2.e = n2.e + [[e, dc, state_attr(e, 'friendly_name') or '', states(e)]] -%}
    {%- endif -%}
  {%- endfor -%}
  {%- set ns.out = ns.out + [{'floor': none, 'floor_name': none, 'area': a, 'name': area_name(a), 'entities': n2.e}] -%}
{%- endfor -%}
{{ ns.out | tojson }}
"""

OUTSIDE_WORDS = ("garden", "tuin", "shed", "schuur", "bbq", "front door", "front_door", "voordeur", "terras",
                 "terrace", "balkon", "balcony", "garage", "carport", "oprit", "driveway", "outside", "buiten")
ATTIC_WORDS = ("attic", "zolder", "vliering")
# technical spaces: not a room in the heat model (installation, meter cupboard, server)
TECH_WORDS = ("heating", "verwarming", "meter", "technical", "technische", "installatie", "utility", "server",
              "cv-ruimte", "cv_ruimte")
# climate entities that are equipment, not a room thermostat
NOT_ROOM_CLIMATE = ("heat_pump", "heatpump", "warmtepomp", "boiler", "tado_home", "_dhw", "water_heater")
# words in a sensor's entity id or name that make it a poor room temperature (self-heated or not about the room)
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
        # the humidity sensor of the same device as the chosen temperature, else the best-ranked one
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
    """Turn the registry into a house description (plain dict, ready for YAML).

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
    # attic: an attic area without sensor (or no attic area at all) takes the engine's attic sensors
    if attic_sensors:
        if not attic:
            attic.append({"area": None, "naam": "Zolder", "verdieping": None, "temperatuur": []})
        for at in attic:
            if not at["temperatuur"]:
                at["temperatuur"] = list(attic_sensors)
                at["controleer"] = "sensoren overgenomen uit de engine-config; ze hangen in HA in: " + \
                    ", ".join(f"{s} -> {sensor_area.get(s, '?')}" for s in attic_sensors)
    # zones in the engine that were not found in an area
    found = {r.get("climate") for r in rooms}
    for z in zones:
        if z["climate"] not in found:
            notes.append(f"Zone {z['name']} ({z['climate']}) hangt in HA niet in een ruimte; voeg hem met de hand toe")
    # neighbours: the engine's pairs where both exist, made symmetric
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

    ``bekend`` remembers every area a scan has seen. An area you deleted from the file stays in ``bekend`` and
    therefore does not come back on the next scan. Areas that are no longer in HA are listed under ``verdwenen``.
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


def load_house(path, cfg_zones=None, defaults=None):
    """Read huis.yaml and turn it into the room list for the engine (step 2).

    Controlled rooms come first, in the order of the engine's own ``zones`` config where the ids match (so
    stored per-zone values keep their place), then any other controlled rooms, then the uncontrolled rooms.
    Priors (envelope, solar, internal, emitter) come from the matching config zone; new rooms get defaults,
    scaled by ``oppervlak_m2`` when it is filled in.

    Args:
        path: Location of huis.yaml.
        cfg_zones: The engine's ``zones`` (id, name, climate, floor, envelope, ...), for priors and order.
        defaults: Optional overrides of the new-room priors.

    Returns:
        None when the file is missing or has no controlled room, else a dict:
        rooms (for mpc_core.configure, controlled first), zones (controlled, engine format with climate),
        uncontrolled (id, name, sensor, floor), attic_sensors (list, empty = the house has no attic node: the roof
        sees the outdoor air), notes (list of what was assumed) and signature (to detect a changed topology).
    """
    if not path or not os.path.exists(path):
        return None
    with open(path) as fh:
        desc = yaml.safe_load(fh) or {}
    dflt = dict({"envelope": 8.0, "solar": 0.10, "internal": 0.10, "emitter": 40.0, "envelope_per_m2": 0.6}, **(defaults or {}))
    level = {f.get("id"): int(f.get("niveau", i)) for i, f in enumerate(desc.get("verdiepingen") or [])}
    cfgz = {z["id"]: z for z in (cfg_zones or [])}
    by_climate = {z.get("climate"): z for z in (cfg_zones or [])}
    notes = []
    rooms = [r for r in (desc.get("kamers") or []) if r.get("rol") in ("controlled", "uncontrolled")]
    ids = {r["id"] for r in rooms}

    def prior(r, ctrl):
        """Room dict for configure() from a huis.yaml room and the matching config zone."""
        z = cfgz.get(r["id"]) or (by_climate.get(r.get("climate")) if ctrl else None) or {}
        fl = level.get(r.get("verdieping"), z.get("floor", 0))
        area = r.get("oppervlak_m2")
        out = {"id": r["id"], "name": r.get("naam") or r["id"], "floor": int(fl), "controlled": ctrl,
               "neighbours": [n for n in (r.get("buren") or []) if n in ids and n != r["id"]]}
        for k in ("envelope", "solar", "internal", "emitter"):
            if k in z:
                out[k] = z[k]
            elif k == "envelope" and area:
                out[k] = round(float(area) * dflt["envelope_per_m2"], 1)
            elif not (k == "emitter" and not ctrl):
                out[k] = dflt[k]
        unknown = [n for n in (r.get("buren") or []) if n not in ids]
        if unknown:
            notes.append(f"{out['name']}: buren {', '.join(unknown)} bestaan niet in huis.yaml en zijn genegeerd")
        if ctrl:
            out["climate"] = r.get("climate") or z.get("climate")
            out["sensor"] = r.get("temperatuur")
        else:
            out["sensor"] = r.get("temperatuur")
        return out

    ctrl = [prior(r, True) for r in rooms if r.get("rol") == "controlled" and r.get("climate")]
    if not ctrl:
        return None
    order = {z["id"]: i for i, z in enumerate(cfg_zones or [])}
    ctrl.sort(key=lambda z: order.get(z["id"], len(order)))
    unc = []
    for r in rooms:
        if r.get("rol") != "uncontrolled":
            continue
        if not r.get("temperatuur"):
            notes.append(f"{r.get('naam', r['id'])}: geen temperatuursensor, overgeslagen")
            continue
        unc.append(prior(r, False))
    # shares of sun and internal gains: config zones keep their value, new rooms take theirs from the default
    attic = []
    for at in desc.get("zolder") or []:
        attic += [t for t in (at.get("temperatuur") or []) if t]
    all_rooms = ctrl + unc
    zones = [{k: v for k, v in z.items() if k != "controlled"} for z in ctrl]
    for z in zones:
        base = cfgz.get(z["id"]) or {}
        for k in ("blind", "name"):
            if k in base and k not in z:
                z[k] = base[k]
    sig = {"rooms": [r["id"] for r in all_rooms], "controlled": len(ctrl),
           "floors": sorted({r["floor"] for r in all_rooms}), "attic": bool(attic),
           "pairs": sorted(sorted([r["id"], n]) for r in all_rooms for n in r["neighbours"])}
    sig["pairs"] = [list(x) for x in sorted({tuple(p) for p in sig["pairs"]})]
    return {"rooms": all_rooms, "zones": zones,
            "uncontrolled": [{"id": r["id"], "name": r["name"], "sensor": r["sensor"], "floor": r["floor"]} for r in unc],
            "attic_sensors": attic, "notes": notes, "signature": sig}


HEADER = """# huis.yaml - beschrijving van het huis voor MPC (stap 1 van het generaliseren)
# Gemaakt door house_discovery uit de verdiepingen, ruimtes en entiteiten in Home Assistant.
# Dit bestand beslist; een nieuwe scan voegt alleen nieuwe ruimtes toe (nieuw: true) en laat jouw wijzigingen staan.
#
# rol:          controlled   = thermostaat, MPC stuurt
#               uncontrolled = geen thermostaat, MPC voorspelt de temperatuur en rekent ermee voor de buren
#               (zolder en buiten staan in eigen lijsten; een ruimte weghalen = hier verwijderen of rol: ignore)
# bekend:       alle ruimtes die een scan heeft gezien; wat je weghaalt komt daardoor niet terug bij een nieuwe scan
# temperatuur:  de sensor die de kamertemperatuur is (kandidaten staat erbij, beste eerst, met de waarde bij de scan)
# buren:        kamers die direct warmte uitwisselen (wand, vloer of plafond); één kant noemen is genoeg, het model
#               maakt de koppeling in beide richtingen
# oppervlak_m2: optioneel; bepaalt de breedte in de huistekening en de startwaarden van de fit
# controleer / let_op: punten om na te kijken; haal ze weg als het klopt
"""


def dump(desc):
    """YAML text with the explanatory header."""
    return HEADER + "\n" + yaml.safe_dump(desc, allow_unicode=True, sort_keys=False, width=120)


_Base = hass.Hass if hass is not None else object   # plain object for offline tests and the docs


class HouseDiscovery(_Base):
    """AppDaemon app: scan on start when huis.yaml is missing, and on mpc_command cmd=discover."""

    def initialize(self):
        """Register the event and run a first scan when there is no description yet."""
        self.path = self.args.get("path") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "huis.yaml")
        self.listen_event(self.on_command, "mpc_command")
        if not os.path.exists(self.path):
            self.run_in(lambda kw: self.scan("eerste start"), 30)

    def on_command(self, event, data, kwargs):
        """mpc_command with cmd: discover -> scan now."""
        if (data or {}).get("cmd") == "discover":
            self.scan("handmatig")

    def engine_cfg(self):
        """Zones, attic and outdoor sensor of the running MPC engine (from its app arguments)."""
        try:
            eng = self.get_app(self.args.get("engine", "mpc_engine"))
            return eng.cfg.get("zones", []), eng.cfg.get("t_attic", []), eng.cfg.get("t_out")
        except Exception:
            return [], [], None

    def scan(self, reason):
        """Fetch the registry, propose, merge with the existing file and write it."""
        raw = self.render_template(REGISTRY_TEMPLATE)
        registry = json.loads(raw) if isinstance(raw, str) else raw
        zones, attic, t_out = self.engine_cfg()
        cT = {}
        for a in registry:
            for e in a.get("entities", []):
                if e[0].startswith("climate."):
                    cT[e[0]] = _num(self.get_state(e[0], attribute="current_temperature"))
        prop = propose(registry, zones, attic, t_out, cT)
        existing = None
        if os.path.exists(self.path):
            with open(self.path) as fh:
                existing = yaml.safe_load(fh) or None
        desc = merge(existing, prop)
        with open(self.path, "w") as fh:
            fh.write(dump(desc))
        new = [r["naam"] for r in desc["kamers"] if r.get("nieuw")]
        msg = (f"Huisscan ({reason}): {len(desc['kamers'])} kamers, {len(desc.get('zolder', []))} zolder, "
               f"{len(desc.get('buiten', []))} buiten" + (f"; nieuw: {', '.join(new)}" if new else "") +
               f". Bekijk {self.path}.")
        self.log(msg)
        self.fire_event("mpc_house_scanned", message=msg, path=self.path)
