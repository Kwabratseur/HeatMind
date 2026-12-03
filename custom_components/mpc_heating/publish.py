"""Publish the HACS integration's data as the mpc.json / live.json dashboard contract.

The rich dashboard pages (heatmind-dashboard repo, www/house/mpc.html + house_overview.html) were
built against the AppDaemon app's ``www/house/mpc.json`` / ``live.json``. So the HACS integration
writes the SAME files (``<config>/www/house/mpc.json`` every 15-min cycle, ``live.json`` every
60-s live tick): the pages keep working unchanged, now fed by the integration instead of AppDaemon.

This module is the pure mapper (coordinator data -> mpc.json schema); the file writing happens in
the coordinator. Keys the pages use but the HACS side (yet) doesn't compute are present with safe
empty values, so the render degrades gracefully instead of crashing.
"""
import time

STEP_S = 900  # 15-min grid, same as the AppDaemon app


def _arr(v, n):
    """Array of length n: interpolate first->last when two values are given, else repeat/null-fill."""
    if n <= 0:
        return []
    if isinstance(v, (list, tuple)):
        if len(v) == n:
            return list(v)
        if len(v) == 1:
            return [v[0]] * n
        # linear interpolation between first and last
        a, b = v[0], v[-1]
        if a is None and b is None:
            return [None] * n
        return [None if (a is None or b is None) else round(a + (b - a) * i / max(n - 1, 1), 3)
                for i in range(n)]
    return [v] * n


def _nulls(n):
    return [None] * n


