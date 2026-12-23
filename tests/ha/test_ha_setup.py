"""The integration in a real Home Assistant: setup per house profile, the exact entity ids the
dashboard reads (no '_2'), services, a full cycle, reload and unload, and the config/options flows."""
import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from harness import houses

DOMAIN = "mpc_heating"
SERVICES = ("refresh", "fit_now", "restore_model", "learn_on", "learn_off", "outlook_now",
            "discover_house", "import_state", "import_appdaemon_config", "presence_control")
# ids the dashboard and the docs use literally
FIXED = ["switch.mpc_heating_active", "sensor.mpc_heating_status", "sensor.mpc_heating_plan",
         "select.mpc_heating_profiel", "select.mpc_heating_cv_modus", "select.mpc_heating_lucht",
         "select.mpc_heating_comfortklasse", "switch.mpc_heating_nachtverlaging",
         "switch.mpc_heating_boiler_actief", "switch.mpc_heating_tapwater_plan",
         "time.mpc_heating_nacht_start", "time.mpc_heating_tapwater_klaar",
         "number.mpc_heating_offset", "number.mpc_heating_tapwater_douches",
         "sensor.mpc_appliance_links", "sensor.hf_data_quality"]


async def _states(hass, prof):
    for e, v in prof.states.items():
        s, a = (v if isinstance(v, tuple) else (v, {}))
        hass.states.async_set(e, s, dict(a))


async def _setup(hass, prof):
    await _states(hass, prof)
    entry = MockConfigEntry(domain=DOMAIN, title=f"HeatMind {prof.name}", data=prof.cfg, options={}, version=1)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id), prof.name
    await hass.async_block_till_done()
    return entry


def _ours(hass, entry):
    return sorted(e.entity_id for e in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id))


@pytest.mark.parametrize("name", houses.PROFILES)
async def test_setup_entities_cycle_reload_unload(hass, name, caplog):
    prof = houses.profile(name)
    entry = await _setup(hass, prof)
    assert entry.state is ConfigEntryState.LOADED
    ids = _ours(hass, entry)
    assert not [e for e in ids if e.endswith("_2")], ids
    for e in FIXED:
        if e == "sensor.mpc_heating_tapwater" and name != "L4+":
            continue
        assert e in ids, f"{name}: {e} missing; got {ids}"
    if name == "L4+":
        assert "sensor.mpc_heating_tapwater" in ids
    for s in SERVICES:
        assert hass.services.has_service(DOMAIN, s), s
    st = hass.states.get("sensor.mpc_heating_status")
    assert st is not None and st.state in ("shadow", "active"), st
    health = st.attributes.get("health") or {}
    assert health.get("level") == prof.level, (name, health.get("level"), health.get("next"))
    plan = hass.states.get("sensor.mpc_heating_plan")
    assert plan is not None and plan.state not in ("unavailable", "unknown", "error"), plan
    # a manual refresh runs a full cycle
    await hass.services.async_call(DOMAIN, "refresh", {}, blocking=True)
    await hass.async_block_till_done()
    # reload keeps every entity id (a re-registration would give '_2' ids)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    assert _ours(hass, entry) == ids
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.NOT_LOADED
    errors = [r for r in caplog.records if r.levelname in ("ERROR", "CRITICAL")
              and ("mpc_heating" in r.name or "moprecont" in r.name or "mpc_heating" in r.getMessage())]
    assert not errors, [f"{r.name}: {r.getMessage()}" for r in errors]


async def test_price_forecasts_for_haeo(hass):
    """The buying and selling price with a forecast HAEO can read; nothing when the price is HAEO's own."""
    prof = houses.profile("L4+")
    entry = await _setup(hass, prof)
    await hass.services.async_call(DOMAIN, "refresh", {}, blocking=True)
    await hass.async_block_till_done()
    for kind in ("buy", "sell"):
        st = hass.states.get(f"sensor.mpc_heating_{kind}_price_forecast")
        fc = st.attributes["forecast"]
        assert st.attributes["interpolation_mode"] == "previous" and st.attributes["unit_of_measurement"] == "€/kWh"
        assert float(st.state) == fc[0]["value"] and len(fc) > 2
        assert [p["time"] for p in fc] == sorted({p["time"] for p in fc})
    er.async_get(hass).async_get_or_create("sensor", "haeo", "grid_price", suggested_object_id="haeo_price")
    hass.config_entries.async_update_entry(entry, data={**prof.cfg, "price": "sensor.haeo_price"})
    hass.states.async_set("sensor.haeo_price", "0.29", {"unit_of_measurement": "€/kWh"})
    await hass.async_block_till_done()
    await hass.services.async_call(DOMAIN, "refresh", {}, blocking=True)
    await hass.async_block_till_done()
    assert hass.states.get("sensor.mpc_heating_buy_price_forecast").state == "unavailable"


