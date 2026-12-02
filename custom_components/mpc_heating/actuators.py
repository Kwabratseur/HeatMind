"""Actuator writes for the HACS integration (fase 3) — STRICTLY gated by the marker switch.

``switch.mpc_heating_active`` ON means: this integration is in control (the AppDaemon app
then sits in shadow via its ``hacs_marker``). Only in that state may we write:
- per-zone climate setpoints + supply setpoint (the plan's first step)
- the master thermostat gate (control.gate_decision / master_setpoint)
- the DHW boiler setpoint (control.boiler_target, price bands + comfort floor)

Marker off/unknown -> never write (pure shadow). This is the fallback protocol of
docs/HACS.md §1: the AppDaemon MPC remains the fallback option as long as the marker is off.
EV charging is exposed as plan data only for now (no charger writes yet).
"""
import logging
import time

from homeassistant.core import HomeAssistant

from . import control
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

MARKER = "switch.mpc_heating_active"
_gate_state = {}   # entry_id -> "on"/"off" (hysteresis of the master gate)


def _num(state):
    try:
        return float(state.state)
    except (TypeError, ValueError, AttributeError):
        return None


async def _set_temperature(hass, entity, value):
    await hass.services.async_call("climate", "set_temperature",
                                    {"entity_id": entity, "temperature": value}, blocking=True)


