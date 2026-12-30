"""A1-A5: config-flow fields and the AppDaemon importer (mpc_heating.import_appdaemon_config).

The importer is tested against the DEFAULTS block of the retired AppDaemon mpc_engine.py (frozen in
tests/fixtures/appdaemon_defaults.json): that is the configuration the HACS options must reproduce.

Run:  python3 tests/test_hacs_config_import.py
"""
import importlib.util
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PKG = os.path.join(ROOT, "custom_components", "mpc_heating")


def _load(name):
    if name in ("blinds", "control", "live", "criteria", "network", "fan", "heatflows", "forecast", "dhw", "plan", "ring", "cooling", "fitpipe", "price", "fitdata", "learn", "appliances", "outlook", "ev", "ensemble", "pareto", "cycles", "health", "trust", "house"):   # moved to the moprecont library
        return __import__("importlib").import_module("moprecont." + name)
    spec = importlib.util.spec_from_file_location(f"mpc_heating_{name}", os.path.join(PKG, name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


house = _load("house")
const = _load("const")


def _ad_defaults():
    """The DEFAULTS block of the retired AppDaemon mpc_engine.py (frozen as a fixture)."""
    with open(os.path.join(HERE, "fixtures", "appdaemon_defaults.json"), encoding="utf-8") as f:
        return json.load(f)


def test_importer_maps_the_appdaemon_defaults():
    ad = _ad_defaults()
    m = house.ad_to_options(ad, {})
    # solar gain and the PV forecast stay two different inputs
    assert m["solar_gain"] == ad["solar_gain"]
    assert m["solcast_now"] == ad["solcast_now"]
    assert m["solcast_days"] == ad["solcast_days"] and isinstance(m["solcast_days"], list)
    # all internal-gain sensors, not just the first
    assert m["internal_gains"] == ad["internal_gains"] and len(m["internal_gains"]) == 2
    assert m["ventilation"] == ad["ventilation"]
    # outlook numbers
    for k in ("base_load_w", "dhw_shift", "ev_max_w", "battery_reserve", "survival_temp", "snap_horizon_h"):
        assert m[k] == ad[k], k
    ex = m["extras"]
    assert ex["ev"] == {"plan": ad["ev_plan"], "entity": ad["ev_power"], "soc": ad["ev_soc"]}
    assert ex["boiler"]["tank"] == ad["dhw_tank"] and ex["boiler"]["entity"] == ad["dhw_setpoint"]
    assert ex["fan"]["entity"] == ad["ventilation_fan"] and ex["fan"]["co2"] == ad["fan"]["co2"]
    assert ex["blinds"]["entity"] == ad["blinds"]["entity"]


def test_importer_keeps_existing_extras_and_single_string_gains():
    m = house.ad_to_options({"internal_gains": "sensor.one", "ev_soc": "sensor.soc"},
                            {"ev": {"plan": "sensor.haeo"}, "cooling": {"climate": "climate.hp"}})
    assert m["internal_gains"] == ["sensor.one"]
    assert m["extras"]["ev"] == {"plan": "sensor.haeo", "soc": "sensor.soc"}
    assert m["extras"]["cooling"] == {"climate": "climate.hp"}


def test_solar_gain_is_pv_fallback_only_without_pv_sensor():
    assert house.ad_to_options({"solar_gain": "sensor.hf"})["solcast_now"] == "sensor.hf"
    m = house.ad_to_options({"solar_gain": "sensor.hf", "solcast_now": "sensor.pv"})
    assert m["solcast_now"] == "sensor.pv" and m["solar_gain"] == "sensor.hf"


def test_entity_list():
    assert house.entity_list("sensor.a") == ["sensor.a"]
    assert house.entity_list(["sensor.a", "", None]) == ["sensor.a"]
    assert house.entity_list(None) == []


def test_every_flow_field_has_a_label():
    keys_adv = set(const.ADVANCED_ENTITIES) | set(const.ADVANCED_MULTI) | set(const.ADVANCED_NUMBERS) \
        | set(const.ADVANCED_BOOLS)
    for f in ("strings.json", "translations/en.json", "translations/nl.json"):
        d = json.load(open(os.path.join(PKG, f)))
        for flow in ("config", "options"):
            labels = {k for st in d[flow]["step"].values() for s in (st, *(st.get("sections") or {}).values()) for k in s.get("data") or {}}
            missing = keys_adv - labels
            assert not missing, f"{f} {flow} misses {sorted(missing)}"
        out = set(d["options"]["step"]["outlook"]["data"])
        missing = (set(const.OUTLOOK_NUMBERS) | set(const.OUTLOOK_BOOLS)) - out
        assert not missing, f"{f} options.outlook misses {sorted(missing)}"


def test_every_multi_and_entity_key_has_domains():
    for k in list(const.ADVANCED_ENTITIES) + list(const.ADVANCED_MULTI):
        assert k in const.ADVANCED_DOMAINS, k


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
