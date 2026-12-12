"""Render de gegenereerde huis-pagina (doorsnede + Sankey) vanuit de config entry.

Gebruikt de gevendorede house_render-generator (stdlib-only) met to_house_yaml() als input,
plus een snapshot uit de live coordinator-data. Resultaat wordt weggeschreven als
www/house/house_gen.html; de heatmind-dashboard page-kaart laadt die dynamisch.
"""
import time

from moprecont.house import build_house, to_house_yaml
from .house_render import house_render_v2 as hrv2
from .house_render.build_overview import build_html

DEFAULT_INSTALLATIE = {
    "dak": "punt", "warmtebron": "warmtepomp", "warmtepomp": "tuin",
    "boilervat": True, "buffer": True, "ventilatie": "mechanisch",
    "pv": "bijgebouw", "batterij": "geen", "ev": False, "keukenafzuig": "centraal",
}

_ENT_MAP = {
    "ent_buiten": "t_out", "ent_prijs": "price", "ent_wp": "hp_power",
    "ent_hz": "hp_compressor", "ent_aanvoer": "hp_outlet", "ent_vent": "ventilation",
    "ent_zon": "solcast_now", "ent_ev": "ev_plan", "ent_pv": "pv",
    "ent_tank": "dhw_tank",
}


def _climate_heating(hass, ent, states=None):
    """True/False from the climate's hvac_action (the real heat demand), None when unknown."""
    if not ent:
        return None
    st = (states.get(ent) if states is not None else hass.states.get(ent))
    act = st.attributes.get("hvac_action") if st is not None else None
    if act in (None, "", "unknown"):
        return None
    return act == "heating"


def cv_flowing(hass, cfg, states=None):
    """True/False when a CV-flow entity is configured (on/off, or a flow rate > 0), else None."""
    ent = cfg.get("cv_flow")
    if not ent:
        return None
    st = (states.get(ent) if states is not None else hass.states.get(ent))
    if st is None or st.state in ("unavailable", "unknown", ""):
        return None
    if st.state in ("on", "off"):
        return st.state == "on"
    try:
        return float(st.state) > 0
    except (TypeError, ValueError):
        return None


def tank_entity(cfg):
    """DHW tank sensor: the boiler device block, else the configured DHW sensor."""
    ex = cfg.get("extras") if isinstance(cfg.get("extras"), dict) else {}
    b = ex.get("boiler") if isinstance(ex.get("boiler"), dict) else {}
    return b.get("tank") or cfg.get("dhw_tank") or None


def buffer_entity(cfg):
    """Buffer-tank sensor (extras "buffer_temp"); without one the buffer shows the supply temperature."""
    ex = cfg.get("extras") if isinstance(cfg.get("extras"), dict) else {}
    return (cfg.get("buffer_temp") or ex.get("buffer_temp") or (cfg.get("house") or {}).get("storage_sensor") or None)


def _num(hass, ent, states=None):
    if not ent:
        return None
    st = (states.get(ent) if states is not None else hass.states.get(ent))
    if st is None or st.state in ("unavailable", "unknown", ""):
        return None
    try:
        return float(st.state)
    except (TypeError, ValueError):
        return None


def build_snapshot(hass, cfg, data, states=None):
    plan = (data or {}).get("plan") or {}
    house = build_house(cfg)
    _bat = plan.get("battery") or {}
    id_of = {r["name"]: r["id"] for r in house.get("rooms", [])}
    measured = plan.get("measured") or {}
    zones = plan.get("zones") or {}
    T, sp = {}, {}
    for name, t in measured.items():
        if t is not None and name in id_of:
            T[id_of[name]] = round(float(t), 2)
    for name, z in zones.items():
        if name in id_of and z.get("sp_now") is not None:
            sp[id_of[name]] = round(float(z["sp_now"]), 2)
    t_out = _num(hass, cfg.get("t_out"), states)
    T["buiten"] = round(t_out, 1) if t_out is not None else 0.0
    live = (data or {}).get("live") or {}
    hf = live.get("hf") or {}
    clim = {r["name"]: r.get("climate") for r in house.get("rooms", [])}
    rad = {}
    for n, z in zones.items():
        if n not in id_of:
            continue
        h = _climate_heating(hass, clim.get(n), states)
        if h is None:       # no hvac_action: demand = setpoint above the room temperature
            h = bool(z.get("sp_now") is not None and measured.get(n) is not None
                     and float(z["sp_now"]) > float(measured[n]) + 0.1)
        rad[id_of[n]] = h
    battery = {"soc_pct": _bat.get("soc_pct"), "power_w": ((_bat.get("now") or {}).get("power_w") or 0),
               "backup": bool((_bat.get("backup") or {}).get("active"))} if _bat else None
    return {"battery": battery,
        "rad": rad, "hf_loss": hf.get("per_zone") or {},
        "tijd": time.strftime("%Y-%m-%d %H:%M"),
        "T": T, "sp": sp, "rh": {}, "co2": {},
        "buiten": T.get("buiten") if T.get("buiten") is not None else 0.0,
        "prijs": _num(hass, cfg.get("price"), states) or 0.0,
        "wp": {"W": _num(hass, cfg.get("hp_power"), states) or 0.0, "p": _num(hass, cfg.get("hp_power"), states) or 0.0,
               "hz": _num(hass, cfg.get("hp_compressor"), states) or 0.0,
               "tank": _num(hass, tank_entity(cfg), states),
               "outlet": _num(hass, cfg.get("hp_outlet"), states),
               "buffer": _num(hass, buffer_entity(cfg), states)},
        "pv": _num(hass, cfg.get("pv"), states) or 0,
        "ev": _num(hass, cfg.get("ev_plan"), states) or 0,
        "vent": _num(hass, cfg.get("ventilation"), states) or 0,
        "zon": {"W": _num(hass, cfg.get("solcast_now"), states) or 0},
        "hf": live.get("hf") or {},
        "cv_flow": cv_flowing(hass, cfg, states),
        "delta_t": None,
        "model_x": None,
    }


