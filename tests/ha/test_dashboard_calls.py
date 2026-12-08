"""The service calls the dashboard (heatmind-dashboard mpc.html / cards) makes, against the real
services: a call the page sends that HA rejects only shows up as a red toast on a user's screen."""
import pytest
from homeassistant.exceptions import HomeAssistantError
from pytest_homeassistant_custom_component.common import MockConfigEntry

from harness import houses

# (domain, service, data) exactly as the dashboard sends them
CALLS = [
    ("time", "set_value", {"entity_id": "time.mpc_heating_nacht_start", "time": "23:30:00"}),
    ("time", "set_value", {"entity_id": "time.mpc_heating_tapwater_klaar", "time": "19:00:00"}),
    ("number", "set_value", {"entity_id": "number.mpc_heating_tapwater_douches", "value": 3}),
    ("number", "set_value", {"entity_id": "number.mpc_heating_band", "value": 1.5}),
    ("select", "select_option", {"entity_id": "select.mpc_heating_profiel", "option": "Zuinig"}),
    ("switch", "turn_on", {"entity_id": "switch.mpc_heating_tapwater_plan"}),
    ("switch", "turn_off", {"entity_id": "switch.mpc_heating_nachtverlaging"}),
    ("mpc_heating", "presence_control", {"away_k": 2.5}),
    ("mpc_heating", "presence_control", {"predict": False}),
    ("mpc_heating", "refresh", {}),
]


async def test_dashboard_service_calls_are_accepted(hass):
    prof = houses.profile("L4+")
    for e, v in prof.states.items():
        s, a = (v if isinstance(v, tuple) else (v, {}))
        hass.states.async_set(e, s, dict(a))
    entry = MockConfigEntry(domain="mpc_heating", data=prof.cfg, options={}, version=1)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    bad = []
    for dom, svc, data in CALLS:
        try:
            await hass.services.async_call(dom, svc, dict(data), blocking=True)
        except (HomeAssistantError, Exception) as err:          # noqa: BLE001 - report every rejection
            bad.append(f"{dom}.{svc} {data}: {err!r}")
    assert not bad, "\n".join(bad)
    await hass.async_block_till_done()
    assert hass.states.get("time.mpc_heating_tapwater_klaar").state == "19:00:00"
    assert float(hass.states.get("number.mpc_heating_away_k").state) == 2.5
    coord = hass.data["mpc_heating"][entry.entry_id]
    assert coord.engine._act.get("presence_predict") is False
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_presence_buttons_do_not_reload_the_integration(hass):
    """The page's -/+ for 'lower when away' and the prediction toggle used to rewrite the config
    entry, which reloads the whole integration (entities unavailable, engine restarted) per click."""
    prof = houses.profile("L2")
    for e, v in prof.states.items():
        s, a = (v if isinstance(v, tuple) else (v, {}))
        hass.states.async_set(e, s, dict(a))
    entry = MockConfigEntry(domain="mpc_heating", data=prof.cfg, options={}, version=1)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coord = hass.data["mpc_heating"][entry.entry_id]
    went = []
    hass.bus.async_listen("state_changed", lambda ev: went.append(ev.data["entity_id"])
                          if ev.data.get("new_state") is not None and ev.data["new_state"].state == "unavailable"
                          and ev.data["entity_id"].startswith(("sensor.mpc_heating", "switch.mpc_heating")) else None)
    for data in ({"away_k": 3.0}, {"predict": False}, {"away_k": 1.5}):
        await hass.services.async_call("mpc_heating", "presence_control", data, blocking=True)
        await hass.async_block_till_done()
    assert hass.data["mpc_heating"][entry.entry_id] is coord, "the integration was reloaded"
    assert not went, went
    assert entry.options == {}
    assert float(hass.states.get("number.mpc_heating_away_k").state) == 1.5
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_the_old_page_call_with_value_is_rejected(hass):
    """mpc.html sent {value: ...} for time entities; HA's time.set_value wants {time: ...}."""
    prof = houses.profile("L0")
    for e, v in prof.states.items():
        s, a = (v if isinstance(v, tuple) else (v, {}))
        hass.states.async_set(e, s, dict(a))
    entry = MockConfigEntry(domain="mpc_heating", data=prof.cfg, options={}, version=1)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    with pytest.raises(Exception):
        await hass.services.async_call("time", "set_value",
                                       {"entity_id": "time.mpc_heating_nacht_start", "value": "23:30:00"}, blocking=True)
    assert await hass.config_entries.async_unload(entry.entry_id)
