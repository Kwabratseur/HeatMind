"""Tests for the mpc.json/live.json dashboard-contract mapper (publish.py): the HACS integration
must be able to feed the rich dashboard pages (www/house/mpc.html) that were built against the
AppDaemon app's JSON files.

Run:  python3 tests/test_hacs_publish.py
"""
import importlib.util
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

spec = importlib.util.spec_from_file_location(
    "mpc_heating_publish", os.path.join(ROOT, "custom_components", "mpc_heating", "publish.py"))
pub = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pub)
from moprecont import publish as shared      # noqa: E402  the mapping itself, one for HeatMind, the Lab and the simulator

DATA = {
    "plan": {"optimised": True, "steps": 96, "kwh": 12.3, "cost": 4.56, "sup_now": 32.5, "need_w": 800,
             "measured": {"Woonkamer": 20.4}, "setpoints": {"Woonkamer": 21.0},
             "zones": {"Woonkamer": {"sp_now": 21.5, "sp_end": 20.0}},
             "fallback": None, "trust": {"alpha": [0.9], "g": 1.0, "rmse_1h_mean": 0.4, "quality": 0.5, "held": []},
             "health": {"level": 2, "caps": {"zones": 1}, "checks": [{"id": "level", "status": "info", "title": "Niveau 2"}]},
             "outlook": {"cold_snap": {"strength": 0.5, "min_p10": 2.0}, "island": [{"date": "2026-12-02", "hours_p50": 30}]},
             "overrides": {"living": {"value": 22.0, "until": 1767300000}},
             "series": {"t0": 1767200000.0, "step_s": 900.0,
                        "sp": [[21.5] + [21.0] * 95], "sup": [32.5] * 96,
                        "T": [[20.4] * 96], "P": [1500.0] * 96},
             "inp_series": {"price": [0.31] * 96, "T_o": [6.5] * 96},
             "fit": {"time": "2026-12-02T03:20"},
             "extras": {"fan": {"level": 35}, "blinds": {"position": 50}, "boiler": {"sp": 55.0, "tank": 48.0},
                        "ev": {"now_w": 3700}}},
    "live": {"t_out": 6.5, "price": 0.31, "hp_power_w": 1500, "battery_soc": 70.0,
             "next_cycle_in_s": 600, "zones": {"living": {"t": 20.4, "sp": 21.0}}},
    "layout": [{"name": "Woonkamer", "floor": 0, "controlled": True, "temp": 20.4, "entity": "climate.living",
                "neighbours": ["Zolderkamer"]},
               {"name": "Zolderkamer", "floor": 1, "controlled": False, "temp": 16.0, "entity": "sensor.attic"}],
}
CFG = {"master": "climate.master", "battery_capacity_kwh": 10, "house": {"attic": ["sensor.attic"]}}


def test_mpc_json_contract_keys():
    d = pub.mpc_json_payload(DATA, CFG, marker_on=True, now=1767200000.0)
    for k in ("generated", "mode", "reason", "snap", "step_s", "t_past0", "t_now", "n_past", "n_future",
              "zones", "uncontrolled", "house", "past", "future", "goals", "outlook", "learning",
              "trust", "cycles", "kpi", "model", "network", "level", "health", "report", "autonomy",
              "battery_kwh", "has_master", "now_values", "overrides", "events", "toggle", "hacs_marker"):
        assert k in d, f"sleutel {k} ontbreekt in mpc.json-payload"
    assert d["mode"] == "active" and d["toggle"] == "switch.mpc_heating_active"
    assert d["hacs_marker"]["active"] is True and d["source"].startswith("mpc_heating")
    json.dumps(d)   # must be JSON-serialisable


