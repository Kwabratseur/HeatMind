"""Drop-one matrix: start from the full house (L4+, past its first fit, in control) and break one
entity at a time in every way entities break in real installs (see harness.houses.MODES).

For each case the whole cycle must stay clean (no error, no warning, valid JSON, house picture),
and:
  - the level is what the missing piece allows (LEVEL_WITHOUT below: the spec, written by hand);
  - the health page names the broken entity with the right status;
  - nothing is written to an entity that does not exist or is unavailable;
  - every write stays inside the entity's own min/max;
  - a room whose thermostat gives no reading is not written at all.

Run:  python3 tests/test_harness_matrix.py   (needs numpy and moprecont; ~1-2 min, uses all cores)
"""
import os
import sys
from multiprocessing import Pool

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from harness import houses, pipeline  # noqa: E402

BASE = "L4+"

# level when the entity is gone (absent, renamed, never configured). Not listed: stays 4 because
# something else covers it (outdoor -> reserve sensor, electric power -> thermal power, one of
# three thermostats, ventilation -> its own sensor), or it is an extra outside the ladder.
LEVEL_WITHOUT = {
    "sensor.stroomprijs": 3,          # price forecast is a level-4 input
    "sensor.ventilatie_debiet": 3, "sensor.solcast_nu": 3, "sensor.interne_winst": 3,
    "sensor.wp_thermisch": 2, "sensor.wp_aanvoer": 2,   # compressor frequency: optional (power says when it runs)
    "number.wp_aanvoer_setpoint": 2,
}
# never configured: the fan entity then stands in as the ventilation source (health.detect)
LEVEL_UNCONFIGURED = {"sensor.ventilatie_debiet": 4}
# level when the entity exists but lost its attributes (unavailable, unknown, attributes gone)
LEVEL_WITHOUT_ATTRS = {"sensor.stroomprijs": 3}

GONE = ("absent", "renamed", "unconfigured")
NO_ATTRS = ("unavailable", "unknown", "no_attributes")
STATUS = {"absent": "ontbreekt", "renamed": "ontbreekt", "unavailable": "unavailable",
          "unknown": "unavailable"}
NUMERIC = ("sensor.", "number.", "input_number.")


def expected_level(entity, mode):
    if mode == "unconfigured" and entity in LEVEL_UNCONFIGURED:
        return LEVEL_UNCONFIGURED[entity]
    if mode in GONE:
        return LEVEL_WITHOUT.get(entity, 4)
    if mode in NO_ATTRS:
        return LEVEL_WITHOUT_ATTRS.get(entity, 4)
    return 4


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def check_case(arg):
    """One (entity, mode) case; returns a list of failures (empty = pass)."""
    entity, mode = arg
    q = houses.with_failure(houses.profile(BASE), entity, mode)
    # the startup modes also run the hourly outlook: it has its own fallbacks for missing inputs
    res = pipeline.run(q, marker_on=True, fitted=True, outlook=mode in ("absent", "unknown"))
    tag = f"{entity} {mode}"
    fails = [f"{tag}: {p}" for p in res.problems]
    want = expected_level(entity, mode)
    if res.level != want:
        fails.append(f"{tag}: level {res.level}, expected {want} (next: {res.health.get('next')})")
    status = {e["entity"]: e["status"] for e in res.health.get("entities") or []}
    if mode in STATUS and entity in status and status[entity] != STATUS[mode]:
        fails.append(f"{tag}: health status {status[entity]!r}, expected {STATUS[mode]!r}")
    if mode == "junk" and entity.startswith(NUMERIC) and entity in status and status[entity] != "geen getal":
        fails.append(f"{tag}: health status {status[entity]!r} for a text state, expected 'geen getal'")
    if mode == "unconfigured" and entity in status:
        fails.append(f"{tag}: still listed in health after removing it from the config")
    table = q.table()
    for domain, service, data in res.calls:
        ent = data.get("entity_id")
        st = table.get(ent)
        if st is None or st.state == "unavailable":
            fails.append(f"{tag}: wrote {domain}.{service} to {ent} which is "
                         f"{'missing' if st is None else 'unavailable'}")
            continue
        v = _num(data.get("temperature", data.get("value")))
        lo = _num(st.attributes.get("min_temp", st.attributes.get("min")))
        hi = _num(st.attributes.get("max_temp", st.attributes.get("max")))
        if v is not None and ((lo is not None and v < lo - 1e-9) or (hi is not None and v > hi + 1e-9)):
            fails.append(f"{tag}: wrote {v} to {ent} outside its range [{lo}, {hi}]")
    if entity.startswith("climate.") and entity != "climate.master" and mode in ("absent", "unavailable", "unknown",
                                                                               "no_attributes", "renamed"):
        if any(d.get("entity_id") == entity for _, _, d in res.calls):
            fails.append(f"{tag}: a room without a reading was still written")
    return fails


def cases():
    base = houses.profile(BASE)
    return [(e, m) for e in base.entities() for m in houses.MODES]


def run_matrix(processes=None):
    with Pool(processes or os.cpu_count() or 2) as pool:
        out = pool.map(check_case, cases())
    return [f for fs in out for f in fs]


def test_drop_one_matrix():
    fails = run_matrix()
    assert not fails, f"{len(fails)} failures:\n" + "\n".join(f[:400] for f in fails)


def test_writes_respect_entity_limits():
    """The thermostat's min_temp and the supply number's min clamp the plan (the clamp used to call
    _num() on a plain number, so it never applied and HA rejected the out-of-range write)."""
    p = houses.profile(BASE)
    p.states["number.wp_aanvoer_setpoint"] = ("35", {"min": 30, "max": 55})
    p.states["climate.slaapkamer"][1]["min_temp"] = 19.0
    res = pipeline.run(p, marker_on=True, fitted=True, outlook=False)
    assert res.ok, res.problems
    w = {d["entity_id"]: d.get("value", d.get("temperature")) for _, _, d in res.calls}
    assert w["number.wp_aanvoer_setpoint"] >= 30.0, w
    assert w["climate.slaapkamer"] >= 19.0, w


def test_master_without_reading_does_not_stop_the_other_writes():
    """A master thermostat that is unknown/unavailable after a restart used to raise TypeError in
    the actuator step, so the boiler (written after it) was never set either."""
    for mode in ("unknown", "no_attributes", "unavailable"):
        q = houses.with_failure(houses.profile(BASE), "climate.master", mode)
        res = pipeline.run(q, marker_on=True, fitted=True, outlook=False)
        assert res.ok, (mode, res.problems)
        assert res.writes_to("number.boiler_setpoint"), (mode, res.calls)


if __name__ == "__main__":
    for name, fn in sorted({k: v for k, v in globals().items() if k.startswith("test_")}.items()):
        fn()
        print(f"  ok {name}")