async def test_sensors_without_state_yet(hass, caplog):
    """The 8 Dec 2026 report, in a real HA: one room + loft/outside sensor, nothing reported yet."""
    prof = houses.profile("L0")
    prof.states["sensor.buiten"] = "unknown"
    prof.states["sensor.zolder"] = "unknown"
    prof.states["climate.woonkamer"] = ("heat", {"current_temperature": None, "temperature": None})
    entry = await _setup(hass, prof)
    assert entry.state is ConfigEntryState.LOADED
    assert hass.states.get("sensor.mpc_heating_status") is not None
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_config_flow_starts(hass):
    res = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert res["type"] == "form", res


async def test_options_flow_opens(hass):
    entry = await _setup(hass, houses.profile("L4+"))
    res = await hass.config_entries.options.async_init(entry.entry_id)
    assert res["type"] in ("menu", "form"), res
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_remove_and_add_again_keeps_the_entity_ids(hass):
    """Removing the integration and adding it again (a common fix attempt) must give the same entity
    ids, not '_2' ones: the dashboard reads sensor.mpc_heating_status by name."""
    prof = houses.profile("L2")
    entry = await _setup(hass, prof)
    first = _ours(hass, entry)
    assert await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    entry2 = MockConfigEntry(domain=DOMAIN, title="HeatMind again", data=prof.cfg, options={}, version=1)
    entry2.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry2.entry_id)
    await hass.async_block_till_done()
    second = _ours(hass, entry2)
    assert second == first, sorted(set(second) ^ set(first))
    assert await hass.config_entries.async_unload(entry2.entry_id)


