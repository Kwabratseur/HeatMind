"""Which optional devices are configured (light module: no Home Assistant imports)."""
from moprecont.house import effective_config


def ev_configured(entry):
    """HeatMind steers the car's charging when the EV device has a charger-current entity."""
    ex = effective_config(entry).get("extras") or {}
    return bool((ex.get("ev") or {}).get("current"))
