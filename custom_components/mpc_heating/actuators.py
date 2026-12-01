"""Actuator writes for the HACS integration (fase 3) — STRICTLY gated by the marker switch.

``switch.mpc_heating_active`` ON means: this integration is in control (the AppDaemon app
then sits in shadow via its ``hacs_marker``). Only in that state may we write setpoints.
Marker off/unknown -> never write (pure shadow). This is the fallback protocol of
docs/HACS.md §1: the AppDaemon MPC remains the fallback option as long as the marker is off.
"""
import logging

from homeassistant.core import HomeAssistant

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

MARKER = "switch.mpc_heating_active"


async def async_apply_plan(hass: HomeAssistant, zones, plan_summary, cfg) -> bool:
    """Write the first plan step to the climate entities (and supply setpoint if configured).

    Returns True when writes were attempted (marker on). Never raises.
    """
    marker = hass.states.get(MARKER)
    if marker is None or marker.state != "on":
        return False
    sup = plan_summary.get("sup_now")
    for z, info in zip(zones, plan_summary.get("zones", {}).values()):
        sp = info.get("sp_now")
        if z.get("climate") and sp is not None:
            try:
                await hass.services.async_call(
                    "climate", "set_temperature",
                    {"entity_id": z["climate"], "temperature": sp}, blocking=True)
            except Exception as err:
                _LOGGER.warning("mpc_heating: setpoint %s -> %s mislukt: %r", z["climate"], sp, err)
    sup_ent = cfg.get("supply_setpoint")
    if sup_ent and sup is not None:
        try:
            await hass.services.async_call("number", "set_value",
                                           {"entity_id": sup_ent, "value": sup}, blocking=True)
        except Exception as err:
            _LOGGER.warning("mpc_heating: supply %s -> %s mislukt: %r", sup_ent, sup, err)
    return True
