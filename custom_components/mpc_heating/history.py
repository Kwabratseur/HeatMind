"""Recorder history: state rows and 5-minute statistics as plain rows (epoch, state, attributes).
Turning rows into the grid the model needs is done by moprecont.series."""
# the pure part (rows -> grid series) lives in moprecont.series; re-exported for the callers here
from moprecont.series import (  # noqa: F401
    _sum_series, _to_float, build_fit_data, fit_grid, series_from_rows)


# ---------------------------------------------------------------- HA side
async def async_fetch_rows(hass, entity_ids, start, end):
    """Fetch state rows per entity from the recorder: {key: [(epoch, state, attributes)]}.

    Uses get_significant_states (one call, stable entity_ids-list API) with
    significant_changes_only=False so attribute updates of climate entities (the
    current_temperature we need) are included. When that query fails, the entities are read one
    by one with state_changes_during_period.
    """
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
            for eid in ids:
                r = state_changes_during_period(hass, s_dt, e_dt, entity_id=eid)
                out[eid] = [(s.last_updated.timestamp(), s.state, dict(s.attributes))
                            for s in (r.get(eid) or [])]
            return out

    return await get_instance(hass).async_add_executor_job(_fetch)


from moprecont.series import _stat_rows  # noqa: E402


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
