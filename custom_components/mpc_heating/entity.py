"""Shared entity helpers: every entity of this integration belongs to the HeatMind device."""
from .const import DOMAIN


def device_info(entry):
    """DeviceInfo of the integration's device (same identifiers as __init__._link_entities_to_device),
    so all sensors, numbers, selects, switches and times show under Settings -> Devices -> HeatMind."""
    try:
        from homeassistant.helpers.device_registry import DeviceInfo
    except ImportError:      # offline test stubs
        DeviceInfo = dict
    return DeviceInfo(identifiers={(DOMAIN, entry.entry_id)}, name=entry.title or "HeatMind MPC",
                      manufacturer="Kwabratseur", model="Home Heating MPC")
