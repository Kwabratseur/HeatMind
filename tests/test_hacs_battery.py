"""Home battery in the integration: what is written to the battery and when (only with the marker
and 'Battery control' on, never in fallback or backup, no chatter, clamped to the entity's range,
sign per charge_positive), the minimum charge and grid-charge switch; the battery device form and
the power-failure / feed-in fields of the options flow; and the Electric-goals entities.

Run: python3 -m pytest tests/test_hacs_battery.py
"""
import asyncio
import importlib.util
import os
import sys
import types

HERE = os.path.dirname(os.path.abspath(__file__))
_spec = importlib.util.spec_from_file_location("rg_battery", os.path.join(HERE, "test_hacs_runtime_guards.py"))
rg = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rg)
actuators, S, FakeStates, FakeServices, FakeEntry, _engine_with = (
    rg.actuators, rg.S, rg.FakeStates, rg.FakeServices, rg.FakeEntry, rg._engine_with)

BCFG = {"power": "number.inv_power", "min_soc": "number.inv_min_soc", "grid_charge": "switch.inv_grid_charge"}


def _table(**over):
    t = {"switch.mpc_heating_active": S("on"), "switch.mpc_heating_battery_control": S("on"),
         "climate.bedroom": S("heat", current_temperature=20.0, temperature=20.0, min_temp=5, max_temp=30),
         "number.inv_power": S("0", min=-5000, max=5000), "number.inv_min_soc": S("10"),
         "switch.inv_grid_charge": S("off")}
    t.update(over)
    return t


def _run(table, battery, cfg_extra=None, fallback=None, bcfg=None, act=None):
    eng = _engine_with(table)
    if act is not None:
        eng._act.update(act)
    plan = {"zones": {"bedroom": {"sp_now": 20.0}}, "measured": {"bedroom": 20.0}, "battery": battery}
    if fallback:
        plan["fallback"] = fallback
    cfg = {"extras": {"battery": dict(BCFG if bcfg is None else bcfg)}, **(cfg_extra or {})}
    hass = types.SimpleNamespace(states=FakeStates(table))
    hass.services = FakeServices(hass, lambda e, v, c: None)
    out = asyncio.run(actuators.async_apply_plan(hass, FakeEntry(), eng.house["zones"], plan, cfg, act=eng._act))
    bat = [c for c in hass.services.calls if c[2].get("entity_id", "").startswith(("number.inv", "switch.inv"))]
    _run.last_act = eng._act
    return out, bat


CMD = {"cmd": {"power_w": 3000, "min_soc_pct": 20.0, "grid_charge": True}}


def test_writes_power_min_soc_and_grid_charge():
    out, calls = _run(_table(), CMD)
    assert ("number", "set_value", {"entity_id": "number.inv_power", "value": 3000}) in calls
    assert ("number", "set_value", {"entity_id": "number.inv_min_soc", "value": 20.0}) in calls
    assert ("switch", "turn_on", {"entity_id": "switch.inv_grid_charge"}) in calls
    assert out["battery"] == 3000


def test_nothing_without_control_or_marker():
    _o, calls = _run(_table(**{"switch.mpc_heating_battery_control": S("off")}), CMD)
    assert calls == []
    _o, calls = _run(_table(**{"switch.mpc_heating_active": S("off")}), CMD)
    assert calls == []
    _o, calls = _run(_table(), CMD, fallback="model diverged")
    assert calls == []
    _o, calls = _run(_table(), {"cmd": None})                       # backup: the engine sends no command
    assert calls == []
    _o, calls = _run(_table(), CMD, bcfg={})                        # no power entity configured
    assert calls == []


def test_no_chatter_and_clamped_and_signed():
    _o, calls = _run(_table(**{"number.inv_power": S("2950", min=-5000, max=5000)}), CMD)
    assert not any(c[2]["entity_id"] == "number.inv_power" for c in calls)      # < 100 W change
    _o, calls = _run(_table(**{"number.inv_power": S("0", min=-2000, max=2000)}), CMD)
    assert ("number", "set_value", {"entity_id": "number.inv_power", "value": 2000}) in calls
    _o, calls = _run(_table(), CMD, bcfg=dict(BCFG, charge_positive=False))
    assert ("number", "set_value", {"entity_id": "number.inv_power", "value": -3000}) in calls
    # an input_number is written with its own domain
    t = _table(**{"input_number.bat": S("0", min=-5000, max=5000)})
    out, _ = _run(t, CMD, bcfg={"power": "input_number.bat"})
    assert out["battery"] == 3000


