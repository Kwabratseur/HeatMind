"""Level detection and health checks for the MPC engine.

Levels describe what the installation can do with the sensors it has. The engine switches features on
and off from the capabilities, so a house with one thermostat still gets a (simpler) model.

  0  one or more thermostats + outdoor temperature     single/multi-zone RC model, pre-heat, cool-down time
  1  + electric power of the heat pump / boiler          cost-aware pre-heating, COP from defaults
  2  + per-room temperatures with valve/heating state    coupled multi-zone network, per-room errors
  3  + heat-pump internals and a writable supply setpoint  stooklijn + COP fit, tap-water detection, supply control
  4  + ventilation, solar and internal gains, price forecast  the full model incl. island operation

The checks below are the ones that had to be done by hand while setting up the first house:
each returns a status, what was found and what to do about it.
"""
import math
import time

import numpy as np

import mpc_core as mc

LEVEL_TEXT = {
    0: "Thermostaat + buitentemperatuur",
    1: "+ elektrisch vermogen warmtepomp",
    2: "+ temperatuur en klepstand per kamer",
    3: "+ interne warmtepompdata en aanvoer-setpoint",
    4: "+ ventilatie, zon, interne winst en prijsverwachting",
}
LEVEL_GAINS = {
    0: "RC-model, voorverwarmtijd, afkoeltijd bij stroomuitval",
    1: "kostenbewust voorverwarmen op de prijs",
    2: "gekoppeld netwerk per kamer, voorspelfout per kamer",
    3: "stooklijn- en COP-fit, tapwaterdetectie, aanvoertemperatuur sturen",
    4: "volledig model incl. eilandbedrijf",
}

# role, config key, needed for level, critical for a fit
ROLES = [
    ("Buitentemperatuur", "t_out", 0, True),
    ("Buitentemperatuur (reserve)", "t_out_fallback", None, False),
    ("Weersverwachting (uur)", "weather_forecast", None, False),
    ("Elektrisch vermogen warmtepomp", "hp_power", 1, False),
    ("Thermisch vermogen warmtepomp", "hp_capacity_kw", 3, True),
    ("Aanvoertemperatuur", "hp_outlet", 3, True),
    ("Compressorfrequentie", "hp_compressor", 3, True),
    ("Aanvoer-setpoint (schrijven)", "supply_setpoint", 3, False),
    ("Boilertemperatuur", "dhw_tank", None, False),
    ("Tapwater-signaal", "dhw", None, False),
    ("Zoldertemperatuur", "t_attic", None, False),
    ("Ventilatiedebiet", "ventilation", 4, False),
    ("Zonnewinst ramen", "solar_gain", 4, False),
    ("Interne winst", "internal_gains", 4, False),
    ("Prijs (met verwachting)", "price", 4, False),
    ("PV-verwachting", "solcast_days", None, False),
    ("Vrijgave-thermostaat", "master", None, False),
    ("Thuisbatterij", "battery_soc", None, False),
    ("EV-laadplan", "ev_plan", None, False),
]


def _exists(app, e):
    """True when the entity id is set and the entity exists in Home Assistant."""
    return bool(e) and app.get_state(e) is not None


def _available(app, e):
    """True when the entity exists and is not unavailable or unknown."""
    s = app.get_state(e) if e else None
    return s is not None and s not in ("unavailable", "unknown")


