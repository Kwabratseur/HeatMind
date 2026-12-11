"""Decision tests: the cycle runs clean, but is what the controller decides also sensible?

Each test sets up a situation with an answer that follows from physics or from the user's own
settings, and checks the decision against it, not against a stored number. These catch a
controller that is "valid but wrong": no error anywhere, the dashboard looks fine, and the house
is planned at the wrong outdoor temperature or heated during the evening peak.

Found with these tests (8 Dec 2026): without a weather entity the plan assumed 10 °C outside for
the whole horizon, whatever the outdoor sensor said (moprecont forecast.weather_to_t_out).

Run:  python3 tests/test_harness_decisions.py   (needs numpy and moprecont)
"""
import datetime as dt
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import houses, pipeline  # noqa: E402

ZONES = ("climate.woonkamer", "climate.keuken", "climate.slaapkamer")
PEAK = (17, 18, 19, 20)
CHEAP = (2, 3, 4, 5, 13, 14)


def run(p, **kw):
    kw.setdefault("marker_on", True)
    kw.setdefault("fitted", True)
    kw.setdefault("outlook", False)
    res = pipeline.run(p, **kw)
    assert res.ok, res.problems
    return res


def outside(p, t):
    """Outdoor sensor(s) and, when there is one, the weather forecast at ``t`` °C."""
    for e in ("sensor.buiten", "sensor.buiten_reserve"):
        if e in p.states:
            p.states[e] = str(t)
    if "weather.thuis" in p.states:
        p.states["weather.thuis"][1]["forecast"] = houses.weather_forecast(t=t)
        p.states["weather.thuis"][1]["temperature"] = t
    return p


def rooms_at(p, t):
    for z in ZONES:
        if z in p.states:
            p.states[z][1]["current_temperature"] = t
    return p


def prices(p, low, high, base=0.28):
    p.states["sensor.stroomprijs"] = (str(base), {"forecast": houses.price_forecast(low=low, high=high, base=base)})
    return p


def shares(res):
    """Share of the planned and of the baseline heat-pump energy in the peak and the cheap hours."""
    s = res.plan["series"]
    P, Pb = np.asarray(s["P"], float), np.asarray(s["P_base"], float)
    t = s["t0"] + np.arange(len(P)) * s["step_s"]
    hrs = np.array([dt.datetime.fromtimestamp(x).hour for x in t])
    pk, ch = np.isin(hrs, PEAK), np.isin(hrs, CHEAP)
    return {"peak": P[pk].sum() / P.sum(), "peak_base": Pb[pk].sum() / Pb.sum(),
            "cheap": P[ch].sum() / P.sum(), "cheap_base": Pb[ch].sum() / Pb.sum()}


# ------------------------------------------------------------------ the weather
def test_outdoor_sensor_drives_the_plan_without_a_weather_entity():
    """Levels 0-3 usually have an outdoor sensor and no weather entity: the plan must use it."""
    plans = {}
    for t in (-5.0, 5.0):
        res = run(outside(houses.profile("L2"), t))
        assert res.plan["inp_series"]["T_o"][0] == t, res.plan["inp_series"]["T_o"][:3]
        plans[t] = res.plan["kpi"]["kwh_plan"]
    assert plans[-5.0] > 1.3 * plans[5.0], plans


def test_colder_forecast_means_more_heat():
    kwh = [run(outside(houses.profile("L4+"), t)).plan["kpi"]["kwh_plan"] for t in (10.0, 0.0, -8.0)]
    assert kwh[0] < kwh[1] < kwh[2], kwh


# ------------------------------------------------------------------ warm and cold houses
def test_warm_house_is_not_heated():
    res = run(rooms_at(houses.profile("L4+"), 23.5))
    assert res.plan["need_w"] == 0, res.plan["need_w"]
    assert res.wrote.get("gate") == "off", res.wrote
    P = np.asarray(res.plan["series"]["P"], float)
    assert P[:8].mean() <= 100.0, P[:8]          # standby only for the next two hours


