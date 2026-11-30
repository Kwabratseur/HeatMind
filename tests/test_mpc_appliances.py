"""Tests for mpc_appliances (stdlib + numpy, no AppDaemon)."""
import json
import math
import os
import sys
import tempfile
import time
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import mpc_appliances as ma


class FakeApp(ma.ApplianceLearning):
    """ApplianceLearning with the AppDaemon surface stubbed out."""

    def __init__(self, args):
        self.args = args
        self.logs, self.states, self.services, self.timers = [], {}, [], []
        self._ema = {}

    def log(self, text, **kw):
        self.logs.append(text)

    def run_in(self, cb, delay, **kw):
        self.timers.append(("in", delay, cb))

    def run_every(self, cb, start, interval):
        self.timers.append(("every", interval))

    def run_daily(self, cb, when):
        self.timers.append(("daily", when))

    def listen_event(self, cb, name):
        self.timers.append(("event", name))

    def set_state(self, eid, state, attributes=None):
        self.states[eid] = {"state": state, "attributes": attributes or {}}

    def call_service(self, service, **kw):
        self.services.append((service, kw))

    def get_state(self, entity_id=None, attribute=None):
        if entity_id is None:
            return self.all_states
        if attribute == "all":
            return self.all_attrs.get(entity_id, {})
        return self.all_states.get(entity_id)


def make_app(tmp, args=None):
    args = dict(args or {})
    args["state_dir"] = tmp
    args["discover"] = False
    args["appliances"] = {"warm": "sensor.warm_power"}
    args["zones"] = {"z1": "sensor.z1_temp", "z2": "sensor.z2_temp"}
    app = FakeApp(args)
    app.all_states = {}
    app.initialize()
    return app


def write_log(path, rows):
    with open(path, "w") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")


def synthetic_rows():
    """A 300 W appliance that runs at night and warms z1; z2 stays constant."""
    base = datetime(2026, 11, 25, 23, 0)
    rows = []
    for i in range(45):                       # night (23-07), appliance ON
        t = time.mktime((base + timedelta(minutes=5 * i)).timetuple())
        jitter = 0.04 * ((i % 5) - 2)
        rows.append({"t": t, "p": {"warm": 300.0 + jitter},
                     "tz": {"z1": 21.5 + jitter, "z2": 21.0 + jitter}})
    for i in range(45):                       # night, appliance OFF
        t = time.mktime((base + timedelta(minutes=5 * (45 + i))).timetuple())
        jitter = 0.04 * ((i % 5) - 2)
        rows.append({"t": t, "p": {"warm": 5.0}, "tz": {"z1": 20.3 + jitter, "z2": 21.0 + jitter}})
    day = datetime(2026, 11, 25, 12, 0)
    for i in range(100):                      # day, appliance OFF (no contrast expected)
        t = time.mktime((day + timedelta(minutes=5 * i)).timetuple())
        rows.append({"t": t, "p": {"warm": 5.0}, "tz": {"z1": 20.9, "z2": 21.0}})
    return rows


def test_welch():
    a = [21.5] * 50 + [21.4] * 10
    b = [20.3] * 50 + [20.4] * 10
    delta, t = ma.ApplianceLearning._welch(a, b)
    assert abs(delta - 1.2) < 0.05, delta
    assert t > 20, t
    assert all(math.isnan(v) for v in ma.ApplianceLearning._welch([1, 2], [3, 4]))


def test_scan_proposes_warming_room_only():
    with tempfile.TemporaryDirectory() as tmp:
        app = make_app(tmp)
        write_log(os.path.join(tmp, "appliances.jsonl"), synthetic_rows())
        app.scan(None)
        s = app.states["sensor.mpc_appliance_correlations"]
        assert "1 voorstellen" in s["state"], s["state"]
        assert "0 geaccepteerd" in s["state"]
        assert s["attributes"]["proposals"][0]["appliance"] == "warm"
        assert s["attributes"]["proposals"][0]["zone"] == "z1"
        assert s["attributes"]["proposals"][0]["delta_k"] >= 0.25
        assert s["attributes"]["proposals"][0]["window"] == "nacht"
        # z2 mirrors z1 (zero-sum excess) but may not become a proposal
        assert all(p["zone"] == "z1" for p in s["attributes"]["proposals"])
        # a persistent notification was created for the new proposal
        assert any("persistent_notification/create" in svc for svc in app.services)


def test_scan_too_little_data():
    with tempfile.TemporaryDirectory() as tmp:
        app = make_app(tmp)
        write_log(os.path.join(tmp, "appliances.jsonl"), synthetic_rows()[:10])
        app.scan(None)
        s = app.states["sensor.mpc_appliance_correlations"]
        assert "verzamelt" in s["state"], s["state"]


