"""The config flow, reconfigure and the options flow in a real Home Assistant: every step, every
error and going on after it."""
import json
from unittest.mock import patch

import pytest
from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntryState
from homeassistant.data_entry_flow import FlowResultType, section
from homeassistant.helpers import area_registry as ar, entity_registry as er, floor_registry as fr
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.mpc_heating import flow_common as fc
from harness import houses
from test_ha_setup import DOMAIN, _setup

LIVING = {"name": "Living", "controlled": True, "climate": "climate.living", "neighbours": []}
HALL = {"name": "Hall", "controlled": False, "sensor": "sensor.hall", "neighbours": ["Living"]}
HOUSE = {"floor_envelope": 12.0, "calibration": 1.0, "roof": "flat"}
C = {"unit_of_measurement": "°C", "device_class": "temperature"}


@pytest.fixture
def house_states(hass):
    """Entities a user would pick, good and bad ones."""
    for entity_id, state, attrs in (
            ("climate.living", "heat", {"current_temperature": 20.1, "temperature": 20.5}),
            ("climate.blind", "heat", {"temperature": 20.5}),
            ("climate.asleep", "unavailable", {}),
            ("sensor.hall", "17.5", C),
            ("sensor.outdoor", "4.2", C),
            ("sensor.outdoor_f", "39.6", {"unit_of_measurement": "°F", "device_class": "temperature"}),
            ("sensor.outdoor_wrong", "2100", {}),
            ("sensor.outdoor_off", "unavailable", C),
            ("sensor.text", "sunny", {}),
            ("sensor.nan", "nan", {}),
            ("sensor.hp_power", "640", {"unit_of_measurement": "W", "device_class": "power"}),
            ("sensor.price", "0.24", {"unit_of_measurement": "EUR/kWh"}),
            ("sensor.supply", "31", C)):
        hass.states.async_set(entity_id, state, attrs)


class Dialog:
    """A flow the way a user clicks through it."""

    def __init__(self, manager, result):
        self.manager, self.result = manager, result

    async def submit(self, **values):
        """Send the form as the page does: fields inside a section go in that section."""
        schema = getattr(self.result.get("data_schema"), "schema", {})
        for name, part in schema.items():
            if isinstance(part, section):
                values.setdefault(name, {k: values.pop(k) for k in map(str, part.schema.schema) if k in values})
        self.result = await self.manager.async_configure(self.result["flow_id"], values)
        return self

    async def choose(self, option):
        assert self.result["type"] is FlowResultType.MENU, self.result
        assert option in self.result["menu_options"], self.result["menu_options"]
        return await self.submit(next_step_id=option)

    def at(self, step, **errors):
        assert self.result["type"] in (FlowResultType.FORM, FlowResultType.MENU), self.result
        assert self.result["step_id"] == step, self.result
        assert (self.result.get("errors") or {}) == errors
        return self

    @property
    def suggested(self):
        """{field: value shown}, sections included."""
        out = {}
        for key, value in self.result["data_schema"].schema.items():
            for k in (value.schema.schema if isinstance(value, section) else (key,)):
                if (k.description or {}).get("suggested_value") is not None:
                    out[str(k)] = k.description["suggested_value"]
        return out


async def _start(hass):
    manager = hass.config_entries.flow
    return Dialog(manager, await manager.async_init(DOMAIN, context={"source": config_entries.SOURCE_USER}))


async def _options(hass, entry):
    manager = hass.config_entries.options
    return Dialog(manager, await manager.async_init(entry.entry_id))


