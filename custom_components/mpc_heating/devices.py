"""Which optional devices are configured (light module: no Home Assistant imports)."""
from moprecont.house import effective_config


def ev_configured(entry):
    """HeatMind steers the car's charging when the EV device has a charger-current entity."""
    ex = effective_config(entry).get("extras") or {}
    return bool((ex.get("ev") or {}).get("current"))


def export_cap_configured(entry):
    """The battery form has an export-limit entity (cap the export at negative prices)."""
    ex = effective_config(entry).get("extras") or {}
    return bool((ex.get("battery") or {}).get("export_limit"))
