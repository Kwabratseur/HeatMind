"""One full HeatMind cycle offline, the way coordinator._cycle runs it, collecting every problem.

The engine never raises (a failed plan becomes ``{"error": ...}``), publish/house-picture failures
are logged and swallowed, and a JSON file that cannot be written only shows as a debug line. That is
exactly how a broken install looks fine in tests and dead on the user's dashboard. So ``run`` looks
for all of those quiet failures and lists them in ``Result.problems``.
"""
import asyncio
import contextlib
import json
import logging
import math
import os
import time
import traceback

from . import stubs
from .houses import NOW

MARKER = "switch.mpc_heating_active"

os.environ.setdefault("TZ", "Europe/Amsterdam")
if hasattr(time, "tzset"):
    time.tzset()


@contextlib.contextmanager
def clock(now):
    """Freeze time.time() at ``now`` (the engine, plan grid, shower and presence code all use it)."""
    real = time.time
    state = {"t": float(now)}
    time.time = lambda: state["t"]
    try:
        yield state
    finally:
        time.time = real


class _Collect(logging.Handler):
    def __init__(self):
        super().__init__(logging.WARNING)
        self.records = []

    def emit(self, record):
        self.records.append(record)


def _safe(o):
    """The coordinator's NaN/Inf -> None conversion before json.dump."""
    if isinstance(o, float) and (o != o or o in (float("inf"), float("-inf"))):
        return None
    if isinstance(o, dict):
        return {k: _safe(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_safe(v) for v in o]
    return o


def _error_keys(v, path="plan", out=None):
    """Paths of every non-empty '*error*' value in a nested structure (diagnostics the engine
    tucks away instead of raising: network_error, extras.water.error, ...)."""
    out = [] if out is None else out
    if isinstance(v, dict):
        for k, x in v.items():
            if isinstance(k, str) and "error" in k.lower() and x not in (None, "", [], {}, False, 0):
                out.append(f"{path}.{k}={str(x)[:160]}")
            else:
                _error_keys(x, f"{path}.{k}", out)
    elif isinstance(v, (list, tuple)):
        for i, x in enumerate(v[:50]):
            _error_keys(x, f"{path}[{i}]", out)
    return out


def _nan_paths(v, path, out):
    if isinstance(v, float) and not math.isfinite(v):
        out.append(path)
    elif isinstance(v, dict):
        for k, x in v.items():
            _nan_paths(x, f"{path}.{k}", out)
    elif isinstance(v, (list, tuple)):
        for i, x in enumerate(v[:400]):
            _nan_paths(x, f"{path}[{i}]", out)
    return out


class Result:
    def __init__(self):
        self.problems = []      # human-readable, one per quiet failure
        self.plan = None
        self.wrote = None
        self.live = None
        self.mpc = None
        self.live_json = None
        self.model_json = None
        self.house_html = None
        self.calls = []         # (domain, service, data) the actuators made
        self.waiting = None     # entities the coordinator would still wait for during the startup grace
        self.warnings = []
        self.engine = None

    @property
    def ok(self):
        return not self.problems

    @property
    def level(self):
        return ((self.plan or {}).get("health") or {}).get("level")

    @property
    def health(self):
        return (self.plan or {}).get("health") or {}

    def writes_to(self, prefix=""):
        return [(d, s, x) for d, s, x in self.calls if str(x.get("entity_id", "")).startswith(prefix)]

    def __repr__(self):
        return f"<Result level={self.level} problems={self.problems}>"


def make_engine(prof, now=NOW, marker_on=False, outlook=True, fitted=False):
    """ShadowEngine on a fake hass for ``prof``; returns (engine, hass).

    ``outlook=False`` marks the hourly 7-day outlook as just computed, so a cycle skips it
    (it is ~80% of a cycle's time; the full-profile tests keep it on).
    ``fitted=True`` starts from a house past its first fit, so the MPC path runs instead of the
    'no fitted model yet' fallback (which only writes the normal setpoints)."""
    mods = stubs.install()
    table = prof.table(now)
    table[MARKER] = stubs.FakeState(MARKER, "on" if marker_on else "off")
    hass = stubs.FakeHass(table)
    entry = stubs.FakeEntry(prof.cfg)
    with clock(now):
        eng = mods.engine.ShadowEngine(hass, entry)
    if fitted:
        eng._track["fitted"] = True
    if not outlook:
        eng._act["outlook"] = {"skipped": "harness"}
        eng._act["outlook_t"] = now + 10 * 86400
    return eng, hass


def run(prof, now=NOW, marker_on=False, eng=None, hass=None, cycles=1, step_s=900, strict=True, outlook=True,
        fitted=False):
    """Run ``cycles`` full cycles (15 min apart) for profile ``prof``; returns the last Result.

    Pass ``eng``/``hass`` from ``make_engine`` to keep state across calls (restart, learning).
    ``strict``: warnings logged by the integration or the engine count as problems.
    """
    mods = stubs.install()
    from moprecont.house import build_house, effective_config, entities_ready, set_snapshot
    if eng is None:
        eng, hass = make_engine(prof, now, marker_on, outlook=outlook, fitted=fitted)
    else:
        hass.states.table[MARKER] = stubs.FakeState(MARKER, "on" if marker_on else "off")
    handler = _Collect()
    root = logging.getLogger()
    root.addHandler(handler)
    old_level = root.level
    root.setLevel(logging.WARNING)
    res = Result()
    res.engine = eng
    try:
        for k in range(cycles):
            t = now + k * step_s
            with clock(t):
                res = _one_cycle(mods, eng, hass, prof, marker_on, res, build_house, effective_config,
                                 entities_ready, set_snapshot)
    finally:
        root.removeHandler(handler)
        root.setLevel(old_level)
    res.warnings = [f"{r.name}: {r.getMessage()}" for r in handler.records]
    if strict:
        res.problems.extend(f"logged {w}" for w in res.warnings)
    return res


def _one_cycle(mods, eng, hass, prof, marker_on, prev, build_house, effective_config, entities_ready,
               set_snapshot):
    res = Result()
    res.engine = eng
    entry = eng.entry
    cfg = effective_config(entry)

    def step(name, fn):
        try:
            return fn()
        except Exception as err:
            res.problems.append(f"{name} raised {err!r}\n{traceback.format_exc(limit=4)}")
            return None

    snap = {s.entity_id: s for s in hass.states.async_all()}
    eng.set_states(snap)
    set_snapshot(snap)
    ready, missing = entities_ready(cfg, build_house(cfg), snap)
    res.waiting = None if ready else missing

    res.plan = step("engine.run_cycle", eng.run_cycle) or {}
    if res.plan.get("error"):
        res.problems.append(f"plan error: {res.plan['error']}")
    res.problems.extend(f"quiet error {p}" for p in _error_keys(
        {k: v for k, v in res.plan.items() if k != "error"}))

    n_calls = len(hass.services.calls)
    res.wrote = step("actuators.async_apply_plan", lambda: asyncio.run(mods.actuators.async_apply_plan(
        hass, entry, eng.house.get("zones", []), res.plan, cfg, act=eng._act))) or {}
    res.calls = hass.services.calls[n_calls:]
    if res.wrote.get("errors"):
        res.problems.append(f"actuator write errors: {res.wrote['errors']}")

    data = {"shadow": not marker_on, "zones": {}, "sensors": {}, "plan": res.plan, "wrote": res.wrote}
    res.live = step("engine.build_live", lambda: eng.build_live(marker_on, next_cycle_in_s=600))
    data["live"] = dict(res.live or {})
    hf = step("engine.live_heatflows", lambda: eng.live_heatflows(hass))
    if hf is not None:
        data["live"]["hf"] = hf
    house = build_house(cfg)
    measured = res.plan.get("measured") or {}
    sensor_of = {u["id"]: u.get("sensor") for u in house.get("uncontrolled", [])}
    data["layout"] = [{"id": r["id"], "name": r["name"], "floor": r["floor"], "controlled": r["controlled"],
                       "temp": measured.get(r["name"]), "entity": r.get("climate") or sensor_of.get(r["id"])}
                      for r in house.get("rooms", [])]

    res.mpc = step("publish.mpc_json_payload", lambda: mods.publish.mpc_json_payload(
        data, cfg, marker_on, params=eng._p, track=eng._track, ring=eng._act.get("past_ring"),
        events=eng._act.get("events")))
    res.live_json = step("publish.live_json_payload", lambda: mods.publish.live_json_payload(data, marker_on))
    from moprecont.publish import model_json_payload
    res.model_json = step("model_json_payload", lambda: model_json_payload(eng))
    for name, payload in (("mpc.json", res.mpc), ("live.json", res.live_json), ("model.json", res.model_json)):
        if payload is None:
            continue
        try:
            json.dumps(_safe(payload), allow_nan=False)
        except Exception as err:   # the coordinator only logs this at debug level: the file just goes stale
            res.problems.append(f"{name} is not JSON-serialisable: {err!r}")
    res.house_html = step("house_page.render_house_page", lambda: mods.house_page.render_house_page(
        hass, entry, data, states=eng._states))
    if res.house_html is not None and "<svg" not in res.house_html:
        res.problems.append("house picture rendered without an <svg>")
    # the status sensor's attributes go through HA's JSON encoder: must at least be plain data
    try:
        json.dumps(_safe(res.plan), default=_np_default)
    except Exception as err:
        res.problems.append(f"plan attributes are not serialisable: {err!r}")
    return res


def _np_default(o):
    """What Home Assistant's JSON encoder can handle beyond plain json: numpy scalars/arrays are
    not among them, so anything else fails the check above."""
    raise TypeError(f"{type(o).__name__} is not JSON serialisable")