# ------------------------------------------------------------------ config flow
async def test_the_whole_wizard_with_every_error(hass, house_states):
    d = (await _start(hass)).at("user")
    (await d.submit(name="My house")).at("rooms_menu")
    assert d.result["menu_options"] == ["add_room"]
    (await d.choose("add_room")).at("room")
    # a controlled room without a thermostat, and a name that is only spaces
    (await d.submit(name=" ", controlled=True)).at("room", name="name_required", climate="climate_required")
    # a thermostat that has no temperature of its own needs a sensor
    (await d.submit(name="Living", controlled=True, climate="climate.blind")).at("room", sensor="climate_no_temperature")
    # sensors that can never work are refused each time
    for sensor, error in (("sensor.text", "not_a_number"), ("sensor.nan", "not_a_number"),
                          ("sensor.outdoor_f", "needs_celsius"), ("sensor.outdoor_wrong", "not_a_temperature")):
        for _ in range(2):
            (await d.submit(**{**LIVING, "sensor": sensor})).at("room", sensor=error)
    (await d.submit(**LIVING)).at("rooms_menu")
    assert d.result["menu_options"] == ["add_room", "finish_rooms"]
    # the same name again, a room nobody can estimate, then a good one
    (await d.choose("add_room")).at("room")
    (await d.submit(**{**HALL, "name": "living"})).at("room", name="name_taken")
    (await d.submit(name="Hall", controlled=False)).at("room", base="neighbours_required_unmeasured")
    (await d.submit(**HALL)).at("rooms_menu")
    # a thermostat that is off now is a warning: the second time it is accepted
    await d.choose("add_room")
    asleep = {"name": "Attic", "controlled": True, "climate": "climate.asleep"}
    (await d.submit(**asleep)).at("room", climate="entity_no_value")
    (await d.submit(**asleep)).at("rooms_menu")
    (await d.choose("finish_rooms")).at("house")
    (await d.submit(**HOUSE)).at("heating")
    (await d.submit(heat_source="monoblock")).at("heating_details")
    # inside sections the error is at the top, with the entities in the text
    (await d.submit(hp_outlet="sensor.outdoor_off", supply_baseline="sensor.text")).at("heating_details", base="section_not_a_number")
    assert d.result["description_placeholders"]["entities"] == "sensor.text"
    (await d.submit(hp_outlet="sensor.outdoor_off")).at("heating_details", base="section_entity_no_value")
    assert d.suggested["hp_outlet"] == "sensor.outdoor_off"
    (await d.submit(hp_outlet="sensor.outdoor_off")).at("energy")
    (await d.submit(price="sensor.text")).at("energy", price="not_a_number")
    assert d.suggested["price"] == "sensor.text"
    (await d.submit(price="sensor.price")).at("weather")
    (await d.submit(t_out="sensor.typo")).at("weather", t_out="entity_missing")
    assert d.suggested["t_out"] == "sensor.typo"
    (await d.submit(t_out="sensor.typo")).at("presence")
    with patch("custom_components.mpc_heating.async_setup_entry", return_value=True) as setup:
        await d.submit()
        await hass.async_block_till_done()
    assert d.result["type"] is FlowResultType.CREATE_ENTRY and d.result["title"] == "My house"
    entry = d.result["result"]
    assert len(setup.mock_calls) == 1 and entry.unique_id == "my_house"
    data = entry.data
    assert [r["name"] for r in data["rooms"]] == ["Living", "Hall", "Attic"]
    assert data["rooms"][0]["neighbours"] == ["Hall"], "a neighbour counts both ways"
    assert data["house"]["roof"] == "flat" and data["house"]["floor_envelope"] == 12.0
    assert (data["t_out"], data["price"], data["hp_outlet"]) == ("sensor.typo", "sensor.price", "sensor.outdoor_off")


async def test_the_same_house_twice_is_refused(hass):
    MockConfigEntry(domain=DOMAIN, title="My house", unique_id="my_house", data={"rooms": []}).add_to_hass(hass)
    d = await _start(hass)
    await d.submit(name="My House")
    assert d.result["type"] is FlowResultType.ABORT and d.result["reason"] == "already_configured"
    d = await _start(hass)
    (await d.submit(name="Another house")).at("rooms_menu")


async def _wizard_at(hass, step, **heating):
    """A new wizard, clicked through with empty forms up to ``step``."""
    d = await _start(hass)
    await d.submit(name=f"House {step}")
    await d.choose("add_room")
    await d.submit(**LIVING)
    await d.choose("finish_rooms")
    await d.submit(**HOUSE)
    while d.result["step_id"] != step:
        await d.submit(**(heating if d.result["step_id"] == "heating" else {}))
    return d


