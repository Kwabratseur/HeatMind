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


async def async_apply_plan(hass: HomeAssistant, entry, zones, plan_summary, cfg) -> dict:
    """Write the first plan step (zones, supply, master gate, boiler) — only when marker on.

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
        for z, info in zip(zones, (plan_summary.get("zones") or {}).values()):
            sp = info.get("sp_now")
            if z.get("climate") and sp is not None:
                await _set_temperature(hass, z["climate"], sp)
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
                await _set_temperature(hass, master, sp)
            out["gate"] = gate

        # DHW boiler (price bands + comfort floor)
        boiler = cfg.get("boiler") or {}
        bent = boiler.get("entity")
        if bent:
            tank = _num(hass.states.get(boiler.get("tank"))) if boiler.get("tank") else None
            price = plan_summary.get("price") or 0.30
            target = control.boiler_target(boiler.get("bands") or [[1.01, boiler.get("min", 45.0)]],
                                           price, tank_temp=tank,
                                           comfort_floor_c=float(boiler.get("comfort_floor_c", 50.0)),
                                           very_cheap=float(boiler.get("very_cheap", 0.05)),
                                           min_c=float(boiler.get("min", 45.0)),
                                           max_c=float(boiler.get("max", 60.0)))
            await hass.services.async_call("number", "set_value",
                                           {"entity_id": bent, "value": target}, blocking=True)
            out["boiler"] = target
    except Exception as err:
        _LOGGER.warning("mpc_heating: actuator write failed: %r", err)
        out["error"] = repr(err)
    return out