def test_accept_publishes_zone_gains_and_survives_restart():
    with tempfile.TemporaryDirectory() as tmp:
        app = make_app(tmp)
        write_log(os.path.join(tmp, "appliances.jsonl"), synthetic_rows())
        app.scan(None)
        app.on_corr("mpc_corr", {"cmd": "accept", "appliance": "warm", "zone": "z1"}, None)
        assert app.states["sensor.mpc_appliance_correlations"]["state"] == \
            "0 voorstellen · 1 geaccepteerd"
        # live gains per zone appear as soon as the appliance draws power
        app.all_states = {"sensor.warm_power": "300", "sensor.z1_temp": "21", "sensor.z2_temp": "21"}
        app.record(None)
        assert "sensor.hf_gain_electric_z1" in app.states
        assert float(app.states["sensor.hf_gain_electric_z1"]["state"]) >= 299
        assert app.states["sensor.hf_gain_electric_z1"]["attributes"]["appliances"]["warm"] >= 299
        # the notification is dismissed once everything is handled
        assert any("persistent_notification/dismiss" in svc for svc in app.services)
        # decision survives a restart (new instance, same state dir)
        app2 = make_app(tmp)
        assert json.loads(open(os.path.join(tmp, "appliances_state.json")).read()) == \
            {"warm:z1": "accepted"}
        app2.all_states = {"sensor.warm_power": "300", "sensor.z1_temp": "21", "sensor.z2_temp": "21"}
        app2.record(None)
        assert "sensor.hf_gain_electric_z1" in app2.states


def test_reject_and_reset():
    with tempfile.TemporaryDirectory() as tmp:
        app = make_app(tmp)
        write_log(os.path.join(tmp, "appliances.jsonl"), synthetic_rows())
        app.scan(None)
        app.on_corr("mpc_corr", {"cmd": "reject", "appliance": "warm", "zone": "z1"}, None)
        assert app.states["sensor.mpc_appliance_correlations"]["state"] == \
            "0 voorstellen · 0 geaccepteerd"
        app.record(None)
        assert "sensor.hf_gain_electric_z1" not in app.states
        app.on_corr("mpc_corr", {"cmd": "reset", "appliance": "warm", "zone": "z1"}, None)
        assert app.decisions == {}
        # after reset the pair is a proposal again
        assert "1 voorstellen" in app.states["sensor.mpc_appliance_correlations"]["state"]


def test_discovery_filters():
    with tempfile.TemporaryDirectory() as tmp:
        args = {"state_dir": tmp, "discover": True,
                "appliances": {"configured": "sensor.configured_power"}}
        app = FakeApp(args)
        app.all_states = {
            "sensor.desk_plug_power": "50", "sensor.kitchen_radiator_power": "60",
            "sensor.shed_solis_inverter_0402_inverter_ac_power": "2000",
            "sensor.hf_loss_living": "400", "sensor.tv_corner_power": "0.001",
            "sensor.humidity_thing": "55"}
        app.all_attrs = {
            "sensor.desk_plug_power": {"device_class": "power", "unit_of_measurement": "W",
                                       "friendly_name": "Desk plug"},
            "sensor.kitchen_radiator_power": {"device_class": "power", "unit_of_measurement": "W"},
            "sensor.shed_solis_inverter_0402_inverter_ac_power": {"device_class": "power",
                                                                  "unit_of_measurement": "W"},
            "sensor.hf_loss_living": {"device_class": "power", "unit_of_measurement": "W"},
            "sensor.tv_corner_power": {"device_class": "power", "unit_of_measurement": "W"},
            "sensor.humidity_thing": {"device_class": "humidity", "unit_of_measurement": "%"}}
        app.initialize()
        assert app.appliances == {"configured": "sensor.configured_power",
                                  "desk_plug": "sensor.desk_plug_power"}, app.appliances


def test_prune_keeps_recent():
    with tempfile.TemporaryDirectory() as tmp:
        app = make_app(tmp)
        now = time.time()
        write_log(os.path.join(tmp, "appliances.jsonl"),
                  [{"t": now - 40 * 86400, "p": {"warm": 1.0}, "tz": {"z1": 20.0, "z2": 20.0}}]
                  + [{"t": now - 100, "p": {"warm": 2.0}, "tz": {"z1": 20.0, "z2": 20.0}}])
        app.record(None)                       # triggers the (hourly-capped) prune
        lines = open(os.path.join(tmp, "appliances.jsonl")).readlines()
        assert len(lines) == 2, lines          # old line pruned, new sample appended


if __name__ == "__main__":
    fails = 0
    for name, fn in sorted(globals().items()):
        if name.startswith("test_"):
            try:
                fn()
                print(f"{name}: ok")
            except AssertionError as err:
                fails += 1
                print(f"{name}: FAIL {err!r}")
    sys.exit(1 if fails else 0)