async def test_entities_are_restored_after_a_restart(hass):
    """Goals settings come back after HA restarts (RestoreEntity): unload, change nothing, set up again."""
    prof = houses.profile("L4+")
    entry = await _setup(hass, prof)
    await hass.services.async_call("time", "set_value", {"entity_id": "time.mpc_heating_tapwater_klaar",
                                                         "time": "19:15:00"}, blocking=True)
    await hass.services.async_call("number", "set_value", {"entity_id": "number.mpc_heating_tapwater_douches",
                                                           "value": 4}, blocking=True)
    await hass.async_block_till_done()
    assert hass.states.get("time.mpc_heating_tapwater_klaar").state == "19:15:00"
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get("time.mpc_heating_tapwater_klaar").state == "19:15:00"
    assert float(hass.states.get("number.mpc_heating_tapwater_douches").state) == 4
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_discover_house_service_runs(hass, caplog):
    """Issue #89: mpc_heating.discover_house must not crash ('str' object can't be awaited)."""
    prof = houses.profile("L2")
    entry = await _setup(hass, prof)
    resp = await hass.services.async_call(DOMAIN, "discover_house", {}, blocking=True, return_response=True)
    await hass.async_block_till_done()
    res = resp[entry.entry_id]
    assert set(res) == {"new_rooms", "skipped", "notes", "scanned"}
    scan = (hass.data[DOMAIN][entry.entry_id].data or {}).get("house_scan")
    assert scan is not None and scan.get("new") is not None and scan.get("scanned")
    # without a response the service still runs (automations call it like that)
    await hass.services.async_call(DOMAIN, "discover_house", {}, blocking=True)
    errors = [r for r in caplog.records if r.levelname in ("ERROR", "CRITICAL") and "mpc_heating" in r.name]
    assert not errors, [r.getMessage() for r in errors]
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_fix_entity_ids_only_renames_own_entities(hass):
    """Issue #99: a configured input sensor (e.g. the price sensor) must never be renamed;
    only our own entities with unique_id {entry_id}_{uid} on our device are restored to the
    fixed dashboard ids."""
    from custom_components import mpc_heating
    prof = houses.profile("L2")
    entry = await _setup(hass, prof)
    reg = er.async_get(hass)

    # our own entity got a device-name prefix: restored to the fixed id
    own = reg.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_appliance_links")
    assert own == "sensor.mpc_appliance_links", own
    reg.async_update_entity(own, new_entity_id="sensor.heatmind_mpc_appliance_links")
    mpc_heating._fix_entity_ids(hass, entry)
    assert reg.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_appliance_links") == "sensor.mpc_appliance_links"

    # a registry entry with our unique_id but NOT on our device / entry: left alone
    other = MockConfigEntry(domain=DOMAIN, title="other", data=prof.cfg, options={}, version=1)
    other.add_to_hass(hass)
    foreign = reg.async_update_entity(
        reg.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_hf_data_quality"),
        new_entity_id="sensor.heatmind_hf_data_quality")
    reg.async_update_entity("sensor.heatmind_hf_data_quality", config_entry_id=other.entry_id, device_id=None)
    mpc_heating._fix_entity_ids(hass, entry)
    assert reg.async_get("sensor.heatmind_hf_data_quality") is not None, "foreign-owned entity was renamed"
    assert reg.async_get("sensor.hf_data_quality") is None

    # a user-configured price sensor keeps its id
    price = prof.cfg.get("price") or "sensor.price_user"
    hass.states.async_set(price, "0.25", {"unit_of_measurement": "EUR/kWh"})
    mpc_heating._fix_entity_ids(hass, entry)
    assert hass.states.get(price) is not None
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_repair_raised_when_a_configured_entity_vanishes(hass):
    """Issue #99: any configured input entity without a state (renamed/deleted outside HeatMind)
    raises a 'configured_entity_missing' repair after an hour, and the repair clears when the
    entity is back."""
    import time as _t
    from homeassistant.helpers import issue_registry as ir
    prof = houses.profile("L2")
    entry = await _setup(hass, prof)
    coord = hass.data[DOMAIN][entry.entry_id]
    price = prof.cfg.get("price") or "sensor.price_gone"
    key = (DOMAIN, f"configured_entity_missing_{entry.entry_id}")
    t0 = _t.time()
    coord._repairs.update([], None, now=t0, missing=[price])
    assert ir.async_get(hass).issues.get(key) is None, "repair must wait for the hold time"
    coord._repairs.update([], None, now=t0 + 3700, missing=[price])
    iss = ir.async_get(hass).issues.get(key)
    assert iss is not None and price in (iss.translation_placeholders or {}).get("entities", ""), iss
    coord._repairs.update([], None, now=t0 + 7400, missing=[])
    assert ir.async_get(hass).issues.get(key) is None, "repair must clear when the entity is back"
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_status_sensor_exposes_split_units(hass):
    """Rooms ticked hvac_split must show up on sensor.mpc_heating_status as split.units,
    with the live running/swaps state from the engine (dashboard reads this)."""
    prof = houses.profile("L2")
    for r in prof.cfg.get("rooms", []):
        if r.get("name") == "Woonkamer":
            r["emitter_types"] = ["radiator", "hvac_split"]
    entry = await _setup(hass, prof)
    st = hass.states.get("sensor.mpc_heating_status")
    split = st.attributes.get("split")
    assert split is not None and any(u.get("zone") == "woonkamer" for u in split.get("units", [])), split
    assert "running" in split and "swaps_today" in split, split
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_split_attribute_absent_without_hvac_split(hass):
    """No room ticked hvac_split -> no split attribute at all (dashboard stays quiet)."""
    prof = houses.profile("L2")
    entry = await _setup(hass, prof)
    st = hass.states.get("sensor.mpc_heating_status")
    assert st.attributes.get("split") is None, st.attributes.get("split")
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_split_attribute_reflects_engine_state(hass):
    """The status attribute mirrors the engine's split decision of the last cycle
    (extras.split in the plan + act state), for every hvac_split room."""
    prof = houses.profile("L2")
    for r in prof.cfg.get("rooms", []):
        if r.get("name") == "Keuken":
            r["emitter_types"] = ["hvac_split"]
    entry = await _setup(hass, prof)
    await hass.services.async_call(DOMAIN, "refresh", {}, blocking=True)
    await hass.async_block_till_done()
    st = hass.states.get("sensor.mpc_heating_status")
    split = st.attributes.get("split")
    plan = hass.states.get("sensor.mpc_heating_plan")
    dec = ((plan.attributes.get("extras") or {}).get("split")) or {}
    assert split is not None, "split attribute missing"
    assert any(u.get("zone") == "keuken" for u in split.get("units", [])), split
    assert split.get("running") == bool(dec.get("running")), (split, dec)
    assert "swaps_today" in split, split
    assert await hass.config_entries.async_unload(entry.entry_id)
