"""Tests for the per-zone temperature fallback chain in heat_flows.py.

A zone temperature must survive, in order: a dead primary sensor (template platform down),
a dead reference sensor, and only then fall back to the fitted wall-box model. The model itself
must refuse impossible inputs (recorder glitches, out-of-range results).

Run:  python3 tests/test_heat_flows.py   (or via pytest)
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import heat_flows as hf

UNAVAIL = "unavailable"


class FakeApp(hf.HeatFlows):
    """Only what zone_temp/_update need: states, published entities and log capture."""

    def __init__(self, states=None, args=None):
        self.args = args or {}
        self.states = states or {}
        self.published = {}
        self.services = []
        self.logs = []
        self.ema = {}

    def get_state(self, e):
        return self.states.get(e)

    def set_state(self, e, state=None, attributes=None):
        self.published[e] = (state, attributes)

    def call_service(self, service, **kwargs):
        self.services.append((service, kwargs))

    def log(self, msg, *a, **k):
        self.logs.append(str(msg))

    def run_in(self, cb, s):
        pass

    def run_every(self, cb, start, s):
        pass


def base_states():
    """All primary tiers alive, every fallback and wall source dead."""
    return {
        "sensor.livingroom_air_temperature": "20.6",
        "sensor.kitchen_air_temperature": "19.4",
        "sensor.bedroom_air_temperature": "19.6",
        "sensor.office_air_temperature": "19.9",
        "sensor.guestroom_air_temperature": "19.5",
        "sensor.guest_room_bathroom_temperature": "20.0",
        "sensor.attic_temperature": "17.0",
        "sensor.corridor_temperature": "15.0",
        "sensor.outdoor_temperature": "5.0",
    }


def test_primary_wins():
    app = FakeApp(base_states())
    app.initialize()
    v, src = app.zone_temp("living", 5.0)
    assert v == 20.6 and src == "primary", (v, src)


def test_fallback_tier_used_when_primary_dead():
    st = base_states()
    st["sensor.livingroom_air_temperature"] = UNAVAIL
    st["sensor.room_temperature"] = "21.1"
    app = FakeApp(st)
    app.initialize()
    v, src = app.zone_temp("living", 5.0)
    assert v == 21.1 and src == "fallback", (v, src)


def test_wall_model_used_when_all_sensors_dead():
    st = base_states()
    st["sensor.kitchen_air_temperature"] = UNAVAIL
    st["sensor.kitchen_kitchen_thermostat_temperature_temperature"] = UNAVAIL
    st["sensor.kitchen_aht_temperature"] = "35.0"       # self-heating wall box
    app = FakeApp(st)
    app.initialize()
    v, src = app.zone_temp("kitchen", -3.5)
    # kitchen fit: 19.457 + 0.0902·35 − 0.0604·(−3.5)
    assert src == "wall model" and abs(v - (19.457 + 0.0902 * 35.0 + 0.0604 * 3.5)) < 0.05, (v, src)


def test_wall_model_refuses_glitch_and_out_of_range():
    st = base_states()
    st["sensor.kitchen_air_temperature"] = UNAVAIL
    st["sensor.kitchen_kitchen_thermostat_temperature_temperature"] = UNAVAIL
    st["sensor.kitchen_aht_temperature"] = "97280.0"    # a real recorder glitch from this sensor
    app = FakeApp(st)
    app.initialize()
    assert app.zone_temp("kitchen", 5.0) == (None, None)

    st["sensor.bedroom_air_temperature"] = UNAVAIL      # bedroom: a=1.759, b=0.5522, c=-0.0907
    st["sensor.bedroom_thermostat_temperature_temperature"] = UNAVAIL
    st["sensor.bedroom_aht_temperature"] = "1.0"       # in range, but the model result is not
    app = FakeApp(st)
    app.initialize()
    assert app.zone_temp("bedroom", 5.0) == (None, None)

    st["sensor.bedroom_aht_temperature"] = "35.0"      # plausible box, no outdoor temperature
    app = FakeApp(st)
    app.initialize()
    assert app.zone_temp("bedroom", None) == (None, None)


def test_attic_keeps_mean_within_tier():
    app = FakeApp(base_states())
    app.initialize()
    v, src = app.zone_temp("attic", 5.0)
    assert v == 16.0 and src == "primary", (v, src)


def test_update_warns_when_zone_has_no_source():
    st = {e: UNAVAIL for e in base_states()}            # nothing at all is available
    app = FakeApp(st)
    app.initialize()
    app._update()
    assert any("no temperature for" in m for m in app.logs), app.logs
    assert not any(e.startswith("sensor.hf_") for e in app.published), list(app.published)


def test_update_publishes_sources():
    st = base_states()
    st["sensor.livingroom_air_temperature"] = UNAVAIL  # living falls back to its reference
    st["sensor.room_temperature"] = "21.1"
    st["sensor.ventilation_rate"] = "189.0"
    app = FakeApp(st)
    app.initialize()
    app._update()
    state, attrs = app.published["sensor.hf_loss_living"]
    assert state and attrs["temperature_source"] == "fallback", (state, attrs)
    assert abs(attrs["zone_temperature"] - 21.1) < 0.01
    assert app.published["sensor.hf_loss_kitchen"][1]["temperature_source"] == "primary"
    assert any("Zone temperature sources" in m for m in app.logs), app.logs


def test_update_wall_model_end_to_end():
    st = base_states()
    for e in ("sensor.bedroom_air_temperature", "sensor.bedroom_thermostat_temperature_temperature"):
        st[e] = UNAVAIL
    st["sensor.bedroom_aht_temperature"] = "35.0"
    app = FakeApp(st)
    app.initialize()
    app._update()
    state, attrs = app.published["sensor.hf_loss_bedroom"]
    # bedroom fit: 1.759 + 0.5522·35 − 0.0907·5
    expected = 1.759 + 0.5522 * 35.0 - 0.0907 * 5.0
    assert attrs["temperature_source"] == "wall model" and abs(attrs["zone_temperature"] - expected) < 0.05


def test_config_override():
    st = base_states()
    st["sensor.livingroom_air_temperature"] = UNAVAIL
    args = {"temps": {"living": [["sensor.mijn_kamer_temp"]]},
            "wall_model": {"living": ["sensor.mijn_muurdoos", 5.0, 0.5, 0.0]}}
    st["sensor.mijn_kamer_temp"] = "20.0"
    app = FakeApp(st, args)
    app.initialize()
    assert app.zone_temp("living", 5.0) == (20.0, "primary")
    st2 = {k: v for k, v in st.items()}
    st2["sensor.mijn_kamer_temp"] = UNAVAIL
    st2["sensor.mijn_muurdoos"] = "30.0"
    app2 = FakeApp(st2, args)
    app2.initialize()
    v, src = app2.zone_temp("living", 5.0)
    assert src == "wall model" and abs(v - (5.0 + 0.5 * 30.0)) < 0.01, (v, src)


def test_quality_sensor_and_notification():
    st = base_states()
    st["sensor.livingroom_air_temperature"] = UNAVAIL  # living drops to its reference tier
    st["sensor.room_temperature"] = "21.1"
    st["sensor.ventilation_rate"] = "189.0"
    app = FakeApp(st)
    app.initialize()
    app._update()
    state, attrs = app.published["sensor.hf_data_quality"]
    assert state == "fallback" and attrs["degraded_zones"] == ["living"], (state, attrs)
    assert attrs["zone_sources"]["kitchen"] == "primary"
    assert attrs["estimated_error_w"] == "0.0"                # tier 2 = same reference, no accuracy loss
    assert attrs["estimated_error_k"]["living"] == "0.00"    # strings: 0.0 survives the set_state chain
    created = [s for s in app.services if s[0] == "persistent_notification/create"]
    assert created and "living (fallback)" in created[0][1]["message"], app.services
    # recovery: all primaries again -> notification dismissed, state ok
    st["sensor.livingroom_air_temperature"] = "20.6"
    app._update()
    assert app.published["sensor.hf_data_quality"][0] == "ok"
    dismissed = [s for s in app.services if s[0] == "persistent_notification/dismiss"]
    assert dismissed, app.services
    # a second degraded minute must not spam a new notification
    n_created = len([s for s in app.services if s[0] == "persistent_notification/create"])
    st["sensor.livingroom_air_temperature"] = UNAVAIL
    app._update()
    assert len([s for s in app.services if s[0] == "persistent_notification/create"]) == n_created + 1


def test_quality_sensor_wall_model_error_estimate():
    st = base_states()
    for e in ("sensor.kitchen_air_temperature", "sensor.kitchen_kitchen_thermostat_temperature_temperature"):
        st[e] = UNAVAIL
    st["sensor.kitchen_aht_temperature"] = "35.0"
    st["sensor.ventilation_rate"] = "189.0"
    app = FakeApp(st)
    app.initialize()
    app._update()
    state, attrs = app.published["sensor.hf_data_quality"]
    assert state == "wall model" and attrs["degraded_zones"] == ["kitchen"], (state, attrs)
    assert float(attrs["estimated_error_k"]["kitchen"]) == hf.WALL_RMSE_K["kitchen"]
    hz_kitchen = sum(u * a * b for _, a, u, b in hf.ENVELOPE["kitchen"])
    expected_w = hf.WALL_RMSE_K["kitchen"] * hz_kitchen * float(app.published["sensor.hf_calibration"][0])
    assert abs(float(attrs["estimated_error_w_per_zone"]["kitchen"]) - expected_w) < 0.2, attrs
    assert float(attrs["estimated_error_w"]) > 0
    assert any(s[0] == "persistent_notification/create" for s in app.services), app.services


def test_entities_override_and_t_out_list():
    st = base_states()
    st["sensor.outdoor_temperature"] = UNAVAIL           # default t_out is dead
    st["sensor.b_tweede"] = "6.5"                       # only the second t_out candidate has a value
    args = {"entities": {"t_out": "sensor.mijn_buiten"}, "t_out": ["sensor.a_eerste", "sensor.b_tweede"]}
    app = FakeApp(st, args)
    app.initialize()
    assert app.ent["t_out"] == "sensor.mijn_buiten"      # entities-override gelesen
    assert app.t_out_cfg == ["sensor.a_eerste", "sensor.b_tweede"]
    app._update()
    assert not any("outdoor" in m for m in app.logs), app.logs   # t_out gevonden via de lijst
    assert any(e == "sensor.hf_loss_living" for e in app.published), list(app.published)


def test_unknown_zone_ids_do_not_crash():
    # a house with its own zone ids (not the demo ENVELOPE/FLOORS keys) must still publish
    st = {"sensor.kamer_temp": "20.0", "sensor.outdoor_temperature": "5.0", "sensor.ventilation_rate": "189.0"}
    args = {"temps": {"moira": [["sensor.kamer_temp"]]}}
    app = FakeApp(st, args)
    app.initialize()
    app._update()                                        # mag niet KeyError gooien
    state, attrs = app.published["sensor.hf_loss_moira"]
    assert state is not None and attrs["temperature_source"] == "primary"
    assert float(app.published["sensor.hf_ground_to_first"][0]) == 0.0   # FLOORS past niet -> 0


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    failed = 0
    for fn in fns:
        try:
            fn()
            print(f"PASS {fn.__name__}")
        except AssertionError as err:
            failed += 1
            print(f"FAIL {fn.__name__}: {err}")
    print(f"{len(fns) - failed}/{len(fns)} geslaagd")
    sys.exit(1 if failed else 0)
