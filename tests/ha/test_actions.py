"""The actions (services) in a real Home Assistant: what they do and what they answer when it goes wrong."""
import json
from datetime import timedelta
from unittest.mock import AsyncMock, patch

import pytest
import voluptuous as vol
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from harness import houses
from test_ha_setup import DOMAIN, SERVICES, _setup

NEEDS = {"import_state": {"path": "x.json"}, "usual_days": {"days": []}}


@pytest.fixture
async def entry(hass):
    entry = await _setup(hass, houses.profile("L2"))
    yield entry
    if entry.state.recoverable:
        await hass.config_entries.async_unload(entry.entry_id)


@pytest.fixture
def config_dir(hass, tmp_path):
    hass.config.config_dir = str(tmp_path)
    return tmp_path


async def _call(hass, name, response=False, **data):
    return await hass.services.async_call(DOMAIN, name, data, blocking=True, return_response=response)


def _raises(key, kind=ServiceValidationError):
    return pytest.raises(kind, match=".*") if key is None else _Raises(key, kind)


class _Raises:
    """An error of this kind, with a translated message of this key."""

    def __init__(self, key, kind):
        self.key, self.inner = key, pytest.raises(kind)

    def __enter__(self):
        self.info = self.inner.__enter__()
        return self.info

    def __exit__(self, *exc):
        done = self.inner.__exit__(*exc)
        err = self.info.value
        assert (err.translation_domain, err.translation_key) == (DOMAIN, self.key)
        return done


@pytest.mark.parametrize("name", SERVICES)
async def test_an_action_without_a_running_entry(hass, name):
    """The actions exist as soon as the integration is there, and say why they cannot work."""
    assert await async_setup_component(hass, DOMAIN, {})
    data = {**NEEDS.get(name, {}), "response": name == "debug_report"}      # that one always answers
    with _raises("no_entry_loaded"):
        await _call(hass, name, **data)
    MockConfigEntry(domain=DOMAIN, entry_id="stopped", title="Cottage", data={}).add_to_hass(hass)
    MockConfigEntry(domain="other", entry_id="not_ours").add_to_hass(hass)
    with _raises("entry_not_loaded") as err:
        await _call(hass, name, entry_id="stopped", **data)
    assert err.value.translation_placeholders == {"title": "Cottage"}
    for entry_id in ("not_ours", "nothing"):
        with _raises("entry_not_found"):
            await _call(hass, name, entry_id=entry_id, **data)


async def test_an_action_for_one_entry_leaves_the_others_alone(hass, entry):
    second = MockConfigEntry(domain=DOMAIN, title="Cottage", data=houses.profile("L0").cfg)
    second.add_to_hass(hass)
    assert await hass.config_entries.async_setup(second.entry_id)
    await hass.async_block_till_done()
    for target, touched in ({"entry_id": second.entry_id}, [second]), ({}, [entry, second]):
        for e in (entry, second):
            e.runtime_data.engine._act.pop("presence_away_until", None)
        await _call(hass, "presence_control", away=True, **target)
        assert [e for e in (entry, second) if e.runtime_data.engine._act.get("presence_away_until")] == touched
    assert await hass.config_entries.async_unload(second.entry_id)


@pytest.mark.parametrize(("name", "data"), [
    ("learn_on", {"days": 0}), ("learn_on", {"days": 30}), ("learn_on", {"days": "long"}),
    ("import_state", {}), ("import_state", {"path": ""}), ("presence_control", {"away_hours": 0}),
    ("presence_control", {"away_k": 40}), ("presence_control", {"away": "maybe"}), ("refresh", {"unknown": 1})])
async def test_wrong_input_is_refused(hass, entry, name, data):
    with pytest.raises(vol.Invalid):
        await _call(hass, name, **data)


async def test_refresh(hass, entry):
    coordinator = entry.runtime_data
    with patch.object(type(coordinator.engine), "run_cycle", return_value={"error": "no temperature"}), \
            _raises("cycle_failed", HomeAssistantError) as err:
        await _call(hass, "refresh")
    assert err.value.translation_placeholders == {"error": "no temperature"}
    coordinator._debounced_refresh.async_cancel()
    before = coordinator.last_cycle
    await _call(hass, "refresh")
    assert coordinator.last_cycle > before and not coordinator.data["plan"].get("error")
    coordinator._debounced_refresh.async_cancel()
    with patch.object(coordinator, "_cycle", side_effect=RuntimeError("engine broke")), \
            _raises("cycle_failed", HomeAssistantError):
        await _call(hass, "refresh")


@pytest.mark.parametrize(("reason", "key"), [
    ("fit loopt al", "fit_running"), ("onvoldoende historie", "fit_no_history"), ("solver stopped", "fit_failed")])
async def test_fit_now_that_fails(hass, entry, reason, key):
    with patch.object(entry.runtime_data.engine, "run_fit", AsyncMock(return_value={"ok": False, "reason": reason})), \
            _raises(key, HomeAssistantError):
        await _call(hass, "fit_now")
    assert entry.runtime_data.data["fit_result"]["reason"] == reason


async def test_fit_now_and_restore_the_previous_model(hass, entry):
    engine = entry.runtime_data.engine
    with patch.object(engine, "run_fit", AsyncMock(return_value={"ok": True})) as fit:
        await _call(hass, "fit_now")
    fit.assert_awaited_once()
    with _raises("no_previous_model", HomeAssistantError):
        await _call(hass, "restore_model")
    from moprecont.core import mpc_core as mc
    engine._prev_model = {"params": mc.params_to_json(engine._p), "plant": None, "fit": {"t": 1}}
    await _call(hass, "restore_model")
    assert engine.last_fit == {"t": 1}


