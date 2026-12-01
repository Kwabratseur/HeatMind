"""HA-native shadow engine (fase 3): gathers live states and runs the vendored MPC core.

Keeps the Kalman estimator alive between cycles. Shadow only — it never calls
climate.set_temperature etc.; the plan goes to the coordinator and from there to the
sensors (sensor.mpc_heating_status / sensor.mpc_heating_plan). Writing actuators is a later
fase-3 step, gated by the marker switch (docs/HACS.md §1).
"""
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from . import plan as plan_mod
from .house import build_house, effective_config


def _num(state) -> float | None:
    if state is None:
        return None
    try:
        return float(state.state)
    except (TypeError, ValueError):
        return None


class ShadowEngine:
    """Runs one MPC cycle per coordinator update, in shadow mode."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        cfg = effective_config(entry)
        self.house = build_house(cfg)
        house = cfg.get("house") or {}
        self.floor_envelope = float(house.get("floor_envelope", 3.0))
        self.calibration = float(house.get("calibration", 1.0))
        self._est = None
        self._p = None
        self._plant = None

    def _zone_readings(self):
        """(temps for ALL rooms, setpoints for controlled zones, zone names) from live states."""
        temps, names = [], []
        for room in self.house["rooms"]:
            names.append(room["name"])
            ent = room.get("climate") if room.get("controlled") else None
            st = self.hass.states.get(ent) if ent else None
            if st is None and not room.get("controlled"):
                sensor = next((u["sensor"] for u in self.house["uncontrolled"] if u["id"] == room["id"]), None)
                st = self.hass.states.get(sensor) if sensor else None
            temps.append(_num(st) if st is not None else 20.0)
        sps = []
        for z in self.house["zones"]:
            st = self.hass.states.get(z.get("climate")) if z.get("climate") else None
            sp = None
            if st is not None:
                sp = st.attributes.get("temperature")
            sps.append(float(sp) if sp is not None else 21.0)
        return temps, sps, names

    def run_cycle(self) -> dict:
        """One shadow cycle. Never raises — a failed plan degrades to diagnostics only."""
        cfg = effective_config(self.entry)
        t_out = _num(self.hass.states.get(cfg.get("t_out"))) or 10.0
        t_att = t_out + 5.0
        price = _num(self.hass.states.get(cfg.get("price"))) or 0.30
        temps, sps, names = self._zone_readings()
        try:
            out = plan_mod.run_shadow_plan(self.house, self.floor_envelope, self.calibration,
                                           temps, sps, t_out, t_att, price=price,
                                           est=self._est, p=self._p, plant=self._plant)
            self._est, self._p, self._plant = out["est"], out["p"], out["plant"]
            summary = plan_mod.plan_summary(out, names)
            summary.update({"t_out": t_out, "price": price,
                            "measured": {n: round(t, 2) for n, t in zip(names, temps)},
                            "setpoints": {z["name"]: round(s, 2) for z, s in zip(self.house["zones"], sps)}})
            return summary
        except Exception as err:  # keep the coordinator alive on any model error
            return {"optimised": False, "error": repr(err), "t_out": t_out, "price": price}
