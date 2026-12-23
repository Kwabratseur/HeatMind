"""Real Home Assistant tests (pytest-homeassistant-custom-component): the integration loaded by an
actual HA core, with the house profiles of tests/harness as entity states.

Run from the repository root:  python3 -m pytest tests/ha -q
(needs: pip install pytest-homeassistant-custom-component; moprecont as pinned in the manifest)
"""
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, "tests"))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(recorder_mock, enable_custom_integrations, hass, tmp_path):
    """A real recorder (HeatMind reads history from it) set up before hass, then our integration.
    Every test has its own folder for the files HeatMind writes."""
    hass.config.config_dir = str(tmp_path)
    yield

# pytest-homeassistant-custom-component brings its own `custom_components` package (its testing
# config) and that one is imported first: put this repository's folder in front of its search path
import custom_components  # noqa: E402

_OURS = os.path.join(ROOT, "custom_components")
if _OURS not in list(custom_components.__path__):
    custom_components.__path__ = [_OURS] + [p for p in custom_components.__path__ if p != _OURS]
