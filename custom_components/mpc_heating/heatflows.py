"""Natively computed heat flows (W) for the generated house page (Sankey) — replaces the
AppDaemon ``heat_flows`` app. Estimated from the configured envelope per zone, measured
temperatures, and the live installation sensors; published in the live snapshot as ``hf``.
"""
from .house import build_house

WH_PER_M3K = 0.336   # lucht: W per (m³/h · K)
UA_PAIR = 30.0       # W/K prior per buurpaar (binnenmuur), voor de inter-kamer stromen


def _num(hass, ent):
    if not ent:
        return None
    st = hass.states.get(ent)
    if st is None or st.state in ("unavailable", "unknown", ""):
        return None
    try:
        return float(st.state)
    except (TypeError, ValueError):
        return None


def compute_hf(hass, cfg, data) -> dict:
    """Heat balance (W, positive = leaving the house). Keys match house_render's sankey/infoblok."""
    plan = (data or {}).get("plan") or {}
    house = build_house(cfg)
    measured = plan.get("measured") or {}
    id_of = {r["name"]: r["id"] for r in house.get("rooms", [])}
    temps = {id_of[n]: float(t) for n, t in measured.items() if n in id_of and t is not None}
    t_out = _num(hass, cfg.get("t_out"))
    binnen = [t for t in temps.values()]
    t_in = sum(binnen) / len(binnen) if binnen else None
    dT = (t_in - t_out) if (t_in is not None and t_out is not None) else None

    walls = 0.0
    per_zone = {}
    for z in house.get("rooms", []):   # alle kamers incl. ongestuurd (huis-plaatje leest hf_loss_<zone> per kamer)
        t = temps.get(z["id"])
        env = float(z.get("envelope") or 0.0)
        if t is not None and dT is not None:
            loss = env * (t - t_out)
            walls += loss
            per_zone[z["id"]] = round(loss, 1)
    floor_env = float((cfg.get("house") or {}).get("floor_envelope") or 0.0)
    floor = floor_env * (dT or 0.0) * 0.6
    roof = floor_env * (dT or 0.0) * 0.8
    vent_m3h = _num(hass, cfg.get("ventilation")) or 0.0
    vent = vent_m3h * WH_PER_M3K * (dT or 0.0)
    infil = 0.25 * vent
    windows = 0.2 * walls
    walls_net = walls - windows

    # measured window gain when configured, else the PV power as proxy (same basis as the model input)
    gain_solar = _num(hass, cfg.get("solar_gain") or cfg.get("solcast_now")) or 0.0
    ig = cfg.get("internal_gains")
    gain_electric = sum((_num(hass, e) or 0.0) for e in ([ig] if isinstance(ig, str) else (ig or [])))
    persons = len([e for e in (hass.states.async_all("person") if hasattr(hass.states, "async_all")
                   else []) if e.state == "home"]) if hasattr(hass.states, "async_all") else 0
    visitors = _num(hass, "number.mpc_heating_bezoekers") or 0.0
    gain_people = (persons + visitors) * 80.0
    hp_w = _num(hass, cfg.get("hp_power")) or 0.0
    dhw_on = (hass.states.get(cfg.get("dhw")) is not None
              and hass.states.get(cfg.get("dhw")).state == "on")
    cop = 3.0
    plant = (plan.get("plant") or {})
    if isinstance(plant, dict) and plant.get("cop_median"):
        cop = float(plant["cop_median"])
    gain_heating = 0.0
    dhw = 0.0
    if dhw_on and hp_w:
        dhw = hp_w * cop
    else:
        gain_heating = hp_w * cop

    losses = walls_net + windows + roof + floor + vent + infil
    gains = gain_solar + gain_electric + gain_people
    storage = gains + gain_heating - losses - dhw
    flows = {}
    seen = set()
    for r in house.get("rooms", []):
        for n in r.get("neighbours") or []:
            pair = tuple(sorted((r["id"], n)))
            if pair in seen or pair[0] == pair[1]:
                continue
            seen.add(pair)
            ta, tb = temps.get(pair[0]), temps.get(pair[1])
            if isinstance(ta, (int, float)) and isinstance(tb, (int, float)):
                flows[f"{pair[0]}>{pair[1]}"] = round(UA_PAIR * (ta - tb), 1)
    return {
        "flows": flows,
        "gains": round(gains, 1), "losses": round(losses, 1), "storage": round(storage, 1),
        "gain_solar": round(gain_solar, 1), "gain_electric": round(gain_electric, 1),
        "gain_people": round(gain_people, 1), "gain_heating": round(gain_heating, 1),
        "walls": round(walls_net, 1), "windows": round(windows, 1), "roof": round(roof, 1),
        "floor": round(floor, 1), "vent": round(vent, 1), "infil": round(infil, 1),
        "roofwin": 0.0, "dhw": round(dhw, 1), "dT": round(dT, 2) if dT is not None else None,
        "per_zone": per_zone,
    }
