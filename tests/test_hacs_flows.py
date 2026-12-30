"""Config/options flow forms: room validation, sections, control and device forms, and a full
options-menu round trip. Uses a permissive homeassistant stub (any selector class accepts any args).

Run:  python3 -m pytest tests/test_hacs_flows.py
"""
import asyncio
import importlib
import os
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

SELECTOR = '''
class _Any:
    def __init__(self, *a, **k): self.a, self.k = a, k
    def __call__(self, v): return v
class _Dict(dict):
    def __init__(self, *a, **k): super().__init__(*a, **k)
def __getattr__(name):
    if name.endswith("Config") or name.endswith("Dict"):
        return _Dict
    if name.endswith("Type") or name.endswith("Mode"):
        return types.SimpleNamespace(TEXT="text", BOX="box", SLIDER="slider", NUMBER="number", DROPDOWN="dropdown", LIST="list")
    return _Any
import types
'''
FLOW = '''
class _Flow:
    hass = None
    def __init_subclass__(cls, **kw): super().__init_subclass__(); cls.handler = kw.get("domain")
    def async_show_menu(self, step_id, menu_options, description_placeholders=None):
        return {"type": "menu", "step_id": step_id, "menu_options": menu_options}
    def async_show_form(self, step_id, data_schema=None, errors=None, description_placeholders=None):
        return {"type": "form", "step_id": step_id, "data_schema": data_schema, "errors": errors or {}}
    def async_create_entry(self, title, data):
        return {"type": "create_entry", "data": data}
    def async_abort(self, reason): return {"type": "abort", "reason": reason}
    async def async_set_unique_id(self, *a, **k): return None
    def _abort_if_unique_id_configured(self): return None
class ConfigEntry:
    def __init__(self, data=None, options=None): self.data, self.options = data or {}, options or {}
class ConfigEntryState: LOADED = "loaded"
class ConfigFlow(_Flow): pass
class OptionsFlow(_Flow): pass
'''
STUBS = {
    "homeassistant/__init__.py": "",
    "homeassistant/core.py": "def callback(f): return f\nclass HomeAssistant: pass\n",
    "homeassistant/config_entries.py": FLOW,
    "homeassistant/data_entry_flow.py": "class section:\n    def __init__(self, schema, opts=None): self.schema, self.opts = schema, opts\n",
    "homeassistant/helpers/__init__.py": "",
    "homeassistant/helpers/selector.py": SELECTOR,
}


VOL = '''
class _Marker(str):
    def __new__(cls, key, default=None, description=None):
        o = super().__new__(cls, key); o.default, o.description = default, description; return o
class Optional(_Marker): pass
class Required(_Marker): pass
class Schema:
    def __init__(self, schema): self.schema = schema
'''