def mpc_json_payload(data, cfg, marker_on, now=None, params=None, track=None, ring=None):
    """Coordinator ``data`` -> mpc.json-shaped dict (the AppDaemon dashboard contract).

    Args:
        data: coordinator.data ({plan, live, zones, sensors, wrote, layout, ...}).
        cfg: effective config dict.
        marker_on: switch.mpc_heating_active state.
        now: epoch seconds (injectable for tests).
        params: fitted model params (engine._p); when given, the network tab gets real
            conductances/flows via mc.network_edges.
        track: engine trust/learn track (probes, rmse) for the learning block.
        ring: engine 48 h past ring ({key: [[t, v], ...]}); when present, the 'past' arrays and
            the per-zone T/sp history get the real 15-min history (n_past = 192) instead of a
            single sample.

    Returns:
        dict with the mpc.json keys (zones, past, future, goals, outlook, trust, kpi, model,
        level, health, report, now_values, overrides, events, toggle, ...).
    """
    now = time.time() if now is None else float(now)
    plan = data.get("plan") or {}
    live = data.get("live") or {}
    health = plan.get("health") or {}
    outlook = plan.get("outlook") or {}
    trust = plan.get("trust") or {}
    zones_plan = plan.get("zones") or {}
    measured = plan.get("measured") or {}
    setpoints = plan.get("setpoints") or {}
    layout = data.get("layout") or []
    n_future = int(plan.get("steps") or 96)
    ring = ring or {}
    n_past = 192 if any(ring.get(k) for k in ring) else 1
    t_now = int(now)
    t_past0 = t_now - (n_past - 1) * STEP_S

    def ring_series(key):
        """Ring samples mapped onto the 15-min grid [t_past0 .. t_now] (last value <= t wins)."""
        pts = ring.get(key) or []
        if not pts:
            return None
        out, j, v = [], 0, None
        for i in range(n_past):
            t = t_past0 + i * STEP_S
            while j < len(pts) and pts[j][0] <= t:
                v = pts[j][1]
                j += 1
            out.append(v)
        return out

    def past1(key, cur):
        """Full-length past array from the ring, falling back to a single current sample."""
        s = ring_series(key)
        if s is not None:
            return s
        a = _nulls(n_past)
        a[-1] = cur
        return a

    series = plan.get("series") or {}
    inp_series = plan.get("inp_series") or {}
    zones = []
    for zi, r in enumerate([r for r in layout if r.get("controlled")]):
        nm = r["name"]
        zp = zones_plan.get(nm) or {}
        sp_plan = series.get("sp")[zi] if series.get("sp") and zi < len(series["sp"]) else \
            _arr([zp.get("sp_now"), zp.get("sp_end")], n_future)
        t_plan = series.get("T")[zi] if series.get("T") and zi < len(series["T"]) else _nulls(n_future)
        zones.append({
            "id": nm, "name": nm,
            "T": past1(f"{nm}|T", measured.get(nm)),
            "pred6": past1(f"{nm}|pred6", None), "pred1": past1(f"{nm}|pred1", None),
            "sp": past1(f"{nm}|sp", setpoints.get(nm)), "sp_plan_past": _nulls(n_past), "sp_base_past": _nulls(n_past),
            "T_plan": t_plan, "T_base": _nulls(n_future),
            "sp_plan": sp_plan,
            "sp_base": _arr([setpoints.get(nm)], n_future),
            "lower": _arr([None if setpoints.get(nm) is None else setpoints[nm] - 1.0], n_future),
            "upper": _arr([None if setpoints.get(nm) is None else setpoints[nm] + 1.0], n_future),
            "rmse_1h": None, "rmse_6h": None, "d": 0.0, "d_hist": _nulls(n_past),
        })
    NC = len(zones)
    sT = series.get("T") or []
    uncontrolled = [{"id": r["name"], "name": r["name"], "sensor": r.get("entity"), "level": r.get("floor"),
                     "T": past1(f"{r['name']}|T", r.get("temp")),
                     "pred6": past1(f"{r['name']}|pred6", None), "pred1": past1(f"{r['name']}|pred1", None),
                     "T_plan": (sT[NC + j] if NC + j < len(sT) else _nulls(n_future)), "T_base": _nulls(n_future),
                     "rmse_1h": _nulls(n_past), "rmse_6h": _nulls(n_past), "neighbours": [],
                     "d": 0.0, "d_hist": _nulls(n_past)}
                    for j, r in enumerate(rr for rr in layout if not rr.get("controlled"))]

    extras = plan.get("extras") or {}
    past_keys = ("sup", "sup_plan", "sup_base", "P", "P_plan", "price", "To", "applied", "mode",
                 "master", "master_plan", "Qv", "cop", "cop_pred", "fan", "fan_plan", "blind", "tank",
                 "tank_sp", "dhw", "blind_plan", "co2", "co2_pred1", "fan_mpc", "blind_mpc", "ev",
                 "ev_soc", "bat_soc")
    past = {k: _nulls(n_past) for k in past_keys}
    past["price"] = past1("price", live.get("price"))
    past["To"] = past1("To", live.get("t_out"))
    past["P"] = past1("P", live.get("hp_power_w"))
    past["fan"] = past1("fan", (extras.get("fan") or {}).get("level"))
    past["blind"] = past1("blind", (extras.get("blinds") or {}).get("position"))
    past["tank"] = past1("tank", (extras.get("boiler") or {}).get("tank"))
    past["bat_soc"] = past1("bat_soc", live.get("battery_soc"))
    past["master"] = past1("master", None)
    past["master_plan"] = past1("master", None)
    past["co2"] = past1("co2", None)

    future_keys = ("master_plan", "dhw_sp", "Qv", "ev_plan", "sup", "sup_base", "Tw", "P", "cop",
                   "heating", "P_base", "price", "To", "pv", "fan", "fan_base", "blind", "blind_base",
                   "co2", "co2_base", "night", "price_eff")
    future = {k: _nulls(n_future) for k in future_keys}
    future["sup"] = series.get("sup") or _arr([plan.get("sup_now")], n_future)
    future["P"] = series.get("P") or _nulls(n_future)
    future["price"] = inp_series.get("price") or _arr([live.get("price")], n_future)
    future["To"] = inp_series.get("T_o") or _arr([live.get("t_out")], n_future)
    future["pv"] = inp_series.get("pv") or _nulls(n_future)   # W, uit het Solcast forecast-attribuut
    m = ring_series("master")
    future["master_plan"] = _arr([m[-1] if m else None], n_future)
    if extras.get("ev"):
        future["ev_plan"] = _arr([extras["ev"].get("now_w")], n_future)
    if extras.get("fan"):
        future["fan"] = _arr([extras["fan"].get("level")], n_future)
        future["fan_plan"] = _arr([extras["fan"].get("level")], n_future)   # geen aparte fan-planreeks; huidig niveau als plan
        future["co2"] = _arr([ring.get("co2", [[None, None]])[-1][1]], n_future) if ring.get("co2") else _nulls(n_future)
    if extras.get("blinds"):
        future["blind"] = _arr([extras["blinds"].get("position")], n_future)
    if extras.get("boiler"):
        future["dhw_sp"] = _arr([extras["boiler"].get("sp")], n_future)

    overrides = [{"zone": k, "value": v.get("value"), "until": int(v.get("until") or 0)}
                 for k, v in (plan.get("overrides") or {}).items()]
    fit = plan.get("fit") or {}
    return {
        "generated": time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime(now)),
        "mode": "active" if marker_on else "shadow",
        "reason": plan.get("fallback"),
        "snap": outlook.get("cold_snap"),
        "step_s": STEP_S, "t_past0": t_past0, "t_now": t_now,
        "n_past": n_past, "n_future": n_future,
        "zones": zones, "uncontrolled": uncontrolled,
        "house": {"file": "config-entry", "rooms": len(layout),
                  "controlled": len(zones), "attic": bool((cfg.get("house") or {}).get("attic")),
                  "notes": []},
        "past": past, "future": future,
        "goals": (data.get("plan") or {}).get("goals") or {},
        "outlook": outlook,
        "pareto": outlook.get("pareto"),
        "learning": learning_payload(track),
        "trust": {"alpha": trust.get("alpha"), "g": trust.get("g"), "rmse_1h_mean": trust.get("rmse_1h_mean"),
                  "quality": trust.get("quality"), "held": trust.get("held")},
        "cycles": None,
        "kpi": _kpi_block(plan, outlook, trust),
        "model": {"fit_time": fit.get("time"), "reason": fit.get("reason"),
                  "plant_info": None, "last_attempt": {},
                  "val_rmse_6h": ((trust or {}).get("fit_val") or {}).get("rmse_6h_mean"),
                  "train_rmse_6h": None, "mismatch": 0,
                  "refits": (trust or {}).get("refits") or [], "plant": (params or {}).get("plant") or {}},
        "network": network_payload(layout, measured, params, live=live, ring_series=ring_series),
        "level": {"level": health.get("level"), "caps": health.get("caps"),
                  "next": health.get("next") or [],
                  "level_text": health.get("level_text") or {}, "level_gains": health.get("level_gains") or {}},
        "health": health.get("checks") or [],
        "report": health,
        "autonomy": outlook.get("island"),
        "battery_kwh": cfg.get("battery_capacity_kwh") or 0,
        "has_master": bool(cfg.get("master")),
        "now_values": live_now_values(live),
        "overrides": overrides,
        "events": [],
        "toggle": "switch.mpc_heating_active",
        "hacs_marker": {"entity": "switch.mpc_heating_active", "active": bool(marker_on)},
        "presence": plan.get("presence"),
        "source": "mpc_heating (HACS)",   # keep literal: this module is loaded standalone by the offline tests
    }


