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
    args.setdefault("appliances", {"warm": "sensor.warm_power"})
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


def cooling_rows():
    """A 40 W fan that runs at night and COOLS z1 (the extraction-hood case); z2 stays constant."""
    base = datetime(2026, 11, 25, 23, 0)
    rows = []
    for i in range(45):                       # night, fan ON: z1 runs cool
        t = time.mktime((base + timedelta(minutes=5 * i)).timetuple())
        jitter = 0.04 * ((i % 5) - 2)
        rows.append({"t": t, "p": {"vent": 40.0 + jitter},
                     "tz": {"z1": 20.0 + jitter, "z2": 21.0 + jitter}})
    for i in range(45):                       # night, fan OFF: z1 recovers
        t = time.mktime((base + timedelta(minutes=5 * (45 + i))).timetuple())
        jitter = 0.04 * ((i % 5) - 2)
        rows.append({"t": t, "p": {"vent": 1.0},
                     "tz": {"z1": 21.2 + jitter, "z2": 21.0 + jitter}})
    day = datetime(2026, 11, 25, 12, 0)
    for i in range(100):                      # day, fan OFF
        t = time.mktime((day + timedelta(minutes=5 * i)).timetuple())
        rows.append({"t": t, "p": {"vent": 1.0}, "tz": {"z1": 20.9, "z2": 21.0}})
    return rows


def switch_rows():
    """An open window (kind switch, 1.0/0.0) that cools z1 at night."""
    base = datetime(2026, 11, 25, 23, 0)
    rows = []
    for i in range(45):                       # night, window OPEN: z1 runs cool
        t = time.mktime((base + timedelta(minutes=5 * i)).timetuple())
        jitter = 0.04 * ((i % 5) - 2)
        rows.append({"t": t, "p": {"raam_woonkamer": 1.0},
                     "tz": {"z1": 20.0 + jitter, "z2": 21.0 + jitter}})
    for i in range(45):                       # night, window CLOSED
        t = time.mktime((base + timedelta(minutes=5 * (45 + i))).timetuple())
        jitter = 0.04 * ((i % 5) - 2)
        rows.append({"t": t, "p": {"raam_woonkamer": 0.0},
                     "tz": {"z1": 21.2 + jitter, "z2": 21.0 + jitter}})
    day = datetime(2026, 11, 25, 12, 0)
    for i in range(100):                      # day, window closed
        t = time.mktime((day + timedelta(minutes=5 * i)).timetuple())
        rows.append({"t": t, "p": {"raam_woonkamer": 0.0}, "tz": {"z1": 20.9, "z2": 21.0}})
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


def test_scan_proposes_cooling_room_only():
    with tempfile.TemporaryDirectory() as tmp:
        app = make_app(tmp, args={"appliances": {"vent": "sensor.vent_power"}})
        write_log(os.path.join(tmp, "appliances.jsonl"), cooling_rows())
        app.scan(None)
        s = app.states["sensor.mpc_appliance_correlations"]
        assert "1 voorstellen" in s["state"], s["state"]
        p = s["attributes"]["proposals"][0]
        assert p["appliance"] == "vent" and p["zone"] == "z1"
        assert p["delta_k"] <= -0.25, p                # the cooling direction is a proposal too
        assert p["dir"] == "koel", p
        # the attribute text and the notification mention the direction
        assert "koelt" in s["attributes"]["vent->z1"], s["attributes"]["vent->z1"]
        assert any("koelt" in str(kw) for svc, kw in app.services if "create" in svc), app.services