def _load():
    tmp = tempfile.mkdtemp()
    try:
        import voluptuous  # noqa: F401
    except ImportError:                       # CI has it; a bare sandbox may not
        STUBS["voluptuous/__init__.py"] = VOL
    for rel, content in STUBS.items():
        p = os.path.join(tmp, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        open(p, "w").write(content)
    saved = {k: v for k, v in sys.modules.items() if k.startswith(("homeassistant", "custom_components", "voluptuous"))}
    for k in saved:
        del sys.modules[k]
    sys.path[:0] = [tmp, ROOT]
    # import the flow modules without running the package __init__ (needs the full HA)
    pkg = types.ModuleType("custom_components.mpc_heating")
    pkg.__path__ = [os.path.join(ROOT, "custom_components", "mpc_heating")]
    cc = types.ModuleType("custom_components")
    cc.__path__ = [os.path.join(ROOT, "custom_components")]
    sys.modules["custom_components"], sys.modules["custom_components.mpc_heating"] = cc, pkg
    try:
        fc = importlib.import_module("custom_components.mpc_heating.flow_common")
        of = importlib.import_module("custom_components.mpc_heating.options_flow")
        cf = importlib.import_module("custom_components.mpc_heating.config_flow")
        ce = importlib.import_module("homeassistant.config_entries")
    finally:
        sys.path.remove(tmp)
        sys.path.remove(ROOT)
        for k in [k for k in sys.modules if k.startswith(("homeassistant", "custom_components", "voluptuous"))]:
            del sys.modules[k]
        sys.modules.update(saved)
    return fc, of, cf, ce


fc, of, cf, ce = _load()


class _St:
    def __init__(self, attrs, state="20"): self.attributes, self.state = attrs, state


class _Hass:
    """Every entity exists with a number, unless given (tests/ha/test_flows.py tests the checks themselves)."""

    def __init__(self, states=None):
        self.states = types.SimpleNamespace(
            get=lambda e: (states or {}).get(e) or _St({"current_temperature": 20.0} if e.startswith("climate.") else {}),
            async_all=lambda: [])


of.MPCOptionsFlow.hass = _Hass()


def run(c):
    return asyncio.run(c)


def test_validate_room():
    rooms = [{"name": "Woonkamer", "climate": "climate.wk", "controlled": True}]
    assert fc.validate_room(None, {"name": ""}, rooms)["name"] == "name_required"
    assert fc.validate_room(None, {"name": "woonkamer", "controlled": False, "sensor": "sensor.x"}, rooms)["name"] == "name_taken"
    assert fc.validate_room(None, {"name": "Woonkamer", "climate": "climate.wk", "controlled": True}, rooms,
                            editing="Woonkamer") == {}
    assert fc.validate_room(None, {"name": "Hal", "controlled": True}, rooms)["climate"] == "climate_required"
    # no sensor: allowed as an unmeasured room, but it needs a neighbour to be estimated from
    assert fc.validate_room(None, {"name": "Hal", "controlled": False}, rooms)["base"] == "neighbours_required_unmeasured"
    assert fc.validate_room(None, {"name": "Hal", "controlled": False, "neighbours": ["Woonkamer"]}, rooms) == {}
    r = fc.room_from_input({"name": "Hal", "controlled": False, "passive": True, "neighbours": ["Woonkamer"]})
    assert r["passive"] is True
    assert fc.room_from_input({"name": "K", "controlled": True, "passive": True})["passive"] is False
    r = fc.room_from_input({"name": "Bad", "controlled": False, "sensor": "sensor.b", "shower": True,
                            "humidity": "sensor.b_rh"})
    assert r["shower"] is True and r.get("humidity") == "sensor.b_rh"
    # split unit per room: kept with hvac_split ticked, dropped otherwise
    r = fc.room_from_input({"name": "Slk", "controlled": True, "climate": "climate.s",
                            "emitter_types": ["radiator", "hvac_split"], "split_cap_w": "2500", "split_eer": 3.6})
    assert r["split_cap_w"] == 2500.0 and r["split_eer"] == 3.6
    r = fc.room_from_input({"name": "Slk", "controlled": True, "climate": "climate.s",
                            "emitter_types": ["radiator"], "split_cap_w": 2500})
    assert "split_cap_w" not in r
    h = _Hass({"climate.k": _St({})})
    assert fc.validate_room(h, {"name": "K", "climate": "climate.k", "controlled": True}, rooms)["sensor"] == "climate_no_temperature"


def test_symmetric_neighbours():
    rooms = fc.symmetric_neighbours([{"name": "A", "neighbours": ["B"]}, {"name": "B"}])
    assert rooms[1]["neighbours"] == ["A"]


def test_sections_flatten_roundtrip():
    assert fc.form_input("heating_details", {}, {"supply": {"hp_outlet": "sensor.out"}})["hp_outlet"] == "sensor.out"
    assert fc.form_input("energy", {}, {"gains": {"internal_gains": "sensor.g"}})["internal_gains"] == ["sensor.g"]
    assert fc.form_input("presence", {}, {"presence_predict": True}) == {"presence_predict": True}
    assert fc.form_schema("heating_details", {"hp_outlet": "sensor.out"}) is not None


def test_control_stores_only_changes():
    out = fc.control_from_input({"master_offset": 0.8, "gate_sun_w": 2000, "master_max_writes": 40,
                                 "fit_time": "03:20:00"})
    assert out == {"gate_sun_w": 2000.0, "master_max_writes": 40}
    assert fc.control_from_input({"fit_time": "04:00:00"}) == {"fit_time": "04:00"}


def test_device_forms():
    assert fc.device_from_input("fan", {}) is None
    cur = {"entity": "fan.wtw", "custom_key": 1}
    block = fc.device_from_input("fan", {"entity": "fan.wtw", "volume": 300, "co2_guard_ppm": 1200}, cur)
    assert block["volume"] == 300.0 and "co2_guard_ppm" not in block and block["custom_key"] == 1
    for dev in fc.DEVICES:
        fc.device_schema(dev, {})


def test_price_model_market_entity_preserves_the_block():
    assert fc.device_from_input("price_model", {"market": "sensor.market"}) == {"market": "sensor.market"}
    block = fc.device_from_input("price_model", {"actual": "sensor.buy", "market": "sensor.market"})
    assert block == {"actual": "sensor.buy", "market": "sensor.market"}
    assert "market" in {str(k) for k in fc.device_schema("price_model", {}).schema}


def test_device_specs_wellformed_and_labelled():
    """Every DEVICES spec must be one real HA selectors accept: a known kind ('room'/'text'/'choice'),
    a bool/number default, or entity domains that are plain lower-case domain strings. A default value
    in the domain position (e.g. ("Sell First", None)) makes device_schema build an EntitySelector
    whose domain list contains None; real HA rejects that (vol.All(cv.ensure_list, [str])) and the
    options form dies with an empty Error dialog. The stub above accepts any selector args, so the
    table itself is asserted here. Every field also needs a label in strings.json and both translations."""
    import json
    import re
    kinds = {"room", "text", "choice"}
    for dev, fields in fc.DEVICES.items():
        for k, spec in fields.items():
            assert isinstance(spec, tuple) and spec, (dev, k)
            head = spec[0]
            if head in kinds:
                if head == "choice":
                    assert isinstance(spec[1], list) and spec[1] and \
                        all(isinstance(o, str) for o in spec[1]), (dev, k)
                elif head == "text":
                    assert len(spec) > 1 and isinstance(spec[1], str), (dev, k)
                continue
            if isinstance(head, (bool, int, float)):
                continue
            for d in spec:                       # entity selector domains
                if d == "multi":
                    continue
                assert isinstance(d, str) and re.fullmatch(r"[a-z][a-z0-9_]*", d), (dev, k, d)
    root = os.path.join(ROOT, "custom_components", "mpc_heating")
    for name in ("strings.json", os.path.join("translations", "en.json"),
                 os.path.join("translations", "nl.json")):
        with open(os.path.join(root, name)) as fh:
            steps = json.load(fh)["options"]["step"]
        for dev, fields in fc.DEVICES.items():
            data = steps[f"dev_{dev}"]["data"]
            for k in fields:
                assert k in data, (name, dev, k)


def test_options_menu_roundtrip():
    entry = ce.ConfigEntry({"rooms": [{"name": "Woonkamer", "climate": "climate.wk", "controlled": True}],
                            "extras": {"fan": {"entity": "fan.wtw"}}})
    f = of.MPCOptionsFlow(entry)
    f.hass = _Hass()
    assert run(f.async_step_init())["type"] == "menu"
    assert "edit_room" in run(f.async_step_rooms_menu())["menu_options"]
    # add a room, then rename the first one
    assert run(f.async_step_add_room())["step_id"] == "room"
    r = run(f.async_step_room({"name": "Keuken", "controlled": False, "sensor": "sensor.k",
                               "neighbours": ["Woonkamer"]}))
    assert r["step_id"] == "rooms_menu"
    run(f.async_step_edit_room({"room": "Woonkamer"}))
    r = run(f.async_step_room({"name": "Living", "climate": "climate.wk", "controlled": True}))
    assert r["step_id"] == "rooms_menu"
    # duplicate name is refused
    run(f.async_step_add_room())
    assert run(f.async_step_room({"name": "living", "controlled": False, "sensor": "s.x"}))["errors"]["name"] == "name_taken"
    # control + device
    assert run(f.async_step_control({"gate_sun_w": 2500}))["step_id"] == "init"
    assert run(f.async_step_dev_fan({}))["step_id"] == "devices"          # empty: fan removed
    run(f.async_step_dev_boiler({"entity": "number.boiler", "min": 45}))
    res = run(f.async_step_save())
    d = res["data"]
    names = {r["name"] for r in d["rooms"]}
    assert names == {"Living", "Keuken"}
    keuken = next(r for r in d["rooms"] if r["name"] == "Keuken")
    living = next(r for r in d["rooms"] if r["name"] == "Living")
    assert keuken["neighbours"] == ["Living"] and "Keuken" in living["neighbours"]
    assert d["gate_sun_w"] == 2500.0
    assert "fan" not in d["extras"] and d["extras"]["boiler"] == {"entity": "number.boiler"}


def test_extras_json_validation():
    f = of.MPCOptionsFlow(ce.ConfigEntry({}))
    assert run(f.async_step_extras({"extras": "[1,2]"}))["errors"] == {"extras": "invalid_json"}
    assert run(f.async_step_extras({"extras": '{"ev": {"plan": "sensor.p"}}'}))["step_id"] == "devices"


def test_config_flow_wizard():
    f = cf.MPCConfigFlow()
    f.hass = _Hass()
    run(f.async_step_user({"name": "Huis"}))
    run(f.async_step_add_room())
    run(f.async_step_room({"name": "A", "controlled": False, "sensor": "sensor.a", "neighbours": []}))
    run(f.async_step_room({"name": "B", "climate": "climate.b", "controlled": True, "neighbours": ["A"]}))
    assert run(f.async_step_room({"name": "b", "controlled": False, "sensor": "s"}))["errors"]["name"] == "name_taken"
    run(f.async_step_finish_rooms())
    run(f.async_step_house({"floor_envelope": 4, "calibration": 1}))
    run(f.async_step_heating({"heat_source": "gas_boiler"}))
    run(f.async_step_heating_details({"source": {"source_meter": "sensor.gas"}, "supply": {"hp_outlet": "sensor.o"}}))
    run(f.async_step_energy({"price": None}))
    run(f.async_step_weather({"t_out": "sensor.t"}))
    d = run(f.async_step_presence({}))["data"]
    assert d["house"]["heat_source"] == "gas_boiler" and d["house"]["floor_envelope"] == 4 and d["source_meter"] == "sensor.gas"
    assert d["name"] == "Huis" and d["t_out"] == "sensor.t" and "price" not in d and d["hp_outlet"] == "sensor.o"
    assert next(r for r in d["rooms"] if r["name"] == "A")["neighbours"] == ["B"]


def test_setup_docs_clarify_climate_vs_sensor_and_price_semantics():
    """Issues #91/#92: the room form must say a climate entity already provides the temperature
    (sensor optional), and the energy form must state the price sensor expects the current
    price per kWh - in strings.json and both translations, in config and options flow."""
    import json
    for fn in ("strings.json", "translations/en.json", "translations/nl.json"):
        s = json.load(open(os.path.join(ROOT, "custom_components", "mpc_heating", fn), encoding="utf-8"))
        for flow in ("config", "options"):
            room = s[flow]["step"]["room"]
            assert "climate" in room["description"].lower() and "sensor" in room["description"].lower(), (fn, flow)
            assert "climate" in room["data"]["sensor"].lower(), (fn, flow)
            sens = s[flow]["step"]["energy"]
            assert "per kWh" in sens["data"]["price"], (fn, flow)


def test_sensors_step_accepts_number_price_and_plain_sensor_outdoor():
    """Cende: HAEO exposes the price as number.grid_import_price (the engine reads it fine), and
    outdoor sensors without a device class (template/min_max/group) must stay selectable. The
    sensors form used to allow only sensor.* for the price and sensor+device_class=temperature
    for t_out, so both were rejected/not listed in the configurator."""
    sels = {str(k): v for form in ("weather", "energy") for k, v in fc.form_schema(form, {}).schema.items()}
    assert {"sensor", "number"} <= set(sels["price"].a[0]["domain"]), sels["price"].a[0]
    assert "device_class" not in sels["t_out"].a[0], sels["t_out"].a[0]
    # both flows have the same forms
    assert issubclass(cf.MPCConfigFlow, fc.Forms) and issubclass(of.MPCOptionsFlow, fc.Forms)
    # and a number price entity survives the submit into the stored config
    f = of.MPCOptionsFlow(ce.ConfigEntry({}))
    f.hass = _Hass()
    run(f.async_step_weather({"t_out": "sensor.garden_temperature"}))
    run(f.async_step_energy({"price": "number.grid_import_price"}))
    assert f._data["t_out"] == "sensor.garden_temperature"
    assert f._data["price"] == "number.grid_import_price"


def test_solar_policy_and_holiday_calendar_options():
    out = fc.form_input("energy", {}, {"feed_in": {"pv_policy": "self_consume", "feed_in_price": "0.05"}})
    assert out["pv_policy"] == "self_consume" and out["feed_in_price"] == 0.05
    assert fc.form_input("presence", {}, {"holiday_calendar": "calendar.holidays"})["holiday_calendar"] == "calendar.holidays"
    assert "holiday_calendar" not in fc.form_input("presence", {}, {})


def test_house_heat_sources_become_the_per_end_use_list():
    import importlib.util, os
    path = os.path.join(os.path.dirname(__file__), "..", "custom_components", "mpc_heating", "plant_sources.py")
    spec = importlib.util.spec_from_file_location("plant_sources", path)
    ps = importlib.util.module_from_spec(spec); spec.loader.exec_module(ps)
    assert ps.sources_from_house({"heat_source": "monoblock"}) == [{"use": "space", "type": "heat_pump"},
                                                                    {"use": "dhw", "type": "heat_pump"}]
    out = ps.sources_from_house({"heat_source": "gas_boiler", "dhw_source": "electric", "boiler_eta": 0.9})
    assert out == [{"use": "space", "type": "gas_boiler", "eta": 0.9}, {"use": "dhw", "type": "electric"}]


def test_room_blinds_sync():
    fc, *_ = _load()
    rooms = [{"name": "Woonkamer", "blinds": ["cover.a"]}, {"name": "Slaapkamer", "zonwering": ["cover.b"]}]
    data = fc.sync_room_blinds({"extras": {"blinds": {"toggle": "switch.t"}}}, rooms)
    b = data["extras"]["blinds"]
    assert b["entity"] == "cover.a" and b["zone"] == "woonkamer" and b["toggle"] == "switch.t"
    assert rooms[1]["blinds"] == ["cover.b"] and "zonwering" not in rooms[1]
    # migration: an old house-level cover moves into its room
    rooms = [{"name": "Woonkamer"}]
    fc.sync_room_blinds({"extras": {"blinds": {"entity": "cover.x", "zone": "woonkamer"}}}, rooms)
    assert rooms[0]["blinds"] == ["cover.x"]
    r = fc.room_from_input({"name": "K", "room_devices": {"blinds": ["cover.y"]}, "room_layout": {"shower": True}})
    assert r["blinds"] == ["cover.y"] and r["shower"] is True


def test_clearing_a_field_removes_it():
    """Cende 2026-12-12: emptying grid_status (and any field added after a list of keys) kept the stored
    value. Every field of every form must clear when submitted empty."""
    for heat in fc.HEAT_SOURCES:
        house = {"heat_source": heat, "dhw_source": "gas_boiler"}
        for form in fc.FORMS:
            keys = [k for k in fc.form_keys(form, {"house": house}) if k not in fc.HOUSE_KEYS]
            stored = {k: (["sensor.x"] if k in fc.MULTI else 1.0 if k in fc.NUMBERS else True if k in fc.BOOLS
                          else "sensor.x") for k in keys}
            f = of.MPCOptionsFlow(ce.ConfigEntry({**stored, "house": dict(house), "rooms": []}))
            f.hass = _Hass()
            run(getattr(f, f"async_step_{form}")({}))
            left = [k for k in keys if k in f._data and k not in fc.BOOLS]
            assert left == [], (heat, form, left)
    f = of.MPCOptionsFlow(ce.ConfigEntry({"grid_status": "binary_sensor.grid", "rooms": []}))
    f.hass = _Hass()
    run(f.async_step_backup({"grid_status": "binary_sensor.other"}))
    assert f._data["grid_status"] == "binary_sensor.other"


def test_no_field_is_on_two_forms_or_on_none():
    """One place for every setting: what the engine can use is on exactly one form of a house."""
    for heat in fc.HEAT_SOURCES:
        for tap in fc.SELECTS["dhw_source"]:
            keys = [k for form in fc.FORMS for k in fc.form_keys(form, {"house": {"heat_source": heat, "dhw_source": tap}})]
            assert len(keys) == len(set(keys)), (heat, tap, sorted(k for k in keys if keys.count(k) > 1))
    from moprecont import const
    every = {k for form in fc.FORMS for k in fc._every_key(form)}
    known = {*const.ADVANCED_ENTITIES, *const.ADVANCED_MULTI, *const.ADVANCED_NUMBERS, *const.ADVANCED_BOOLS}
    assert known <= every, sorted(known - every)
    assert not every & set(fc.CONTROL)


if __name__ == "__main__":
    for name, fn in sorted({k: v for k, v in globals().items() if k.startswith("test_")}.items()):
        fn()
        print(f"  ok {name}")