@pytest.mark.parametrize("source, asks, hides", [
    ("gas_boiler", {"source_meter", "boiler_eta", "gas_kwh_m3", "source_on"}, {"hp_compressor", "wake_entity", "outdoor_unit"}),
    ("district", {"source_meter", "source_level"}, {"boiler_eta", "gas_kwh_m3", "hp_power", "hp_compressor"}),
    ("electric_boiler", {"hp_power", "source_max_kw"}, {"boiler_eta", "hp_compressor", "outdoor_unit"}),
    ("ventilation_hp", {"hp_power", "hp_compressor"}, {"source_meter", "boiler_eta", "outdoor_unit"})])
async def test_the_wizard_asks_what_fits_the_heat_source(hass, house_states, source, asks, hides):
    hass.states.async_set("sensor.gas", "1234.5", {"unit_of_measurement": "m³", "device_class": "gas"})
    hass.states.async_set("sensor.heat", "88.1", {"unit_of_measurement": "GJ", "device_class": "energy"})
    d = await _wizard_at(hass, "heating_details", heat_source=source)
    shown = {k for v in d.result["data_schema"].schema.values() if isinstance(v, section) for k in map(str, v.schema.schema)}
    assert asks <= shown and not hides & shown
    fuel = source in ("gas_boiler", "district")
    meter = {"gas_boiler": "sensor.gas", "district": "sensor.heat"}.get(source)
    if fuel:      # a sensor that measures no energy can never work
        (await d.submit(source_meter="sensor.outdoor")).at("heating_details", base="section_not_an_energy_meter")
        assert "°C" in d.result["description_placeholders"]["entities"]
    (await d.submit(**({"source_meter": meter} if fuel else {"hp_power": "sensor.hp_power"}))).at("energy")
    assert ("fuel" in {str(k) for k in d.result["data_schema"].schema}) == fuel
    if source == "gas_boiler":      # the gas meter is no heat from an appliance
        (await d.submit(price="sensor.price", internal_gains=["sensor.gas"])).at("energy", base="section_not_appliance_power")
        assert "sensor.gas" in d.result["description_placeholders"]["entities"]
    (await d.submit(price="sensor.price", **({"fuel_price": 1.2} if fuel else {}))).at("weather")
    (await d.submit(t_out="sensor.outdoor")).at("presence")
    with patch("custom_components.mpc_heating.async_setup_entry", return_value=True):
        await d.submit()
        await hass.async_block_till_done()
    data = d.result["result"].data
    assert data["house"]["heat_source"] == source and data["house"]["outdoor_unit"] is False
    assert data.get("source_meter") == meter and data.get("fuel_price") == (1.2 if fuel else None)


async def test_the_wizard_proposes_what_it_finds(hass, house_states):
    """Suggestions come from the entities in Home Assistant; an error there never stops the form."""
    hass.states.async_set("weather.home", "sunny", {"temperature": 4.0})
    hass.states.async_set("person.someone", "home")
    d = await _start(hass)
    await d.submit(name="x")
    await d.choose("add_room")
    await d.submit(**LIVING)
    await d.choose("finish_rooms")
    with patch("custom_components.mpc_heating.flow_common.suggest", side_effect=RuntimeError("boom")):
        (await d.submit(**HOUSE)).at("heating")
        (await d.submit()).at("heating_details")
        (await d.submit()).at("energy")
        assert d.result["description_placeholders"]["suggested"] == "-"
        await d.submit()
    d = await _wizard_at(hass, "weather")
    assert d.suggested["weather"] == "weather.home"
    (await d.submit()).at("presence")
    assert d.suggested["presence"] == ["person.someone"]
    assert "person.someone" in d.result["description_placeholders"]["suggested"]