def test_switch_kind_discovery_record_scan():
    with tempfile.TemporaryDirectory() as tmp:
        args = {"state_dir": tmp, "discover": True, "appliances": {},
                "zones": {"z1": "sensor.z1_temp", "z2": "sensor.z2_temp"}}
        app = FakeApp(args)
        app.all_states = {
            "binary_sensor.raam_woonkamer_contact": "off",
            "switch.afzuigkap": "off",
            "switch.heat_pump_pompje": "on",            # excluded: the heating itself
            "sensor.humidity_thing": "55"}
        app.all_attrs = {
            "binary_sensor.raam_woonkamer_contact": {"device_class": "opening",
                                                     "friendly_name": "Raam woonkamer"},
            "switch.afzuigkap": {"friendly_name": "Afzuigkap"},
            "switch.heat_pump_pompje": {"friendly_name": "Warmtepomp pompje"},
            "sensor.humidity_thing": {"device_class": "humidity", "unit_of_measurement": "%"}}
        app.initialize()
        assert app.appliances == {"raam_woonkamer": "binary_sensor.raam_woonkamer_contact",
                                  "afzuigkap": "switch.afzuigkap"}, app.appliances
        assert app.kinds == {"raam_woonkamer": "switch", "afzuigkap": "switch"}, app.kinds
        # record: on/open -> 1.0, closed -> 0.0, unavailable -> no sample at all
        app.all_states = {"binary_sensor.raam_woonkamer_contact": "on",
                           "switch.afzuigkap": "unavailable",
                           "sensor.z1_temp": "20", "sensor.z2_temp": "21"}
        app.record(None)
        row = json.loads(open(os.path.join(tmp, "appliances.jsonl")).readlines()[-1])
        assert row["p"] == {"raam_woonkamer": 1.0}, row
        app.all_states["binary_sensor.raam_woonkamer_contact"] = "off"
        app.record(None)
        row = json.loads(open(os.path.join(tmp, "appliances.jsonl")).readlines()[-1])
        assert row["p"] == {"raam_woonkamer": 0.0}, row
        # scan: the open window cools z1 -> a proposal with kind switch, no p95 threshold
        app.appliances = {"raam_woonkamer": "binary_sensor.raam_woonkamer_contact"}
        app.kinds = {"raam_woonkamer": "switch"}
        write_log(os.path.join(tmp, "appliances.jsonl"), switch_rows())
        app.scan(None)
        s = app.states["sensor.mpc_appliance_correlations"]
        assert "1 voorstellen" in s["state"], s["state"]
        p = s["attributes"]["proposals"][0]
        assert p["kind"] == "switch" and p["p95_w"] is None and p["dir"] == "koel", p
        # an accepted switch link publishes NO electric gain (that is fase 3 metadata)
        app.on_corr("mpc_corr", {"cmd": "accept", "appliance": "raam_woonkamer", "zone": "z1"}, None)
        app.all_states["binary_sensor.raam_woonkamer_contact"] = "on"
        app.record(None)
        assert "sensor.hf_gain_electric_z1" not in app.states
        # the accept event text mentions the cooling direction
        assert any("koelt 'z1'" in str(kw) for svc, kw in app.services if "logbook" in svc), app.services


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
        # decision survives a restart (new instance, same state dir); fase 3: the file now also
        # carries the metadata (direction, contrast, kind) of the accepted link
        app2 = make_app(tmp)
        data = json.loads(open(os.path.join(tmp, "appliances_state.json")).read())
        assert data["decisions"] == {"warm:z1": "accepted"}
        assert data["meta"]["warm:z1"]["dir"] == "warm"
        assert data["meta"]["warm:z1"]["delta_k"] >= 0.25
        app2.all_states = {"sensor.warm_power": "300", "sensor.z1_temp": "21", "sensor.z2_temp": "21"}
        app2.record(None)
        assert "sensor.hf_gain_electric_z1" in app2.states
        # fase 3: the accepted link is published live for the engine, with direction and watts
        lk = app2.states["sensor.mpc_appliance_links"]
        assert lk["state"] == "1 koppeling", lk["state"]
        assert lk["attributes"]["links"] == [{"appliance": "warm", "zone": "z1", "kind": "power",
                                               "dir": "warm", "delta_k": data["meta"]["warm:z1"]["delta_k"],
                                               "window": "nacht", "w": 300.0, "on": True}], \
            lk["attributes"]["links"]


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
            "sensor.pv_inverter_inverter_ac_power": "2000",
            "sensor.hf_loss_living": "400", "sensor.tv_corner_power": "0.001",
            "sensor.humidity_thing": "55"}
        app.all_attrs = {
            "sensor.desk_plug_power": {"device_class": "power", "unit_of_measurement": "W",
                                       "friendly_name": "Desk plug"},
            "sensor.kitchen_radiator_power": {"device_class": "power", "unit_of_measurement": "W"},
            "sensor.pv_inverter_inverter_ac_power": {"device_class": "power",
                                                                  "unit_of_measurement": "W"},
            "sensor.hf_loss_living": {"device_class": "power", "unit_of_measurement": "W"},
            "sensor.tv_corner_power": {"device_class": "power", "unit_of_measurement": "W"},
            "sensor.humidity_thing": {"device_class": "humidity", "unit_of_measurement": "%"}}
        app.initialize()
        assert app.appliances == {"configured": "sensor.configured_power",
                                  "desk_plug": "sensor.desk_plug_power"}, app.appliances


