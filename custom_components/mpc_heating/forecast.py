"""Forecast inputs for the HACS integration (fase 3) — pure python, no HA imports.

Turns entity attributes (weather forecast, price forecast, solcast) into per-step arrays on
the MPC grid, and builds the ``inp`` dict mc.optimise / mc.simulate expect. Falls back to
constants when an entity has no usable forecast, so a missing Solcast never breaks planning.
"""
import numpy as np

try:
    from .core import mpc_core as mc
except ImportError:  # offline tests
    import os
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "core"))
    import mpc_core as mc


def _series_from_points(points, grid, default):
    """points: [(epoch, value)] -> per-grid value (last point <= grid, else first/default)."""
    arr = np.full(len(grid), float(default), float)
    pts = sorted((p for p in points if p[1] is not None), key=lambda p: p[0])
    if not pts:
        return arr
    ts = np.array([p[0] for p in pts], float)
    vs = np.array([float(p[1]) for p in pts])
    idx = np.searchsorted(ts, grid, side="right") - 1
    ok = idx >= 0
    arr[ok] = vs[idx[ok]]
    return arr


def weather_to_t_out(attrs, grid):
    """HA weather entity attributes -> outdoor temperature per grid step."""
    fc = (attrs or {}).get("forecast") or []
    pts = []
    for f in fc:
        ts = f.get("datetime", f.get("start", f.get("time")))   # HA weather=datetime, EnergyZero=start, meter/shadow-price=time
        t = f.get("temperature")
        if ts is None or t is None:
            continue
        import datetime as _dt
        if isinstance(ts, _dt.datetime):
            ts = ts.timestamp()          # HA state-attributen leveren datetime-objecten
        elif isinstance(ts, str):
            ts = _dt.datetime.fromisoformat(ts).timestamp()
        pts.append((float(ts), float(t)))
    base = (attrs or {}).get("temperature")
    return _series_from_points(pts, grid, base if base is not None else 10.0)


def price_to_series(attrs, grid, default=0.30):
    """Price entity attributes -> price per grid step.

    Accepts a ``forecast`` list of {"start"/"datetime", "value"/"price"/"total"} (EnergyZero/
    template style) or a plain ``prices`` list of numbers; else the constant default.
    """
    attrs = attrs or {}
    pts = []
    fc = attrs.get("forecast")
    if isinstance(fc, list):
        for f in fc:
            if not isinstance(f, dict):
                continue
            ts = f.get("start", f.get("datetime", f.get("time")))   # o.a. meter_switchboard_power_balance_shadow_price gebruikt 'time'
            v = f.get("value", f.get("price", f.get("total")))
            if ts is None or v is None:
                continue
            import datetime as _dt
            if isinstance(ts, _dt.datetime):
                ts = ts.timestamp()          # HA state-attributen leveren datetime-objecten
            elif isinstance(ts, str):
                ts = _dt.datetime.fromisoformat(ts).timestamp()
            pts.append((float(ts), float(v)))
    if not pts and isinstance(attrs.get("prices"), list):
        base = float(grid[0]) if len(grid) else 0.0
        pts = [(base + i * 3600.0, float(v)) for i, v in enumerate(attrs["prices"]) if v is not None]
    return _series_from_points(pts, grid, default)


def solcast_to_solar(attrs, grid, default=0.0):
    """Solcast-style attributes (``forecast`` list with ``pv_estimate``/``watts``) -> W per step."""
    attrs = attrs or {}
    pts = []
    fc = attrs.get("forecast")
    if isinstance(fc, list):
        for f in fc:
            if not isinstance(f, dict):
                continue
            ts = f.get("period_start", f.get("start", f.get("datetime", f.get("time"))))
            v = f.get("pv_estimate", f.get("watts"))
            if ts is None or v is None:
                continue
            import datetime as _dt
            if isinstance(ts, _dt.datetime):
                ts = ts.timestamp()          # HA state-attributen leveren datetime-objecten
            elif isinstance(ts, str):
                ts = _dt.datetime.fromisoformat(ts).timestamp()
            pts.append((float(ts), float(v)))
    return _series_from_points(pts, grid, default)


def make_forecast_inputs(grid, t_out_series, price_series, solar_series,
                         internal=0.0, ventilation=0.0):
    """Per-step disturbance inputs for the optimiser (replaces the constant make_inputs)."""
    n = len(grid)
    return {"T_o": np.asarray(t_out_series, float)[:n] if len(t_out_series) >= n else np.full(n, float(t_out_series[0] if len(t_out_series) else 10.0)),
            "T_att": np.asarray(t_out_series, float)[:n] + 5.0 if len(t_out_series) >= n else np.full(n, 15.0),
            "S": np.asarray(solar_series, float)[:n] if len(solar_series) >= n else np.full(n, float(solar_series[0] if len(solar_series) else 0.0)),
            "I": np.full(n, float(internal)),
            "Qv": np.full(n, float(ventilation)),
            "Iz": np.zeros((n, mc.NZ)),
            "price": np.asarray(price_series, float)[:n] if len(price_series) >= n else np.full(n, 0.30)}