# ------------------------------------------------------------------ reconfigure
async def test_reconfigure_the_core_sensors(hass, house_states):
    entry = await _setup(hass, houses.profile("L2"))
    hass.config_entries.async_update_entry(entry, options={**entry.options, "price": "sensor.old", "band": 1.5})
    await hass.async_block_till_done()
    d = Dialog(hass.config_entries.flow, await entry.start_reconfigure_flow(hass))
    d.at("reconfigure")
    assert d.suggested["t_out"] == entry.data["t_out"] and d.suggested["price"] == "sensor.old"
    (await d.submit(t_out="sensor.outdoor_f", price="sensor.price")).at("reconfigure", t_out="needs_celsius")
    await d.submit(t_out="sensor.outdoor", price="sensor.price")
    assert d.result["type"] is FlowResultType.ABORT and d.result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    assert (entry.data["t_out"], entry.data["price"]) == ("sensor.outdoor", "sensor.price")
    assert "hp_power" not in entry.data, "an emptied field is removed"
    assert entry.options == {"band": 1.5} and entry.data["rooms"]
    assert entry.state is ConfigEntryState.LOADED and entry.runtime_data.engine.cfg["price"] == "sensor.price"
    assert await hass.config_entries.async_unload(entry.entry_id)
    # an entry that is not running is started again with the new sensors
    d = Dialog(hass.config_entries.flow, await entry.start_reconfigure_flow(hass))
    await d.submit(t_out="sensor.outdoor")
    assert d.result["reason"] == "reconfigure_successful"
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED and "price" not in entry.data
    assert await hass.config_entries.async_unload(entry.entry_id)


# ------------------------------------------------------------------ options flow
@pytest.fixture
def entry(hass, house_states):
    """Two rooms; not loaded, so that only the flow runs."""
    entry = MockConfigEntry(domain=DOMAIN, title="HeatMind", unique_id="heatmind", data={
        "name": "HeatMind", "t_out": "sensor.gone", "rooms": [dict(LIVING, neighbours=["Hall"]), dict(HALL)],
        "house": {"floor_envelope": 12.0}, "extras": {"fan": {"entity": "fan.mv"}}})
    entry.add_to_hass(hass)
    return entry


async def _save(hass, d, entry):
    if d.result["step_id"] in ("rooms_menu", "devices"):
        await d.choose("init")
    await d.choose("save")
    assert d.result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    return entry.options


async def test_options_rooms(hass, entry):
    d = (await _options(hass, entry)).at("init")
    (await d.choose("rooms_menu")).at("rooms_menu")
    assert d.result["description_placeholders"]["rooms"] == "Living, Hall"
    (await d.choose("edit_room")).at("edit_room")
    (await d.submit(room="Living")).at("room")
    assert d.suggested["climate"] == "climate.living"
    (await d.submit(**{**LIVING, "name": "Hall"})).at("room", name="name_taken")
    (await d.submit(**{**LIVING, "name": "Living room"})).at("rooms_menu")
    (await d.choose("add_room")).at("room")
    (await d.submit(name="Attic", controlled=False, sensor="sensor.typo", neighbours=["Hall"])).at("room", sensor="entity_missing")
    (await d.submit(name="Attic", controlled=False, sensor="sensor.typo", neighbours=["Hall"])).at("rooms_menu")
    (await d.choose("remove_room")).at("remove_room")
    (await d.submit(room="Hall")).at("rooms_menu")
    rooms = {r["name"]: r for r in (await _save(hass, d, entry))["rooms"]}
    assert set(rooms) == {"Living room", "Attic"}
    assert rooms["Attic"]["neighbours"] == [] and rooms["Living room"]["neighbours"] == []


async def test_options_without_a_room_cannot_be_saved(hass):
    entry = MockConfigEntry(domain=DOMAIN, data={"name": "Empty"})
    entry.add_to_hass(hass)
    d = (await _options(hass, entry)).at("init")
    assert "save" not in d.result["menu_options"]
    await d.choose("rooms_menu")
    assert "edit_room" not in d.result["menu_options"] and d.result["description_placeholders"]["rooms"] == "-"


