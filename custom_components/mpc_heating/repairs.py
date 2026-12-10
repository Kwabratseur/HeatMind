"""Repair issues (Settings → System → Repairs) for problems the user has to fix.

Only for lasting, actionable problems, never for the informational health checks:
- a critical entity (outdoor temperature, a room thermostat) missing or unavailable for an hour;
- the planning cycle failing an hour in a row;
- a possible water leak (whole-house water meter: continuous flow, or flow every night).
Each issue is removed automatically as soon as the problem is gone. Everything else stays in the
health card, so a well-configured installation shows no repairs.
"""
from __future__ import annotations

import logging
import time

_LOGGER = logging.getLogger(__name__)

DOMAIN = "mpc_heating"
HOLD_S = 3600          # a problem must last this long before it becomes a repair
FAIL_CYCLES = 4        # consecutive failing cycles (15 min each) before "cycle_failing"

# roles that make HeatMind useless when gone (outdoor temperature, room thermostats);
# optional sensors stay in the health card


def critical_problems(entities):
    """Entity ids of critical roles that are configured but missing/unavailable.

    Args:
        entities: health entity rows ({role, entity, status, critical, ...}).
    """
    out = []
    for e in entities or []:
        st, ent = e.get("status"), e.get("entity")
        if not ent or st in ("ok", "niet ingesteld"):
            continue
        role = str(e.get("role") or "")
        if role.startswith("Thermostaat ") or (role == "Buitentemperatuur"):
            out.append(ent)
    return sorted(set(out))


class RepairTracker:
    """Keeps the 'since when' state per problem and raises/clears HA repair issues."""

    def __init__(self, hass, entry_id):
        self.hass = hass
        self.entry_id = entry_id
        self._since = {}
        self._fails = 0
        self._open = set()

    def decide(self, entities, plan_error, now=None, checks=None, missing=None):
        """Pure part: which issues should be open now. Returns {issue_id: placeholders}.

        ``missing``: configured input entities (price sensor, outdoor temperature, ...) that have
        no state at all anymore — e.g. renamed or deleted outside HeatMind. After HOLD_S a repair
        is raised so the user can pick a new entity; HeatMind itself never renames them (#99)."""
        now = time.time() if now is None else now
        want = {}
        bad = critical_problems(entities)
        key = "entity_unavailable"
        if bad:
            self._since.setdefault(key, now)
            if now - self._since[key] >= HOLD_S:
                want[key] = {"entities": ", ".join(bad)}
        else:
            self._since.pop(key, None)
        missing = sorted(set(missing or []))
        key = "configured_entity_missing"
        if missing:
            self._since.setdefault(key, now)
            if now - self._since[key] >= HOLD_S:
                want[key] = {"entities": ", ".join(missing)}
        else:
            self._since.pop(key, None)
        self._fails = self._fails + 1 if plan_error else 0
        if self._fails >= FAIL_CYCLES:
            want["cycle_failing"] = {"error": str(plan_error)[:200]}
        # a leak is raised at once: the water meter check already waits 2 h / 3 nights
        leak = [c for c in checks or [] if c.get("id") == "water" and c.get("status") == "fail"]
        if leak:
            want["water_leak"] = {"detail": str(leak[0].get("detail") or "")[:200]}
        return want

    def update(self, entities, plan_error, now=None, checks=None, missing=None):
        want = self.decide(entities, plan_error, now, checks, missing)
        try:
            from homeassistant.helpers import issue_registry as ir
        except ImportError:   # offline tests
            return want
        for key in set(want) - self._open:      # log once when a problem becomes a repair ...
            _LOGGER.warning("mpc_heating: %s (%s)", key, want[key])
        for key in self._open - set(want):      # ... and once when it is gone
            _LOGGER.info("mpc_heating: %s resolved", key)
        for key, ph in want.items():
            ir.async_create_issue(self.hass, DOMAIN, f"{key}_{self.entry_id}", is_fixable=False,
                                  severity=ir.IssueSeverity.ERROR if key in ("cycle_failing", "water_leak") else ir.IssueSeverity.WARNING,
                                  translation_key=key, translation_placeholders=ph,
                                  learn_more_url="https://github.com/Kwabratseur/HeatMind/wiki/Troubleshooting")
        for key in self._open - set(want):
            ir.async_delete_issue(self.hass, DOMAIN, f"{key}_{self.entry_id}")
        self._open = set(want)
        return want
