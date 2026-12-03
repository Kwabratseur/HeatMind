"""Recorder history for the HACS integration (fase 3).

The HA side (async_fetch_rows) pulls state rows from the recorder; the pure part
(series_from_rows / build_fit_data) turns rows into the DT-grid arrays mpc_core expects
for fitting (Tz, T_o, T_att, S, I, Qv, Qrad). Pure functions take plain rows
(ts_epoch, state, attributes) so the offline tests need no Home Assistant.
"""
import time

import numpy as np

try:
    from .core import mpc_core as mc
except ImportError:  # offline tests
    import os
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "core"))
    import mpc_core as mc

DT = mc.DT
MAX_AGE_S = 2 * 3600          # a sample older than this no longer counts for a grid point
FIT_MAX_AGE_S = 6 * 3600      # for fitting: climate entities only report on change (gaps up to ~8 h),
                              # so 2 h would leave too many NaN rows to form a 24 h fit segment


def _to_float(v):
    try:
        f = float(v)
        return f if np.isfinite(f) else np.nan
    except (TypeError, ValueError):
        return np.nan


def series_from_rows(rows, grid, mapper=None, max_age=MAX_AGE_S):
    """One entity's rows -> values on the grid (last sample within max_age, else NaN)."""
    arr = np.full(len(grid), np.nan)
    rows = sorted(rows or [], key=lambda r: r[0])
    if not rows:
        return arr
    ts = np.array([r[0] for r in rows], float)
    vals = np.array([_to_float(mapper(r) if mapper else r[1]) for r in rows])
    idx = np.searchsorted(ts, grid, side="right") - 1
    ok = idx >= 0
    ok[ok] &= (grid[ok] - ts[idx[ok]]) <= max_age
    arr[ok] = vals[idx[ok]]
    return arr


def _sum_series(parts, n):
    """Sum of several sensor series (NaN where all are NaN)."""
    if not parts:
        return np.full(n, np.nan)
    A = np.vstack(parts)
    out = np.nansum(A, axis=0)
    out[np.all(np.isnan(A), axis=0)] = np.nan
    return out


def build_fit_data(rows_by_entity, grid, zones, uncontrolled, t_att_default=None):
    """Recorder rows -> fit dataset for mc.fit_building / segment_sim.

    zones: engine zones (climate entity); uncontrolled: {"sensor": ...}. Qrad is approximated
    from the valve state (heating/not) times a nominal emitter power; the Kalman disturbance
    absorbs the rest. Returns None when there is too little outdoor data.
    """
    def _t_out(r):
        v = _to_float(r[1])
        return v if -40.0 <= v <= 45.0 else np.nan   # sensor glitches out

    t_out = series_from_rows(rows_by_entity.get("t_out"), grid, mapper=_t_out, max_age=FIT_MAX_AGE_S)  # noqa: E501
    t_att = series_from_rows(rows_by_entity.get("t_att"), grid, max_age=FIT_MAX_AGE_S)
    if t_att_default is not None:
        t_att = np.where(np.isnan(t_att), t_att_default, t_att)
    def _cur_t(r):
        # climate glitches report current_temperature 0.0; anything outside 5..40 C is no reading
        v = (r[2] or {}).get("current_temperature")
        try:
            v = float(v)
        except (TypeError, ValueError):
            return np.nan
        return v if 5.0 <= v <= 40.0 else np.nan

    tz_cols = [series_from_rows(rows_by_entity.get(z["climate"]), grid,
                                mapper=_cur_t, max_age=FIT_MAX_AGE_S)
               for z in zones]
    tz_cols += [series_from_rows(rows_by_entity.get(u.get("sensor")), grid, max_age=FIT_MAX_AGE_S)
                for u in uncontrolled]
    if not tz_cols:
        return None
    tz = np.column_stack(tz_cols)
    valve = np.column_stack([
        series_from_rows(rows_by_entity.get(z["climate"]), grid,
                         mapper=lambda r: 1.0 if (r[2] or {}).get("hvac_action") == "heating"
                         else (0.0 if r[1] != "off" else np.nan),
                         max_age=FIT_MAX_AGE_S)
        for z in zones])
    qrad = np.zeros((len(grid), mc.NZ))
    n_c = min(len(zones), mc.NC)
    qrad[:, :n_c] = np.nan_to_num(valve) * 1500.0      # nominal emitter W while heating
    data = {"grid": grid, "Tz": tz, "T_o": t_out, "T_att": t_att,
            "S": series_from_rows(rows_by_entity.get("solar"), grid),
            "I": _sum_series([series_from_rows(rows_by_entity.get(k), grid)
                              for k in sorted(rows_by_entity) if k == "internal" or str(k).startswith("internal#")],
                             len(grid)),
            "Qv": series_from_rows(rows_by_entity.get("ventilation"), grid),
            "Qrad": qrad}
    for k in ("S", "I", "Qv"):
        if np.isnan(data[k]).all():
            data[k] = np.zeros(len(grid))
    if np.isnan(t_out).mean() > 0.5:
        return None
    return data


