"""Incident timeline follow-up after each cycle (moprecont 1.7 incidents)."""
from __future__ import annotations

import logging
import time

_LOGGER = logging.getLogger(__name__)


async def async_followup(hass, engine, cfg, data):
    """Feed write failures and the battery rail into the incident timeline, notify incidents that
    stay open for an hour (persistent notification + the optional notify entity) and dismiss the
    notification when the incident ends."""
    try:
        wrote = data.get("wrote") or {}
        for step_name, err in (wrote.get("errors") or {}).items():
            engine.incident("write_failed", "write_error", {"step": step_name, "error": str(err)[:120]})
        if wrote.get("battery_disabled"):
            engine.incident("battery_disabled", "not_following")
        inc = (data.get("plan") or {}).get("incidents") or {}
        for i in inc.get("notify") or []:
            nid = f"heatmind_incident_{i['kind']}"
            await hass.services.async_call("persistent_notification", "create", {
                "notification_id": nid, "title": "HeatMind", "message": i["text"]}, blocking=False)
            if cfg.get("notify_entity"):
                await hass.services.async_call("notify", "send_message", {
                    "entity_id": cfg["notify_entity"], "title": "HeatMind", "message": i["text"]}, blocking=False)
        open_kinds = {i["kind"] for i in inc.get("open") or []}
        for i in inc.get("recent") or []:
            if i.get("end") is not None and i.get("kind") not in open_kinds and i.get("notified") \
                    and i.get("start") != i.get("end") and time.time() - float(i["end"]) < 1200:
                await hass.services.async_call("persistent_notification", "dismiss", {
                    "notification_id": f"heatmind_incident_{i['kind']}"}, blocking=False)
    except Exception as err:          # never break the cycle for notifications
        _LOGGER.debug("incident follow-up failed: %r", err)
