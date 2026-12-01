"""Test for tools/export_config.py: it must turn the DEFAULTS of mpc_engine.py/mpc_price.py
into a parseable apps.yaml fragment with the mpc_engine, price_model and boiler blocks.
Run: python3 tests/test_export_config.py   (needs PyYAML)
"""
import os
import subprocess
import sys

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
TOOL = os.path.join(ROOT, "tools", "export_config.py")


def run_tool(*extra):
    r = subprocess.run([sys.executable, TOOL, *extra], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
    body = "\n".join(l for l in r.stdout.splitlines() if not l.startswith("#"))
    return yaml.safe_load(body)


def test_export_current_defaults():
    d = run_tool()
    assert set(d) >= {"mpc_engine", "price_model", "boiler"}
    zones = d["mpc_engine"]["zones"]
    assert zones and all("id" in z and "climate" in z for z in zones)
    assert d["mpc_engine"]["toggle"] == "input_boolean.mpc_active"
    assert "actual" in d["price_model"] and "entity" in d["boiler"]


def test_export_old_file_via_args():
    # a copy of the engine source somewhere else must work via --engine/--price
    import shutil
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        eng = os.path.join(td, "old_engine.py")
        shutil.copy(os.path.join(ROOT, "mpc_engine.py"), eng)
        d = run_tool("--engine", eng, "--price", os.path.join(ROOT, "mpc_price.py"))
        assert "mpc_engine" in d and d["mpc_engine"]["zones"]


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
