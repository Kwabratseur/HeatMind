"""Tests for the bad-input flag in mpc_engine.tracking: ring rows whose interval ran on dead
inputs (dead template platform / dead sensor) must be skipped, so one outage cannot poison the
trust window for 48 h and keep MPC on the safety net for a day. Plus the one-time migration that
distrusts rows written before the flag existed.

Run:  python3 tests/test_tracking_badrows.py   (needs numpy)
"""
import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ad = types.ModuleType("appdaemon")
plugs = types.ModuleType("appdaemon.plugins")
hassm = types.ModuleType("appdaemon.plugins.hass")
apim = types.ModuleType("appdaemon.plugins.hass.hassapi")


class _Hass:
    pass


apim.Hass = _Hass
ad.plugins = plugs
plugs.hass = hassm
hassm.hassapi = apim
for name, mod in (("appdaemon", ad), ("appdaemon.plugins", plugs),
                  ("appdaemon.plugins.hass", hassm), ("appdaemon.plugins.hass.hassapi", apim)):
    sys.modules.setdefault(name, mod)
yaml_stub = types.ModuleType("yaml")          # house_discovery imports it; unused in these tests
sys.modules.setdefault("yaml", yaml_stub)

import mpc_core as mc
import mpc_engine as me

NOW = 1_800_000_000


def ring_row(pred_err=0.2, bad=False, cold=None):
    """One ring row: pred1 a fixed error off T, a normal shortfall of ~1 K below sp_base,
    optionally a bad flag and (with ``cold``) a larger shortfall per controlled zone."""
    t = [20.0] * mc.NZ
    row = {"T": list(t),
           "pred1": [v + pred_err for v in t],
           "pred6": [v + pred_err for v in t],
           "sp_base": [21.0] * mc.NC + [None] * (mc.NZ - mc.NC),
           "sp_plan": [19.0] * mc.NZ,          # below base, applied -> counts for the cold check
           "applied": True, "sup_plan": 30.0, "sup_base": 45.0, "dhw": 0.0}
    if cold is not None:
        row["sp_base"] = [20.0 + cold] * mc.NC + [None] * (mc.NZ - mc.NC)
    if bad:
        row["bad"] = True
    return row


class FS:
    def __init__(self, ring):
        self.st = {"ring": ring}


def test_tracking_skips_bad_rows():
    ring = {int(NOW - 900): ring_row(0.2),                 # clean: error 0.2 K
            int(NOW - 1800): ring_row(9.0, bad=True)}      # outage garbage: error 9 K, flagged
    out = me.MPCEngine.tracking(FS(ring), NOW)
    assert out["rmse_1h_n"] == 1, out
    assert abs(out["rmse_1h"][0] - 0.2) < 0.01, out
    assert abs(out["rmse_1h_mean"] - 0.2) < 0.01, out
    assert out["rmse_6h_n"] == 1, out                     # the flagged row is skipped there too
    assert abs(out["rmse_6h"][0] - 0.2) < 0.01, out


def test_cold_check_skips_bad_rows():
    ring = {int(NOW - 900): ring_row(0.0, bad=True, cold=2.0),   # flagged: shortfall ignored
            int(NOW - 4500): ring_row(0.0, cold=1.5)}            # clean, within the 2 h window
    out = me.MPCEngine.tracking(FS(ring), NOW)
    expected = 1.5 - mc.THERMOSTAT_OFFSET
    assert abs(max(out["cold"]) - expected) < 0.01, out   # the 2.0 K shortfall of the bad row is gone


def test_migrate_ring_flags_old_rows_once():
    fs = FS({1: {"T": [20.0]}, 2: {"bad": False, "T": [20.0]}})
    me.MPCEngine._migrate_ring(fs)
    assert all(r.get("bad") for r in fs.st["ring"].values()), fs.st["ring"]
    assert fs.st["ring_trust_v2"] is True
    fs.st["ring"][3] = {"T": [20.0]}                       # a fresh row after the migration
    me.MPCEngine._migrate_ring(fs)                          # second call: no-op
    assert not fs.st["ring"][3].get("bad"), fs.st["ring"]
    assert all(fs.st["ring"][k].get("bad") for k in (1, 2)), fs.st["ring"]


if __name__ == "__main__":
    fns = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    failed = 0
    for fn in fns:
        try:
            fn()
            print(f"PASS {fn.__name__}")
        except AssertionError as err:
            failed += 1
            print(f"FAIL {fn.__name__}: {err}")
    print(f"{len(fns) - failed}/{len(fns)} geslaagd")
    sys.exit(1 if failed else 0)
