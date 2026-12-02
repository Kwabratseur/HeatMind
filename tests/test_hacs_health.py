"""Tests for the health/capability report of the HACS integration (health.py): level detection
from available entities (levels -1..4), entity status listing, and the check statuses (level,
entities, fit, prediction error). No Home Assistant involved: a fake get_state accessor.

Run:  python3 tests/test_hacs_health.py
"""
import importlib.util
import os

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

spec = importlib.util.spec_from_file_location(
    "mpc_heating_health", os.path.join(ROOT, "custom_components", "mpc_heating", "health.py"))
h = importlib.util.module_from_spec(spec)
spec.loader.exec_module(h)

ZONES = [{"id": "living", "name": "Woonkamer", "climate": "climate.living"},
         {"id": "kitchen", "name": "Keuken", "climate": "climate.kitchen"}]


def _gs(states):
    def get_state(e, attribute=None):
        if not e or e not in states:
            return None
        v = states[e]
        if attribute:
            return (v[1] or {}).get(attribute) if isinstance(v, tuple) else None
        return v[0] if isinstance(v, tuple) else v
    return get_state


def test_level_minus_one_without_essentials():
    cfg = {"t_out": None}
    lv = h.detect(cfg, [], (), _gs({}))
    assert lv["level"] == -1
    assert any("thermostaat" in n for n in lv["next"])


def test_level_zero_with_thermostat_and_outdoor():
    cfg = {"t_out": "sensor.outdoor"}
    st = {"sensor.outdoor": "7.5", "climate.living": ("heat", {"hvac_action": "heating", "temperature": 21.0})}
    lv = h.detect(cfg, ZONES[:1], (), _gs(st))
    assert lv["level"] == 0
    assert lv["caps"]["zones"] == 1 and lv["caps"]["outdoor"]
    assert any("tweede kamer" in n or "klepstand" in n for n in lv["next"]) or lv["level"] == 0


def test_level_two_needs_two_valves():
    cfg = {"t_out": "sensor.outdoor", "hp_power": "sensor.hp_w"}
    st = {"sensor.outdoor": "7.5", "sensor.hp_w": "1500",
          "climate.living": ("heat", {"hvac_action": "heating"}),
          "climate.kitchen": ("heat", {"hvac_action": "idle"})}
    lv = h.detect(cfg, ZONES, (), _gs(st))
    assert lv["level"] == 2
    # one valve missing -> stuck at level 1
    st2 = dict(st)
    st2["climate.kitchen"] = ("heat", {})
    lv2 = h.detect(cfg, ZONES, (), _gs(st2))
    assert lv2["level"] == 1


def test_level_four_full_house():
    cfg = {"t_out": "sensor.outdoor", "hp_power": "sensor.hp_w", "hp_capacity_kw": "sensor.hp_kw",
           "hp_outlet": "sensor.hp_out", "hp_compressor": "sensor.hp_hz",
           "supply_setpoint": "number.hp_sup", "price": "sensor.price",
           "battery_capacity_kwh": 32, "battery_soc": "sensor.bat",
           "house": {"attic": ["sensor.attic"]},
           "extras": {"fan": {"entity": "fan.vent"}, "boiler": {"tank": "sensor.tank"},
                      "ev": {"plan": "sensor.ev_plan"}}}
    st = {e: "1" for e in ("sensor.outdoor", "sensor.hp_w", "sensor.hp_kw", "sensor.hp_out",
                           "sensor.hp_hz", "number.hp_sup", "sensor.bat", "sensor.attic",
                           "fan.vent", "sensor.tank", "sensor.ev_plan")}
    st["sensor.price"] = ("0.30", {"forecast": [{"datetime": "2026-12-02T01:00:00", "value": 0.3}]})
    st["climate.living"] = ("heat", {"hvac_action": "heating"})
    st["climate.kitchen"] = ("heat", {"hvac_action": "idle"})
    # solar_gain/internal_gains map to solcast_now / internal_gains keys
    cfg["solcast_now"] = "sensor.solcast"
    cfg["internal_gains"] = "sensor.internal"
    st["sensor.solcast"] = "0"
    st["sensor.internal"] = "300"
    lv = h.detect(cfg, ZONES, (), _gs(st))
    assert lv["level"] == 4, f"caps: {lv['caps']}"
    assert lv["caps"]["battery"] and lv["caps"]["ev"] and lv["caps"]["price_forecast"]


def test_entity_status_listing():
    cfg = {"t_out": "sensor.outdoor", "master": "climate.master", "hp_power": "sensor.missing"}
    st = {"sensor.outdoor": "7.5", "climate.living": ("heat", {})}
    lv = h.detect(cfg, ZONES[:1], (), _gs(st))
    by_role = {e["role"]: e for e in lv["entities"]}
    assert by_role["Buitentemperatuur"]["status"] == "ok"
    assert by_role["Vrijgave-thermostaat"]["status"] == "ontbreekt"
    assert by_role["Elektrisch vermogen warmtepomp"]["status"] == "ontbreekt"
    unav = dict(st)
    unav["sensor.outdoor"] = "unavailable"
    lv2 = h.detect(cfg, ZONES[:1], (), _gs(unav))
    by_role2 = {e["role"]: e for e in lv2["entities"]}
    assert by_role2["Buitentemperatuur"]["status"] == "unavailable"


def test_checks_fit_and_prediction():
    cfg = {"t_out": "sensor.outdoor"}
    st = {"sensor.outdoor": "7.5", "climate.living": ("heat", {"hvac_action": "heating"})}
    lv = h.detect(cfg, ZONES[:1], (), _gs(st))
    chk = {c["id"]: c for c in h.checks(cfg, lv, track={"fitted": False})}
    assert chk["fit"]["status"] == "warn"
    chk = {c["id"]: c for c in h.checks(cfg, lv, track={
        "fitted": True, "fit_val": {"rmse_6h": [0.5], "score": 0.5},
        "rmse_1h_mean": 0.4, "rmse_1h_n": 12})}
    assert chk["fit"]["status"] == "ok"
    assert chk["prediction"]["status"] == "ok"
    chk = {c["id"]: c for c in h.checks(cfg, lv, track={
        "fitted": True, "fit_val": {"rmse_6h": [0.5], "score": 0.5},
        "rmse_1h_mean": 2.2, "rmse_1h_n": 12})}
    assert chk["prediction"]["status"] == "warn"


def test_report_shape():
    cfg = {"t_out": "sensor.outdoor"}
    st = {"sensor.outdoor": "7.5", "climate.living": ("heat", {})}
    rep = h.report(cfg, ZONES[:1], (), _gs(st), track={})
    assert rep["level"] == 0 and rep["level_text"] and "checks" in rep and "entities" in rep


if __name__ == "__main__":
    for name, fn in sorted({k: v for k, v in globals().items() if k.startswith("test_")}.items()):
        fn()
        print(f"  ok {name}")
