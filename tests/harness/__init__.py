"""Fixture harness: run HeatMind's whole cycle offline against a fake Home Assistant.

    from harness import houses, pipeline
    res = pipeline.run(houses.profile("L2"))
    assert res.ok, res.problems

``houses``   house profiles per capability level (L-1 .. L4+) with realistic entity states, and
             sensor failure modes (absent, unavailable, unknown, junk, renamed, ...).
``pipeline`` one full cycle the way the coordinator runs it: engine cycle, live snapshot,
             mpc.json / live.json payloads, the house picture, and the actuator writes against a
             fake service registry. Collects every error, warning and NaN it finds.

Home Assistant itself is not needed: ``stubs.install()`` provides the few modules the integration
imports, before the integration package is loaded.
"""