def fit_grid(end, days):
    """DT-aligned grid of interval starts for the fit window. The start is FLOORED to a DT
    boundary; filtering `grid % DT == 0` on an unaligned start yields an EMPTY grid, which
    surfaced live as 'too little data for a fit (0 segments of 24 h)' (v1.0.15)."""
    start = (int(end) - days * 86400) // DT * DT
    return np.arange(start, int(end), DT, dtype=float)


# ---------------------------------------------------------------- HA side
async def async_fetch_rows(hass, entity_ids, start, end):
    """Fetch state rows per entity from the recorder: {key: [(epoch, state, attributes)]}.

    Uses get_significant_states (one call, stable entity_ids-list API) with
    significant_changes_only=False so attribute updates of climate entities (the
    current_temperature we need) are included. Falls back per-entity to
    state_changes_during_period, whose 4th arg changed from entity_ids=[...] to a
    singular entity_id='...' in HA 2026.x (a positional list crashes with
    "'list' object has no attribute 'lower'"), picking the keyword by signature.
    """
    import inspect

    from homeassistant.components.recorder import get_instance
    from homeassistant.util import dt as dt_util

    ids = [e for e in entity_ids if e]
    s_dt = dt_util.utc_from_timestamp(start)
    e_dt = dt_util.utc_from_timestamp(end)

    def _fetch():
        out = {}
        try:
            from homeassistant.components.recorder.history import get_significant_states
            res = get_significant_states(hass, s_dt, e_dt, entity_ids=ids,
                                         include_start_time_state=True,
                                         significant_changes_only=False,
                                         no_attributes=False)
            for eid in ids:
                out[eid] = [(s.last_updated.timestamp(), s.state, dict(s.attributes))
                            for s in (res.get(eid) or [])]
            return out
        except Exception:
            from homeassistant.components.recorder.history import state_changes_during_period
            params = inspect.signature(state_changes_during_period).parameters
            for eid in ids:
                if "entity_ids" in params:
                    r = state_changes_during_period(hass, s_dt, e_dt, entity_ids=[eid])
                elif "entity_id" in params:
                    r = state_changes_during_period(hass, s_dt, e_dt, entity_id=eid)
                else:
                    r = state_changes_during_period(hass, s_dt, e_dt, [eid])
                out[eid] = [(s.last_updated.timestamp(), s.state, dict(s.attributes))
                            for s in (r.get(eid) or [])]
            return out

    return await get_instance(hass).async_add_executor_job(_fetch)