def test_grid_charge_off_when_discharging_or_own_use():
    t = _table(**{"switch.inv_grid_charge": S("on")})
    _o, calls = _run(t, {"cmd": {"power_w": -2000, "min_soc_pct": 20.0, "grid_charge": True}})
    assert ("switch", "turn_off", {"entity_id": "switch.inv_grid_charge"}) in calls
    _o, calls = _run(t, {"cmd": {"power_w": 2000, "min_soc_pct": 20.0, "grid_charge": False}})
    assert ("switch", "turn_off", {"entity_id": "switch.inv_grid_charge"}) in calls
    # min soc unchanged within 1 %: not written
    _o, calls = _run(_table(**{"number.inv_min_soc": S("20.4")}), CMD)
    assert not any(c[2]["entity_id"] == "number.inv_min_soc" for c in calls)


def test_unavailable_battery_entity_is_skipped_rest_goes_on():
    out, calls = _run(_table(**{"number.inv_power": S("unavailable")}), CMD)
    assert not any(c[2]["entity_id"] == "number.inv_power" for c in calls)
    assert ("number", "set_value", {"entity_id": "number.inv_min_soc", "value": 20.0}) in calls


# ------------------------------------------------------------------ flow: battery form, backup, feed-in
def _fc():
    spec = importlib.util.spec_from_file_location("flows_for_battery", os.path.join(HERE, "test_hacs_flows.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m._load()[0]


def test_battery_device_form_round_trip():
    fc = _fc()
    keys = {str(k) for k in fc.device_schema("battery", {}).schema}
    assert {"power", "min_soc", "grid_charge", "charge_positive", "max_w", "eta", "wear_eur_kwh", "grid_cap_w"} <= keys
    blk = fc.device_from_input("battery", {"power": "number.p", "charge_positive": False, "max_w": 8000, "eta": 0.95,
                                           "grid_cap_w": 6000})
    assert blk["power"] == "number.p" and blk["charge_positive"] is False and blk["max_w"] == 8000.0
    assert "eta" not in blk and blk["grid_cap_w"] == 6000.0         # defaults are not stored
    assert fc.device_from_input("battery", {"eta": 0.95}) is None    # no power entity, nothing else: no block


def test_backup_and_feed_in_fields_in_the_advanced_step():
    fc = _fc()
    assert fc.SECTIONS["backup"] == ["grid_status", "grid_down_state", "grid_doubt_w", "backup_setpoint",
                                     "backup_shed", "storm_warning", "storm_wind_kmh", "notify_entity"]
    assert fc.NUMBERS["grid_doubt_w"][0] == "W" and fc.EXTRA_DOMAINS["notify_entity"] == ["notify"]
    assert "grid_power" in fc.SECTIONS["energy"] and "backup_shed" in fc.MULTI
    assert "feed_in_entity" in fc.SECTIONS["energy"]
    flat = fc.advanced_from_input({"backup": {"grid_status": "binary_sensor.grid", "grid_down_state": "off",
                                              "backup_setpoint": 17.5},
                                   "energy": {"feed_in_entity": "sensor.sell"}})
    assert flat["grid_status"] == "binary_sensor.grid" and flat["backup_setpoint"] == 17.5
    assert flat["grid_down_state"] == "off" and flat["feed_in_entity"] == "sensor.sell"
    schema = fc.advanced_schema({})
    assert "backup" in {str(k) for k in schema.schema}


def test_engine_maps_the_battery_form_to_moprecont_keys():
    eng = _engine_with({})
    eng.entry = types.SimpleNamespace(entry_id="e1", data={"rooms": [], "battery_capacity_kwh": 32,
                                                           "extras": {"battery": {"power": "number.p", "max_w": 8000.0,
                                                                                  "eta": 0.9, "grid_cap_w": 6000.0}}},
                                      options={})
    cfg = eng._effective_cfg()
    assert cfg["battery_max_w"] == 8000.0 and cfg["battery_eta"] == 0.9 and cfg["battery_grid_cap_w"] == 6000.0


def test_engine_battery_limits_use_ac_inverter_semantics():
    import numpy as np
    from moprecont import battery
    eng = _engine_with({})
    eng.entry = types.SimpleNamespace(entry_id="e1", data={"rooms": [], "battery_capacity_kwh": 10,
                                                           "extras": {"battery": {"power": "number.p", "max_w": 5000.0,
                                                                                  "max_discharge_w": 3000.0, "eta": 0.95}}},
                                      options={})
    cfg = eng._effective_cfg()
    c, d = battery.step_limits(battery.settings(cfg), np.array([5.0]))
    assert c[0] == 47 and d[0] == 31
    assert c[0] * 100 / 0.95 <= 5000 and d[0] * 100 * 0.95 <= 3000
    tiny = dict(cfg, battery_max_w=50.0, battery_max_discharge_w=40.0, battery_taper_pct=0.0)
    c, d = battery.step_limits(battery.settings(tiny), np.array([5.0]), dt_h=0.25)
    assert c[0] == 0 and d[0] == 0


def test_translations_cover_the_new_fields():
    import json
    for fn in ("strings.json", "translations/en.json", "translations/nl.json"):
        d = json.load(open(os.path.join(rg.PKG, fn)))
        st = d["options"]["step"]
        assert set(st["dev_battery"]["data"]) >= {"power", "min_soc", "grid_charge", "grid_cap_w"}
        adv = st["advanced"]["sections"]
        assert set(adv["backup"]["data"]) == {"grid_status", "grid_down_state", "grid_doubt_w", "backup_setpoint",
                                              "backup_shed", "storm_warning", "storm_wind_kmh", "notify_entity"}
        assert {"actual", "temp", "ev_from_battery", "taper_pct"} <= set(st["dev_battery"]["data"])
        assert "feed_in_entity" in adv["energy"]["data"]



# ------------------------------------------------------------------ safety rails
import time as _t  # noqa: E402


def _calls_all(table, battery, act, bcfg=None):
    eng = _engine_with(table)
    eng._act.update(act)
    plan = {"zones": {"bedroom": {"sp_now": 20.0}}, "measured": {"bedroom": 20.0}, "battery": battery}
    cfg = {"extras": {"battery": dict(BCFG if bcfg is None else bcfg)}}
    hass = types.SimpleNamespace(states=FakeStates(table))
    hass.services = FakeServices(hass, lambda e, v, c: None)
    out = asyncio.run(actuators.async_apply_plan(hass, FakeEntry(), eng.house["zones"], plan, cfg, act=eng._act))
    return out, hass.services.calls, eng._act


def test_no_direction_flip_within_the_dwell():
    act = {"bat_last": {"p": 3000.0, "t": _t.time() - 60}}
    out, calls, _a = _calls_all(_table(**{"number.inv_power": S("3000", min=-5000, max=5000)}),
                                {"cmd": {"power_w": -2500, "min_soc_pct": 10.0, "grid_charge": False}}, act)
    assert out.get("battery_dwell") and ("number", "set_value", {"entity_id": "number.inv_power", "value": 0}) in calls
    act = {"bat_last": {"p": 3000.0, "t": _t.time() - 900}}
    out, calls, _a = _calls_all(_table(**{"number.inv_power": S("3000", min=-5000, max=5000)}),
                                {"cmd": {"power_w": -2500, "min_soc_pct": 10.0, "grid_charge": False}}, act)
    assert ("number", "set_value", {"entity_id": "number.inv_power", "value": -2500}) in calls


def test_follow_check_turns_control_off_after_three_misses():
    bcfg = dict(BCFG, actual="sensor.inv_actual")
    t = _table(**{"sensor.inv_actual": S("0"), "number.inv_power": S("3000", min=-5000, max=5000)})
    act = {"bat_last": {"p": 3000.0, "t": _t.time() - 900}, "bat_miss": 0}
    for k in range(3):
        out, calls, act = _calls_all(t, CMD, act, bcfg)
    assert out.get("battery_disabled")
    assert ("switch", "turn_off", {"entity_id": "switch.mpc_heating_battery_control"}) in calls
    assert any(c[0] == "persistent_notification" and "did not follow" in c[2]["message"] for c in calls)
    # following within tolerance resets the count
    t2 = _table(**{"sensor.inv_actual": S("2800"), "number.inv_power": S("3000", min=-5000, max=5000)})
    out, calls, act2 = _calls_all(t2, CMD, {"bat_last": {"p": 3000.0, "t": _t.time() - 900}, "bat_miss": 2}, bcfg)
    assert act2["bat_miss"] == 0 and not out.get("battery_disabled")


def test_power_cut_sheds_and_restores_loads():
    t = _table(**{"switch.dryer": S("on"), "switch.boiler_element": S("off")})
    shed = {"cmd": None, "backup": {"active": True}, "shed": ["switch.dryer", "switch.boiler_element"]}
    out, calls, act = _calls_all(t, shed, {})
    assert ("switch", "turn_off", {"entity_id": "switch.dryer"}) in calls
    assert not any(c[2].get("entity_id") == "switch.boiler_element" for c in calls)    # was off: left alone
    assert act["shed_restore"] == ["switch.dryer"]
    out, calls, act = _calls_all(t, {"cmd": None, "backup": {"active": False}, "shed": []}, act)
    assert ("switch", "turn_on", {"entity_id": "switch.dryer"}) in calls and act["shed_restore"] == []


def test_meters_frequency_and_compare_fields():
    fc = _fc()
    assert {"grid_power", "grid_export"} <= set(fc.SECTIONS["energy"]) and {"grid_power", "grid_export", "compare_load"} <= fc.MULTI
    assert fc.SECTIONS["compare"] == ["compare_battery_soc", "compare_load", "compare_cost"]
    assert "hp_running_w" in fc.SECTIONS["heat_pump"]
    # an old single grid_power string still opens the form (shown as a one-item list)
    schema = fc.advanced_schema({"grid_power": "sensor.p1"})
    assert "energy" in {str(k) for k in schema.schema}
    flat = fc.advanced_from_input({"energy": {"grid_power": ["sensor.t1", "sensor.t2"], "grid_export": ["sensor.e1"]},
                                   "compare": {"compare_load": ["sensor.hafo"], "compare_battery_soc": "sensor.soc"},
                                   "heat_pump": {"hp_running_w": 250}})
    assert flat["grid_power"] == ["sensor.t1", "sensor.t2"] and flat["compare_load"] == ["sensor.hafo"]
    assert flat["hp_running_w"] == 250.0
    import json
    for fn in ("strings.json", "translations/en.json", "translations/nl.json"):
        d = json.load(open(os.path.join(rg.PKG, fn)))
        adv = d["options"]["step"]["advanced"]["sections"]
        assert set(adv["compare"]["data"]) == {"compare_battery_soc", "compare_load", "compare_cost"}
        assert {"grid_power", "grid_export"} <= set(adv["energy"]["data"]) and "hp_running_w" in adv["heat_pump"]["data"]
        assert "(opt" in adv["heat_pump"]["data"]["hp_compressor"]


def test_translations_stay_in_their_language():
    """No Dutch sentences in en.json and no English ones in nl.json (a mixed label slipped in once:
    "'on' = aanwezig — wint boven de person-entiteit" in English), and both have the same keys."""
    import json
    import re
    nl_words = re.compile(r"\b(de|het|een|niet|wordt|voor|bij|naar|warmte|aanwezig|lading|batterij|alleen|geen|laden|boven)\b", re.I)
    en_words = re.compile(r"\b(the|and|with|when|without|this|from|only|charge|battery|above)\b", re.I)

    def strings(x, p=""):
        if isinstance(x, dict):
            for k, v in x.items():
                yield from strings(v, p + "/" + k)
        elif isinstance(x, str):
            yield p, x
    en = json.load(open(os.path.join(rg.PKG, "translations/en.json")))
    nl = json.load(open(os.path.join(rg.PKG, "translations/nl.json")))
    bad = [(p, s) for p, s in strings(en) if len(nl_words.findall(s)) >= 2]
    bad += [(p, s) for p, s in strings(nl) if len(en_words.findall(s)) >= 2]
    assert not bad, bad[:5]
    assert {p for p, _ in strings(en)} == {p for p, _ in strings(nl)}


def test_incident_followup_notifies_and_feeds_the_timeline():
    """Incidents open for an hour: a persistent notification (+ the notify entity when set); write
    failures and the battery rail become incidents; a closed incident dismisses its notification."""
    import asyncio
    import time as _t
    from custom_components.mpc_heating import incident_notify as inm
    calls = []

    class Svc:
        async def async_call(self, dom, srv, data, blocking=False):
            calls.append((dom, srv, data))

    got = []
    eng = types.SimpleNamespace(incident=lambda k, c, v=None: got.append((k, c, v)))
    hass = types.SimpleNamespace(services=Svc())
    now = _t.time()
    data = {"wrote": {"errors": {"supply": "boom"}, "battery_disabled": True},
            "plan": {"incidents": {"notify": [{"kind": "safety_net", "text": "Comfort safety net: x"}],
                                   "open": [{"kind": "safety_net"}],
                                   "recent": [{"kind": "backup", "start": now - 4000, "end": now - 60, "notified": True}]}}}
    asyncio.run(inm.async_followup(hass, eng, {"notify_entity": "notify.phone"}, data))
    assert ("write_failed", "write_error", {"step": "supply", "error": "boom"}) in got
    assert ("battery_disabled", "not_following", None) in got
    assert ("persistent_notification", "create", {"notification_id": "heatmind_incident_safety_net",
                                                  "title": "HeatMind", "message": "Comfort safety net: x"}) in calls
    assert any(d == "notify" and x["entity_id"] == "notify.phone" for d, s, x in calls)
    assert ("persistent_notification", "dismiss", {"notification_id": "heatmind_incident_backup"}) in calls


if __name__ == "__main__":
    for name, fn in sorted({k: v for k, v in globals().items() if k.startswith("test_")}.items()):
        fn()
        print(f"  ok {name}")