def _kpi_block(plan, outlook, trust):
    """KPI-chips bovenaan (kosten/kWh/comfort/starts/voorspelfout); 'normaal' uit de pareto-basisrij."""
    goals = (plan or {}).get("goals") or {}
    terms = goals.get("terms") or {}
    prows = ((outlook or {}).get("pareto") or {}).get("rows") or []
    brow = next((r for r in prows if r.get("profile") == "Balans"), None) or {}
    fit_val = (trust or {}).get("fit_val") or {}
    return {"cost_plan": plan.get("cost"), "cost_base": brow.get("energie"),
            "starts_plan_day": terms.get("starts"), "starts_base_day": None,
            "kwh_plan": plan.get("kwh"), "kwh_base": brow.get("kwh"),
            "under_kh_plan": terms.get("kh_onder"), "under_kh_base": None,
            "rmse_1h": (trust or {}).get("rmse_1h_mean"),
            "rmse_6h": fit_val.get("rmse_6h_mean"), "terminal": None}


def live_now_values(live):
    """mpc.json's now_values block from the live snapshot."""
    nv = {"t_out": live.get("t_out"), "price": live.get("price"), "hp_power_w": live.get("hp_power_w"),
          "fan_pct": live.get("fan_pct"), "blinds_pos": live.get("blinds_pos"), "tank_c": live.get("tank_c"),
          "battery_soc": live.get("battery_soc")}
    for zid, z in (live.get("zones") or {}).items():
        nv[zid] = {"t": z.get("t"), "sp": z.get("sp")}
    return nv