async def test_options_house_heating_energy_and_weather(hass, entry):
    d = await _options(hass, entry)
    (await d.choose("house")).at("house")
    (await d.submit(**HOUSE, plant_room="Hall", construction_year=1995, typology="hoekwoning", floor_area=120)).at("init")
    (await d.choose("house")).at("house")
    assert d.suggested["plant_room"] == "Hall" and d.suggested["floor_area"] == 120
    await d.submit(**HOUSE, plant_room="Hall")
    # the stored outdoor sensor is gone, but it was not touched: no error about it
    (await d.choose("weather")).at("weather")
    (await d.submit(t_out="sensor.gone", ventilation="sensor.text")).at("weather", ventilation="not_a_number")
    (await d.submit(t_out="sensor.gone")).at("init")
    (await d.choose("heating")).at("heating")
    (await d.submit(heat_source="split")).at("heating_details")
    (await d.submit(hp_outlet="sensor.typo", dhw_tank="sensor.typo2")).at("heating_details", base="section_entity_missing")
    assert d.result["description_placeholders"]["entities"] == "sensor.typo, sensor.typo2"
    (await d.submit(hp_outlet="sensor.supply", hp_power="sensor.hp_power", storage_volume_l=200, collector_m2=4)).at("init")
    (await d.choose("energy")).at("energy")
    (await d.submit(feed_in_price=0.08)).at("init")
    await d.choose("heating")
    (await d.submit(heat_source="split")).at("heating_details")
    assert d.suggested["hp_outlet"] == "sensor.supply" and d.suggested["storage_volume_l"] == 200
    (await d.submit(hp_power="sensor.hp_power")).at("init")
    options = await _save(hass, d, entry)
    assert options["plant_room"] == options["house"]["plant_room"] == "Hall"
    assert (options["t_out"], options["hp_power"], options["feed_in_price"]) == ("sensor.gone", "sensor.hp_power", 0.08)
    assert "hp_outlet" not in options, "an emptied field is removed"
    assert options["house"]["heat_source"] == "split" and options["house"]["floor_envelope"] == 12.0


async def test_a_heat_pump_that_makes_place_for_a_boiler(hass, house_states):
    """Fields that no longer fit are not on the form, so they must not keep working unseen."""
    entry = MockConfigEntry(domain=DOMAIN, data={
        "name": "H", "rooms": [dict(LIVING)], "hp_compressor": "sensor.hz", "hp_running_w": 200.0, "export_price": 0.11,
        "wake_entity": "number.wake", "house": {"heat_source": "monoblock", "outdoor_unit": True, "roof": "flat"}})
    entry.add_to_hass(hass)
    hass.states.async_set("sensor.gas", "2.1", {"unit_of_measurement": "m³/h"})
    d = await _options(hass, entry)
    await d.choose("heating")
    await d.submit(heat_source="gas_boiler", dhw_source="same")
    (await d.submit(source_meter="sensor.gas", boiler_eta=0.95)).at("init")
    await d.choose("energy")
    assert d.suggested["feed_in_price"] == 0.11, "the old export price is this field now"
    await d.submit(feed_in_price=0.11)
    options = await _save(hass, d, entry)
    assert options["source_meter"] == "sensor.gas" and options["feed_in_price"] == 0.11
    assert not {"hp_compressor", "hp_running_w", "wake_entity", "export_price"} & set(options)
    assert options["house"] | {} == {"heat_source": "gas_boiler", "dhw_source": "same", "outdoor_unit": False, "roof": "flat",
                                     "boiler_eta": 0.95, "storage_kind": "system"}


async def test_a_gas_boiler_from_before_the_heat_source_field(hass, house_states):
    """A thermostat in the hot-water block was how a boiler was described; the form shows it as one."""
    entry = MockConfigEntry(domain=DOMAIN, data={
        "name": "H", "rooms": [dict(LIVING)], "extras": {"boiler": {"entity": "climate.living"}}})
    entry.add_to_hass(hass)
    d = await _options(hass, entry)
    (await d.choose("heating")).at("heating")
    field = next(k for k in d.result["data_schema"].schema if str(k) == "heat_source")
    assert field.default() == "gas_boiler"


async def test_options_control_and_outlook_store_only_changes(hass, entry):
    d = await _options(hass, entry)
    (await d.choose("control")).at("control")
    (await d.submit(gate_sun_w=2000, fit_time="04:10:00")).at("init")
    (await d.choose("outlook")).at("outlook")
    fields = {str(k): k for k in d.result["data_schema"].schema}
    numbers = {k: v.description["suggested_value"] for k, v in fields.items() if v.description}
    changed = next(iter(numbers))
    switch = next(k for k in fields if k not in numbers)
    (await d.submit(**{**numbers, changed: numbers[changed] + 1, switch: not fields[switch].default()})).at("init")
    options = await _save(hass, d, entry)
    assert options["gate_sun_w"] == 2000.0 and options["fit_time"] == "04:10"
    assert options[changed] == numbers[changed] + 1 and options[switch] is not fields[switch].default()
    assert not (set(numbers) - {changed}) & set(options), "defaults are not stored"
    # back to the defaults: nothing stays behind
    d = await _options(hass, entry)
    await d.choose("outlook")
    await d.submit(**numbers, **{switch: fields[switch].default()})
    options = await _save(hass, d, entry)
    assert changed not in options and switch not in options


