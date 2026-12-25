"""What HeatMind writes to the house: the service calls for a given plan, and what it leaves alone."""
import datetime as dt
from types import SimpleNamespace

import pytest
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.mpc_heating import actuators as act_mod
from custom_components.mpc_heating.flow_common import covers_of, repair_blinds, sync_room_blinds
from harness import houses
from test_ha_setup import _setup

ZONES = [{"id": "living", "name": "Living", "climate": "climate.living"},
         {"id": "bed", "name": "Bed", "climate": "climate.bed"}]
HEAT = {"temperature": 20.0, "current_temperature": 19.5, "min_temp": 5, "max_temp": 25, "hvac_modes": ["heat", "cool", "off"]}


@pytest.fixture
def house(hass):
    """A house under control of HeatMind, with every service recorded."""
    act_mod._gate_state.clear()
    hass.states.async_set(act_mod.MARKER, "on")
    for z in ZONES:
        hass.states.async_set(z["climate"], "heat", HEAT)
    names = (("climate", "set_temperature"), ("climate", "set_hvac_mode"), ("number", "set_value"), ("select", "select_option"),
             ("switch", "turn_on"), ("switch", "turn_off"), ("input_boolean", "turn_on"), ("input_boolean", "turn_off"),
             ("cover", "set_cover_position"), ("fan", "set_percentage"), ("water_heater", "set_temperature"),
             ("input_number", "set_value"), ("input_datetime", "set_datetime"), ("persistent_notification", "create"))
    calls = []

    def record(domain, service):
        def _add(call):
            calls.append((f"{domain}.{service}", dict(call.data)))
        hass.services.async_register(domain, service, _add)

    for domain, service in names:
        record(domain, service)

    async def apply(plan=None, cfg=None, act=None):
        calls.clear()
        out = await act_mod.async_apply_plan(hass, SimpleNamespace(entry_id="x"), ZONES, plan or {}, cfg or {}, act=act)
        await hass.async_block_till_done()
        return out, list(calls)

    return SimpleNamespace(apply=apply, calls=calls)


def _breaks(hass, domain, service):
    def _raise(_call):
        raise HomeAssistantError("device is offline")
    hass.services.async_register(domain, service, _raise)


# ------------------------------------------------------------------ when nothing may be written
async def test_nothing_without_the_switch_or_a_plan(hass, house):
    zones = {"Living": {"sp_now": 21}, "Bed": {"sp_now": 18}}
    out, calls = await house.apply({"error": "no weather", "zones": zones})
    assert (out["wrote"], out["reason"], calls) == (False, "plan error: no weather", [])
    hass.states.async_set(act_mod.MARKER, "off")
    out, calls = await house.apply({"zones": zones})
    assert not out["wrote"] and calls == []


async def test_a_failing_room_does_not_stop_the_other(hass, house):
    async def _set(call):
        if call.data["entity_id"] == "climate.living":
            raise HomeAssistantError("thermostat is offline")
        house.calls.append(("bed", call.data["temperature"]))
    hass.services.async_register("climate", "set_temperature", _set)
    act = {"notify": [("mpc_season", "HeatMind", "Summer")]}
    out, calls = await house.apply({"zones": {"Living": {"sp_now": 40}, "Bed": {"sp_now": 18}}}, act=act)
    assert "zone:climate.living" in out["errors"] and "= 25.0 (plan 40" in out["errors"]["zone:climate.living"]
    assert ("bed", 18.0) in calls and "notify" not in act
    assert [d["message"] for n, d in calls if n == "persistent_notification.create"] == ["Summer"]


# ------------------------------------------------------------------ cooling and airco
COOL = {"climate": "climate.pump", "work_mode": "select.pump", "setpoint": "number.cool", "work_heat": "Heat",
        "work_cool": "Cool", "work_off": "Water"}


