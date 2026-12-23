"""HA-version compat for history.async_fetch_rows.

Primary path: get_significant_states(hass, start, end, entity_ids=[...]) — one call. Fallback:
per-entity state_changes_during_period(entity_id='...'), the same on every supported version
(2025.1 and later); passing a list there crashes with "'list' object has no attribute 'lower'"
(seen live on fit_now).

Run:  python3 tests/test_hacs_history_compat.py   (needs numpy)
"""
import asyncio
import importlib
import os
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PKG = os.path.join(ROOT, "custom_components", "mpc_heating")


class FakeState:
    def __init__(self, ts, state):
        import datetime
        self.last_updated = datetime.datetime.fromtimestamp(ts, datetime.timezone.utc)
        self.state = state
        self.attributes = {"temperature": 20.0}


FAKE = types.ModuleType("fake_states")


def _import_history(variant):
    """variant: 'modern' (get_significant_states list API) or 'per_entity' (only
    state_changes_during_period, one entity at a time)."""
    tmp = tempfile.mkdtemp()
    stubs = {
        "homeassistant/__init__.py": "",
        "homeassistant/util/__init__.py": "",
        "homeassistant/util/dt.py": (
            "import datetime\n"
            "def utc_from_timestamp(ts): return datetime.datetime.fromtimestamp(ts, datetime.timezone.utc)\n"),
        "homeassistant/components/__init__.py": "",
        "homeassistant/components/recorder/__init__.py": (
            "class _Inst:\n"
            "    async def async_add_executor_job(self, fn): return fn()\n"
            "def get_instance(hass): return _Inst()\n"),
    }
    if variant == "modern":
        hist_mod = (
            "def get_significant_states(hass, start, end, entity_ids=None, **kw):\n"
            "    return {e: [__import__('sys').modules['fake_states'].S] for e in (entity_ids or [])}\n")
    else:
        hist_mod = (
            "def state_changes_during_period(hass, start, end, entity_id=None):\n"
            "    e = entity_id.lower()\n"   # HA 2026.x behaviour: str expected, list crashes
            "    return {e: [__import__('sys').modules['fake_states'].S]}\n")
    stubs["homeassistant/components/recorder/history.py"] = hist_mod
    for rel, content in stubs.items():
        path = os.path.join(tmp, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(content)
    for mod in [m for m in list(sys.modules) if m == "homeassistant" or m.startswith("homeassistant.")
                or m == "custom_components" or m.startswith("custom_components.")]:
        del sys.modules[mod]
    sys.path.insert(0, tmp)
    FAKE.S = FakeState(1700000000, "20.5")
    sys.modules["fake_states"] = FAKE
    cc = types.ModuleType("custom_components")
    cc.__path__ = [os.path.join(ROOT, "custom_components")]
    pkg = types.ModuleType("custom_components.mpc_heating")
    pkg.__path__ = [PKG]
    sys.modules["custom_components"] = cc
    sys.modules["custom_components.mpc_heating"] = pkg
    # keep tmp on sys.path: async_fetch_rows imports homeassistant lazily at call time
    return importlib.import_module("custom_components.mpc_heating.history")


class FakeHass:
    pass


def test_fetch_rows_modern_significant_states():
    hist = _import_history("modern")
    rows = asyncio.run(hist.async_fetch_rows(FakeHass(), ["sensor.t_out"], 1700000000, 1700003600))
    assert rows["sensor.t_out"][0][1] == "20.5", rows


def test_fetch_rows_per_entity_fallback():
    # live bug: positional [eid] on the 2026.x signature -> AttributeError 'list' has no 'lower'
    hist = _import_history("per_entity")
    rows = asyncio.run(hist.async_fetch_rows(FakeHass(), ["sensor.t_out"], 1700000000, 1700003600))
    assert rows["sensor.t_out"][0][1] == "20.5", rows


if __name__ == "__main__":
    for name, fn in sorted({k: v for k, v in globals().items() if k.startswith("test_")}.items()):
        fn()
        print(f"  ok {name}")
    print("test_hacs_history_compat: alle tests geslaagd")