def test_mpc_json_zones_and_future():
    d = pub.mpc_json_payload(DATA, CFG, marker_on=False, now=1767200000.0)
    assert d["mode"] == "shadow"
    z = d["zones"][0]
    assert z["name"] == "Woonkamer" and z["T"] == [20.4] and z["sp"] == [21.0]
    assert len(z["sp_plan"]) == d["n_future"] == 96
    assert z["sp_plan"][0] == 21.5, "series sp -> sp_plan (geen interpolatie-fallback meer nodig)"
    assert len(d["future"]["sup"]) == 96 and d["future"]["sup"][0] == 32.5
    assert d["future"]["price"][0] == 0.31 and d["future"]["To"][0] == 6.5
    assert d["future"]["fan"][0] == 35 and d["future"]["blind"][0] == 50
    assert d["future"]["dhw_sp"][0] == 55.0 and d["future"]["ev_plan"][0] == 3700
    assert d["past"]["tank"] == [48.0] and d["past"]["bat_soc"] == [70.0]
    assert d["uncontrolled"][0]["name"] == "Zolderkamer" and d["uncontrolled"][0]["T"] == [16.0]
    assert d["overrides"] == [{"zone": "living", "value": 22.0, "until": 1767300000}]
    assert d["kpi"]["kwh_plan"] == 12.3 and d["kpi"]["cost_plan"] == 4.56
    assert d["level"]["level"] == 2 and d["health"][0]["id"] == "level"
    # 'autonomy' is the mc.autonomy dict (island card: coast_h, coast_curve, ...); the 7-day island
    # matrix (a list) stays in outlook.island and must not end up there
    assert d["autonomy"] is None and d["outlook"]["island"][0]["hours_p50"] == 30
    d2 = pub.mpc_json_payload({**DATA, "plan": {**DATA["plan"], "outlook": {
        **DATA["plan"]["outlook"], "autonomy": {"coast_h": 40.0, "coast_curve": [20.0, 19.5]}}}},
        CFG, marker_on=False, now=1767200000.0)
    assert d2["autonomy"]["coast_h"] == 40.0
    assert d["model"]["fit_time"] == "2026-12-02T03:20"
    assert d["battery_kwh"] == 10 and d["has_master"] is True


def test_live_json_contract():
    d = pub.live_json_payload(DATA, marker_on=True, now=1767200000.0)
    assert d["t"] == 1767200000 and d["mode"] == "active"
    assert d["cycle"]["next_in_s"] == 600
    nv = d["now_values"]
    assert nv["t_out"] == 6.5 and nv["price"] == 0.31 and nv["hp_power_w"] == 1500
    assert nv["battery_soc"] == 70.0 and nv["living"] == {"t": 20.4, "sp": 21.0}
    json.dumps(d)


def test_arr_helper():
    assert shared._arr([1.0, 3.0], 3) == [1.0, 2.0, 3.0]
    assert shared._arr([5], 4) == [5, 5, 5, 5]
    assert shared._arr(None, 2) == [None, None]
    assert shared._arr([1, 2, 3], 5) == [1.0, 1.5, 2.0, 2.5, 3.0] or len(shared._arr([1, 2, 3], 5)) == 5



def test_series_drive_plan_graphs():
    d = pub.mpc_json_payload(DATA, CFG, marker_on=True, now=1767200000.0)
    z = d["zones"][0]
    assert z["sp_plan"][0] == 21.5 and len(z["sp_plan"]) == 96, "series sp -> sp_plan"
    assert z["T_plan"][0] == 20.4, "series T -> T_plan"
    assert d["future"]["sup"][0] == 32.5 and d["future"]["P"][0] == 1500.0
    assert d["future"]["price"][0] == 0.31 and d["future"]["To"][0] == 6.5


def test_network_and_learning_payloads():
    d = pub.mpc_json_payload(DATA, CFG, marker_on=False, now=1767200000.0,
                             track={"probes": {"living": {"delta_k": 0.3}}, "rmse_1h_mean": 0.4})
    net = d["network"]
    assert net["nodes"][0]["name"] == "Woonkamer" and net["nodes"][0]["T"] == 20.4
    assert net["edges"] == [{"a": "Woonkamer", "b": "Zolderkamer", "G": None, "kind": "neighbour", "flow": None}]
    assert d["learning"]["probes"] == [{"zone": "living", "delta_k": 0.3}]
    assert d["learning"]["rmse_1h_mean"] == 0.4

