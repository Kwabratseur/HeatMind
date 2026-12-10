"""Repair issues (repairs.py): a configured input entity that has no state anymore (renamed or
deleted outside HeatMind, issue #99) must raise a 'configured_entity_missing' repair after the
hold time, for ANY configured entity — and clear by itself when the entity is back.

Run:  python3 tests/test_hacs_repairs.py
"""
import importlib.util
import os

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

spec = importlib.util.spec_from_file_location(
    "mpc_heating_repairs", os.path.join(ROOT, "custom_components", "mpc_heating", "repairs.py"))
r = importlib.util.module_from_spec(spec)
spec.loader.exec_module(r)

T0 = 1_800_000_000.0


def test_vanished_configured_entity_raises_repair_after_hold():
    tr = r.RepairTracker(None, "entry1")
    assert tr.decide([], None, now=T0, missing=["sensor.price_gone"]) == {}, "not yet after HOLD_S"
    want = tr.decide([], None, now=T0 + r.HOLD_S, missing=["sensor.price_gone"])
    assert want == {"configured_entity_missing": {"entities": "sensor.price_gone"}}, want


def test_any_configured_entity_is_covered():
    tr = r.RepairTracker(None, "entry1")
    missing = ["sensor.price_gone", "sensor.outdoor", "climate.living", "sensor.hp_power"]
    tr.decide([], None, now=T0, missing=missing)
    want = tr.decide([], None, now=T0 + r.HOLD_S + 1, missing=missing)
    assert want["configured_entity_missing"]["entities"] == ", ".join(sorted(missing)), want


def test_repair_clears_when_entities_are_back():
    tr = r.RepairTracker(None, "entry1")
    tr.decide([], None, now=T0, missing=["sensor.price_gone"])
    assert "configured_entity_missing" in tr.decide([], None, now=T0 + r.HOLD_S, missing=["sensor.price_gone"])
    assert tr.decide([], None, now=T0 + 2 * r.HOLD_S, missing=[]) == {}, "must clear once the entity has a state again"


def test_existing_repairs_unaffected():
    tr = r.RepairTracker(None, "entry1")
    rows = [{"role": "Thermostaat Woonkamer", "entity": "climate.living", "status": "unavailable"}]
    assert tr.decide(rows, None, now=T0) == {}
    want = tr.decide(rows, None, now=T0 + r.HOLD_S)
    assert want == {"entity_unavailable": {"entities": "climate.living"}}, want


if __name__ == "__main__":
    test_vanished_configured_entity_raises_repair_after_hold()
    test_any_configured_entity_is_covered()
    test_repair_clears_when_entities_are_back()
    test_existing_repairs_unaffected()
    print("OK")