async def test_cooling_modes(hass, house):
    hass.states.async_set("climate.pump", "heat", HEAT)
    hass.states.async_set("select.pump", "Heat", {"options": ["Heat", "Cool", "Water"]})
    cfg = {"extras": {"cooling": COOL}, "supply_setpoint": "number.supply", "master": "climate.living"}
    cooling = {"active": True, "hvac": "cool", "running": True, "supply": 18.5, "blocked": None}
    out, calls = await house.apply({"extras": {"cooling": cooling}, "sup_now": 35, "need_w": 2000}, cfg)
    assert calls == [("number.set_value", {"entity_id": "number.cool", "value": 18.5}),
                     ("climate.set_hvac_mode", {"entity_id": "climate.pump", "hvac_mode": "cool"}),
                     ("select.select_option", {"entity_id": "select.pump", "option": "Cool"})], "the water first, and no heating writes"
    assert out["cooling"] == {"hvac": "cool", "running": True, "supply": 18.5, "blocked": None}
    hass.states.async_set("climate.pump", "cool", HEAT)
    hass.states.async_set("select.pump", "Cool", {})
    _, calls = await house.apply({"extras": {"cooling": {**cooling, "running": False}}}, cfg)
    assert calls == []
    _, calls = await house.apply({"extras": {"cooling": {"hand_heat": True}}}, cfg)
    assert calls[:2] == [("select.select_option", {"entity_id": "select.pump", "option": "Heat"}),
                         ("climate.set_hvac_mode", {"entity_id": "climate.pump", "hvac_mode": "heat"})]
    assert calls[2][1]["entity_id"] == "climate.living", "the master thermostat works again"


async def test_no_cooling_with_water_of_an_unknown_temperature(hass, house):
    """The heat pump refuses the temperature: with the one of last time the pipes could get wet."""
    hass.states.async_set("climate.pump", "heat", HEAT)
    hass.states.async_set("select.pump", "Heat", {"options": ["Heat", "Cool", "Water"]})
    _breaks(hass, "number", "set_value")
    cooling = {"active": True, "hvac": "cool", "running": True, "supply": 21.5, "blocked": None}
    out, calls = await house.apply({"extras": {"cooling": cooling}}, {"extras": {"cooling": COOL}})
    assert "cooling:supply" in out["errors"] and calls == []


async def test_airco_of_a_room(hass, house):
    rooms = [{"name": n, "climate": f"climate.{n.lower()}", "emitter_types": ["hvac_split"]} for n in ("Living", "Bed", "Gone")]
    plan = {"extras": {"split": {"on": {"living": True}, "setpoints": {"living": 24}}}, "zones": {"Living": {"sp_now": 20}}}
    out, calls = await house.apply(plan, {"rooms": rooms + [{"name": "Hall"}]})
    assert ("climate.set_temperature", {"entity_id": "climate.living", "temperature": 24.0}) in calls
    assert ("climate.set_hvac_mode", {"entity_id": "climate.living", "hvac_mode": "cool"}) in calls
    assert out["split"] == {"living": "cool"}


# ------------------------------------------------------------------ blinds
async def test_every_cover_of_a_room_moves(hass, house):
    for e in ("cover.a", "cover.b"):
        hass.states.async_set(e, "open", {"current_position": 100})
    data = sync_room_blinds({}, [{"name": "Living", "blinds": ["cover.a", "cover.b", "cover.off"]}])
    assert data["extras"]["blinds"]["entity"] == "cover.a", "the engine reads one position"
    plan = {"extras": {"blinds": {"position": 20, "current": 100, "reason": "MPC-plan"}}}
    out, calls = await house.apply(plan, data)
    assert calls == [("cover.set_cover_position", {"entity_id": ["cover.a", "cover.b"], "position": 20})]
    assert out["blinds"] == 20 and out["skipped"] == ["blinds: cover.off ontbreekt"]
    for extra in ({"current": 22}, {"reason": "handmatig bediend"}):
        _, calls = await house.apply({"extras": {"blinds": {**plan["extras"]["blinds"], **extra}}}, data)
        assert calls == []