async def async_fetch_fit_data(hass, cfg, house, days=8):
    """Convenience: fetch all configured entities and build the fit dataset (or None)."""
    zones = house.get("zones", [])
    unc = house.get("uncontrolled", [])
    # solar: the measured window gain only (solar_gain). The optimiser's forecast S is not yet on
    # a matching basis (solcast_now has no forecast attribute on BJReplay Solcast), so the PV power
    # is deliberately NOT used here; the 7-day outlook release builds S from solcast_days.
    # internal gains: all configured sensors, summed in build_fit_data
    ig = cfg.get("internal_gains")
    internal = [ig] if isinstance(ig, str) else [e for e in (ig or []) if e]
    ids = {"t_out": cfg.get("t_out"), "solar": cfg.get("solar_gain"),
           "ventilation": cfg.get("ventilation")}
    for i, e in enumerate(internal):
        ids[f"internal#{i}"] = e
    for z in zones:
        ids[z["climate"]] = z["climate"]
    for u in unc:
        if u.get("sensor"):
            ids[u["sensor"]] = u["sensor"]
    t_att_ids = cfg.get("t_attic") or (cfg.get("house") or {}).get("attic") or []
    if isinstance(t_att_ids, str):
        t_att_ids = [t_att_ids]
    attic = t_att_ids[0] if t_att_ids else None
    if attic:
        ids["t_att"] = attic
    end = int(time.time())
    start = end - days * 86400
    rows = await async_fetch_rows(hass, list(ids.values()), start, end)
    # remap entity-id keys to logical keys
    logical = {v: k for k, v in ids.items()}
    rows_by_entity = {}
    for eid, rws in rows.items():
        key = logical.get(eid, eid)
        rows_by_entity[key] = rws
        rows_by_entity[eid] = rws
    grid = fit_grid(end, days)
    return build_fit_data(rows_by_entity, grid, zones, unc,
                          t_att_default=None if attic else (rows and 10.0))


def _stat_rows(points):
    """statistics_during_period rows -> (epoch, mean, {}) rows (start may be a float or a datetime)."""
    out = []
    for r in points or []:
        t = r.get("start")
        if hasattr(t, "timestamp"):
            t = t.timestamp()
        m = r.get("mean")
        if t is None or m is None:
            continue
        out.append((float(t), m, {}))
    return out


async def async_fetch_week_rows(hass, entity_ids, start, end):
    """Rows for the 8-day week dataset without loading raw high-frequency sensor states.

    Numeric sensors come from the recorder's 5-minute long-term statistics (mean), which HA keeps
    for ~10 days: a Tuya power sensor that reports every few seconds is a few thousand rows
    instead of hundreds of thousands of states (that query ran for many minutes and loaded the
    host). Everything else (climate attributes, fan %, cover position, binary sensors, numbers) and
    sensors without statistics come from states with significant_changes_only=True (climate
    attribute changes are significant in HA; sensor attribute noise is not).
    Returns {entity_id: [(epoch, state, attributes)]}.
    """
    from homeassistant.components.recorder import get_instance
    from homeassistant.util import dt as dt_util

    ids = sorted({e for e in entity_ids if e})
    sensors = [e for e in ids if e.startswith("sensor.")]
    s_dt = dt_util.utc_from_timestamp(start)
    e_dt = dt_util.utc_from_timestamp(end)

    def _fetch():
        out, need_states = {}, [e for e in ids if not e.startswith("sensor.")]
        try:
            from homeassistant.components.recorder.statistics import statistics_during_period
            stats = statistics_during_period(hass, s_dt, e_dt, set(sensors), "5minute", None, {"mean"})
            for eid in sensors:
                rows = _stat_rows(stats.get(eid))
                if rows:
                    out[eid] = rows
                else:
                    need_states.append(eid)        # no long-term statistics (no state_class)
        except Exception:
            need_states.extend(sensors)
        if need_states:
            from homeassistant.components.recorder.history import get_significant_states
            res = get_significant_states(hass, s_dt, e_dt, entity_ids=need_states,
                                         include_start_time_state=True,
                                         significant_changes_only=True, no_attributes=False)
            for eid in need_states:
                out[eid] = [(st.last_updated.timestamp(), st.state, dict(st.attributes))
                            for st in (res.get(eid) or [])]
        return out

    return await get_instance(hass).async_add_executor_job(_fetch)