def detect(app):
    """Capabilities and level from what exists in Home Assistant right now."""
    c = app.cfg
    ents = lambda k: [e for e in (c.get(k) if isinstance(c.get(k), list) else [c.get(k)]) if e]
    has = lambda k: any(_exists(app, e) for e in ents(k))
    zones = [z for z in app.zones if _exists(app, z["climate"])]
    valve = [z for z in zones if app.get_state(z["climate"], attribute="hvac_action") is not None]
    caps = {
        "zones": len(zones),
        "valves": len(valve),
        "outdoor": has("t_out") or has("t_out_fallback"),
        "weather_forecast": bool(app.get_state(c.get("weather_forecast"), attribute="forecast")) if c.get("weather_forecast") else False,
        "hp_electric": has("hp_power"),
        "hp_thermal": has("hp_capacity_kw"),
        "hp_internal": has("hp_outlet") and has("hp_compressor"),
        "supply_control": has("supply_setpoint"),
        "dhw": has("dhw_tank") or has("dhw_derivative") or has("dhw"),
        "attic": has("t_attic"),
        "ventilation": has("ventilation"),
        "solar": has("solar_gain"),
        "internal": has("internal_gains"),
        "price_forecast": bool(app.get_state(c.get("price"), attribute="forecast")) if c.get("price") else False,
        "price": has("price") or has("price_fallback"),
        "master": has("master"),
        "battery": has("battery_soc") and bool(c.get("battery_capacity_kwh")),
        "ev": has("ev_plan") or has("ev_soc"),
    }
    need = {
        0: caps["zones"] >= 1 and caps["outdoor"],
        1: caps["hp_electric"] or caps["hp_thermal"],
        2: caps["zones"] >= 2 and caps["valves"] >= 2,
        3: caps["hp_thermal"] and caps["hp_internal"] and caps["supply_control"],
        4: caps["ventilation"] and caps["solar"] and caps["internal"] and caps["price_forecast"],
    }
    level = -1
    for lv in range(5):
        if need[lv]:
            level = lv
        else:
            break
    missing_next = []
    if level < 4:
        nxt = level + 1
        for role, key, lv, _ in ROLES:
            if lv == nxt and not has(key):
                missing_next.append(role)
        if nxt == 0 and caps["zones"] == 0:
            missing_next.append("minstens één thermostaat (climate)")
        if nxt == 2:
            if caps["zones"] < 2:
                missing_next.append("tweede kamer met thermostaat")
            if caps["valves"] < 2:
                missing_next.append("klepstand per kamer (hvac_action van de thermostaat)")
    entities = []
    for role, key, lv, crit in ROLES:
        if key == "t_attic" and getattr(app, "attic_outdoor", False):
            entities.append({"role": role, "entity": None, "status": "geen zolder (huis.yaml): dak naar buiten",
                             "level": lv, "critical": crit})
            continue
        for e in ents(key) or [None]:
            st = "niet ingesteld" if not e else ("ontbreekt" if not _exists(app, e) else
                                                  "ok" if _available(app, e) else "unavailable")
            entities.append({"role": role, "entity": e, "status": st, "level": lv, "critical": crit})
    for z in app.zones:
        st = "ontbreekt" if not _exists(app, z["climate"]) else ("ok" if _available(app, z["climate"]) else "unavailable")
        entities.append({"role": f"Thermostaat {z['name']}", "entity": z["climate"], "status": st, "level": 0, "critical": True})
    for r in getattr(app, "uncontrolled", []):
        st = "ontbreekt" if not _exists(app, r["sensor"]) else ("ok" if _available(app, r["sensor"]) else "unavailable")
        entities.append({"role": f"Ongestuurde kamer {r['name']}", "entity": r["sensor"], "status": st, "level": None,
                         "critical": False})
    return {"level": level, "caps": caps, "next": missing_next, "entities": entities,
            "level_text": LEVEL_TEXT, "level_gains": LEVEL_GAINS}


def _num(v):
    """Float value of a state, or None when it is missing, not numeric or not finite."""
    try:
        f = float(v)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _chk(out, key, status, title, detail="", advice=""):
    """Append one health check result.

    Args:
        out: List of checks.
        key: Identifier of the check.
        status: ``ok``, ``info``, ``warn`` or ``fail``.
        title: One-line result.
        detail: Measured facts behind the result.
        advice: What to do about it.
    """
    out.append({"id": key, "status": status, "title": title, "detail": detail, "advice": advice})