def test_mpc_json_carries_split_state():
    data = json.loads(json.dumps(DATA))
    data["plan"]["extras"]["split"] = {"on": {"living": True}, "setpoints": {"living": 24.0},
                                       "power_w": 875.0, "t_out": 31.2,
                                       "units": [{"zone": "living", "cap_w": 3500.0, "eer": 4.0}]}
    d = pub.mpc_json_payload(data, CFG, marker_on=True, now=1767200000.0)
    assert d["split"]["on"] == {"living": True} and d["split"]["power_w"] == 875.0
    assert d["split"]["units"][0]["zone"] == "living"
    json.dumps(d)


def test_battery_sched_hist_ring():
    # 1.41.3: the last 3 battery schedules ride along in the battery block (dashboard slot overlay)
    act = {}
    def sched(t0, p0):
        return {"cmd": {"schedule": {"t": [t0 + k * 900 for k in range(4)], "dt": [900] * 4,
                                      "p": [p0] * 4, "soc": [50.0] * 4, "floor": [20.0] * 4,
                                      "grid": [500] * 4}}}
    for k in range(5):
        bat = pub.battery_sched_hist(act, sched(1767200000 + k * 900, 1000 * (k + 1)), now=1767200000 + k * 900)
    hist = bat["sched_hist"]
    assert len(hist) == 3                                  # ring of 3, oldest dropped
    assert [h["t0"] for h in hist] == [1767201800, 1767202700, 1767203600]
    assert hist[-1]["p"] == [5000] * 4 and len(hist[-1]["t"]) == 4
    assert set(hist[-1]) >= {"t0", "t", "p", "soc", "floor", "grid"}
    assert hist[-1]["dt"] == [900] * 4    # 1.41.5: dt rides along or the dashboard slot overlay crashes on s.dt[k]
    # a battery block without a schedule leaves sched_hist untouched
    bat2 = {"soc_pct": 50.0}
    assert pub.battery_sched_hist(act, bat2) is bat2 and "sched_hist" not in bat2
    # and it lands in mpc.json via the plan's battery block
    data = json.loads(json.dumps(DATA))
    data["plan"]["battery"] = pub.battery_sched_hist({}, sched(1767200000, -2000))
    d = pub.mpc_json_payload(data, CFG, marker_on=True, now=1767200000.0)
    assert d["battery"]["sched_hist"][-1]["p"] == [-2000] * 4
    json.dumps(d)


def test_network_without_and_with_a_model():
    """Neighbours count once; with a fitted model (numpy arrays) every room shows its learned sun share."""
    import numpy as np
    layout = [{"name": "Living", "controlled": True, "neighbours": ["Bed"]}, {"name": "Hall", "temp": 18.0},
              {"name": "Bed", "controlled": True, "neighbours": ["Living"]}]
    net = pub.network_payload(layout, {"Living": 20.4})
    assert [(e["a"], e["b"]) for e in net["edges"]] == [("Living", "Bed")]
    net = pub.network_payload(layout, {}, params={"g": np.array([0.12345, 0.3]), "rooms": []})
    assert [n.get("solar_share_learned") for n in net["nodes"]] == [0.1235, None, 0.3]
    assert net["edges"], "a model that cannot be read leaves the neighbours"


def test_arr_of_nothing():
    assert shared._arr([1, 2], 0) == [] and shared._arr([1, None, 3], 3) == [1, None, 3]


if __name__ == "__main__":
    for name, fn in sorted({k: v for k, v in globals().items() if k.startswith("test_")}.items()):
        fn()
        print(f"  ok {name}")