def test_cold_house_is_heated_and_never_set_lower():
    res = run(outside(rooms_at(houses.profile("L4+"), 17.0), -3.0))
    assert res.plan["need_w"] > 500, res.plan["need_w"]
    assert res.wrote.get("gate") == "on", res.wrote
    pref = res.plan["setpoints"]
    for name, z in res.plan["zones"].items():
        assert z["sp_now"] >= pref[name] - 1e-6, (name, z["sp_now"], pref[name])


def _no_auto_learn(p):
    """Copy of profile ``p`` with the auto-learning switch off: the comfort-band test below checks
    the MPC plan itself; learning's deliberate excitation is bounded separately (see the next test)."""
    p.cfg["learn_auto"] = False
    return p


def test_setpoints_stay_inside_the_comfort_band():
    """Never below the band's lower edge, never more than raise_max (0.5 K) above the normal
    setpoint: MPC may pre-heat a little, not turn a room into a sauna. Auto-learning is off here:
    its excitation may use the extra 0.4 K headroom on top of the cap, which is tested separately."""
    for p in (_no_auto_learn(houses.profile("L4+")), _no_auto_learn(outside(houses.profile("L4+"), -8.0)),
              _no_auto_learn(prices(houses.profile("L4+"), 0.02, 0.8))):
        res = run(p)
        assert not (res.plan.get("learning") or {}).get("auto", {}).get("active"), res.plan["learning"]
        s = res.plan["series"]
        sp, lo = np.asarray(s["sp"], float), np.asarray(s["lower"], float)
        pref = np.array([res.plan["setpoints"][n] for n in res.plan["zones"]])
        assert (sp >= lo - 1e-6).all(), (sp.min(axis=1), lo.min(axis=1))
        assert (sp <= pref[:, None] + 0.5 + 1e-6).all(), (sp.max(axis=1), pref)


def test_auto_learning_excitation_stays_within_its_headroom():
    """With auto-learning on (the default), the excited plan may exceed the raise_max cap by the
    learning headroom (0.4 K, learn.py's cap + 0.4) but never the ATG upper limit (+ thermostat
    offset): the excitation stays a probe, not a sauna."""
    for p in (houses.profile("L4+"), prices(houses.profile("L4+"), 0.02, 0.8)):
        res = run(p)
        s = res.plan["series"]
        sp, lo, up = (np.asarray(s[k], float) for k in ("sp", "lower", "upper"))
        pref = np.array([res.plan["setpoints"][n] for n in res.plan["zones"]])
        assert (sp >= lo - 1e-6).all(), (sp.min(axis=1), lo.min(axis=1))
        assert (sp <= pref[:, None] + 0.5 + 0.4 + 1e-6).all(), (sp.max(axis=1), pref)
        assert (sp <= up + 0.5 + 1e-6).all(), (sp.max(axis=1), up.max(axis=1))


def test_plan_is_never_less_comfortable_than_doing_nothing():
    for p in (houses.profile("L4+"), outside(houses.profile("L4+"), -8.0), prices(houses.profile("L4+"), 0.02, 0.8)):
        k = run(p).plan["kpi"]
        assert k["under_kh_plan"] <= k["under_kh_base"] + 0.1, k


# ------------------------------------------------------------------ prices
def test_price_spread_never_moves_energy_into_the_peak():
    """With cheap nights and an expensive evening the plan may shift little (pre-heating is capped
    at +0.5 K), but it must never move heat *into* the peak compared with doing nothing."""
    for t in (5.0, -5.0):
        sh = shares(run(prices(outside(houses.profile("L4+"), t), 0.05, 0.60)))
        assert sh["peak"] <= sh["peak_base"] + 0.01, sh
        assert sh["cheap"] >= sh["cheap_base"] - 0.01, sh


def test_boiler_loads_hotter_when_power_is_cheap_now():
    """The DHW boiler setpoint follows the price rank: cheap now -> higher than expensive now."""
    sp = {}
    for label, cheap in (("cheap", (11, 12, 13)), ("peak", (2, 3, 4, 5, 6, 7, 8, 9))):
        p = houses.profile("L4+")
        fc = houses.price_forecast(cheap=cheap, peak=(12,) if label == "peak" else (), high=0.55, low=0.08)
        p.states["sensor.stroomprijs"] = ("0.28", {"forecast": fc})
        res = run(p)
        sp[label] = res.plan["extras"]["boiler"]["sp"]
    assert sp["cheap"] > sp["peak"], sp