def checks(app, lv):
    """Health checks; status ok / info / warn / fail."""
    out = []
    c, st = app.cfg, app.st
    caps = lv["caps"]
    # 1. level
    if lv["level"] < 0:
        _chk(out, "level", "fail", "Te weinig sensoren voor een model",
             "Nodig: minstens één thermostaat (climate-entiteit) en een buitentemperatuur.",
             "Vul zones en t_out in apps.yaml in.")
    else:
        nxt = ", ".join(lv["next"]) if lv["next"] else ""
        _chk(out, "level", "info", f"Niveau {lv['level']}: {LEVEL_TEXT[lv['level']]}",
             f"Mogelijk: {LEVEL_GAINS[lv['level']]}." + (f" Voor niveau {lv['level'] + 1} ontbreekt: {nxt}." if nxt else ""))
    # 2. entities
    bad = [e for e in lv["entities"] if e["status"] in ("ontbreekt", "unavailable") and e["entity"]]
    crit = [e for e in bad if e["critical"]]
    if crit:
        _chk(out, "entities", "fail", "Belangrijke entiteiten ontbreken of zijn unavailable",
             "; ".join(f"{e['role']}: {e['entity']} ({e['status']})" for e in crit),
             "Controleer de entiteitnamen in apps.yaml of de integratie die ze levert.")
    elif bad:
        _chk(out, "entities", "warn", "Sommige entiteiten ontbreken of zijn unavailable",
             "; ".join(f"{e['role']}: {e['entity']} ({e['status']})" for e in bad),
             "Niet nodig voor het model, wel voor de functies die ze voeden.")
    else:
        _chk(out, "entities", "ok", "Alle ingestelde entiteiten zijn beschikbaar")
    # 3. data availability over the last week
    av = (app.week or {}).get("avail") or {}
    low = {k: v for k, v in av.items() if v is not None and v < 0.8}
    if low:
        _chk(out, "availability", "warn", "Gaten in de historie van de afgelopen week",
             ", ".join(f"{k} {v * 100:.0f}% beschikbaar" for k, v in low.items()),
             "Setpoints worden vastgehouden en korte gaten geïnterpoleerd; langere gaten maken de fit zwakker. "
             "Kijk of de integratie vaak herstart of uitvalt.")
    elif av:
        _chk(out, "availability", "ok", "Historie van de afgelopen week is compleet genoeg")
    # 4. history requests
    failed = (app.week or {}).get("failed") or []
    if failed:
        _chk(out, "history", "warn", "History-aanvragen mislukt", ", ".join(failed),
             "Meestal tijdelijk (direct na een herstart van HA). Blijft het, sluit dan snel veranderende sensoren "
             "niet uit van de recorder maar verlaag hun updatefrequentie.")
    # 5. tap-water signal sanity
    w = app.week or {}
    if caps["dhw"] and w.get("dhw_binary_frac") is not None and w.get("dhw_tank_frac") is not None:
        b, t = w["dhw_binary_frac"], w["dhw_tank_frac"]
        if b > 0.15 and b > 3 * max(t, 0.01):
            _chk(out, "dhw", "info", "Tapwater-signaal staat veel vaker aan dan de boiler opwarmt",
                 f"Binaire sensor {b * 100:.0f}% van de tijd aan, boiler stijgt {t * 100:.0f}% van de tijd.",
                 "De engine gebruikt daarom de boilertemperatuur. De binaire sensor betekent waarschijnlijk "
                 "'tapwater ingeschakeld' of 'bufferladen', niet 'nu tapwater maken'.")
    # 6. supply setpoint / wake-up
    if caps["supply_control"]:
        sp_state = app.get_state(c["supply_setpoint"])
        if sp_state == "unknown":
            _chk(out, "supply", "info", "Aanvoer-setpoint heeft nog geen waarde (unknown)",
                 "Normaal na een herstart: de integratie kent de waarde pas als de warmtepomp die meldt.",
                 "Schrijven werkt gewoon; de engine leest zolang de heating temperature als waarde.")
        elif sp_state == "unavailable":
            fails = st.get("wake_failures", 0)
            _chk(out, "supply", "fail" if fails >= 3 else "warn", "Aanvoer-setpoint is unavailable (integratie offline)",
                 f"{c['supply_setpoint']}; wakker maken {fails}× mislukt.",
                 "Verander de heating temperature één keer met de hand, of herstart de integratie.")
        else:
            _chk(out, "supply", "ok", "Aanvoer-setpoint is beschikbaar en kan geschreven worden")
    # 7. model fit
    fit = st.get("fit") or {}
    if not st.get("params"):
        _chk(out, "fit", "fail", "Nog geen gefit model", "", "De eerste fit draait bij de start en elke nacht om "
             f"{c['fit_time']}; er is minstens 3 dagen historie nodig.")
    else:
        qa = fit.get("val", {}).get("rmse_6h") or []
        q = [v for v in qa[:mc.NC] if v is not None]
        m6 = float(np.mean(q)) if q else None
        qu = [v for v in qa[mc.NC:] if v is not None]
        if m6 is not None:
            stt = "ok" if m6 < 0.5 else "warn" if m6 < 1.0 else "fail"
            fl = st.get("fit_last") or {}
            last_txt = ""
            if fl and fl.get("epoch") != fit.get("epoch"):
                last_txt = (f" Laatste poging {fl['time'].replace('T', ' ')} ({fl['reason']}): niet overgenomen, "
                            f"validatie {fl['val_new']:.2f} K tegen {fl['val_old']:.2f} K; een nieuw model moet minstens 5 % beter zijn"
                            + (f" (of 10 % in de gesloten lus: {fl['cl_new']:.3f} tegen {fl['cl_old']:.3f} K)" if fl.get("cl_new") and fl.get("cl_old") else "")
                            + ". Thermostaat-offsets en zonverhouding zijn wel bijgewerkt.")
            _chk(out, "fit_quality", stt, f"Validatiefout 6 uur vooruit: {m6:.2f} K",
                 f"Model van {fit.get('time', '').replace('T', ' ')} ({fit.get('reason', '')})." + last_txt,
                 "" if stt == "ok" else "Kijk bij de parameters tegen hun grens en bij structurele storingen per zone.")
            if qu:
                names = [r["name"] for r in getattr(app, "uncontrolled", [])]
                mu = float(np.mean(qu))
                _chk(out, "fit_uncontrolled", "ok" if mu < 0.8 else "warn",
                     f"Ongestuurde kamers, 6 uur vooruit: {mu:.2f} K",
                     ", ".join(f"{n} {v:.2f} K" for n, v in zip(names, qa[mc.NC:]) if v is not None) +
                     ". MPC stuurt hier niets; de voorspelling telt mee als warmte-uitwisseling met de buren.",
                     "" if mu < 0.8 else "Kijk in huis.yaml of de buren en de temperatuursensor kloppen.")
        pi = fit.get("plant_info") or {}
        if caps["hp_thermal"] and pi and pi.get("usable", 0) <= 30:
            _chk(out, "plant", "warn", "Warmtepompfit overgeslagen",
                 f"{pi.get('usable', 0)} van {pi.get('steps', 0)} kwartieren bruikbaar (warmte aan {pi.get('heat_on')}, "
                 f"zonder tapwater {pi.get('no_tapwater')}, aanvoer gemeten {pi.get('outlet_known')}, "
                 f"setpoint bekend {pi.get('supply_sp_known')}).",
                 "De laagste waarde wijst de sensor aan die het probleem is.")
        elif pi.get("usable"):
            _chk(out, "plant", "ok", f"Warmtepompfit op {pi['usable']} kwartieren",
                 f"COP mediaan {pi.get('cop_median', float('nan')):.1f}" if pi.get("cop_median") else "")
        if pi.get("emitter_used") is False and pi.get("emitter_cl_after") is None:
            _chk(out, "emitter", "info", "Afgifte per zone niet gefit",
                 f"R² {pi.get('emitter_r2', float('nan')):.2f}: met een buffervat lopen warmtepompvermogen en kleppen niet gelijk op.",
                 "Vul de radiatorvermogens (emitter, W/K) per zone in apps.yaml in.")
        if pi.get("h_model") and pi.get("h_target"):
            r = pi["h_model"] / pi["h_target"]
            if r < 0.75 or r > 1.33:
                _chk(out, "h_ratio", "warn", "Warmteverlies van het model wijkt af van de meting",
                     f"Model {pi['h_model']:.0f} W/K, doel {pi['h_target']:.0f} W/K.",
                     "Controleer h_reference en de envelope-waarden per zone, of er ontbreekt een warmtebron in het model.")
        # parameters at their bounds
        try:
            lo, hi = mc.bounds()
            th = mc.pack(app.p)
            names = [n for n, k, *_ in mc.PARAM_SPEC for _ in range(k)]
            at = sorted({names[i] for i in range(len(th)) if th[i] <= lo[i] + 0.02 * (hi[i] - lo[i]) or th[i] >= hi[i] - 0.02 * (hi[i] - lo[i])})
            if at:
                _chk(out, "bounds", "warn", "Parameters tegen hun grens", ", ".join(at),
                     "Het model wil iets wat de prior niet toestaat: vaak een verkeerde sensor of een ontbrekende "
                     "warmtebron/-put. Kijk in het RC-netwerk bij die parameter.")
        except Exception:
            pass
    # 7b. plan spends more than normal while normal is predicted too cold: model underestimates the heating
    lp = getattr(app, "last_plan", None)
    if lp:
        ep, eb = float(lp["opt"]["res"]["P"].sum()), float(lp["base"]["P"].sum())
        ub = mc.under_kh(lp["base"], lp["sp_base"])
        if eb > 0 and ep > 1.05 * eb and ub > 3:
            _chk(out, "underestimate", "warn", "Plan verbruikt meer dan normaal om comfort te halen",
                 f"Normaal zou volgens het model {ub:.1f} K·u te koud worden; het plan gebruikt {100 * (ep / eb - 1):.0f} % meer.",
                 "Meestal onderschat het model het afgiftevermogen. De nachtelijke fit ijkt dat in gesloten lus; "
                 "blijft het, vul dan de radiatorvermogens (emitter) per zone in.")
    pi2 = (st.get("fit") or {}).get("plant_info") or {}          # the model in use
    pil = (st.get("fit_last") or st.get("fit") or {}).get("plant_info") or {}   # latest measurement (sun, thermostats)
    if pi2.get("stooklijn_note"):
        _chk(out, "stooklijn", "info", "Stooklijn bijgesteld", pi2["stooklijn_note"] + ".",
             "Een positieve buitencoëfficiënt is fysisch onwaarschijnlijk; de fit gebruikt nu alleen het setpoint.")
    if pi2.get("emitter_cl_after") is not None and math.isfinite(pi2["emitter_cl_after"]) and math.isfinite(pi2.get("emitter_cl_before") or float("nan")):
        _chk(out, "emitter_cl", "ok" if pi2["emitter_cl_after"] < 0.6 else "warn",
             f"Afgifte per zone in gesloten lus geijkt: {pi2['emitter_cl_before']:.2f} → {pi2['emitter_cl_after']:.2f} K",
             "Radiatorvermogen (W/K): " + ", ".join(f"{z['name']} {u:.0f}" for z, u in zip(app.zones, pi2.get("UA", [])))
             + (f". Lekafgifte zonder warmtevraag: {100 * pi2['leak']:.0f} % van het vermogen zolang de warmtepomp levert"
                if pi2.get("leak") else ""))
    # 7d. tap water (boiler has priority over space heating)
    try:
        ds = app.dhw_stats()
    except Exception:
        ds = None
    if ds:
        days = max(1.0, len(app.week["grid"]) * 900 / 86400) if app.week is not None else 7.0
        share = float(np.mean(ds["profile"])) * 100
        sd = f"{ds['start_deficit']:.0f} K onder het setpoint" if ds["start_deficit"] is not None else "nog onbekend (minder dan 3 starts)"
        _chk(out, "dhw", "ok" if ds["n"] else "info",
             f"Tapwater: {ds['n'] / days:.1f} keer per dag, meestal {ds['run'] * 15} min, {share:.0f} % van de tijd",
             f"Herkend aan de stijgende boilertemperatuur of een aanvoer ver boven het verwarmingssetpoint. "
             f"De warmtepomp begint met laden bij een boiler {sd}. "
             + (f"Nu: {app.dhw_expect}." if getattr(app, "dhw_expect", None) else ""),
             "In die kwartieren rekent MPC met minder (of geen) verwarmingsvermogen, omdat de boiler voorgaat.")
    # 7c. sun on the windows versus the PV forecast
    sr = pil.get("sol_ratio")
    if sr:
        prof = sr["hourly"]
        pk = max(range(24), key=lambda h: prof[h])
        sf = getattr(app, "sun_factor", 1.0)
        _chk(out, "sol_ratio", "ok" if 0.6 <= sf <= 1.6 else "warn",
             f"Zon op de ramen per PV-watt: gemiddeld {sr['ratio']:.2f}, hoogst om {pk}:00 ({prof[pk]:.2f})",
             f"Op {sr['n']} kwartieren met PV. Nu meet de zonnewinst-sensor {sf:.2f}× de verwachting; MPC neemt die factor de komende uren mee.",
             "Wijkt de meting lang af, dan staan ramen en panelen anders op de zon dan de fit denkt; "
             "na een paar zonnige dagen corrigeert de nachtelijke fit dat.")
    # 8. tracking
    tr = st.get("track") or {}
    if tr.get("rmse_1h_mean") is not None and tr.get("rmse_1h_n", 0) >= 8:
        r1, r6 = tr["rmse_1h_mean"], tr.get("rmse_6h_mean")
        stt = "ok" if r1 < 0.3 and (r6 is None or r6 < 0.6) else "warn"
        _chk(out, "tracking", stt, f"Voorspelfout afgelopen 48 u: {r1:.2f} K (1 u)" + (f", {r6:.2f} K (6 u)" if r6 is not None else ""))
    # 9. persistent Kalman disturbance per zone
    now = time.time()
    ds = [r["d"] for t, r in st.get("ring", {}).items() if now - 86400 <= t <= now and r.get("d")]
    if len(ds) >= 24:
        mean = mc.nanmean0(mc.pad_rows(ds), axis=0)
        names = getattr(app, "room_names", [z["name"] for z in app.zones])
        big = [(names[i], mean[i]) for i in range(min(len(mean), len(names))) if np.isfinite(mean[i]) and abs(mean[i]) > 250]
        if big:
            _chk(out, "disturbance", "warn", "Structurele warmtestoring in een zone",
                 ", ".join(f"{n}: {v:+.0f} W gemiddeld over 24 u" for n, v in big),
                 "Positief: een warmtebron die het model mist (kachel, apparaten, zon). Negatief: een put "
                 "(open raam/deur, koude brug, verkeerde sensorplek).")
    # 10. forecasts
    if not caps["weather_forecast"]:
        _chk(out, "weather", "warn", "Geen uurlijkse weersverwachting",
             "De buitentemperatuur wordt voorspeld met het patroon van gisteren.",
             "Voeg de template-sensor uit configuration_mpc.yaml toe.")
    if not caps["price_forecast"]:
        _chk(out, "price", "info", "Geen prijsverwachting", "Het plan rekent met de huidige prijs.",
             "Koppel een sensor met een forecast-attribuut (bijv. HAEO) aan 'price'.")
    # 10a. graded trust
    tj = app.trust_json() if hasattr(app, "trust_json") else None
    if tj:
        held = [z for z in tj["zones"] if z["hold_until"]]
        part = [z for z in tj["zones"] if not z["hold_until"] and z["alpha"] < 0.95]
        names = {z["id"]: z["name"] for z in app.zones}
        if held:
            _chk(out, "trust", "warn", "Zone(s) tijdelijk op normaal (vangnet): " + ", ".join(names[z["id"]] for z in held),
                 "; ".join(f"{names[z['id']]}: {z['hold_reason']}" for z in held),
                 "De andere zones blijven onder MPC. Gebeurt het vaak in dezelfde zone, kijk dan naar de sensorplek of het radiatorvermogen.")
        if part or tj["g"] < 0.95:
            _chk(out, "trust_part", "info", f"MPC stuurt met beperkte invloed (model {round(tj['g'] * 100)} %)",
                 ", ".join(f"{names[z['id']]} {round(z['alpha'] * tj['g'] * 100)} % ({z['note']})" for z in part) or
                 f"validatiefout {tj['quality']:.2f} K",
                 "Hoe kleiner de voorspelfout, hoe verder MPC van je normale setpoints mag afwijken.")
        elif not held:
            _chk(out, "trust", "ok", "MPC heeft volledige invloed in alle zones")
    # 10b. goals, ventilation and blinds
    if lp and lp.get("criteria"):
        cr = lp["criteria"]
        ents = []
        for k, e in app.crit_cfg.items():
            if isinstance(e, str) and "." in e:
                ents += [e.format(id=z["id"]) for z in app.zones] if "{id}" in e else [e]
        miss = [e for e in ents if app.get_state(e) is None]
        if miss:
            _chk(out, "goals", "info", f"Doelen: profiel {cr['profile']}, {len(miss)} hulpentiteiten ontbreken",
                 ", ".join(miss[:6]) + (" …" if len(miss) > 6 else ""),
                 "Voeg het blok 'Doelen' uit configuration_mpc.yaml toe om profiel, luchtkwaliteit en nachtverlaging te kiezen.")
        else:
            _chk(out, "goals", "ok", f"Doelen: profiel {cr['profile']}, lucht {cr['air']}, comfortklasse {cr['cls']}"
                 + (f", nachtverlaging {str(cr['night_start'])[:5]}–{str(cr['night_end'])[:5]}" if cr["night"] else ""))
    if getattr(app, "fan_cfg", None):
        f = app.fan_cfg
        ff = st.get("fan_fit")
        if app.get_state(f["entity"]) is None:
            _chk(out, "fan", "fail", "Ventilator niet gevonden", f["entity"], "Controleer fan.entity in apps.yaml.")
        elif ff:
            _chk(out, "fan", "ok", f"Ventilatorcurve gefit: {ff['a']:.0f} + {ff['b']:.2f}·% m³/h",
                 f"R² {ff['r2']:.2f} op {ff['n']} kwartieren" + (" · MPC stuurt" if app.fan_active() and app.mode() == "active" else " · schaduw"))
        else:
            _chk(out, "fan", "info", "Ventilatorcurve nog niet gefit", "Er wordt gerekend met 1,89 m³/h per % (CVE, 189 m³/h bij 100 %).",
                 "De nachtelijke fit leert de curve zodra de ventilator een paar verschillende standen heeft gehad.")
        if f.get("co2") and not (lp or {}).get("ctx", {}).get("co2"):
            _chk(out, "co2", "warn", "CO2-sensor voor het planmodel geeft geen bruikbare waarde", f["co2"],
                 "Zonder CO2 plant MPC de ventilatie alleen op energie; de bewakers blijven werken.")
        sat = [e for e in f.get("co2_guard", []) if (lambda v: v is not None and v >= 1990)(_num(app.get_state(e)))]
        if sat:
            _chk(out, "co2_sat", "warn", "CO2-sensor zit tegen zijn meetbereik", ", ".join(sat),
                 "Een MH-Z19 staat vaak op 0–2000 ppm; zet hem op 5000 ppm of haal hem uit co2_guard.")
        if getattr(app, "fan_guard_reason", None):
            _chk(out, "fan_guard", "info", f"Ventilatie door bewaking vastgezet: {app.fan_guard_reason}")
    if getattr(app, "blind_cfg", None):
        b = app.blind_cfg
        if app.get_state(b["entity"]) is None:
            _chk(out, "blind", "fail", "Zonwering niet gevonden", b["entity"], "Controleer blinds.entity in apps.yaml.")
        else:
            _chk(out, "blind", "ok" if app.blind_active() else "info",
                 f"Zonwering {app.zones[app.blind_zone]['name']}: " + ("MPC stuurt" if app.blind_active() and app.mode() == "active" else "schaduw"),
                 f"'s Nachts dicht, overdag open; op een warme dag (> {b.get('shade_tout', 15):.0f} °C) kiest MPC overdag een stand, hoogstens eens per {b.get('min_move_minutes', 60)} min. Zonfactor dicht {b['fc_closed']:.2f}.",
                 "Zet de zonsopgang/-ondergang-automations uit wanneer je MPC de zonwering laat sturen." if app.blind_active() else "")
    # 10c. 7-day outlook inputs
    ol = getattr(app, "outlook", None)
    if ol:
        miss, fix = [], []
        if ol["T_o"].get("no_forecast_h"):
            miss.append(f"weer: {round(ol['T_o']['no_forecast_h'] / 24, 1)} dag zonder verwachting")
            wf = app.cfg.get("weather_forecast")
            daily = app.get_state(wf, attribute="daily") if wf else None
            if not daily:
                fix.append("neem het attribuut 'daily' uit configuration_mpc.yaml over in de weer-template")
            else:
                fix.append(f"de weersverwachting levert {len(daily)} dagen (dat is de grens van de weer-integratie, "
                           "niet van je configuratie); daarna rekent MPC met het gemiddelde van de laatste dag en een bredere band")
        if ol["pv"].get("no_solcast_h"):
            miss.append(f"zon: {round(ol['pv']['no_solcast_h'] / 24, 1)} dag zonder Solcast")
            off = [e for e in app.cfg.get("solcast_days", []) if not app.get_state(e, attribute="detailedForecast")]
            fix.append("zet in de Solcast-integratie aan: " + ", ".join(off) if off else
                       "Solcast levert niet verder vooruit; daarna rekent MPC met het gemiddelde dagprofiel")
        if miss:
            _chk(out, "outlook", "info", "7-daagse vooruitblik met bredere band", "; ".join(miss) + ".",
                 "; ".join(fix).capitalize() + ".")
        else:
            _chk(out, "outlook", "ok", "7-daagse vooruitblik: weer en zon voor alle dagen beschikbaar",
                 f"{ol['members']} varianten, {ol.get('seconds', 0)} s")
    # 10f. compressor starts (cycling)
    ci = getattr(app, "cycle_info", None)
    lp_ = getattr(app, "last_plan", None)
    if ci and ci.get("days"):
        avg7 = float(np.mean([d["starts"] for d in ci["days"]]))
        short = sum(d["short"] for d in ci["days"])
        cmp_txt = (f"Dagen met MPC gemiddeld {ci['mpc_avg']:.0f} starts ({ci['mpc_n']} d), zonder {ci['normal_avg']:.0f} ({ci['normal_n']} d). "
                   if ci.get("mpc_avg") is not None and ci.get("normal_avg") is not None else
                   "Nog geen hele dagen met én zonder MPC om te vergelijken. ")
        plan_txt = ""
        if lp_ and lp_.get("opt"):
            o = lp_["opt"]
            f = 86400 / (len(lp_["grid"]) * 900)
            plan_txt = f"Plan komende 36 u: {o['terms'].get('starts', 0) * f:.0f} warmteblokken per dag met MPC, normaal {o['base_terms'].get('starts', 0) * f:.0f}. "
        _chk(out, "cycles", "ok" if avg7 <= 24 and short <= 7 else "warn",
             f"Compressorstarts: {avg7:.0f} per dag (7 d), laatste 24 u {ci['last24']}",
             cmp_txt + plan_txt + f"Korte runs (< 10 min) in 7 dagen: {short}.",
             "Minder pendelen: verhoog 'Rust' (profiel Eigen) of kies Zuinig; MPC weegt elke start dan zwaarder. "
             "Tapwaterruns tellen mee als start." if avg7 > 24 or short > 7 else "")
    # 10e. boiler setpoint
    di = getattr(app, "dhw_info", None)
    if di:
        _chk(out, "dhw_sp", "ok" if di["writes"] else "info",
             f"Boilersetpoint: MPC adviseert {di['sp']:.0f} °C ({di['why']})" + (", MPC schrijft" if di["writes"] else ", alleen advies"),
             f"Nu ingesteld {di['current']:.0f} °C" if di.get("current") is not None else "",
             "" if di["writes"] else "Zet input_boolean.mpc_boiler_actief aan om MPC de boiler te laten sturen "
             "(en laat je eigen boiler-automation dan stoppen), of laat je automation sensor.mpc_dhw_setpoint gebruiken.")
    # 10d. price predictor
    pm = st.get("price_model") or {}
    if pm.get("error"):
        _chk(out, "price_model", "info", "Prijsvoorspeller nog niet gefit", pm["error"],
             f"Hij leert uit de historie van {app.price_cfg()['actual']} en {app.price_cfg()['wind']}; na een paar dagen lukt het.")
    elif pm.get("coef") is not None or pm.get("r2") is not None:
        _chk(out, "price_model", "ok" if pm["r2"] > pm["r2_hour_only"] else "info",
             f"Prijsvoorspeller: R² {pm['r2']:.2f} (alleen uurprofiel {pm['r2_hour_only']:.2f}) op {pm['n']} uur",
             f"10 km/u wind {pm['wind_eur_per_10kmh'] * 100:+.1f} ct, 1 kW zon {pm['sun_eur_per_kw'] * 100:+.1f} ct, "
             f"10 °C warmer {pm['temp_eur_per_10k'] * 100:+.1f} ct; spreiding ±{pm['sigma'] * 100:.1f} ct. "
             "Gebruikt na de gepubliceerde dagprijzen, in het MPC-plan en de 7-daagse vooruitblik.",
             "" if pm["r2"] > pm["r2_hour_only"] else "Wind, zon en temperatuur voegen nog weinig toe; meer historie helpt.")
    # 11. cycle duration
    cd = st.get("cycle_seconds")
    if cd is not None and cd > 30:
        _chk(out, "cycle", "warn", f"Kwartiercyclus duurt {cd:.0f} s",
             "Normaal enkele seconden; de nachtelijke fit mag langer duren.",
             "Kijk of history-aanvragen traag zijn (veel snel veranderende sensoren).")
    order = {"fail": 0, "warn": 1, "info": 2, "ok": 3}
    out.sort(key=lambda x: order[x["status"]])
    return out