async def test_options_every_device_form(hass, entry):
    d = await _options(hass, entry)
    (await d.choose("devices")).at("devices")
    (await d.choose("dev_fan")).at("dev_fan")
    assert d.suggested["entity"] == "fan.mv"
    (await d.submit()).at("devices")                                     # emptied: the fan is gone
    for dev, values in (("cooling", {"climate": "climate.living", "supply_max": 21, "supply_min": 12}), ("boiler", {"entity": "number.boiler"}),
                        ("ev", {"current": "number.charger"}), ("battery", {"power": "number.inverter", "driver": "power"}),
                        ("price_model", {"market": "sensor.market"}), ("blinds", {"shade_tout": 19})):      # covers are picked per room
        (await d.choose(f"dev_{dev}")).at(f"dev_{dev}")
        (await d.submit(**values)).at("devices")
    (await d.choose("dev_battery")).at("dev_battery")
    (await d.submit(power="number.inverter", driver="auto")).at("devices")       # the default is not stored
    (await d.choose("extras")).at("extras")
    stored = json.loads(d.suggested["extras"])
    assert set(stored) == {"cooling", "boiler", "ev", "battery", "price_model"}, "blinds have no cover yet"
    assert stored["cooling"] == {"climate": "climate.living", "supply_max": 21.0}, "a default is not stored"
    assert stored["battery"]["power"] == "number.inverter" and "driver" not in stored["battery"]
    for wrong in ("{", "[1, 2]", '"text"'):
        (await d.submit(extras=wrong)).at("extras", extras="invalid_json")
    (await d.submit(extras=json.dumps({"ev": stored["ev"]}))).at("devices")
    options = await _save(hass, d, entry)
    assert options["extras"] == {"ev": {"current": "number.charger"}}
    d = await _options(hass, entry)
    await d.choose("devices")
    await d.choose("extras")
    await d.submit(extras="")
    assert "extras" not in (await _save(hass, d, entry))


async def test_blinds_form_keeps_the_covers_of_the_rooms(hass, house_states):
    entry = MockConfigEntry(domain=DOMAIN, data={"name": "H", "rooms": [dict(LIVING, blinds=["cover.south"])],
                                                 "price_model": {"market": "sensor.market"}})
    entry.add_to_hass(hass)
    d = await _options(hass, entry)
    await d.choose("devices")
    await d.choose("dev_blinds")
    await d.submit(shade_tout=22)
    (await d.choose("dev_price_model")).at("dev_price_model")
    assert d.suggested["market"] == "sensor.market"
    await d.submit(market="sensor.market")
    extras = (await _save(hass, d, entry))["extras"]
    assert (extras["blinds"]["entity"], extras["blinds"]["zone"], extras["blinds"]["shade_tout"]) == ("cover.south", "living", 22)
    assert extras["price_model"] == {"market": "sensor.market"}


@pytest.mark.parametrize("lang", ["en", "nl"])
async def test_options_scan_the_house(hass, entry, lang):
    hass.config.language = lang
    floor = fr.async_get(hass).async_create("First floor", level=1)
    area = ar.async_get(hass).async_create("Bedroom", floor_id=floor.floor_id)
    reg = er.async_get(hass)
    sensor = reg.async_get_or_create("sensor", "test", "bed_t", suggested_object_id="bedroom_temperature",
                                     original_device_class="temperature", unit_of_measurement="°C")
    reg.async_update_entity(sensor.entity_id, area_id=area.id)
    hass.states.async_set(sensor.entity_id, "18.4", C)
    d = await _options(hass, entry)
    await d.choose("rooms_menu")
    (await d.choose("scan_house")).at("scan_house")
    assert "Bedroom" in d.result["description_placeholders"]["found"]
    assert ("verdieping" if lang == "nl" else "floor") in d.result["description_placeholders"]["found"]
    (await d.submit(add=["Bedroom"])).at("rooms_menu")
    (await d.choose("scan_house")).at("scan_house")
    assert "Bedroom" not in d.result["description_placeholders"]["found"]
    (await d.submit()).at("rooms_menu")
    rooms = (await _save(hass, d, entry))["rooms"]
    assert [r["name"] for r in rooms] == ["Living", "Hall", "Bedroom"]
    # a scan that fails says so and the menu goes on
    d = await _options(hass, entry)
    await d.choose("rooms_menu")
    with patch("custom_components.mpc_heating.options_flow.disc.async_scan", side_effect=RuntimeError("template broke")):
        (await d.choose("scan_house")).at("scan_house", base="scan_failed")
    assert "template broke" in d.result["description_placeholders"]["notes"]
    (await d.submit()).at("rooms_menu")