async def test_two_covers_stored_by_an_older_version(hass):
    """Up to 1.47 the list went to the engine, and every cycle of such a house failed."""
    assert repair_blinds({"extras": "text"}) is None and repair_blinds({"extras": {"blinds": {"entity": "cover.a"}}}) is None
    assert repair_blinds({"extras": {"blinds": {"entity": []}, "fan": 1}}) == {"extras": {"fan": 1}}
    prof = houses.profile("L5")
    room = prof.cfg["rooms"][0]
    room["blinds"] = ["cover.a", "cover.b"]
    prof.cfg["extras"]["blinds"] = {"entity": ["cover.a", "cover.b"], "zone": room["name"].lower(), "shade_tout": 20}
    for e in room["blinds"]:
        hass.states.async_set(e, "open", {"current_position": 100})
    entry = await _setup(hass, prof)
    assert entry.runtime_data.data["plan"].get("error") is None
    block = entry.data["extras"]["blinds"]
    assert covers_of(block) == ["cover.a", "cover.b"] and block["shade_tout"] == 20 and block["entity"] == "cover.a"
    assert await hass.config_entries.async_unload(entry.entry_id)


# ------------------------------------------------------------------ master thermostat
async def test_the_master_thermostat(hass, house):
    cfg = {"master": "climate.living"}
    plan = {"need_w": 2000, "measured": {"Living": 19.5, "Bed": 19.5}, "zones": {}}
    out, calls = await house.apply(plan, cfg)
    assert out["gate"] == "on" and calls == [("climate.set_temperature", {"entity_id": "climate.living", "temperature": 20.3})]
    act = {}
    out, calls = await house.apply({**plan, "gate_veto": "too warm"}, cfg, act)
    assert out["gate"] == "off" and out["gate_veto"] == "too warm" and act["gate_veto"] == "too warm" and act["events"]
    assert calls[0][1]["temperature"] == 18.5 and act["master_writes"]["n"] == 1
    # at most one write per half hour
    out, calls = await house.apply(plan, cfg, act)
    assert calls == [] and out["gate_skipped"]
    # learning: a sweep above the highest room setpoint
    learn = {**plan, "zones": {"Living": {"sp_now": 21}}, "master_learn": {"sweep": 1.5}}
    out, _ = await house.apply(learn, cfg)
    assert (out["gate"], out["master_sp"]) == ("learn", 22.5)


# ------------------------------------------------------------------ boiler
async def test_the_boiler(hass, house):
    from custom_components.mpc_heating.const import ENT_BOILER
    hass.states.async_set(ENT_BOILER, "on")
    hass.states.async_set("number.boiler", "50", {"min": 40, "max": 58})
    hass.states.async_set("sensor.tank", "42")
    hass.states.async_set("switch.boost", "off")
    cfg = {"extras": {"boiler": {"entity": "number.boiler"}},
           "boiler": {"entity": "number.boiler", "tank": "sensor.tank", "bands": [[0.3, 60], [1.01, 45]]}}
    # without a plan for the tank: the price bands
    for price, target in ((0.06, 58.0), (0.40, 50.0)):
        out, calls = await house.apply({"price": price}, cfg)
        assert (out["boiler"], out["boiler_reason"]) == (target, "band fallback")
        assert ("number.set_value", {"entity_id": "number.boiler", "value": target}) in calls
    act = {}
    for on, service in ((True, "switch.turn_on"), (False, "switch.turn_off")):
        plan = {"extras": {"boiler": {"allowed": True, "sp": 52, "reason": "plan", "boost": {"entity": "switch.boost", "on": on}}}}
        out, calls = await house.apply(plan, cfg, act)
        assert out["boiler"] == 52 and (service, {"entity_id": "switch.boost"}) in calls
        hass.states.async_set("switch.boost", "on")


# ------------------------------------------------------------------ export limit and car
async def test_export_limit_problems_are_reported(hass, house):
    cap = {"entity": "number.export", "normal": None, "active": True, "cmd": {"entity": "number.export", "value": 0}}
    out, _ = await house.apply({"export_cap": cap})
    assert out["skipped"] == ["export cap: number.export missing"]
    hass.states.async_set("number.export", "8000")
    act = {}
    out, calls = await house.apply({"export_cap": cap}, act=act)
    assert calls == [("number.set_value", {"entity_id": "number.export", "value": 0.0})] and act["export_capped"]
    out, calls = await house.apply({"export_cap": {**cap, "cmd": None}}, act=act)
    assert calls == [] and not act["export_capped"], "no normal value known: leave it"
    _breaks(hass, "number", "set_value")
    out, _ = await house.apply({"export_cap": cap})
    assert "offline" in out["errors"]["export_cap"]


