"""Export what the dashboard reads, per house profile, from the fixture harness: mpc.json, live.json,
house_gen.html/.js and the Home Assistant states (with the integration's own entities), for the
page tests in heatmind-dashboard (tests/fixtures/pages/<profile>/).

    python3 tests/harness/export_pages.py ../heatmind-dashboard/tests/fixtures/pages

Each profile runs a few cycles first so the 48 h ring and the plan have some history.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from harness import houses, pipeline  # noqa: E402
from harness.pipeline import _safe  # noqa: E402

# the integration's own entities, as they exist in a real install (states the page reads live)
OWN = {
    "switch.mpc_heating_active": ("on", {}),
    "sensor.mpc_heating_status": ("active", {"api": 2}),
    "select.mpc_heating_profiel": ("Balans", {"options": ["Comfort", "Balans", "Zuinig", "Goedkoop", "Gezonde lucht", "Zon", "Eigen"]}),
    "select.mpc_heating_cv_modus": ("Auto", {"options": ["Auto", "Verwarmen", "Koelen", "Uit"]}),
    "select.mpc_heating_lucht": ("Normaal", {"options": ["Ruim", "Normaal", "Zuinig"]}),
    "select.mpc_heating_comfortklasse": ("II", {"options": ["I", "II", "III"]}),
    "switch.mpc_heating_nachtverlaging": ("on", {}),
    "switch.mpc_heating_presence_override": ("on", {}),
    "switch.mpc_heating_boiler_actief": ("on", {}),
    "switch.mpc_heating_leermodus_auto": ("on", {}),
    "time.mpc_heating_nacht_start": ("23:00:00", {}),
    "time.mpc_heating_nacht_end": ("07:00:00", {}),
    "number.mpc_heating_nacht_min": ("18.5", {"min": 15, "max": 22, "step": 0.5, "unit_of_measurement": "°C"}),
    "number.mpc_heating_offset": ("0.0", {"min": -2, "max": 2, "step": 0.5}),
    "number.mpc_heating_bezoekers": ("0.0", {"min": 0, "max": 20, "step": 1}),
    "number.mpc_heating_away_k": ("2.0", {"min": 0, "max": 10, "step": 0.5}),
    "number.mpc_heating_away_hours": ("8.0", {"min": 0.5, "max": 720, "step": 0.5}),
    "number.mpc_heating_band": ("1.0", {"min": 0, "max": 3, "step": 0.25}),
    "number.mpc_heating_w_comfort": ("6.0", {"min": 0, "max": 20, "step": 0.5}),
    "number.mpc_heating_w_air": ("0.05", {"min": 0, "max": 1, "step": 0.05}),
    "number.mpc_heating_w_price": ("0.7", {"min": 0, "max": 1, "step": 0.05}),
    "number.mpc_heating_w_calm": ("0.02", {"min": 0, "max": 0.2, "step": 0.01}),
    "number.mpc_heating_w_sun": ("0.0", {"min": 0, "max": 1, "step": 0.05}),
    "person.bewoner": ("home", {"friendly_name": "Bewoner"}),
}

CASES = {
    "L0_fresh": ("L0", "fresh"),
    "L0": ("L0", None),
    "L2": ("L2", None),
    "L4": ("L4", None),
    "L4plus_showers": ("L4+", "showers"),
    "L5_battery": ("L5", None),
    "L2_gas": ("L2", "gas_boiler"),          # thermostats, a gas meter and a power price
    "L5_district": ("L5", "district"),       # district heating with solar, a battery and a car
    "L5_island": ("L5", "island"),   # grid-status says down, the meter imports: a doubtful power cut
}
BATTERY_OWN = {
    "switch.mpc_heating_battery_control": ("off", {}),
    "select.mpc_heating_battery_mode": ("bill", {"options": ["own_use", "bill", "arbitrage"]}),
    "number.mpc_heating_battery_trading": ("0.5", {"min": 0, "max": 1, "step": 0.05}),
    "number.mpc_heating_battery_safety": ("20", {"min": 0, "max": 100, "step": 5, "unit_of_measurement": "%"}),
    "number.mpc_heating_battery_backup_hours": ("0", {"min": 0, "max": 72, "step": 1, "unit_of_measurement": "h"}),
    "number.mpc_heating_battery_reserve_ev": ("5", {"min": 0, "max": 100, "step": 0.5, "unit_of_measurement": "kWh"}),
    "number.mpc_heating_battery_reserve_flex": ("0", {"min": 0, "max": 100, "step": 0.5, "unit_of_measurement": "kWh"}),
}


EV_OWN = {
    "switch.mpc_heating_export_cap": ("off", {}),
    "switch.mpc_heating_ev_control": ("off", {}),
    "select.mpc_heating_ev_mode": ("cheapest", {"options": ["cheapest", "solar", "now", "off"]}),
    "number.mpc_heating_ev_target": ("90", {"min": 20, "max": 100, "step": 5, "unit_of_measurement": "%"}),
    "number.mpc_heating_ev_min": ("30", {"min": 0, "max": 100, "step": 5, "unit_of_measurement": "%"}),
    "number.mpc_heating_ev_opportunistic": ("70", {"min": 0, "max": 100, "step": 5, "unit_of_measurement": "%"}),
    "number.mpc_heating_ev_cheap_price": ("0.16", {"min": -0.5, "max": 1, "step": 0.01, "unit_of_measurement": "€/kWh"}),
    "time.mpc_heating_ev_ready": ("07:30:00", {}),
    **{f"switch.mpc_heating_ev_day_{d}": ("on" if i < 5 else "off", {})
       for i, d in enumerate(("mon", "tue", "wed", "thu", "fri", "sat", "sun"))},
}


def build(name):
    base, variant = CASES[name]
    p = houses.profile(base)
    if variant == "fresh":
        p.states["sensor.buiten"] = "unknown"
        p.states["sensor.zolder"] = "unknown"
        p.states["climate.woonkamer"] = ("heat", {"current_temperature": None, "temperature": None})
    if variant == "island":
        p.states["binary_sensor.net_aanwezig"] = "off"
    if variant in houses.FUELS:
        p = houses.with_source(p, variant)
    if variant == "showers":
        p = houses.with_shower_plan(p, showers=4, minutes=9)
    if base == "L5":                  # felt comfort on, so the pages have the felt block
        p.states["number.mpc_heating_felt_weight"] = ("0.5", {"min": 0, "max": 1, "step": 0.1})
        p.states["switch.mpc_heating_lowest_supply"] = ("on", {})
    eng, hass = pipeline.make_engine(p, marker_on=True, fitted=variant != "fresh")
    if base == "L5":                  # a learned room need, so the pages have the lowest-supply block
        import time as _t
        nz = len(eng.house["zones"])
        eng._track["supply_k"] = {"t": _t.time() + 10 * 86400, "k": [0.5] * nz, "n": [100] * nz}
    res = None
    for k in range(4):
        res = pipeline.run(p, now=houses.NOW + k * 900, eng=eng, hass=hass, marker_on=True,
                           strict=False, outlook=(k == 0))
    states = {}
    for e, st in hass.states.table.items():
        states[e] = {"state": st.state, "attributes": st.attributes}
    for e, (s, a) in OWN.items():
        states.setdefault(e, {"state": s, "attributes": a})
    if base == "L5":
        for e, (s, a) in {**BATTERY_OWN, **EV_OWN}.items():
            states.setdefault(e, {"state": s, "attributes": a})
    plan = res.plan or {}
    states["sensor.mpc_heating_status"]["attributes"].update(
        {"health": plan.get("health"), "battery": plan.get("battery"), "plan": {k: v for k, v in plan.items() if k not in ("series", "inp_series", "network")}})
    b = (plan.get("extras") or {}).get("boiler") or {}
    if b.get("deadline"):
        dl = dict(b["deadline"])
        states["sensor.mpc_heating_tapwater"] = {"state": str(dl.get("tank_at_ready")),
                                                 "attributes": {"plan": dl, "showers": b.get("showers"), "boost": b.get("boost")}}
        for e, s, a in (("time.mpc_heating_tapwater_klaar", "18:30:00", {}), ("time.mpc_heating_tapwater_tot", "21:30:00", {}),
                        ("time.mpc_heating_tapwater_klaar_weekend", "18:30:00", {}), ("time.mpc_heating_tapwater_tot_weekend", "21:30:00", {}),
                        ("number.mpc_heating_tapwater_douches", "4.0", {"min": 0, "max": 12, "step": 1}),
                        ("number.mpc_heating_tapwater_minuten", "9.0", {"min": 0, "max": 40, "step": 1}),
                        ("number.mpc_heating_tapwater_max", "65.0", {"min": 45, "max": 75, "step": 1}),
                        ("number.mpc_heating_tapwater_grens", "42.0", {"min": 35, "max": 50, "step": 0.5})):
            states[e] = {"state": s, "attributes": a}
    return {"mpc.json": _safe(res.mpc), "live.json": _safe(res.live_json), "house_gen.html": res.house_html,
            "states.json": _safe(states), "problems": res.problems}


def main(out):
    for name in CASES:
        d = os.path.join(out, name)
        os.makedirs(d, exist_ok=True)
        r = build(name)
        for f in ("mpc.json", "live.json", "states.json"):
            with open(os.path.join(d, f), "w") as fh:
                json.dump(r[f], fh, default=float, separators=(",", ":"))
        with open(os.path.join(d, "house_gen.html"), "w") as fh:
            fh.write(r["house_gen.html"] or "")
        with open(os.path.join(d, "house_gen.js"), "w") as fh:
            fh.write("window.__HEATMIND_HOUSE_GEN = " + json.dumps(r["house_gen.html"] or "") + ";\n")
        print(f"{name}: {os.path.getsize(os.path.join(d, 'mpc.json')) // 1024} kB mpc.json"
              + (f", harness problems: {r['problems']}" if r["problems"] else ""))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "pages")