def report(app, lv, chk):
    """Plain-text report to paste into an AI assistant or a forum post."""
    lines = ["# MPC diagnoserapport", f"Niveau: {lv['level']} ({LEVEL_TEXT.get(lv['level'], '-')})",
             "Capabilities: " + ", ".join(f"{k}={v}" for k, v in lv["caps"].items()), "", "## Controles"]
    for x in chk:
        lines.append(f"- [{x['status']}] {x['title']}" + (f": {x['detail']}" if x["detail"] else ""))
    lines += ["", "## Entiteiten"]
    for e in lv["entities"]:
        lines.append(f"- {e['role']}: {e['entity'] or '-'} ({e['status']})")
    fit = app.st.get("fit") or {}
    lines += ["", "## Model", f"Model van: {fit.get('time')} (laatste poging: {(app.st.get('fit_last') or {}).get('time')}, "
                                    f"{'overgenomen' if (app.st.get('fit_last') or {}).get('accepted') else 'niet overgenomen'})", f"Warmtepompfit: {fit.get('plant_info')}",
              f"Zones: {[z['id'] for z in app.zones]}, verdiepingen: {mc.NF}, buren: {mc.NEIGH}",
              "Parameters: " + ", ".join(f"{k}={np.round(v, 2).tolist()}" for k, v in app.p.items() if k in ("k_env", "Hm", "Hc", "H_slab", "K", "kI")),
              "Plant: " + ", ".join(f"{k}={v}" for k, v in app.plant.items())]
    return "\n".join(lines)
