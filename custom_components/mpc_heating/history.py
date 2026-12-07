"""Recorder history for the HACS integration (fase 3).

The HA side (async_fetch_rows) pulls state rows from the recorder; the pure part
(series_from_rows / build_fit_data) turns rows into the DT-grid arrays mpc_core expects
for fitting (Tz, T_o, T_att, S, I, Qv, Qrad). Pure functions take plain rows
(ts_epoch, state, attributes) so the offline tests need no Home Assistant.
"""
import time

import numpy as np

from moprecont.core import mpc_core as mc

DT = mc.DT
MAX_AGE_S = 2 * 3600          # a sample older than this no longer counts for a grid point
FIT_MAX_AGE_S = 6 * 3600      # for fitting: climate entities only report on change (gaps up to ~8 h),
                              # so 2 h would leave too many NaN rows to form a 24 h fit segment


# the pure part (rows -> grid series) lives in moprecont.series; re-exported for the callers here
from moprecont.series import (  # noqa: E402,F401
    _sum_series, _to_float, build_fit_data, fit_grid, series_from_rows)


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


from moprecont.series import _stat_rows  # noqa: E402,F401


ATTR_DOMAINS = ("fan", "cover")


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
            # fan % and cover position live in attributes; for those domains HA's "significant
            # changes" are state changes only (on/off, open/closed), so every speed or position
            # step would be dropped. They change rarely, so fetch all their rows.
            attr_dom = [e for e in need_states if e.split(".", 1)[0] in ATTR_DOMAINS]
            rest = [e for e in need_states if e not in attr_dom]
            res = {}
            for ents, sig in ((rest, True), (attr_dom, False)):
                if ents:
                    res.update(get_significant_states(hass, s_dt, e_dt, entity_ids=ents,
                                                      include_start_time_state=True,
                                                      significant_changes_only=sig, no_attributes=False))
            for eid in need_states:
                out[eid] = [(st.last_updated.timestamp(), st.state, dict(st.attributes))
                            for st in (res.get(eid) or [])]
        return out

    return await get_instance(hass).async_add_executor_job(_fetch)