def test_boiler_plan_is_not_undone_between_its_writes():
    """After a planned boiler write the next cycles hold it (no change, or throttled). The actuator
    used to write its 45 °C band fallback on every such cycle."""
    p = houses.profile("L4+")
    eng, hass = pipeline.make_engine(p, marker_on=True, fitted=True, outlook=False)
    log = []
    for k in range(8):
        res = pipeline.run(p, now=houses.NOW + k * 900, eng=eng, hass=hass, marker_on=True)
        assert res.ok, res.problems
        b = res.plan["extras"]["boiler"]
        w = [d["value"] for _, _, d in res.writes_to("number.boiler_setpoint")]
        log.append((k, b["sp"], b["allowed"], w))
        if b["allowed"]:
            assert w == [b["sp"]], log           # the planned value, nothing else
        else:
            assert w == [], log                  # held: no write at all
    assert sum(1 for *_x, w in log if w) <= 3, log


# ------------------------------------------------------------------ the residents
def test_nobody_home_lowers_the_setpoints():
    def with_presence(state):
        p = houses.profile("L4+")
        p.cfg.update(presence="person.bewoner", presence_away_k=2.0, presence_predict=False)
        p.states["person.bewoner"] = state
        return run(p)
    home, away = with_presence("home"), with_presence("not_home")
    for name in home.plan["setpoints"]:
        assert away.plan["setpoints"][name] < home.plan["setpoints"][name] - 0.4, (name, home.plan["setpoints"],
                                                                                   away.plan["setpoints"])


def test_the_away_slider_is_what_counts():
    """The Goals-page number 'lower when away' decides the drop (it used to be ignored: the engine
    only read the config entry option)."""
    def away(k_entity):
        p = houses.profile("L4+")
        p.cfg.update(presence="person.bewoner", presence_away_k=2.0, presence_predict=False)
        p.states["person.bewoner"] = "not_home"
        if k_entity is not None:
            p.states["number.mpc_heating_away_k"] = (str(k_entity), {"min": 0, "max": 10, "step": 0.5})
        return run(p).plan["presence"]["drop_applied_k"]
    assert away(None) == 2.0
    assert away(4.0) == 4.0 and away(0.0) == 0.0


def test_a_manual_change_is_left_alone():
    p = houses.profile("L4+")
    eng, hass = pipeline.make_engine(p, marker_on=True, fitted=True, outlook=False)
    eng.note_external_change("climate.woonkamer", 23.0, now=houses.NOW)
    hass.states.table["climate.woonkamer"].attributes["temperature"] = 23.0
    res = pipeline.run(p, eng=eng, hass=hass, marker_on=True)
    assert res.ok, res.problems
    assert not res.writes_to("climate.woonkamer"), res.calls
    assert res.writes_to("climate.keuken"), res.calls


def test_a_bad_model_hands_back_to_the_normal_setpoints():
    """Prediction error far too large for long enough: fallback, only the normal setpoints."""
    p = houses.profile("L4+")
    eng, hass = pipeline.make_engine(p, marker_on=True, fitted=True, outlook=False)
    eng._track.update({"fit_val": {"rmse_6h": [3.5, 3.5, 3.5]}})
    res = pipeline.run(p, eng=eng, hass=hass, marker_on=True)
    assert res.ok, res.problems
    assert res.plan.get("fallback"), res.plan.get("fallback")
    written = {d["entity_id"] for _, _, d in res.calls}
    assert written == set(ZONES), written
    for name, z in res.plan["zones"].items():
        assert z["sp_now"] == res.plan["setpoints"][name], (name, z, res.plan["setpoints"])


if __name__ == "__main__":
    for name, fn in sorted({k: v for k, v in globals().items() if k.startswith("test_")}.items()):
        fn()
        print(f"  ok {name}")
