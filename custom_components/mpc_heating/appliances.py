"""Appliance learning (data-only port of mpc_appliances) — pure python.

Correlates heat-pump/house power swings with per-zone temperature movement to estimate
which appliance feeds which zone (W/K). Exposed as sensor attributes; accepting/linking
them to the model is a later step (same as the AppDaemon accept/reject flow).
"""
import numpy as np


def correlate_power_temp(power_w, temps, dt_s=900.0, min_samples=40):
    """power_w: (n,) W series; temps: (n, NZ) zone temps. Returns per-zone estimated gain (W/K)
    and correlation, from regressing dT/dt on dP/dt (both smoothed). None when too little data."""
    p = np.asarray(power_w, float)
    t = np.asarray(temps, float)
    if p.ndim != 1 or t.ndim != 2 or len(p) != len(t) or len(p) < min_samples:
        return None
    dp = np.gradient(p)
    out = []
    for z in range(t.shape[1]):
        if np.isnan(t[:, z]).any():
            out.append({"gain_w_per_k": None, "corr": None})
            continue
        dtdt = np.gradient(t[:, z]) / (dt_s / 3600.0)     # K/h
        dpdt = dp / (dt_s / 3600.0)                        # W/h
        mask = np.isfinite(dtdt) & np.isfinite(dpdt)
        if mask.sum() < min_samples:
            out.append({"gain_w_per_k": None, "corr": None})
            continue
        A = dpdt[mask]
        b = dtdt[mask]
        var = float(np.var(A))
        gain = float(np.cov(A, b)[0, 1] / var) if var > 1e-9 else None   # K/h per W/h ~ K/W
        corr = float(np.corrcoef(A, b)[0, 1]) if var > 1e-9 else None
        # gain in W/K = 1/gain if positive relationship
        out.append({"gain_w_per_k": (1.0 / gain) if gain and gain > 0 else None,
                    "corr": corr})
    return out