async def test_the_car_and_the_export_limit_both_fail(hass, house):
    hass.states.async_set("switch.mpc_heating_ev_control", "on")
    hass.states.async_set("number.charger", "6")
    hass.states.async_set("number.export", "8000")
    _breaks(hass, "number", "set_value")
    plan = {"extras": {"ev": {"cmd": {"entity": "number.charger", "amps": 16}, "charge": {"amps": 16}}},
            "export_cap": {"entity": "number.export", "active": True, "cmd": {"entity": "number.export", "value": 0}}}
    out, _ = await house.apply(plan)
    assert set(out["errors"]) == {"ev_current", "export_cap"}, out


# ------------------------------------------------------------------ the heat pump that stopped answering
WAKE = {"supply_setpoint": "number.supply", "wake_entity": "number.pump_local"}


async def _later(hass, seconds):
    async_fire_time_changed(hass, dt_util.utcnow() + dt.timedelta(seconds=seconds))
    await hass.async_block_till_done()


async def test_wake_up_a_silent_heat_pump(hass, house, freezer):
    wake = act_mod.wake_heat_pump
    act = {"last_supply_ok": 34.0}
    assert not await wake(hass, {}, act)
    assert not await wake(hass, {"supply_setpoint": "number.supply"}, act), "nothing to nudge"
    assert not await wake(hass, WAKE, act), "no value to change by one"
    hass.states.async_set("number.pump_local", "40")
    assert not await wake(hass, {**WAKE, "wake_in_shadow": False}, act)
    assert await wake(hass, WAKE, act)
    assert house.calls == [("number.set_value", {"entity_id": "number.pump_local", "value": 41.0})]
    assert not await wake(hass, WAKE, act), "not again within ten minutes"
    # it answers again: its own setpoint is restored
    hass.states.async_set("number.supply", "30")
    await _later(hass, 91)
    assert house.calls[-1] == ("number.set_value", {"entity_id": "number.supply", "value": 34.0})
    assert await wake(hass, WAKE, act), "it works: nothing to do"
    assert act["wake_failures"] == 0


async def test_give_up_after_three_attempts(hass, house, freezer):
    act = {"wake_failures": 0}
    hass.states.async_set("number.pump_local", "60")
    hass.states.async_set("number.supply", "unavailable")
    for n in (1, 2, 3):
        freezer.tick(700)
        assert await act_mod.wake_heat_pump(hass, WAKE, act)
        assert house.calls[-1] == ("number.set_value", {"entity_id": "number.pump_local", "value": 59.0})
        await _later(hass, 91)
        assert house.calls[-1 if n < 3 else -2][1] == {"entity_id": "number.pump_local", "value": 60.0}
        assert act["wake_failures"] == n
    assert house.calls[-1][0] == "persistent_notification.create" and "number.supply" in house.calls[-1][1]["message"]
    freezer.tick(700)
    assert not await act_mod.wake_heat_pump(hass, WAKE, act)


async def test_a_failed_write_wakes_the_heat_pump(hass, house, freezer):
    hass.states.async_set("number.supply", "unavailable")
    hass.states.async_set("number.pump_local", "40")
    _breaks(hass, "climate", "set_temperature")
    act = {}
    out, calls = await house.apply({"sup_now": 33, "zones": {"Living": {"sp_now": 21}}}, WAKE, act)
    assert out["errors"] and not out["supply_writable"] and act["pending_supply"] == 33.0
    assert ("number.set_value", {"entity_id": "number.pump_local", "value": 41.0}) in calls
    hass.states.async_set("number.supply", "30")
    _breaks(hass, "number", "set_value")
    await _later(hass, 91)                          # the restore fails too: logged, nothing else breaks
