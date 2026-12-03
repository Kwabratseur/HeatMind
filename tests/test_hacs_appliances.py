"""Appliance learning mode and fan bands (AppDaemon mpc_appliances port): discovery, the on/off
contrast scan, proposals in the strongest direction, accept/reject/reset, live links and the
per-room heat input the plan gets from them.

Run:  python3 tests/test_hacs_appliances.py   (needs numpy)
"""
import importlib.util
import os
import types

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.join(os.path.dirname(HERE), "custom_components", "mpc_heating")
spec = importlib.util.spec_from_file_location("mpc_heating_appliances", os.path.join(PKG, "appliances.py"))
ap = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ap)

N = 7 * 288
GRID = 1_796_000_400.0 - 300 * np.arange(N)[::-1]


def _data(seed=3):
    rng = np.random.default_rng(seed)
    desk = np.where((np.arange(N) // 36) % 3 == 0, 300.0, 2.0) + rng.normal(0, 2, N)     # on 1/3 of the time
    window = ((np.arange(N) // 50) % 5 == 0).astype(float)
    base = 20 + 0.3 * np.sin(np.arange(N) / 288 * 2 * np.pi)
    temps = {"office": base + 0.6 * (desk > 100) + rng.normal(0, 0.1, N),
             "bath": base - 0.8 * window + rng.normal(0, 0.1, N),
             "living": base + rng.normal(0, 0.1, N)}
    fan = np.where((np.arange(N) // 72) % 2 == 0, 20.0, 75.0)
    temps["living"] = temps["living"] - 0.5 * (fan > 50)
    return {"desk": desk, "window": window, "lamp": np.full(N, 8.0)}, temps, fan


def test_discover_power_switch_opening_and_excludes():
    S = lambda e, a: types.SimpleNamespace(entity_id=e, state="1", attributes=a)
    states = [S("sensor.desk_power", {"device_class": "power", "unit_of_measurement": "W", "friendly_name": "Desk"}),
              S("sensor.heat_pump_power", {"device_class": "power", "unit_of_measurement": "W"}),
              S("binary_sensor.bath_window", {"device_class": "window"}),
              S("switch.kettle", {}), S("sensor.temp", {"device_class": "temperature"})]
    out = ap.discover(states, known={"switch.kettle"})
    assert out == {"desk": ("sensor.desk_power", "power"), "bath_window": ("binary_sensor.bath_window", "switch")}


def test_scan_finds_warming_and_cooling_and_proposes_the_strongest_direction():
    powers, temps, _fan = _data()
    night = np.zeros(N, bool)          # day window only, deterministic
    res = ap.scan(GRID, powers, temps, {"desk": "power", "window": "switch", "lamp": "power"}, night=night)
    assert res["desk:office"]["delta_k"] > 0.4 and res["desk:office"]["dir"] == "warm"
    assert res["window:bath"]["delta_k"] < -0.5 and res["window:bath"]["kind"] == "switch"
    assert not any(k.startswith("lamp:") for k in res)      # always on, too small
    prop = ap.proposals(res, {})
    keys = {(p["appliance"], p["zone"]) for p in prop}
    assert ("desk", "office") in keys and ("window", "bath") in keys
    assert all(p["delta_k"] >= 0 for p in prop if p["appliance"] == "desk")   # no mirrored "cooling"


def test_fan_bands_keep_the_sign_per_room():
    _p, temps, fan = _data()
    fb = ap.fan_bands(GRID, temps, fan, (20, 75), night=np.zeros(N, bool))
    assert fb["living"]["75"]["delta_k"] < -0.3


def test_accept_reject_reset_links_and_zone_heat():
    powers, temps, _ = _data()
    st = {"results": ap.scan(GRID, powers, temps, {"desk": "power", "window": "switch"}, night=np.zeros(N, bool)),
          "appliances": {"desk": ["sensor.desk_power", "power"], "window": ["binary_sensor.bath_window", "switch"]}}
    assert "geaccepteerd" in ap.decide(st, "accept", "desk", "office")
    ap.decide(st, "accept", "window", "bath")
    ap.decide(st, "reject", "desk", "living")
    live = {"sensor.desk_power": "250", "binary_sensor.bath_window": "on"}
    ln = ap.links(st, live.get)
    assert {(l["appliance"], l["on"]) for l in ln} == {("desk", True), ("window", True)}
    Iz, moved = ap.zone_heat(ln, ["office", "bath", "living"], G_zone=[100.0, 80.0, 150.0])
    assert Iz[0] == 250.0 and moved == 250.0 and Iz[1] < -40 and Iz[2] == 0.0
    cs, corr, ls, lk = ap.payload(st, ln)
    assert corr["accepted"] == {"desk": "office", "window": "bath"} and ls == "2 koppelingen"
    assert not any(p["appliance"] == "desk" and p["zone"] == "living" for p in corr["proposals"])
    ap.decide(st, "reset", "desk", "office")
    assert "desk:office" not in st["decisions"]


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