_SRC_LABEL = {"heat_pump": "heat pump", "gas_boiler": "gas boiler", "electric": "electric",
              "district": "district heating"}
_EMIT_LABEL = {"radiator": "radiator", "convector": "convector", "floor": "underfloor",
               "hvac_split": "airco split", "hvac_water": "fan coil"}


def _plant_from_config(cfg, huis, inst):
    """Draw what the config flow says is installed, not a fixed demo plant: tank, buffer, solar,
    battery, EV, ventilation, emitters and blinds per room, plus a summary card (inst['plant_rows'])."""
    from .plant_sources import sources_from_house
    hcfg = cfg.get("house") or {}
    ex = cfg.get("extras") or {}
    srcs = {s["use"]: s["type"] for s in sources_from_house(hcfg)}
    has_tank = bool(tank_entity(cfg) or (ex.get("boiler") or {}).get("entity") or (cfg.get("boiler") or {}).get("entity")
                    or srcs.get("dhw") == "heat_pump")
    inst["boilervat"] = has_tank
    st_kind = hcfg.get("storage_kind") if hcfg.get("storage_volume_l") else None
    inst["buffer"] = bool(buffer_entity(cfg)) or st_kind in ("buffer", "combi")
    pv = bool(cfg.get("pv") or cfg.get("solcast_now"))
    bat = float(cfg.get("battery_capacity_kwh") or 0) > 0
    inst["pv"] = ("bijgebouw" if bat else "dak") if pv else "geen"
    inst["batterij"] = "bijgebouw" if (pv and bat) else "geen"
    inst["ev"] = bool(ex.get("ev") or cfg.get("ev_plan"))
    inst["ventilatie"] = "mechanisch" if (ex.get("fan") or {}).get("entity") or cfg.get("ventilation") else "natuurlijk"
    rooms = {r.get("name"): r for r in cfg.get("rooms") or []}
    emit = {}
    nblind = 0
    for k in huis.get("kamers", []):
        r = rooms.get(k.get("naam")) or {}
        b = r.get("blinds") or r.get("zonwering")
        if b:
            k["blinds"] = [b] if isinstance(b, str) else list(b)
            nblind += 1
        if k.get("rol") == "controlled":
            for t in (r.get("emitter_types") or ["radiator"]):
                emit[t] = emit.get(t, 0) + 1
    # an old house-level blinds block without room covers: show it on its zone
    bl = ex.get("blinds") or {}
    if not nblind and bl.get("entity"):
        for k in huis.get("kamers", []):
            if k.get("id") == bl.get("zone") or k.get("naam") == bl.get("zone"):
                k["blinds"] = [bl["entity"]] if isinstance(bl["entity"], str) else list(bl["entity"])
                nblind = 1
    src_space = hcfg.get("heat_source") or "monoblock"
    space_lab = {"monoblock": "heat pump (monoblock)", "split": "heat pump (split)",
                 "ventilation_hp": "ventilation heat pump"}.get(src_space, _SRC_LABEL.get(srcs.get("space"), src_space))
    rows = [("heating", space_lab, True),
            ("hot water", _SRC_LABEL.get(srcs.get("dhw"), srcs.get("dhw") or "–") + (" + tank" if has_tank else ""), True),
            ("outdoor unit", "yes" if inst.get("buitendeel") else "no", bool(inst.get("buitendeel"))),
            ("heat storage", (f"{float(hcfg['storage_volume_l']):.0f} l {st_kind}" if st_kind else ("buffer sensor" if inst["buffer"] else "none"))
             + (f" + {float(hcfg['collector_m2']):.0f} m² collector" if hcfg.get("collector_m2") else ""), bool(st_kind or inst["buffer"])),
            ("emitters", ", ".join(f"{n}× {_EMIT_LABEL.get(t, t)}" for t, n in emit.items()) or "–", bool(emit)),
            ("cooling", "airco split" if emit.get("hvac_split") else ("heat pump" if (ex.get("cooling") or {}).get("climate") else "none"),
             bool(emit.get("hvac_split") or (ex.get("cooling") or {}).get("climate"))),
            ("ventilation", "mechanical (MPC)" if inst["ventilatie"] == "mechanisch" else "not configured", inst["ventilatie"] == "mechanisch"),
            ("blinds", f"{nblind} room(s)" if nblind else "none", bool(nblind)),
            ("solar / battery", ("solar" if pv else "no solar") + (f" + {float(cfg.get('battery_capacity_kwh')):.0f} kWh" if bat else ""), pv or bat),
            ("EV charging", "yes" if inst["ev"] else "no", inst["ev"])]
    inst["plant_rows"] = rows


