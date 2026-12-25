"""The controls HeatMind creates and the table of them in moprecont are the same.

HeatMind Lab and the simulation cases take names, limits, options and starting values from that table
(``moprecont.controls``), so a control that is added or changed here has to be changed there too."""
import pytest
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from harness import houses

controls = pytest.importorskip("moprecont.controls", reason="moprecont before 1.27 has no table of controls")


async def test_every_control_is_in_the_table_with_the_same_limits(hass):
    prof = houses.profile("L5")
    for entity, value in prof.states.items():
        state, attributes = value if isinstance(value, tuple) else (value, {})
        hass.states.async_set(entity, state, dict(attributes))
    entry = MockConfigEntry(domain="mpc_heating", data=prof.cfg, options={}, version=1)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    made = {e.entity_id: hass.states.get(e.entity_id) for e in er.async_entries_for_config_entry(er.async_get(hass), entry.entry_id)
            if e.domain in ("switch", "select", "number", "time")}
    rooms = {e for e in made if e.startswith(controls.ZONE_PREF)}
    assert rooms and set(made) - rooms == set(controls.ALL)
    wrong = []
    for entity, state in made.items():
        want, has = controls.definition(entity), state.attributes
        for key in ("min", "max", "step"):
            if key in want and has[key] != want[key]:
                wrong.append((entity, key, has[key], want[key]))
        if "options" in want and list(has["options"]) != want["options"]:
            wrong.append((entity, "options", has["options"], want["options"]))
        if entity in rooms:
            continue
        if has.get("unit_of_measurement") != want.get("unit"):
            wrong.append((entity, "unit", has.get("unit_of_measurement"), want.get("unit")))
        if not has["friendly_name"].endswith(want["name"]):
            wrong.append((entity, "name", has["friendly_name"], want["name"]))
        # what a house sets up differently starts from its own configuration
        if entity not in ("switch.mpc_heating_boiler_actief", "number.mpc_heating_tapwater_max", "number.mpc_heating_battery_safety") \
                and controls.check(entity, state.state) != want["default"]:
            wrong.append((entity, "default", state.state, want["default"]))
    assert not wrong, "\n".join(map(str, wrong))
    assert await hass.config_entries.async_unload(entry.entry_id)
