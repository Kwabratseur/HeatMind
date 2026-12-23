"""What is configured: optional devices and every entity in use (light module: no Home Assistant imports)."""
from moprecont.house import build_house, effective_config

DOMAINS = ("sensor", "binary_sensor", "input_boolean", "input_number", "input_select", "switch",
           "number", "climate", "weather", "device_tracker", "person", "fan", "cover")


def configured_entities(cfg: dict) -> list[str]:
    """All entity ids the integration is configured with (sensors, rooms, extras)."""
    def _is_entity(v):
        return isinstance(v, str) and "." in v and v.split(".")[0] in DOMAINS

    ids = set()
    for val in cfg.values():
        ids.update(v for v in (val if isinstance(val, list) else [val]) if _is_entity(v))
    house = build_house(cfg)
    for z in house["zones"]:
        ids.update(e for e in (z.get("climate"), z.get("sensor")) if e)
    ids.update(u["sensor"] for u in house["uncontrolled"] if u.get("sensor"))
    for block in (cfg.get("extras") or {}).values():
        if isinstance(block, dict):
            ids.update(v for v in block.values() if _is_entity(v))
    return sorted(ids)


def ev_configured(entry):
    """HeatMind steers the car's charging when the EV device has a charger-current entity."""
    ex = effective_config(entry).get("extras") or {}
    return bool((ex.get("ev") or {}).get("current"))


def export_cap_configured(entry):
    """The battery form has an export-limit entity (cap the export at negative prices)."""
    ex = effective_config(entry).get("extras") or {}
    return bool((ex.get("battery") or {}).get("export_limit"))
