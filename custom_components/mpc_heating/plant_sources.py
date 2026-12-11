"""House-step heat sources -> moprecont per-end-use source list (no Home Assistant imports)."""

# tap water source (moprecont 0.18 sources per end-use): same as space heating, or its own
DHW_SOURCES = ["same", "heat_pump", "electric", "gas_boiler", "district"]
# house heat_source -> moprecont source type for space heating
SPACE_TYPE = {"monoblock": "heat_pump", "split": "heat_pump", "ventilation_hp": "heat_pump",
              "gas_boiler": "gas_boiler", "electric_boiler": "electric", "district": "district"}


def sources_from_house(house: dict) -> list:
    """The house step's heat source + tap-water source as moprecont's per-end-use source list."""
    space = SPACE_TYPE.get((house or {}).get("heat_source") or "monoblock", "heat_pump")
    out = [{"use": "space", "type": space}]
    eta = (house or {}).get("boiler_eta")
    if eta and space in ("gas_boiler", "district"):
        out[0]["eta"] = float(eta)
    dhw = (house or {}).get("dhw_source") or "same"
    out.append({"use": "dhw", "type": space if dhw == "same" else dhw})
    if eta and out[1]["type"] in ("gas_boiler", "district"):
        out[1]["eta"] = float(eta)
    return out