async def async_apply_plan(hass: HomeAssistant, entry, zones, plan_summary, cfg, act=None) -> dict:
    """Write the first plan step (zones, supply, master gate, boiler) — only when marker on.

    ``act`` is the engine's persisted actuator state (overrides, master write quota, last writes);
    when given, zone overrides are honoured (the zone keeps its manual setpoint) and master writes
    respect the daily quota + manual-override hold (control.master_write_decision, AppDaemon parity).

    Returns {"wrote": bool, "gate": ..., "boiler": ...}. Never raises.
    """
    marker = hass.states.get(MARKER)
    if marker is None or marker.state != "on":
        return {"wrote": False, "reason": "marker off (shadow)"}
    if plan_summary.get("fallback"):
        return {"wrote": False, "reason": f"fallback: {plan_summary['fallback']}"}
    if plan_summary.get("error"):
        return {"wrote": False, "reason": f"plan error: {plan_summary['error']}"}
    out = {"wrote": True}
    try:
        extras = plan_summary.get("extras") or {}
        cooling = extras.get("cooling") or {}
        # in an active cooling branch the valve setpoints replace the heating plan setpoints
        cool_sps = cooling.get("setpoints") or {} if cooling.get("active") else {}
        plan_zones = plan_summary.get("zones") or {}
        for z, info in zip(zones, plan_zones.values()):
            sp = cool_sps.get(z.get("id"), (info or {}).get("sp_now"))
            if z.get("climate") and sp is not None:
                if act is not None and (info or {}).get("override"):
                    continue                      # manual override active: leave the zone alone
                await _set_temperature(hass, z["climate"], sp)
                if act is not None:
                    act.setdefault("zone_last_written", {})[z["climate"]] = [float(sp), time.time()]
        # cooling: hvac mode on the heat pump + cooling supply setpoint
        if cooling.get("active"):
            ccfg = (cfg.get("extras") or {}).get("cooling") or {}
            clim = ccfg.get("climate")
            if clim and cooling.get("hvac") in ("cool", "off", "heat"):
                await hass.services.async_call("climate", "set_hvac_mode",
                                               {"entity_id": clim, "hvac_mode": cooling["hvac"]},
                                               blocking=True)
            wm = ccfg.get("work_mode")
            target = {"heat": ccfg.get("work_heat"), "cool": ccfg.get("work_cool"),
                      "off": ccfg.get("work_off")}.get(cooling.get("hvac"))
            if wm and target:
                await hass.services.async_call("select", "select_option",
                                               {"entity_id": wm, "option": target}, blocking=True)
            if cooling.get("running") and ccfg.get("setpoint") and cooling.get("supply") is not None:
                await hass.services.async_call("number", "set_value",
                                               {"entity_id": ccfg["setpoint"], "value": cooling["supply"]},
                                               blocking=True)
            out["cooling"] = {k: cooling.get(k) for k in ("hvac", "running", "supply", "blocked")}
        # fan (write only on a real change >= 3 %)
        fex = extras.get("fan") or {}
        fcfg = (cfg.get("extras") or {}).get("fan") or {}
        if fex.get("level") is not None and fex.get("toggle_on", True) and fcfg.get("entity"):
            cur = fex.get("current")
            if cur is None or abs(float(cur) - float(fex["level"])) >= 3:
                await hass.services.async_call("fan", "set_percentage",
                                               {"entity_id": fcfg["entity"], "percentage": int(round(float(fex["level"])))},
                                               blocking=True)
                out["fan"] = fex["level"]
        # blinds (fixed night/day transitions at once, free moves throttled in the decision)
        bex = extras.get("blinds") or {}
        bcfg = (cfg.get("extras") or {}).get("blinds") or {}
        if bex.get("position") is not None and bex.get("reason") != "handmatig bediend" and bcfg.get("entity"):
            cur = bex.get("current")
            if cur is None or abs(float(cur) - float(bex["position"])) >= 5:
                await hass.services.async_call("cover", "set_cover_position",
                                               {"entity_id": bcfg["entity"], "position": int(round(float(bex["position"])))},
                                               blocking=True)
                out["blinds"] = bex["position"]
        sup_ent = cfg.get("supply_setpoint")
        sup = plan_summary.get("sup_now")
        if sup_ent and sup is not None:
            await hass.services.async_call("number", "set_value",
                                           {"entity_id": sup_ent, "value": sup}, blocking=True)

        # master thermostat gate
        master = cfg.get("master")
        if master:
            mst = hass.states.get(master)
            master_temp = _num(mst) or (mst.attributes.get("current_temperature") if mst else 20.0)
            meas = (plan_summary.get("measured") or {})
            ctrl_names = [z["name"] for z in zones]
            house_avg = sum(meas.get(n, 20.0) for n in ctrl_names) / max(len(ctrl_names), 1)
            gate = control.gate_decision(plan_summary.get("need_w") or 0.0,
                                         prev=_gate_state.get(entry.entry_id),
                                         gate_on_w=float(cfg.get("gate_on_w", 400)),
                                         gate_off_w=float(cfg.get("gate_off_w", 100)))
            _gate_state[entry.entry_id] = gate
            sp = control.master_setpoint(gate, master_temp, house_avg,
                                         offset=float(cfg.get("master_offset", 0.8)))
            if sp is not None:
                if act is not None:
                    allowed, why = control.master_write_decision(
                        time.time(), act.setdefault("master_writes", {}),
                        quota=int(cfg.get("master_max_writes", 30)),
                        override_until_ts=float(act.get("master_override") or 0.0),
                        last_write_ts=float(act.get("master_last_write") or 0.0))
                    if not allowed:
                        out["gate"] = gate
                        out["gate_skipped"] = why
                    else:
                        await _set_temperature(hass, master, sp)
                        act["master_writes"]["n"] = int(act["master_writes"].get("n", 0)) + 1
                        act["master_last_write"] = time.time()
                        out["gate"] = gate
                else:
                    await _set_temperature(hass, master, sp)
                    out["gate"] = gate

        # DHW boiler: full price-rank plan + comfort floor + min_move throttle when configured
        # via extras.boiler, else the simple band fallback (control.boiler_target)
        bex2 = extras.get("boiler") or {}
        bcfg2 = (cfg.get("extras") or {}).get("boiler") or {}
        bent = bcfg2.get("entity") or (cfg.get("boiler") or {}).get("entity")
        if bent:
            if bex2 and bex2.get("allowed") and bex2.get("sp") is not None:
                target, why = bex2["sp"], bex2.get("reason")
            else:
                boiler = cfg.get("boiler") or {}
                tank = _num(hass.states.get(boiler.get("tank"))) if boiler.get("tank") else None
                target = control.boiler_target(boiler.get("bands") or [[1.01, boiler.get("min", 45.0)]],
                                               plan_summary.get("price") or 0.30, tank_temp=tank,
                                               comfort_floor_c=float(boiler.get("comfort_floor_c", 50.0)),
                                               very_cheap=float(boiler.get("very_cheap", 0.05)),
                                               min_c=float(boiler.get("min", 45.0)),
                                               max_c=float(boiler.get("max", 60.0)))
                why = "band fallback"
            await hass.services.async_call("number", "set_value",
                                           {"entity_id": bent, "value": target}, blocking=True)
            out["boiler"] = target
            out["boiler_reason"] = why
    except Exception as err:
        _LOGGER.warning("mpc_heating: actuator write failed: %r", err)
        out["error"] = repr(err)
    return out
