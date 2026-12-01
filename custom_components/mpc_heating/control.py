"""Control decisions for the HACS integration (fase 3) — pure python, no HA imports.

Simplified ports of the AppDaemon engine's master-thermostat gate and DHW/boiler logic:
- gate_decision(): does the plan need enough heat in the next 30 min to run the heat pump?
  Hysteresis via the persisted ``prev`` ("on"/"off"/None).
- boiler_target(): price-band boiler setpoint with a comfort floor on a cold tank.

Both are gated at the caller (actuators.py) by switch.mpc_heating_active — never called
for writing while the marker is off.
"""


def gate_decision(need_w, prev=None, gate_on_w=400.0, gate_off_w=100.0):
    """Master thermostat gate: "on" when the plan needs >= gate_on_w in the next 30 min,
    "off" below gate_off_w, otherwise keep the previous state (hysteresis)."""
    if need_w >= gate_on_w:
        return "on"
    if need_w <= gate_off_w:
        return "off"
    return prev


def master_setpoint(gate, master_temp, house_avg, offset=0.8, lower_k=0.3):
    """Setpoint for the master thermostat given the gate decision.

    on:  clearly above max(master_temp, house_avg) + offset  -> heat pump runs
    off: 1 K under min(master_temp, house_avg)               -> heat pump stops
    """
    if gate == "on":
        return round(max(master_temp, house_avg) + offset, 2)
    if gate == "off":
        return round(min(master_temp, house_avg) - 1.0, 2)
    return None


def boiler_target(bands, price, tank_temp=None, comfort_floor_c=50.0, very_cheap=0.05,
                  price_ref=0.45, min_c=45.0, max_c=60.0):
    """DHW boiler setpoint from price bands + comfort floor.

    bands: [[share, temp_c], ...] with share = upper quantile of the (normalised) price at
    which that temperature applies, e.g. [[0.15, 60], [0.35, 55], ..., [1.01, 45]].
    price is normalised against [very_cheap, price_ref]; a tank below comfort_floor_c lifts
    the target to the floor. Result is clamped to [min_c, max_c].
    """
    norm = (price - very_cheap) / max(price_ref - very_cheap, 1e-6)
    norm = min(max(norm, 0.0), 1.0)
    target = None
    for share, temp in sorted(bands, key=lambda b: b[0]):
        if norm <= share:
            target = float(temp)
            break
    if target is None:
        target = float(bands[-1][1]) if bands else min_c
    if tank_temp is not None and tank_temp < comfort_floor_c:
        target = max(target, comfort_floor_c)
    return round(min(max(target, min_c), max_c), 1)