def live_json_payload(data, marker_on, now=None):
    """live.json-shaped dict: the near-realtime snapshot + cycle countdown."""
    now = time.time() if now is None else float(now)
    live = data.get("live") or {}
    return {"t": int(now), "mode": "active" if marker_on else "shadow",
            "source": "mpc_heating (HACS)",   # keep literal: this module is loaded standalone by the offline tests
            "cycle": {"next_in_s": live.get("next_cycle_in_s")},
            "now_values": live_now_values(live)}


def network_payload(layout, measured, params=None, live=None, ring_series=None):
    """Network-tab payload: nodes = rooms with measured temperature; edges = neighbour pairs.

    With fitted ``params`` the conductances come from the model (mc.network_edges); live heat
    flows (W) come from live.hf.flows (compute_hf), history per edge from the past-ring.
    """
    nodes = [{"id": r["name"], "name": r["name"], "T": measured.get(r["name"]) if r.get("controlled")
              else r.get("temp"), "controlled": bool(r.get("controlled")), "floor": r.get("floor")}
             for r in layout]
    flows = ((live or {}).get("hf") or {}).get("flows") or {}
    if params is not None and isinstance(params.get("g"), (list, tuple)):
        # learned per-room solar gains: g[i] = share of the global solar input (basis = solcast PV,
        # global factor = plant sol_ratio); config-flow "solar" share is only the prior.
        g = list(params["g"])
        zi = 0
        for node in nodes:
            if node["controlled"] and zi < len(g):
                node["solar_share_learned"] = round(float(g[zi]), 4)
                zi += 1
    edges = []
    seen = set()
    for r in layout:
        for n in (r.get("neighbours") or []):
            key = tuple(sorted([r["name"], str(n)]))
            if key in seen:
                continue
            seen.add(key)
            edges.append({"a": r["name"], "b": str(n), "G": None, "kind": "neighbour", "flow": None})
    if params is not None:
        try:
            from .core import mpc_core as mc
            edges = []
            for a, b, G, kind in mc.network_edges(params):
                na = params["rooms"][a]["name"] if isinstance(a, int) and a < len(params.get("rooms", [])) else a
                nb = params["rooms"][b]["name"] if isinstance(b, int) and b < len(params.get("rooms", [])) else b
                edges.append({"a": na, "b": nb, "G": round(float(G), 1), "kind": kind, "flow": None})
        except Exception:
            pass
    # live warmtestroom per edge (uit compute_hf; sleutels zijn gesorteerde naam-paren)
    def ekey(a, b):
        na = nodes[a]["id"] if isinstance(a, int) and a < len(nodes) else a
        nb = nodes[b]["id"] if isinstance(b, int) and b < len(nodes) else b
        pair = sorted([str(na), str(nb)])
        return f"{pair[0]}>{pair[1]}"
    for e in edges:
        k = ekey(e["a"], e["b"])
        e["flow"] = flows.get(k)
    out = {"nodes": nodes, "edges": edges,
           "T_out": (live or {}).get("t_out"), "T_attic": None, "attic": False,
           "H_tr": None, "h_ref": None}
    if ring_series is not None:
        out["flow_hist"] = [ring_series(f"hf|{ekey(e['a'], e['b'])}") or [] for e in edges]
    return out


def learning_payload(track):
    """Learning-tab payload from the engine's trust/learn track (probes, rmse)."""
    track = track or {}
    probes = track.get("probes") or {}
    return {"active": False, "until": None, "days": None, "cost_eur": None, "kwh": None,
            "steps": None, "scaled": None, "dropped": None, "info": {}, "history": [],
            "auto": {"active": False, "today_kwh": None, "today_eur": None, "steps": None},
            "last_command": None, "learn_hist": [],
            "probes": [{"zone": k, "delta_k": v.get("delta_k")} for k, v in probes.items()],
            "rmse_1h_mean": track.get("rmse_1h_mean"), "rmse_1h_n": track.get("rmse_1h_n")}