def test_discovery_energy_sensor():
    """device_class energy (kWh) is een candidate met kind "energy"; grid-totalen blijven excluded."""
    with tempfile.TemporaryDirectory() as tmp:
        args = {"state_dir": tmp, "discover": True, "appliances": {}}
        app = FakeApp(args)
        app.all_states = {
            "sensor.apollo_electricity_energy": "2156.8",
            "sensor.total_energy": "99999",
            "sensor.desk_plug_power": "50"}
        app.all_attrs = {
            "sensor.apollo_electricity_energy": {"device_class": "energy", "unit_of_measurement": "kWh",
                                                 "friendly_name": "Apollo electricity energy"},
            "sensor.total_energy": {"device_class": "energy", "unit_of_measurement": "kWh"},
            "sensor.desk_plug_power": {"device_class": "power", "unit_of_measurement": "W"}}
        app.initialize()
        assert app.kinds.get("apollo_electricity_energy") == "energy", app.kinds
        assert app.units.get("apollo_electricity_energy") == "kWh"
        assert app.appliances.get("apollo_electricity_energy") == "sensor.apollo_electricity_energy"
        assert "total_energy" not in app.kinds and "desk_plug_power" in app.kinds, app.kinds


def test_record_energy_derives_wattage():
    """Een kWh-sensor wordt omgerekend naar W via het verschil tussen twee samples (300 s ertussen)."""
    with tempfile.TemporaryDirectory() as tmp:
        app = make_app(tmp, args={"appliances": {"apollo": "sensor.apollo_electricity_energy"},
                                  "zones": {"z1": "sensor.z1_temp"}})
        app.kinds["apollo"] = "energy"
        app.units["apollo"] = "kWh"
        app.all_states = {"sensor.apollo_electricity_energy": "10.0", "sensor.z1_temp": "21"}
        app.record(None)                                     # eerste sample: nog geen vermogen
        row = json.loads(open(os.path.join(tmp, "appliances.jsonl")).readlines()[-1])
        assert "apollo" not in row["p"], row
        app._last_energy["apollo"] = (time.time() - 300, 10.0)   # simuleer vorige sample 5 min geleden
        app.all_states["sensor.apollo_electricity_energy"] = "10.5"   # +0.5 kWh in 300 s = 6000 W
        app.record(None)
        row = json.loads(open(os.path.join(tmp, "appliances.jsonl")).readlines()[-1])
        assert abs(row["p"]["apollo"] - 6000.0) < 1.0, row
        app.all_states["sensor.apollo_electricity_energy"] = "9.0"    # meter-reset (lager) -> niets
        app.record(None)
        row = json.loads(open(os.path.join(tmp, "appliances.jsonl")).readlines()[-1])
        assert "apollo" not in row["p"], row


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


def test_fan_band_analysis_cooling_zone():
    """Fan-banden (fase 3): band 50% koelt z1 t.o.v. de referentieband 20%; z2 spiegelt."""
    with tempfile.TemporaryDirectory() as tmp:
        app = make_app(tmp, args={"appliances": {}, "fan": "sensor.fan_pct",
                                   "fan_bands": [20, 50]})
        base = datetime(2026, 11, 25, 23, 0)
        rows = []
        for i in range(45):                       # nacht, band 20%: z1 loopt warm
            t = time.mktime((base + timedelta(minutes=5 * i)).timetuple())
            rows.append({"t": t, "p": {}, "fan": 20.0,
                         "tz": {"z1": 21.2 + 0.02 * ((i % 5) - 2), "z2": 21.0}})
        for i in range(45):                       # nacht, band 50%: z1 koelt af
            t = time.mktime((base + timedelta(minutes=5 * (45 + i))).timetuple())
            rows.append({"t": t, "p": {}, "fan": 50.0,
                         "tz": {"z1": 20.0 + 0.02 * ((i % 5) - 2), "z2": 21.0}})
        day = datetime(2026, 11, 25, 12, 0)
        for i in range(100):                      # dag, band 20% (vult de scan-drempel)
            t = time.mktime((day + timedelta(minutes=5 * i)).timetuple())
            rows.append({"t": t, "p": {}, "fan": 20.0,
                         "tz": {"z1": 21.0, "z2": 21.0}})
        write_log(os.path.join(tmp, "appliances.jsonl"), rows)
        app.scan(None)
        bands = app.states["sensor.mpc_appliance_links"]["attributes"]["fan_bands"]
        assert "z1" in bands and "50" in bands["z1"], bands
        assert bands["z1"]["50"]["delta_k"] <= -0.5, bands["z1"]
        assert bands["z1"]["50"]["window"] == "nacht"
        assert bands["z1"]["50"]["n"] >= 40