async def test_learning_mode(hass, entry):
    track = entry.runtime_data.engine._track
    await _call(hass, "learn_off")                       # nothing runs: nothing to do
    assert not track.get("learn")
    await _call(hass, "learn_on", days=2)
    assert track["learn"]["days"] == 2
    await _call(hass, "learn_off")
    assert not track.get("learn")


async def test_usual_days_turn_the_switch_on_and_off(hass, entry):
    """A drawn day starts by itself, an emptied list ends it, and something that is no date is refused."""
    switch, act = "switch.mpc_heating_usual_control", entry.runtime_data.engine._act
    assert hass.states.get(switch).state == "off"
    today = dt_util.now().date()
    await _call(hass, "usual_days", days=[today.isoformat(), (today + timedelta(1)).isoformat()])
    await hass.async_block_till_done()
    assert act["usual"]["days"][0] == today.isoformat() and hass.states.get(switch).state == "on"
    await _call(hass, "usual_days", days=[])
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert act["usual"]["days"] == [] and hass.states.get(switch).state == "off"
    with pytest.raises(vol.Invalid):
        await _call(hass, "usual_days", days=["tomorrow"])


async def test_outlook_now(hass, entry):
    engine = entry.runtime_data.engine
    with patch.object(engine, "run_outlook", return_value={"days": 7}):
        await _call(hass, "outlook_now")
    assert entry.runtime_data.data["plan"]["outlook"] == {"days": 7} == engine._act["outlook"]
    with patch.object(engine, "run_outlook", return_value={"error": "no weather"}), \
            _raises("outlook_failed", HomeAssistantError) as err:
        await _call(hass, "outlook_now")
    assert err.value.translation_placeholders == {"error": "no weather"}


async def test_discover_house(hass, entry):
    answer = await _call(hass, "discover_house", response=True)
    assert set(answer[entry.entry_id]) == {"new_rooms", "skipped", "notes", "scanned"}
    with patch("custom_components.mpc_heating.services.disc.async_scan", side_effect=RuntimeError("broken")), \
            _raises("scan_failed", HomeAssistantError):
        await _call(hass, "discover_house")


async def test_import_state(hass, entry, config_dir):
    from moprecont.core import mpc_core as mc
    engine = entry.runtime_data.engine
    with _raises("file_not_found") as err:
        await _call(hass, "import_state", path="state.json")
    assert err.value.translation_placeholders == {"path": str(config_dir / "state.json")}
    for text in ("{", "[]"):
        (config_dir / "state.json").write_text(text)
        with _raises("file_invalid"):
            await _call(hass, "import_state", path="state.json")
    params = mc.params_to_json(engine._p)
    (config_dir / "state.json").write_text(json.dumps({
        "params": params, "fit": {"rmse": 0.2}, "holds": {"a": 1}, "outlook_cal": [1, 2],
        "param_history": [{"t": i} for i in range(80)]}))
    await _call(hass, "import_state", path="state.json")
    assert engine.last_fit == {"rmse": 0.2} and engine._track["fitted"] and engine._track["holds"] == {"a": 1}
    assert engine._track["outlook_state"]["outlook_cal"] == [1, 2] and len(engine._track["param_history"]) == 60
    (config_dir / "folder").mkdir()
    with _raises("file_invalid"):
        await _call(hass, "import_state", path="folder")


async def test_import_appdaemon_config(hass, entry, config_dir):
    apps = config_dir / "appdaemon" / "apps" / "apps.yaml"
    apps.parent.mkdir(parents=True)
    apps.write_text("lights:\n  module: x\n")
    with _raises("no_engine_block"):
        await _call(hass, "import_appdaemon_config")
    apps.write_text("a: [1")
    with _raises("file_invalid"):
        await _call(hass, "import_appdaemon_config")
    apps.write_text("mpc_engine:\n  module: mpc_engine\n  house_id: x\n  t_out: sensor.other_outdoor\n")
    answer = await _call(hass, "import_appdaemon_config", response=True)
    await hass.async_block_till_done()
    assert answer["entries"][0]["entry_id"] == entry.entry_id
    assert set(answer["entries"][0]["imported"]) <= set(entry.options)


async def test_presence(hass, entry, freezer):
    engine = entry.runtime_data.engine
    now = freezer.time_to_freeze.timestamp()

    async def away(**data):
        return (await _call(hass, "presence_control", response=True, **data))["entries"][0]["away_until"]

    assert await away(away=True, away_hours=5) == pytest.approx(now + 5 * 3600, abs=5)
    await hass.services.async_call("number", "set_value", {"entity_id": "number.mpc_heating_away_hours", "value": 12}, blocking=True)
    assert await away(away=True) == pytest.approx(now + 12 * 3600, abs=5)
    for state in ("unknown", "0"):                       # no usable number entity: the option, else 8 hours
        hass.states.async_set("number.mpc_heating_away_hours", state)
        assert await away(away=True) == pytest.approx(now + 8 * 3600, abs=5)
    hass.states.async_remove("number.mpc_heating_away_hours")
    assert await away(away=True) == pytest.approx(now + 8 * 3600, abs=5)
    assert await away(away=False) is None
    assert await away(predict=False) is None and engine._act["presence_predict"] is False
    await _call(hass, "presence_control", away_k=4)
    assert hass.states.get("number.mpc_heating_away_k").state == "4.0"