def render_house_page(hass, entry, data, states=None):
    """Volledige gegenereerde huis-pagina (HTML) vanuit de config entry + live data.

    ``states`` is optioneel een StatesView (snapshot vanaf de event loop) voor als deze
    functie in een executor-thread draait."""

    cfg = dict(entry.data)
    cfg.update(entry.options or {})
    huis = to_house_yaml(cfg)
    for k in huis.get("kamers", []):
        if k.get("rol") == "controlled" and not k.get("klep") and k.get("climate"):
            k["klep"] = k["climate"]   # radiator-glow volgt de climate (state 'heat' = aan)
    passive = {r.get("name") for r in cfg.get("rooms") or [] if r.get("passive") and not r.get("controlled", True)}
    for k in huis.get("kamers", []):
        k["passief"] = k.get("naam") in passive          # radiator without thermostat
    inst = dict(DEFAULT_INSTALLATIE)
    for ent_key, cfg_key in _ENT_MAP.items():
        if cfg.get(cfg_key):
            inst[ent_key] = cfg[cfg_key]
    roof = ((cfg.get("house") or {}).get("roof") or (cfg.get("extras") or {}).get("roof") or "pitched")
    inst["dak"] = "plat" if roof == "flat" else "punt"
    hcfg = cfg.get("house") or {}
    src = hcfg.get("heat_source") or "monoblock"
    outdoor = bool(hcfg.get("outdoor_unit", True)) and src in ("monoblock", "split")
    inst["warmtebron"] = {"monoblock": "warmtepomp", "split": "split", "gas_boiler": "cv",
                          "electric_boiler": "elektrisch", "district": "stadsverwarming",
                          "ventilation_hp": "ventilatie_wp"}.get(src, "warmtepomp")
    inst["buitendeel"] = outdoor
    # an indoor box unless a monoblock stands outside on its own
    inst["warmtepomp"] = "tuin" if (src == "monoblock" and outdoor) else "zolder"
    plant_room = hcfg.get("plant_room") or cfg.get("plant_room")
    if plant_room:
        inst["plant_room"] = next((k["id"] for k in huis.get("kamers", []) if k.get("naam") == plant_room), None)
    for inst_key, cfg_key in (("rc_muren", "wall_rc"), ("rc_dak", "roof_rc"), ("rc_vloer", "floor_rc"),
                              ("u_ramen", "window_u")):
        if cfg.get(cfg_key):
            inst[inst_key] = float(cfg[cfg_key])             # label values from the control settings
    if tank_entity(cfg):
        inst["ent_tank"] = tank_entity(cfg)
    if buffer_entity(cfg):
        inst["ent_buffer"] = buffer_entity(cfg)
    _plant_from_config(cfg, huis, inst)
    snap = build_snapshot(hass, cfg, data, states)
    try:
        src = states if states is not None else hass.states
        ids = [s.entity_id for s in src.async_all()]
        hrv2.EXISTING.clear()
        hrv2.EXISTING.update(ids)
    except Exception:
        hrv2.EXISTING.clear()
    hrv2.SLOTS.clear()
    hrv2.ZONES.clear()
    svg = hrv2.doorsnede(huis, inst, snap)
    sankey = hrv2.sankey_data(snap)
    return build_html(svg, snap, sankey, "", list(hrv2.SLOTS), dict(hrv2.ZONES), list(hrv2.ZOOMS))