def test_record_logs_fan_percentage():
    """record() schrijft de fanstand in de logrij zodra fan is geconfigureerd."""
    with tempfile.TemporaryDirectory() as tmp:
        app = make_app(tmp, args={"appliances": {}, "fan": "sensor.fan_pct"})
        app.all_states = {"sensor.fan_pct": "35", "sensor.z1_temp": "21", "sensor.z2_temp": "21"}
        app.record(None)
        row = json.loads(open(os.path.join(tmp, "appliances.jsonl")).readlines()[-1])
        assert row["fan"] == 35.0, row
        app.all_states["sensor.fan_pct"] = "unavailable"
        app.record(None)
        row = json.loads(open(os.path.join(tmp, "appliances.jsonl")).readlines()[-1])
        assert "fan" not in row, row


def test_old_flat_decision_file_migrates():
    """Een pre-fase-3 statefile (plat {key: verdict}) blijft gelden en krijgt metadata bij de scan."""
    with tempfile.TemporaryDirectory() as tmp:
        with open(os.path.join(tmp, "appliances_state.json"), "w") as f:
            json.dump({"warm:z1": "accepted"}, f)
        app = make_app(tmp)
        assert app.decisions == {"warm:z1": "accepted"}
        write_log(os.path.join(tmp, "appliances.jsonl"), synthetic_rows())
        app.scan(None)                       # ververs de metadata van de geaccepteerde koppeling
        data = json.loads(open(os.path.join(tmp, "appliances_state.json")).read())
        assert data["meta"]["warm:z1"]["delta_k"] >= 0.25, data
        app.all_states = {"sensor.warm_power": "300", "sensor.z1_temp": "21", "sensor.z2_temp": "21"}
        app.record(None)
        lk = app.states["sensor.mpc_appliance_links"]
        assert lk["state"] == "1 koppeling"
        assert lk["attributes"]["links"][0]["on"] is True


def test_cooling_switch_link_publishes_on_off():
    """Een geaccepteerde schakelaar-koppeling publiceert aan/uit zonder wattage (fase 3)."""
    with tempfile.TemporaryDirectory() as tmp:
        app = make_app(tmp, args={"appliances": {"raam_woonkamer": "binary_sensor.raam_contact"}})
        app.kinds = {"raam_woonkamer": "switch"}
        write_log(os.path.join(tmp, "appliances.jsonl"), switch_rows())
        app.scan(None)
        app.on_corr("mpc_corr", {"cmd": "accept", "appliance": "raam_woonkamer", "zone": "z1"}, None)
        app.all_states = {"binary_sensor.raam_contact": "on",
                          "sensor.z1_temp": "21", "sensor.z2_temp": "21"}
        app.record(None)
        lk = app.states["sensor.mpc_appliance_links"]
        link = lk["attributes"]["links"][0]
        assert link["kind"] == "switch" and link["dir"] == "koel" and link["on"] is True
        assert link["w"] is None and link["delta_k"] <= -0.25, link
        # raam dicht: on wordt False, de koppeling blijft bestaan
        app.all_states = {"binary_sensor.raam_contact": "off",
                          "sensor.z1_temp": "21", "sensor.z2_temp": "21"}
        app.record(None)
        assert app.states["sensor.mpc_appliance_links"]["attributes"]["links"][0]["on"] is False


def test_n_hist_progress_points():
    """n_hist (fase 3): metingenteller wordt elk half uur gesampled, bewaard en gepubliceerd."""
    with tempfile.TemporaryDirectory() as tmp:
        app = make_app(tmp)
        assert app.n_hist == []
        app._sample_hist(10)
        assert len(app.n_hist) == 1 and app.n_hist[-1][1] == 10
        app._sample_hist(12)                    # binnen 30 min: geen nieuw punt
        assert len(app.n_hist) == 1
        app.n_hist[-1] = [app.n_hist[-1][0] - 1800, 10]
        app._sample_hist(14)
        assert app.n_hist[-1][1] == 14 and len(app.n_hist) == 2
        data = json.loads(open(os.path.join(tmp, "appliances_state.json")).read())
        assert [p[1] for p in data["n_hist"]] == [10, 14], data["n_hist"]
        app._publish(proposals={}, info="verzamelt (14 metingen)")
        attrs = app.states["sensor.mpc_appliance_correlations"]["attributes"]
        assert [p[1] for p in attrs["n_hist"]] == [10, 14], attrs["n_hist"]
        # herstart: de reeks komt terug uit appliances_state.json
        app2 = make_app(tmp)
        assert [p[1] for p in app2.n_hist] == [10, 14], app2.n_hist
        # en blijft beperkt tot HIST_KEEP punten
        app2.n_hist = [[int(time.time()) - i * 3600, 5] for i in range(ma.HIST_KEEP + 5)]
        app2._sample_hist(7)
        assert len(app2.n_hist) == ma.HIST_KEEP and app2.n_hist[-1][1] == 7
        print("test_n_hist_progress_points: ok")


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
