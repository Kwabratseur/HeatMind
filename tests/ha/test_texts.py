"""Every form field, entity, error and action has a text in both languages, and every text is used.

The forms are the real voluptuous schemas and the entities the ones Home Assistant registers, so a new
field or entity without a name, an explanation or an icon fails here and not on a user's screen."""
import json
import os
import re

import pytest
import yaml
from homeassistant.data_entry_flow import section
from homeassistant.helpers import entity_registry as er

from custom_components.mpc_heating import flow_common as fc
from custom_components.mpc_heating import options_flow as of
from harness import houses
from test_ha_setup import DOMAIN, _setup

PKG = os.path.dirname(os.path.abspath(fc.__file__))
ROOMS = [{"name": "Woonkamer", "climate": "climate.w"}, {"name": "Hal"}]
PLACEHOLDER = re.compile(r"{(\w+)}")


def _load(name):
    with open(os.path.join(PKG, name), encoding="utf-8") as fh:
        return json.load(fh)


TEXTS = {lang: _load(f"translations/{lang}.json") for lang in ("en", "nl")}


def every(form):
    """({top-level fields}, {section: fields}) of a subject form for any heat source."""
    top, sections = set(), {}
    for heat in fc.HEAT_SOURCES:
        for tap in fc.SELECTS["dhw_source"]:
            t, s = fields(fc.form_schema(form, {"house": {"heat_source": heat, "dhw_source": tap}}, rooms=ROOMS))
            top |= t
            for name, keys in s.items():
                sections[name] = sections.get(name, set()) | keys
    return top, sections


def forms():
    """{(flow, step): schema} of every form; menus and forms with one obvious choice included."""
    out = {("config", "user"): ["name"], ("config", "reconfigure"): sorted({k for m in fc.HEAT_SOURCES for k in fc.core_sensors({"house": {"heat_source": m}})}),
           ("options", "edit_room"): ["room"], ("options", "remove_room"): ["room"], ("options", "scan_house"): ["add"],
           ("options", "extras"): ["extras"], ("options", "companions"): list(of.COMPANION_KEYS),
           ("options", "control"): fc.control_schema({}), ("options", "outlook"): of.outlook_schema({})}
    for flow in ("config", "options"):
        out |= {(flow, "room"): fc.room_schema(ROOMS)} | {(flow, form): every(form) for form in fc.FORMS if (flow, form) != ("config", "backup")}
    out |= {("options", f"dev_{dev}"): fc.device_schema(dev, None) for dev in fc.DEVICES}
    return out


def fields(schema):
    """({top-level fields}, {section: fields})"""
    if isinstance(schema, tuple):
        return schema
    if isinstance(schema, list):
        return set(schema), {}
    top, sections = set(), {}
    for key, value in schema.schema.items():
        if isinstance(value, section):
            sections[str(key)] = {str(k) for k in value.schema.schema}
        else:
            top.add(str(key))
    return top, sections


@pytest.mark.parametrize("lang", TEXTS)
def test_every_field_has_a_label_and_an_explanation(lang):
    wrong = []
    for (flow, step), schema in forms().items():
        text = TEXTS[lang][flow]["step"][step]
        top, sections = fields(schema)
        places = [(text, top, step)] + [(text["sections"][s], keys, f"{step}/{s}") for s, keys in sections.items()]
        assert set(text.get("sections") or {}) == set(sections), (flow, step)
        for place, keys, where in places:
            for kind in ("data", "data_description"):
                have = set(place.get(kind) or {})
                wrong += [f"{flow}/{where}: {kind} missing for {k}" for k in sorted(keys - have)]
                wrong += [f"{flow}/{where}: {kind} for {k}, which is no field" for k in sorted(have - keys)]
    assert not wrong, "\n".join(wrong)


@pytest.mark.parametrize("lang", TEXTS)
def test_every_step_has_a_title(lang):
    for flow in ("config", "options"):
        for step, text in TEXTS[lang][flow]["step"].items():
            assert text.get("title"), (flow, step)