async def test_single_values_from_an_older_version(hass, house_states):
    """Fields that now take several entities held one string; the forms still open filled in."""
    entry = MockConfigEntry(domain=DOMAIN, data={
        "name": "H", "rooms": [dict(LIVING, zonwering="cover.south")], "price_fallback": "sensor.price",
        "extras": {"fan": {"entity": "fan.mv", "co2_guard": "sensor.co2"}}})
    entry.add_to_hass(hass)
    d = await _options(hass, entry)
    await d.choose("energy")
    assert d.suggested["price_fallback"] == ["sensor.price"]
    await d.submit(price_fallback=["sensor.price"])
    await d.choose("devices")
    await d.choose("dev_fan")
    assert d.suggested["co2_guard"] == ["sensor.co2"]
    await d.submit(entity="fan.mv", co2_guard=["sensor.co2"])
    options = await _save(hass, d, entry)
    assert options["rooms"][0]["blinds"] == ["cover.south"] and options["extras"]["blinds"]["zone"] == "living"


async def test_an_old_house_level_cover_moves_into_its_room(hass, house_states):
    entry = MockConfigEntry(domain=DOMAIN, data={
        "name": "H", "rooms": [dict(LIVING)],
        "extras": {"blinds": {"entity": "cover.old", "zone": "living"}}})
    entry.add_to_hass(hass)
    options = await _save(hass, await _options(hass, entry), entry)
    assert options["rooms"][0]["blinds"] == ["cover.old"]
    assert options["extras"]["blinds"] == {"entity": "cover.old", "zone": "living"}


async def test_options_companions(hass, entry):
    prof = houses.profile("L5")
    for e, v in prof.states.items():
        s, a = v if isinstance(v, tuple) else (v, {})
        hass.states.async_set(e, s, a)
    d = await _options(hass, entry)
    (await d.choose("companions")).at("companions")
    (await d.submit(price="sensor.price", internal_gains=["sensor.hp_power"])).at("init")
    options = await _save(hass, d, entry)
    assert (options["price"], options["internal_gains"]) == ("sensor.price", ["sensor.hp_power"])
    d = await _options(hass, entry)
    await d.choose("companions")
    assert d.suggested["price"] == "sensor.price"
    await d.submit()
    assert "price" not in (await _save(hass, d, entry))


async def test_saved_options_restart_the_entry_with_the_new_rooms(hass):
    entry = await _setup(hass, houses.profile("L2"))
    first = entry.runtime_data
    d = await _options(hass, entry)
    await d.choose("rooms_menu")
    await d.choose("add_room")
    await d.submit(name="Shed", controlled=False, neighbours=[entry.data["rooms"][0]["name"]])
    await _save(hass, d, entry)
    assert entry.state is ConfigEntryState.LOADED and entry.runtime_data is not first
    assert "Shed" in [r["name"] for r in entry.runtime_data.engine.house["rooms"]]
    assert await hass.config_entries.async_unload(entry.entry_id)


def test_the_check_of_an_entity(hass, house_states):
    """The same table as in the wizard, for fields that take any state."""
    assert fc.entity_problem(hass, "weather", "sensor.text") is None
    assert fc.entity_problem(hass, "t_out", "climate.living") is None
    assert fc.entity_problem(hass, "presence", "person.nobody") == "entity_missing"
