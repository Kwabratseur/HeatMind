"""Untranslated text: everything a user reads in the English UI must be English (and Dutch in nl).
Covers the config/options flow, services, and texts generated at runtime (scan notes, incidents)."""
import json
import os
import re

import yaml

import importlib.util

HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location("rg_language", os.path.join(HERE, "test_hacs_runtime_guards.py"))
rg = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rg)    # registers the stub HA + package path

PKG = rg.PKG
DUTCH = re.compile(r"\b(de|het|een|niet|geen|voor|wordt|worden|naar|bij|zonder|alleen|ruimte|kamer|kamers|"
                   r"verwarming|warmtepomp|stroom|leeg|optioneel|tussen|boven|onder|uur|dag|dagen|zolder|"
                   r"verdieping|buren|sensoren|controleer|thermostaat)\b", re.I)
ALLOW = {"HeatMind", "HAEO", "HAFO", "Solcast"}


def _strings(d, path=""):
    if isinstance(d, dict):
        for k, v in d.items():
            yield from _strings(v, f"{path}/{k}")
    elif isinstance(d, str):
        yield path, d


def test_strings_json_is_the_english_translation():
    a = json.load(open(os.path.join(PKG, "strings.json")))
    b = json.load(open(os.path.join(PKG, "translations/en.json")))
    assert a == b


def test_every_service_is_translated_in_both_languages():
    services = yaml.safe_load(open(os.path.join(PKG, "services.yaml")))
    for lang in ("en", "nl"):
        tr = json.load(open(os.path.join(PKG, f"translations/{lang}.json")))["services"]
        missing = [s for s in services if s not in tr]
        assert not missing, f"{lang}: services without translation: {missing}"
        for s, spec in services.items():
            fields = set((spec or {}).get("fields") or {})
            assert fields <= set(tr[s].get("fields") or {}), f"{lang}: {s} field translations missing"


def test_no_dutch_in_the_english_ui_text():
    en = json.load(open(os.path.join(PKG, "translations/en.json")))
    bad = [(p, t) for p, t in _strings(en) if DUTCH.search(t) and not any(a in t for a in ALLOW)
           and not re.search(r"\(e\.g\. [^)]*\)", t)]
    assert not bad, bad[:10]


def test_scan_notes_follow_the_ui_language():
    from custom_components.mpc_heating import discovery as d
    nl = "sensoren verschillen meer dan 1 K; kies de juiste kamertemperatuur; vul buren in: met welke kamers " \
         "deelt deze ruimte een wand of vloer?"
    en = d.translate(nl, "en")
    assert en == "sensors differ by more than 1 K; pick the right room temperature; fill in neighbours: which " \
                 "rooms share a wall or floor with this space?"
    assert d.translate(nl, "nl") == nl
    for pat, _rep in d._NL_EN:          # every pattern is reachable and yields English
        assert not DUTCH.search(_rep.replace("\\1", "x").replace("\\2", "y")), _rep
    assert d.translate("Zone Woonkamer (climate.w) hangt in HA niet in een ruimte; voeg hem met de hand toe", "en") \
        == "Zone Woonkamer (climate.w) is not in an area in HA; add it by hand"


def test_scan_rooms_carry_humidity_and_blinds():
    from custom_components.mpc_heating import discovery as d
    desc = {"verdiepingen": [{"id": "f1", "niveau": 1}],
            "kamers": [{"naam": "Study", "verdieping": "f1", "rol": "uncontrolled", "temperatuur": "sensor.t",
                        "vocht": "sensor.h", "zonwering": ["cover.s"], "ramen": ["binary_sensor.w"],
                        "controleer": "sensoren verschillen meer dan 1 K; kies de juiste kamertemperatuur",
                        "area": "study"},
                       {"naam": "Living", "climate": "climate.l", "rol": "controlled", "verdieping": "f1"}]}
    rooms = d.rooms_from_scan(desc, [{"name": "Lounge", "climate": "climate.l"}], "en")
    assert [r["name"] for r in rooms] == ["Study"]
    r = rooms[0]
    assert r["sensor"] == "sensor.t" and r["humidity"] == "sensor.h" and r["blinds"] == ["cover.s"]
    assert r["floor"] == 1 and r["controlled"] is False
    assert r["note"].startswith("sensors differ")


def test_incident_texts_are_english():
    from moprecont import incidents as inc
    for kind in inc.TITLE:
        assert not DUTCH.search(inc.TITLE[kind])
    for cause, t in inc.TEXT.items():
        assert not DUTCH.search(t), cause


if __name__ == "__main__":
    for name, fn in sorted({k: v for k, v in globals().items() if k.startswith("test_")}.items()):
        fn()
        print(f"  ok {name}")