def test_both_languages_have_the_same_texts():
    def paths(node, at=""):
        if not isinstance(node, dict):
            return {at: sorted(PLACEHOLDER.findall(node))}
        return {p: v for k, x in node.items() for p, v in paths(x, f"{at}/{k}").items()}
    en, nl = paths(TEXTS["en"]), paths(TEXTS["nl"])
    assert set(en) == set(nl), sorted(set(en) ^ set(nl))
    assert not [p for p in en if en[p] != nl[p]], "other placeholders"


def _source(*names):
    return "\n".join(open(os.path.join(PKG, n), encoding="utf-8").read() for n in names)


def test_every_error_has_a_text_and_every_text_an_error():
    known = set(re.findall(r'(?:_invalid|_failed)\("(\w+)"', _source("services.py")))
    known |= {"fit_running", "fit_no_history"}
    known |= set(re.findall(r'translation_key="(\w+)"', _source("__init__.py", "coordinator.py")))
    assert set(TEXTS["en"]["exceptions"]) == known
    for flow in ("config", "options"):
        code = _source("flow_common.py", "options_flow.py", "config_flow.py")
        for key in TEXTS["en"][flow]["error"]:
            assert key.removeprefix("section_") in code, (flow, key)


def test_every_action_has_a_text_and_an_icon():
    services = yaml.safe_load(_source("services.yaml"))
    icons = _load("icons.json")["services"]
    assert set(services) == set(icons) == set(TEXTS["en"]["services"])
    for name, spec in services.items():
        for lang, texts in TEXTS.items():
            text = texts["services"][name]
            keys = set((spec or {}).get("fields") or {})
            assert set(text.get("fields") or {}) == keys, (lang, name)
            assert text["name"] and text["description"]


async def test_every_entity_has_a_name_and_an_icon(hass):
    """With the house that has everything: battery, car, boiler, export limit, supply setpoint."""
    prof = houses.profile("L5")
    entry = await _setup(hass, prof)
    icons = _load("icons.json")["entity"]
    used = {}
    for ent in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id):
        platform, key = ent.domain, ent.translation_key
        assert ent.platform == DOMAIN and ent.has_entity_name and key, ent.entity_id
        used.setdefault(platform, set()).add(key)
        for lang, texts in TEXTS.items():
            text = texts["entity"][platform][key]
            assert text["name"], (lang, ent.entity_id)
            if platform == "select" and "state" in text or platform == "sensor" and "options" in (ent.capabilities or {}):
                assert set(text["state"]) == set(ent.capabilities["options"]), (lang, ent.entity_id)
        assert key in icons[platform], f"no icon for {ent.entity_id}"
    for platform, texts in TEXTS["en"]["entity"].items():
        assert set(texts) == set(icons[platform]) == used[platform], platform
    # and the wiki names every one of them, by its real id (rooms and pairs of rooms as <room>)
    with open(os.path.join(PKG, "..", "..", "docs", "wiki", "Entities.md"), encoding="utf-8") as fh:
        page = set(re.findall(r"`(\w+\.[\w<>]+)`", fh.read()))
    ids = [ent.entity_id for ent in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)]
    rooms = {e.removeprefix("sensor.hf_loss_") for e in ids if e.startswith("sensor.hf_loss_")}
    rooms = "|".join(sorted(rooms, key=len, reverse=True))
    lost = []
    for eid in ids:
        name = re.sub(rf"(?<=voorkeur_)({rooms})$|(?<=hf_loss_)({rooms})$", "<room>", eid)
        name = re.sub(rf"(?<=hf_flow_)({rooms})_({rooms})$", "<room>_<room>", name)
        if name not in page and not re.search(r"ev_day_(tue|wed|thu|fri|sat)$", name):
            lost.append(eid)
    assert not lost, f"not in docs/wiki/Entities.md: {sorted(lost)}"
    assert await hass.config_entries.async_unload(entry.entry_id)
