"""The heating step of the settings as moprecont's source list and storage block (no Home Assistant imports)."""
from moprecont.sources import DHW_SOURCES as _DHW
from moprecont.sources import MODELS as SPACE_TYPE  # noqa: F401
from moprecont.sources import from_house as sources_from_house  # noqa: F401

DHW_SOURCES = list(_DHW)          # what makes the hot water: "same" as the rooms, or its own source


def storage_from_house(house: dict):
    """The water storage as moprecont's ``storage`` block (None without a volume)."""
    h = house or {}
    vol = h.get("storage_volume_l")
    if not vol:
        return None
    out = {"volume_l": float(vol), "kind": h.get("storage_kind") or "system"}
    if h.get("storage_sensor"):
        out["sensor"] = h["storage_sensor"]
    if h.get("collector_m2"):
        out["collector_m2"] = float(h["collector_m2"])
    return out
