"""Actuator writes for the HACS integration (fase 3) — STRICTLY gated by the marker switch.

``switch.mpc_heating_active`` ON means: this integration is in control (the AppDaemon app
then sits in shadow via its ``hacs_marker``). Only in that state may we write:
- per-zone climate setpoints + supply setpoint (the plan's first step)
- the master thermostat gate (control.gate_decision / master_setpoint)
- the DHW boiler setpoint (control.boiler_target, price bands + comfort floor)

Marker off/unknown -> never write (pure shadow). This is the fallback protocol of
docs/HACS.md §1: the AppDaemon MPC remains the fallback option as long as the marker is off.
EV charging is exposed as plan data only for now (no charger writes yet).
"""
import asyncio
import time as _time
import logging
import time

from homeassistant.core import Context, HomeAssistant

from moprecont import control
from .const import ENT_BOILER

_LOGGER = logging.getLogger(__name__)

MARKER = "switch.mpc_heating_active"
_gate_state = {}   # entry_id -> "on"/"off" (hysteresis of the master gate)


async def _svc(hass, domain, service, data, context=None):
    """blocking service call met timeout: een hangende device (bv. tuya_heat_pump na een
    herstart) mag de coordinator-cyclus nooit blokkeren."""
    kw = {"blocking": True}
    if context is not None:
        kw["context"] = context
    await asyncio.wait_for(hass.services.async_call(domain, service, data, **kw), timeout=10)


def _own_context():
    """HA Context for our own writes: the state listener recognises them by context id."""
    return Context()


def _num(state):
    try:
        return float(state.state)
    except (TypeError, ValueError, AttributeError):
        return None


def _writable(hass, entity, out, name):
    """True when ``entity`` exists and is not unavailable. Otherwise the write is skipped (and
    listed in out["skipped"]): a service call to a missing or offline device only fails or logs a
    warning every cycle, and for the master thermostat it would also eat the daily write quota."""
    st = hass.states.get(entity) if entity else None
    if st is not None and st.state != "unavailable":
        return True
    out.setdefault("skipped", []).append(f"{name}: {entity} {'ontbreekt' if st is None else 'unavailable'}")
    return False


def _f(v):
    """A plain value (an attribute such as min_temp) as float, None when it is not a number."""
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _num_attr(state, attr):
    return _f(state.attributes.get(attr)) if state is not None else None


async def _set_temperature(hass, entity, value, context=None):
    await _svc(hass, "climate", "set_temperature",
               {"entity_id": entity, "temperature": value}, context=context)


async def wake_heat_pump(hass: HomeAssistant, cfg: dict, act: dict, force: bool = False) -> bool:
    """Nudge de heat-pump-local setpoint-entity (+1 K, 90 s later restore) als de supply-setpoint
    unavailable is — na een herstart blijft die anders stil tot iemand handmatig iets wijzigt.
    Rate-limit: max 1x per 600 s, max 3 mislukte pogingen (zoals de AppDaemon wake_heat_pump)."""
    from homeassistant.helpers.event import async_call_later
    sp_ent = cfg.get("supply_setpoint")
    if not sp_ent:
        return False
    st = hass.states.get(sp_ent)
    if st is not None and st.state != "unavailable":
        return True
    wake = cfg.get("wake_entity")
    if not wake or not (force or cfg.get("wake_in_shadow", True)):
        return False
    now = time.time()
    if now - float(act.get("last_wake") or 0) < 600 or int(act.get("wake_failures") or 0) >= 3:
        return False
    cur = _num(hass.states.get(wake))
    if cur is None:
        return False
    good = act.get("last_supply_ok") or cur
    nudge = cur + 1 if cur < 60 else cur - 1
    act["last_wake"] = now
    await _svc(hass, "number", "set_value", {"entity_id": wake, "value": nudge})
    _LOGGER.info("mpc_heating: warmtepomp wakker gemaakt (%s %s -> %s °C), setpoint %s °C wordt over 90 s hersteld",
                 wake, cur, nudge, good)

    def _event(text):
        act.setdefault("events", []).append({"t": int(time.time()), "text": text})
        del act["events"][:-50]

    _event(f"Warmtepomp-integratie wakker gemaakt ({wake} {cur:g} -> {nudge:g} °C), "
           f"setpoint {good:g} °C wordt over 90 s teruggezet")

    async def _restore(_now):
        v = float(act.pop("pending_supply", None) or good)
        ok = hass.states.get(sp_ent) is not None and hass.states.get(sp_ent).state != "unavailable"
        target = sp_ent if ok else wake
        try:
            await _svc(hass, "number", "set_value", {"entity_id": target, "value": v})
        except Exception as err:
            _LOGGER.warning("mpc_heating: wake restore %s mislukt: %r", target, err)
        if ok:
            act["last_supply_ok"] = v
            act["wake_failures"] = 0
            _event(f"Aanvoer-setpoint weer beschikbaar, teruggezet op {v:g} °C")
        else:
            n = int(act.get("wake_failures") or 0) + 1
            act["wake_failures"] = n
            _event(f"Aanvoer-setpoint nog niet beschikbaar; {wake} teruggezet op {v:g} °C (poging {n}/3)")
            if n >= 3:
                _event("Wakker maken gestopt na 3 pogingen; verander de warmtepomp-temperatuur één keer met de hand")
                try:
                    await _svc(hass, "persistent_notification", "create", {
                        "notification_id": "mpc_wake", "title": "HeatMind: warmtepomp-integratie",
                        "message": f"{sp_ent} blijft unavailable. Verander de temperatuur van de warmtepomp "
                                   f"({wake}) één keer met de hand; daarna probeert HeatMind het weer."})
                except Exception:
                    pass
        act["_wake_dirty"] = True

    async_call_later(hass, 90, _restore)
    return True


async def _apply_boost(hass, boost, out, step, act=None):
    """Switch the heat pump's boost mode to what the plan wants. 'On' is written when asked;
    'off' only for a boost HeatMind itself turned on (act["dhw_boost_on"]), so a family's own boost
    automation is never undone. A switch / input_boolean is turned on/off; a select gets
    ``on_option`` / ``off_option`` (e.g. the Panasonic 'Powerful' modes), checked against its
    options."""
    act = act if act is not None else {}
    ent, want = boost["entity"], bool(boost.get("on"))
    st = hass.states.get(ent)
    dom = ent.split(".", 1)[0]
    if not want and not act.get("dhw_boost_on"):
        return                                     # not ours to switch off
    if dom == "select":
        opt = boost.get("on_option") if want else boost.get("off_option")
        options = (st.attributes.get("options") if st is not None else None) or []
        if not opt or (options and opt not in options):
            out.setdefault("skipped", []).append(f"boost: optie {opt!r} bestaat niet voor {ent}")
            return
        already = st is not None and st.state == opt
        if not already:
            await step("boost", _svc(hass, "select", "select_option", {"entity_id": ent, "option": opt}))
    else:
        already = st is not None and st.state == ("on" if want else "off")
        if not already:
            await step("boost", _svc(hass, dom if dom in ("switch", "input_boolean") else "homeassistant",
                                     "turn_on" if want else "turn_off", {"entity_id": ent}))
    if "boost" not in (out.get("errors") or {}):
        act["dhw_boost_on"] = want
    if not already:
        out["boost"] = want
        out["boost_reason"] = boost.get("reason")


DWELL_S = 600            # no charge <-> discharge flip within 10 minutes
FOLLOW_TOL_W = 500       # the battery follows when within max(500 W, 30 %) of the setpoint
FOLLOW_MISSES = 3        # this many cycles in a row off -> control off + notification
FOLLOW_STALE_S = 2400    # an order nobody repeated for this long (control was off, HA was down) says nothing
FOLLOW_SETTLE_S = 60     # after a cycle the battery still finishes its previous order
RESEND_MAX = 3           # a battery setting the device lost is sent again this many times until the next cycle
RESEND_UNSEEN_S = 300    # the new value was never shown: wait for the device's next read-out
RESEND_STALE_S = 1200    # an older order says nothing: HA was down, or no cycle came


async def _backup_shed(hass, bat, out, step, act):
    """Power cut: switch off the configured non-essential loads (backup_shed) that are on and switch
    them back on when the grid returns (only the ones HeatMind switched off)."""
    if act is None:
        return
    shed = list(bat.get("shed") or [])
    restore = list(act.get("shed_restore") or [])
    if shed:
        for e in shed:
            st = hass.states.get(e)
            if st is not None and st.state == "on" and e not in restore:
                await step("backup_shed", _svc(hass, e.split(".", 1)[0], "turn_off", {"entity_id": e}))
                restore.append(e)
        act["shed_restore"] = restore
        out["shed"] = restore
    elif restore and not (bat.get("backup") or {}).get("active"):
        for e in restore:
            await step("backup_restore", _svc(hass, e.split(".", 1)[0], "turn_on", {"entity_id": e}))
        act["shed_restore"] = []
        out["shed_restored"] = restore


def _battery_actual(hass, bcfg):
    """The measured battery power (W, + = charging), None when it is not known."""
    st = hass.states.get(bcfg["actual"]) if bcfg.get("actual") else None
    actual = _f(st.state) if st is not None else None
    return -actual if actual is not None and not bcfg.get("charge_positive", True) else actual


def note_battery(hass, bcfg, act):
    """Every minute: keep the most the battery did of its last order since the previous cycle. A time slot ends,
    or reaches its target charge, before the next cycle looks: the battery then stands still, and did follow."""
    p, seen = (act.get("bat_last") or {}).get("p"), act.get("bat_seen")
    actual = _battery_actual(hass, bcfg)
    if not seen or not p or actual is None or _time.time() - seen["t"] < FOLLOW_SETTLE_S:
        return
    w = actual if p > 0 else -actual
    seen["w"] = max(w, seen.get("w", w))


async def _battery_follow_check(hass, bcfg, act, out, step, soc_pct=None, floor_pct=None):
    """Safety rail: with an actual battery-power sensor, compare it with the last setpoint (older than
    5 min, |setpoint| >= 500 W). After FOLLOW_MISSES misses in a row HeatMind turns 'Battery control'
    off and leaves a notification: the battery is not doing what it is told.

    What the battery cannot do, or did already, is not a miss:
    - charging a full battery (soc_pct >= 99) or discharging at the floor (soc_pct <= floor + 1): the
      inverter correctly does nothing (Cende 2026-12-18);
    - a time slot that reached its target charge, or ended, before this cycle: it counts what the battery
      did since the previous cycle (``note_battery``), not only this moment (Cende 2026-12-27);
    - charging that the main fuse held back.
    A cycle after which (almost) nothing was asked starts the count again: misses hours apart are not
    'in a row'."""
    if act is None or not bcfg.get("actual"):
        return True
    now, last, seen = _time.time(), act.get("bat_last") or {}, act.get("bat_seen") or {}
    act["bat_seen"] = {"t": now}
    actual = _battery_actual(hass, bcfg)
    p, t = last.get("p"), last.get("t", 0)
    if p is None or abs(p) < FOLLOW_TOL_W or now - seen.get("t", now) > FOLLOW_STALE_S:
        act["bat_miss"] = 0
        return True
    if actual is None or now - t < 300:
        return True
    if soc_pct is not None:
        full = p > 0 and float(soc_pct) >= min(99.0, float(last.get("soc") or 99.0))
        empty = p < 0 and floor_pct is not None and float(soc_pct) <= float(floor_pct) + 1.0
        if full or empty:
            act["bat_miss"] = 0
            return True
    clamp = act.get("fuse_clamp_last") or {}
    if p > 0 and clamp.get("t", 0) >= seen.get("t", now) and float(clamp.get("w") or 0.0) < 0.5 * p:
        return True
    if battery_driver(bcfg) != "power":
        # slots / reserve: a discharge covers the house up to the limit, so only the direction and a
        # charge reaching half its power count
        way = 1.0 if p > 0 else -1.0
        did = max(way * actual, seen.get("w", way * actual))
        miss = did < (0.5 * p if p > 0 else -FOLLOW_TOL_W / 2)
        actual = way * did
        # 1.41.3 anti-pingpong: a sell slot while the inverter is still in zero-export mode cannot
        # export (clipped at the CT) — that is a mode transition, not the battery refusing to follow
        if miss and act.get("bat_slot_action") == "sell":
            wst = hass.states.get(bcfg["work_mode"]) if bcfg.get("work_mode") and bcfg.get("work_zero") else None
            if wst is not None and wst.state == bcfg["work_zero"]:
                miss = False
            pst = hass.states.get(bcfg["peak_shaving"]) if bcfg.get("peak_shaving") else None
            if pst is not None and pst.state == "on":
                miss = False
    else:
        miss = abs(actual - p) > max(FOLLOW_TOL_W, 0.3 * abs(p))
    act["bat_miss"] = (act.get("bat_miss") or 0) + 1 if miss else 0
    out["battery_follow"] = {"setpoint": p, "actual": actual, "misses": act["bat_miss"]}
    if act["bat_miss"] >= FOLLOW_MISSES:
        await step("battery_off", _svc(hass, "switch", "turn_off", {"entity_id": "switch.mpc_heating_battery_control"}))
        await step("notify", _svc(hass, "persistent_notification", "create", {
            "notification_id": "heatmind_battery_follow", "title": "HeatMind: battery control switched off",
            "message": (f"The battery did not follow HeatMind's setpoint ({p:.0f} W asked, {actual:.0f} W measured) "
                        f"for {FOLLOW_MISSES} cycles in a row, so Battery control was turned off. Check the "
                        "inverter's mode (remote/EMS control), the power entity and its sign, then switch it on again.")}))
        act["bat_miss"] = 0
        out["battery_disabled"] = True
        return False
    return True


def tou_targets(cmd, soc_pct, volt=51.2, amps_range=(0.0, 350.0), power_max=32000.0):
    """What one Deye-style time-of-use slot should hold for the plan's current step.

    charge P    -> charging "Grid" (only when the plan draws from the grid) up to the step's target
                   charge, grid-charge current P / battery voltage;
    discharge P -> no grid charging, target = where the plan ends this step (never below the floor),
                   discharge limit = the battery's maximum: it covers what the house uses down to the target;
    hold        -> no grid charging, target = the charge now, discharge limit 0.
    Returns {"charging", "soc", "power", "amps"} (amps None = leave as is)."""
    import math
    p = float(cmd.get("power_w") or 0.0)
    soc = None if soc_pct is None else float(soc_pct)
    nxt = cmd.get("soc_next_pct")
    floor = cmd.get("floor_pct")
    if floor is None:
        floor = cmd.get("min_soc_pct") or 10.0
    lo, hi = float(amps_range[0] or 0.0), float(amps_range[1] or 350.0)
    if p > 50:
        grid = cmd.get("grid_charge", True) and (cmd.get("grid_w") is None or float(cmd["grid_w"]) > 50)
        tgt = max(float(nxt if nxt is not None else 100.0), (soc or 0.0) + 1.0)
        amps = min(hi, max(lo, math.ceil(p / max(1.0, float(volt or 51.2)))))
        return {"charging": "Grid" if grid else "Disabled", "soc": int(min(100, math.ceil(tgt))),
                "power": float(power_max), "amps": float(amps)}
    if p < -50 and soc is not None:
        tgt = max(float(floor), float(nxt if nxt is not None else floor))
        tgt = int(min(math.floor(tgt), math.floor(soc)))
        # the target bounds the energy; no cap at the predicted load (the house may use more)
        return {"charging": "Disabled", "soc": max(int(math.ceil(float(floor))), tgt),
                "power": float(power_max), "amps": None}
    return {"charging": "Disabled", "soc": int(min(100, math.ceil(soc if soc is not None else 100.0))),
            "power": 0.0, "amps": None}


async def _order(hass, out, step, key, domain, service, data):
    """Write one setting of the battery. It is remembered with the value it replaces: ``resend_lost``
    sends it again when the device loses it."""
    st = hass.states.get(data["entity_id"])
    out.setdefault("battery_sent", {})[data["entity_id"]] = {
        "key": key, "was": st.state if st is not None else None, "t": _time.time(), "n": 0, "call": [domain, service, data]}
    await step(key, _svc(hass, domain, service, data))


def _same(a, b):
    x, y = _f(a), _f(b)
    return a == b if x is None or y is None else abs(x - y) < 1e-6


async def resend_lost(hass, act, headroom_w=None):
    """Every minute: a battery setting that is back at the value from before HeatMind's write was lost by
    the device, and is sent again (Cende 2026-12-27: of 15 settings in a row an inverter dropped the last
    two, so it charged at 26 A instead of 195 A until the next cycle). Any other value is somebody else's
    choice, or the device's own rounding: the next cycle deals with it. ``headroom_w``: what the battery
    may charge with now for the main fuse; an order above that waits. Returns what was sent again."""
    orders = (act or {}).get("bat_sent") or {}
    on = [hass.states.get(e) for e in (MARKER, "switch.mpc_heating_battery_control")]
    if not orders or any(st is None or st.state != "on" for st in on):
        return []
    if headroom_w is not None and float((act.get("bat_last") or {}).get("p") or 0.0) > float(headroom_w):
        return []
    again = []
    for ent, o in list(orders.items()):
        if act.get("bat_sent") is not orders:
            break                                # a cycle began meanwhile: it writes what it wants now
        now, st = _time.time(), hass.states.get(ent)
        if st is None or st.state in ("unavailable", "unknown") or not _same(st.state, o["was"]):
            continue
        shown = st.last_changed.timestamp() > o["t"]        # the new value was there, and is gone again
        if o["n"] >= RESEND_MAX or now - o["t"] > RESEND_STALE_S or not (shown or now - o["t"] >= RESEND_UNSEEN_S):
            continue
        o["n"], o["t"] = o["n"] + 1, now
        _LOGGER.info("mpc_heating: the battery lost %s (%s is back at %s), sent again", o["key"], ent, st.state)
        again.append(o["key"])
        try:
            await _svc(hass, *o["call"])
        except Exception as err:
            _LOGGER.warning("mpc_heating: write %s gefaald: %r", o["key"], err)
    if again:
        act["bat_resent"] = {"n": int((act.get("bat_resent") or {}).get("n") or 0) + len(again), "t": int(_time.time()), "last": again}
    return again


async def _tou_write(hass, bcfg, tgt, out, step):
    """Write the slot targets, each only when it differs (integer charge, 100 W, 1 A)."""
    wrote = {}
    sel = bcfg.get("tou_charge")
    st = hass.states.get(sel) if sel else None
    if st is not None and _writable(hass, sel, out, "battery_tou_charge"):
        opts = list(st.attributes.get("options") or [])
        want = next((o for o in opts if str(o).lower() == tgt["charging"].lower()), None)
        if want is not None and st.state != want:
            dom = sel.split(".", 1)[0]
            await _order(hass, out, step, "battery_tou_charge", dom, "select_option", {"entity_id": sel, "option": want})
            wrote["charging"] = want
    for key, ent_key, tol in (("soc", "tou_soc", 0.5), ("power", "power", 99.0), ("amps", "charge_current", 0.5)):
        ent, val = bcfg.get(ent_key), tgt.get(key)
        if not ent or val is None or not _writable(hass, ent, out, f"battery_tou_{key}"):
            continue
        st = hass.states.get(ent)
        lo, hi = _f(st.attributes.get("min")), _f(st.attributes.get("max"))
        v = float(val)
        if lo is not None:
            v = max(lo, v)
        if hi is not None:
            v = min(hi, v)
        cur = _f(st.state)
        if cur is None or abs(cur - v) > tol:
            dom = ent.split(".", 1)[0]
            await _order(hass, out, step, f"battery_tou_{key}", dom, "set_value", {"entity_id": ent, "value": v})
            wrote[key] = v
    if wrote:
        out["battery_tou"] = wrote


def _tou_preview(hass, bcfg, bat):
    """The slot targets HeatMind would write now (also while Battery control is off: a dry run)."""
    cmd = bat.get("cmd") or {}
    if not bcfg.get("tou_soc") or not cmd:
        return None
    volt = None
    if bcfg.get("volt"):
        volt = _num(hass.states.get(bcfg["volt"]))
    rng = (0.0, 350.0)
    if bcfg.get("charge_current"):
        st = hass.states.get(bcfg["charge_current"])
        if st is not None:
            rng = (_f(st.attributes.get("min")) or 0.0, _f(st.attributes.get("max")) or 350.0)
    pmax = float(bcfg.get("max_discharge_w") or 32000.0)
    return tou_targets(cmd, bat.get("soc_pct"), volt or 51.2, rng, pmax)


def battery_driver(bcfg):
    """How the battery takes commands: 'power' (a setpoint), 'slots' (time slots: Deye, Sunsynk,
    Growatt, Fox) or 'reserve' (a backup reserve %: Powerwall, Enphase). Set in the form, else
    from which entities are filled in."""
    d = str(bcfg.get("driver") or "").lower()
    if d in ("power", "slots", "reserve"):
        return d
    if bcfg.get("tou_soc"):
        return "slots"
    if bcfg.get("reserve"):
        return "reserve"
    return "power"


def slot_entities(hass, first, count):
    """The entity of slot 1 and its siblings: slot N's id is slot 1's with that one '1' replaced by
    N (program_1_soc -> program_2_soc, slot1_time -> slot2_time). None when no such set exists."""
    import re
    if not first or count < 1:
        return None
    dom, obj = first.split(".", 1)
    for m in re.finditer(r"(?<!\d)1(?!\d)", obj):
        ids = [f"{dom}.{obj[:m.start()]}{n}{obj[m.end():]}" for n in range(1, count + 1)]
        if all(hass.states.get(e) is not None for e in ids):
            return ids
    return [first] if count == 1 else None


def _slot_plan(hass, bcfg, bat, act=None):
    """The time slots HeatMind wants now (moprecont.drivers.slot_plan) or None."""
    cmd = bat.get("cmd") or {}
    if not cmd.get("schedule") or not bcfg.get("tou_time"):
        return None
    from moprecont import drivers
    count = int(bcfg.get("tou_count") or 6)
    # forecast uncertainty 0..1 for the near-term slot granularity (1.12.4): the spread of the next
    # 24 h of buy prices — wide price swings mean the short term is re-planned in 15-min blocks
    unc = 0.0
    buy = ((bat.get("plan") or {}).get("buy_h") or [])[:24]
    if buy:
        avg = sum(buy) / len(buy)
        if avg > 1e-9:
            unc = min(1.0, max(0.0, (max(buy) - min(buy)) / avg))
    kw = dict(max_charge_w=float(bcfg.get("max_w") or 5000.0),
              max_discharge_w=float(bcfg.get("max_discharge_w") or 5000.0),
              keep=(act or {}).get("bat_slot_cur"),
              keep_action=(act or {}).get("bat_slot_action"))
    return drivers.slot_plan(cmd["schedule"], count, bat.get("soc_pct") or 0.0, uncertainty=unc, **kw)


async def _charge_option(hass, ent, grid, out, step, key):
    """Set a slot's grid-charge option: a select (the option naming the grid, else the one naming
    off/disabled) or a switch / input_boolean."""
    import re
    st = hass.states.get(ent)
    if st is None or not _writable(hass, ent, out, key):
        return False
    dom = ent.split(".", 1)[0]
    if dom in ("switch", "input_boolean"):
        want = "on" if grid else "off"
        if st.state != want:
            await _order(hass, out, step, key, dom, f"turn_{want}", {"entity_id": ent})
            return True
        return False
    opts = [str(o) for o in (st.attributes.get("options") or [])]
    pat = r"grid" if grid else r"disabl|^off$|none|^no$"
    want = next((o for o in opts if re.search(pat, o, re.I)), None)
    if want is not None and st.state != want:
        await _order(hass, out, step, key, dom, "select_option", {"entity_id": ent, "option": want})
        return True
    return False


async def _mode_option(hass, ent, want, out, step, key):
    """Set a select (e.g. the inverter work mode) to an explicit option, only when it differs (1.41.3)."""
    st = hass.states.get(ent) if ent else None
    if st is None or want is None or not _writable(hass, ent, out, key):
        return False
    if st.state != want:
        await _order(hass, out, step, key, "select", "select_option", {"entity_id": ent, "option": want})
        return True
    return False


async def _set_num(hass, ent, value, tol, out, step, key):
    st = hass.states.get(ent) if ent else None
    if st is None or value is None or not _writable(hass, ent, out, key):
        return False
    v = float(value)
    lo, hi = _f(st.attributes.get("min")), _f(st.attributes.get("max"))
    if lo is not None:
        v = max(lo, v)
    if hi is not None:
        v = min(hi, v)
    cur = _f(st.state)
    if cur is None or abs(cur - v) > tol:
        await _order(hass, out, step, key, ent.split(".", 1)[0], "set_value", {"entity_id": ent, "value": v})
        return True
    return False


async def apply_fuse_clamp(hass: HomeAssistant, cfg: dict, clamp_w: float, act: dict = None):
    """60-s guard tick (1.12.3; slot-aware since 1.41.4): cap the battery charge power *now* when
    the main fuse is nearly full (engine.fuse_guard_now). Only writes when the control+marker
    switches are on and the value really changes, so a quiet network costs zero service calls.
    Driver-aware: a power driver gets the W setpoint; a slots/TOU driver (Deye, Sunsynk, Growatt,
    Fox) gets the grid-charge current of the running slot, floor(clamp_w / volt) A — writing
    bcfg["power"] there would set slot 1's *discharge* limit and leave grid charging untouched.
    A reserve driver has no charge-current entity: nothing to clamp. The next full cycle replans
    and overwrites this."""
    bcfg = (cfg.get("extras") or {}).get("battery") or {}
    drv = battery_driver(bcfg)
    ctl = hass.states.get("switch.mpc_heating_battery_control")
    marker = hass.states.get("switch.mpc_heating_active")
    if ctl is None or ctl.state != "on" or marker is None or marker.state != "on":
        return None          # shadow mode / no battery control: never write
    out = {}
    async def step(name, coro):
        await coro
        out[name] = True
    if drv == "power":
        ent = bcfg.get("power")
        if not ent:
            return None
        await _set_num(hass, ent, float(clamp_w), 100.0, out, step, "fuse_clamp")
    elif drv == "slots":
        ent = bcfg.get("charge_current")
        if not ent:
            return None
        volt = _num(hass.states.get(bcfg["volt"])) if bcfg.get("volt") else None
        import math
        amps = math.floor(max(0.0, float(clamp_w)) / max(1.0, volt or 51.2))
        await _set_num(hass, ent, float(amps), 0.5, out, step, "fuse_clamp_amps")
    else:                    # reserve: no charge-current entity to cap
        return None
    out.pop("battery_sent", None)
    ((act or {}).get("bat_sent") or {}).pop(ent, None)      # the plan's own charge power waits for the next cycle
    if out and act is not None:
        act["fuse_clamp_last"] = {"w": float(clamp_w), "t": _time.time()}
    return out or None


async def _set_time(hass, ent, hhmm, out, step, key):
    st = hass.states.get(ent) if ent else None
    if st is None or not _writable(hass, ent, out, key) or str(st.state)[:5] == hhmm:
        return False
    dom = ent.split(".", 1)[0]
    if dom == "input_datetime":
        await _order(hass, out, step, key, dom, "set_datetime", {"entity_id": ent, "time": hhmm + ":00"})
    else:
        await _order(hass, out, step, key, dom, "set_value", {"entity_id": ent, "time": hhmm + ":00"})
    return True


async def _slots_write(hass, bcfg, sp, out, step, act, cap_w=None):
    """Write the day's slots (start, target charge, discharge limit, grid-charge option) and the
    grid-charge current for the slot running now; only what differs. ``cap_w``: the charge power the
    main fuse allows now (the engine's command, fuse-clamped) - the slot's grid-charge current follows
    it every cycle, so a heat pump or car starting up lowers the battery's charging."""
    count = len(sp["slots"])
    times = slot_entities(hass, bcfg.get("tou_time"), count)
    socs = slot_entities(hass, bcfg.get("tou_soc"), count)
    chg = slot_entities(hass, bcfg.get("tou_charge"), count) if bcfg.get("tou_charge") else None
    pws = slot_entities(hass, bcfg.get("power"), count) if bcfg.get("power") else None
    if not times or not socs:
        out.setdefault("errors", {})["battery_slots"] = "slot entities for slots 2..N not found"
        return
    n = 0
    for i, sl in enumerate(sp["slots"]):
        n += await _set_time(hass, times[i], sl["start"], out, step, f"battery_slot{i + 1}_time")
        n += await _set_num(hass, socs[i], sl["soc"], 0.5, out, step, f"battery_slot{i + 1}_soc")
        if pws:
            n += await _set_num(hass, pws[i], sl["power"], 99.0, out, step, f"battery_slot{i + 1}_power")
        if chg:
            n += await _charge_option(hass, chg[i], sl["grid"], out, step, f"battery_slot{i + 1}_charge")
    cur = sp["slots"][sp["now"]]
    # what the battery should do now. A slot can span several plan steps (only N slots a day), so
    # its own charge power is an average; while HeatMind runs, the grid-charge current follows the
    # plan's current step instead (cap_w: fuse-clamped). The slot values are the fallback for when
    # Home Assistant is down.
    expect = 0.0
    if cur.get("action") == "charge_grid":
        cw = float(cap_w) if cap_w is not None else 0.0
        if cap_w is not None and cur.get("charge_w") and float(cap_w) < float(cur["charge_w"]):
            out["battery_fuse_w"] = round(cw)
        expect = cw
        if bcfg.get("charge_current"):
            volt = _num(hass.states.get(bcfg["volt"])) if bcfg.get("volt") else None
            import math
            n += await _set_num(hass, bcfg["charge_current"], math.ceil(max(0.0, cw) / max(1.0, volt or 51.2)),
                                0.5, out, step, "battery_charge_current")
    elif cur.get("action") in ("discharge", "sell"):
        expect = -FOLLOW_TOL_W          # a discharge covers the house, a sell also exports: direction only
    out["battery_slot_expect"] = round(expect)
    if act is not None:
        act["bat_slot_cur"] = sp["current"]
        act["bat_slot_action"] = cur.get("action")     # follow-check guard: sell in zero-export mode is no miss
    out["battery_slots"] = n


async def _battery_write(hass, cfg, bat, out, step, fallback, act=None):
    """Write the battery plan's current hour: the power setpoint (W, sign per charge_positive), the
    minimum charge (safety target) and the grid-charge switch. Skipped without the control switch,
    in fallback, or for changes under 100 W (no chatter); no direction flip within DWELL_S; the
    follow check can switch control off. Backup sheds/restores the configured loads."""
    bcfg = (cfg.get("extras") or {}).get("battery") or {}
    await _backup_shed(hass, bat, out, step, act)
    cmd = bat.get("cmd") or {}
    drv = battery_driver(bcfg)
    sp = _slot_plan(hass, bcfg, bat, act) if drv == "slots" else None
    if sp is not None:
        out["battery_preview"] = {"slots": [f"{x['start']} {x['action']} {x['soc']}% {round(x['power'])}W"
                                            + (" grid" if x["grid"] else "") for x in sp["slots"]], "now": sp["now"]}
        preview = None
    elif drv == "reserve" and cmd.get("schedule"):
        from moprecont import drivers
        preview = drivers.reserve_target(cmd["schedule"], bat.get("soc_pct"))
        if preview is not None:
            out["battery_preview"] = preview
    else:
        preview = _tou_preview(hass, bcfg, bat)
        if preview is not None:
            out["battery_preview"] = preview
    ctl = hass.states.get("switch.mpc_heating_battery_control")
    if not (bcfg.get("power") or bcfg.get("tou_soc") or bcfg.get("reserve")) or not cmd or ctl is None \
            or ctl.state != "on" or fallback:
        return
    # 1.41.3: while the current step sells to the grid, the inverter work mode must allow export
    # (e.g. Deye "Sell First"); in zero-export mode the feed-in is clipped at the CT and the plan
    # would never be reached
    sch = cmd.get("schedule") or {}
    g0 = sch["grid"][0] if sch.get("grid") else None
    p0 = float(cmd.get("power_w") or 0.0)
    a_now = "sell" if (p0 < -50 and g0 is not None and float(g0) < -50) else "hold"
    wm = bcfg.get("work_mode")
    if wm:
        want = (bcfg.get("work_sell") if a_now == "sell" else bcfg.get("work_zero")) or None
        if want:
            await _mode_option(hass, wm, want, out, step, "battery_work_mode")
    ps = bcfg.get("peak_shaving")
    if ps:
        want = "off" if a_now == "sell" else "on"
        st = hass.states.get(ps)
        if st is not None and st.state in ("on", "off") and st.state != want:
            dom = ps.split(".", 1)[0]
            await _order(hass, out, step, "battery_peak_shaving", dom, f"turn_{want}", {"entity_id": ps})
    if not await _battery_follow_check(hass, bcfg, act, out, step,
                                       soc_pct=bat.get("soc_pct"),
                                       floor_pct=(cmd.get("min_soc_pct") or cmd.get("floor_pct"))):
        return
    p = float(cmd.get("power_w") or 0.0)
    if act is not None:
        last = act.get("bat_last") or {}
        lp, lt = last.get("p"), last.get("t", 0)
        if lp is not None and abs(lp) >= 50 and abs(p) >= 50 and (lp > 0) != (p > 0) and _time.time() - lt < DWELL_S:
            out["battery_dwell"] = True          # wait before flipping direction
            p = 0.0
    if drv != "power":
        target = None                            # the charge (%) at which this order is done
        if sp is not None:
            target = sp["slots"][sp["now"]]["soc"]
            # the whole day's slots (times included): the device follows the plan without us
            if not out.get("battery_dwell"):
                await _slots_write(hass, bcfg, sp, out, step, act,
                                   cap_w=float(cmd.get("power_w") or 0.0) if (cmd.get("power_w") or 0) > 0 else None)
        elif drv == "reserve":
            target = (preview or {}).get("reserve")
            if preview is not None and not out.get("battery_dwell"):
                await _set_num(hass, bcfg["reserve"], preview["reserve"], 0.5, out, step, "battery_reserve")
        else:
            # one slot spanning the day: the plan's current step (the dwell above still applies)
            tgt = preview if not out.get("battery_dwell") else _tou_preview(hass, bcfg, dict(bat, cmd=dict(cmd, power_w=0)))
            target = (tgt or {}).get("soc")
            await _tou_write(hass, bcfg, tgt, out, step)
        out["battery"] = round(p)
        if "battery_slot_expect" in out:
            # the follow check compares with what the running slot told the inverter, not with the
            # plan step (a merged slot or a solar-only charge would look like a miss)
            p = float(out["battery_slot_expect"])
        if act is not None:
            prev = act.get("bat_last") or {}
            flip = prev.get("p") is None or (abs(p) >= 50 and (p > 0) != ((prev.get("p") or 0) > 0))
            act["bat_last"] = {"p": p, "t": _time.time() if flip or abs(p - (prev.get("p") or 0)) >= 100 else prev.get("t", 0)}
            if p > 0 and target is not None:
                act["bat_last"]["soc"] = target
        p = None
    elif not bcfg.get("charge_positive", True):
        p = -p
    st = hass.states.get(bcfg["power"]) if p is not None and bcfg.get("power") else None
    if st is not None and _writable(hass, bcfg["power"], out, "battery"):
        lo, hi = _f(st.attributes.get("min")), _f(st.attributes.get("max"))
        if lo is not None:
            p = max(lo, p)
        if hi is not None:
            p = min(hi, p)
        cur = _f(st.state)
        if cur is None or abs(cur - p) >= 100:
            dom = bcfg["power"].split(".", 1)[0]
            await _order(hass, out, step, "battery", dom, "set_value", {"entity_id": bcfg["power"], "value": round(p)})
            out["battery"] = round(p)
            if act is not None:
                pl = p if bcfg.get("charge_positive", True) else -p
                prev = act.get("bat_last") or {}
                flip = prev.get("p") is None or (abs(pl) >= 50 and (pl > 0) != ((prev.get("p") or 0) > 0))
                act["bat_last"] = {"p": pl, "t": _time.time() if flip or abs(pl - (prev.get("p") or 0)) >= 100 else prev.get("t", 0)}
    if bcfg.get("min_soc") and cmd.get("min_soc_pct") is not None:
        ms = hass.states.get(bcfg["min_soc"])
        if ms is not None and _f(ms.state) is not None and abs(_f(ms.state) - float(cmd["min_soc_pct"])) >= 1:
            dom = bcfg["min_soc"].split(".", 1)[0]
            await _order(hass, out, step, "battery_min_soc", dom, "set_value",
                         {"entity_id": bcfg["min_soc"], "value": float(cmd["min_soc_pct"])})
    if bcfg.get("grid_charge"):
        gs = hass.states.get(bcfg["grid_charge"])
        if sp is not None:
            # the device's master switch: on while any slot of the day charges from the grid
            want = "on" if any(x["grid"] for x in sp["slots"]) else "off"
        elif drv == "reserve" and preview is not None:
            want = "on" if preview.get("grid") else "off"
        else:
            want = "on" if (cmd.get("grid_charge") and float(cmd.get("power_w") or 0) > 50) else "off"
        if gs is not None and gs.state in ("on", "off") and gs.state != want:
            dom = bcfg["grid_charge"].split(".", 1)[0]
            await _order(hass, out, step, "battery_grid", dom, f"turn_{want}", {"entity_id": bcfg["grid_charge"]})


async def _ev_now_done(hass, ev, act):
    """'Charge now' is a one-off: once the car reaches its target, or is unplugged after it was
    plugged in during 'now', the EV mode goes back to the mode it came from (its 'previous')."""
    if act is None or not ev:
        return {}
    st = hass.states.get("select.mpc_heating_ev_mode")
    if st is None or st.state != "now":
        act.pop("ev_now_seen", None)
        return {}
    connected = bool(ev.get("connected"))
    if connected:
        act["ev_now_seen"] = True
    reason = (ev.get("charge") or {}).get("reason")
    if not (reason == "at target" or (not connected and act.get("ev_now_seen"))):
        return {}
    prev = st.attributes.get("previous") or "cheapest"
    prev = "cheapest" if prev == "now" else prev
    try:
        await _svc(hass, "select", "select_option", {"entity_id": "select.mpc_heating_ev_mode", "option": prev})
    except Exception as err:          # noqa: BLE001
        return {"errors": {"ev_mode": repr(err)}}
    act.pop("ev_now_seen", None)
    return {"ev_mode_back": prev}


async def _ev_write(hass, ev, act=None):
    """Write the EV plan's current (A) to the charger's current-limit entity when 'EV charging
    control' is on (the engine only sends a command then). Clamped to the entity's range; only when it
    changes by >= 0.5 A. When control is switched off after HeatMind steered, the current goes back
    to the maximum once (hand back: the car charges as without HeatMind).
    Returns {"ev_current": A} or {"errors": {"ev_current": ...}}."""
    cmd = (ev or {}).get("cmd")
    if (not cmd or not cmd.get("entity")) and act is not None and act.get("ev_controlled") and (ev or {}).get("restore"):
        cmd = ev["restore"]
        act["ev_controlled"] = False
    elif cmd and cmd.get("entity") and act is not None:
        act["ev_controlled"] = True
    if not cmd or not cmd.get("entity"):
        return {}
    ent = cmd["entity"]
    st = hass.states.get(ent)
    if st is None or st.state in ("unavailable", "unknown"):
        return {"skipped": [f"ev: {ent} {'missing' if st is None else st.state}"]}
    a = float(cmd["amps"])
    lo, hi = _f(st.attributes.get("min")), _f(st.attributes.get("max"))
    if lo is not None:
        a = max(a, lo)
    if hi is not None:
        a = min(a, hi)
    cur = _f(st.state)
    if cur is not None and abs(cur - a) < 0.5:
        return {"ev_current": a, "ev_unchanged": True}
    try:
        await _svc(hass, ent.split(".", 1)[0], "set_value", {"entity_id": ent, "value": a})
    except Exception as err:          # noqa: BLE001
        _LOGGER.warning("mpc_heating: EV current %s -> %s failed: %r", ent, a, err)
        return {"errors": {"ev_current": repr(err)}}
    return {"ev_current": a}


async def _export_cap_write(hass, blk, act=None):
    """Write the export cap (number value or zero-export switch) while 'Export cap at negative
    prices' is on; when it is switched off after HeatMind capped, the normal value comes back once."""
    blk = blk or {}
    cmd = blk.get("cmd")
    if not cmd and act is not None and act.get("export_capped") and blk.get("entity"):
        cmd = {"entity": blk["entity"], "value": "off" if blk["entity"].split(".")[0] in ("switch", "input_boolean")
               else blk.get("normal")}
        act["export_capped"] = False
        if cmd["value"] is None:
            return {}
    elif cmd and act is not None:
        act["export_capped"] = bool(blk.get("active"))
    if not cmd:
        return {}
    ent, val = cmd["entity"], cmd["value"]
    st = hass.states.get(ent)
    if st is None or st.state in ("unavailable", "unknown"):
        return {"skipped": [f"export cap: {ent} {'missing' if st is None else st.state}"]}
    dom = ent.split(".", 1)[0]
    try:
        if dom in ("switch", "input_boolean"):
            if st.state != val:
                await _svc(hass, dom, "turn_on" if val == "on" else "turn_off", {"entity_id": ent})
        else:
            cur = _f(st.state)
            if cur is None or abs(cur - float(val)) >= 0.5:
                await _svc(hass, dom, "set_value", {"entity_id": ent, "value": float(val)})
    except Exception as err:          # noqa: BLE001
        return {"errors": {"export_cap": repr(err)}}
    return {"export_cap": val}


async def async_apply_plan(hass: HomeAssistant, entry, zones, plan_summary, cfg, act=None) -> dict:
    """Write the first plan step (zones, supply, master gate, boiler) — only when marker on.

    ``act`` is the engine's persisted actuator state (overrides, master write quota, last writes);
    when given, zone overrides are honoured (the zone keeps its manual setpoint) and master writes
    respect the daily quota + manual-override hold (control.master_write_decision, AppDaemon parity).

    Returns {"wrote": bool, "gate": ..., "boiler": ...}. Never raises.
    """
    # EV charging is steered by its own switch ('EV charging control'), also while the heating is in
    # shadow: the car does not depend on the heating plan
    _ev_blk = ((plan_summary or {}).get("extras") or {}).get("ev") or {}
    ev_back = await _ev_now_done(hass, _ev_blk, act)
    ev_out = await _ev_write(hass, _ev_blk, act)
    if ev_back.get("ev_mode_back"):
        ev_out = {**ev_out, "ev_mode_back": ev_back["ev_mode_back"]}
    xo = await _export_cap_write(hass, (plan_summary or {}).get("export_cap"), act)
    for k, v in xo.items():
        if k in ("errors", "skipped") and k in ev_out:
            ev_out[k] = {**ev_out[k], **v} if isinstance(v, dict) else ev_out[k] + v
        else:
            ev_out[k] = v
    marker = hass.states.get(MARKER)
    if marker is None or marker.state != "on":
        return {"wrote": False, "reason": "marker off (shadow)", **ev_out}
    if plan_summary.get("error"):
        return {"wrote": False, "reason": f"plan error: {plan_summary['error']}"}
    out = {"wrote": True, **ev_out}
    # fallback: only the zone setpoints are written, and the engine has set them to the preference
    # (the normal setpoints) - nothing MPC-specific (supply, master gate, boiler, fan, blinds)
    fallback = plan_summary.get("fallback")
    if fallback:
        out["reason"] = f"fallback: {fallback} (zones terug naar normaal)"

    async def step(name, coro):
        """Losse write: een falende entiteit (bv. Tuya offline) mag de andere actuatoren niet blokkeren."""
        try:
            await coro
        except Exception as err:
            _LOGGER.warning("mpc_heating: write %s gefaald: %r", name, err)
            out.setdefault("errors", {})[name] = repr(err)

    extras = plan_summary.get("extras") or {}
    cooling = extras.get("cooling") or {}
    # in an active cooling branch the valve setpoints replace the heating plan setpoints
    cool_sps = (cooling.get("setpoints") or {}) if cooling.get("active") and not fallback else {}
    # split-unit rooms (hvac_split) get their setpoint from the split decision instead
    split_sps = (extras.get("split") or {}).get("setpoints") or {}
    plan_zones = plan_summary.get("zones") or {}
    no_reading = set(plan_summary.get("no_reading") or []) | set(plan_summary.get("no_pref") or [])
    for z, info in zip(zones, plan_zones.values()):
        zid = z.get("id")
        sp = split_sps[zid] if zid in split_sps else cool_sps.get(zid, (info or {}).get("sp_now"))
        if z.get("name") in no_reading:
            out.setdefault("skipped", []).append(z.get("name"))   # no temperature reading: leave it alone
            continue
        if z.get("climate") and sp is not None:
            if act is not None and (info or {}).get("override"):
                continue                      # manual override active: leave the zone alone
            async def _wz(z=z, sp=sp):
                st = hass.states.get(z["climate"])
                v = float(sp)
                lo = hi = None
                if st is not None:   # clamp aan min/max van de thermostaat (anders temp_out_of_range)
                    lo = _f(st.attributes.get("min_temp"))
                    hi = _f(st.attributes.get("max_temp"))
                    if lo is not None:
                        v = max(lo, v)
                    if hi is not None:
                        v = min(hi, v)
                # record BEFORE the call: the state_changed event fires while the call is still
                # awaiting, and must recognise this as our own write (not a manual override)
                ctx = _own_context()
                if act is not None:
                    act.setdefault("zone_last_written", {})[z["climate"]] = [v, time.time(), getattr(ctx, "id", None)]
                try:
                    await _set_temperature(hass, z["climate"], v, context=ctx)
                except Exception as err:
                    raise RuntimeError(f"set_temperature {z['climate']} = {v} (plan {sp}, min {lo}, max {hi}): {err}") from err
            await step(f"zone:{z.get('climate')}", _wz())
    if fallback:
        return out
    # persistent notifications queued by the engine (season flip, cooling notes)
    if act is not None and act.get("notify"):
        for nid, title, msg in act.pop("notify"):
            await step("notify", _svc(hass, "persistent_notification", "create",
                                      {"notification_id": nid, "title": title, "message": msg}))
    # hand heating (CV-modus Verwarmen): the heat pump goes / stays on heating, also in summer
    if cooling.get("hand_heat"):
        ccfg = (cfg.get("extras") or {}).get("cooling") or {}
        wm = ccfg.get("work_mode")
        if wm and ccfg.get("work_heat") and (hass.states.get(wm) is None or hass.states.get(wm).state != ccfg.get("work_heat", "Hot Water + Heating")):
            await step("cooling:workmode", _svc(hass, "select", "select_option",
                                               {"entity_id": wm, "option": ccfg.get("work_heat", "Hot Water + Heating")}))
        clim = ccfg.get("climate")
        if clim and hass.states.get(clim) is not None and hass.states.get(clim).state not in ("heat", "unavailable", "unknown"):
            await step("cooling:hvac", _svc(hass, "climate", "set_hvac_mode", {"entity_id": clim, "hvac_mode": "heat"}))
    # cooling: hvac mode on the heat pump + cooling supply setpoint
    if cooling.get("active"):
        ccfg = (cfg.get("extras") or {}).get("cooling") or {}
        # the water first: a heat pump that starts cooling with the temperature of last time can be too cold for the dew point
        if cooling.get("running") and ccfg.get("setpoint") and cooling.get("supply") is not None:
            await step("cooling:supply", _svc(hass, "number", "set_value",
                                             {"entity_id": ccfg["setpoint"], "value": cooling["supply"]}))
        clim = ccfg.get("climate")
        cst = hass.states.get(clim) if clim else None
        # water of an unknown temperature can make pipes wet: then it does not start
        refused = cooling.get("hvac") == "cool" and "cooling:supply" in (out.get("errors") or {})
        if clim and not refused and cooling.get("hvac") in ("cool", "off", "heat") and cst is not None \
                and cst.state not in ("unavailable", "unknown") and cst.state != cooling["hvac"]:
            await step("cooling:hvac", _svc(hass, "climate", "set_hvac_mode",
                                           {"entity_id": clim, "hvac_mode": cooling["hvac"]}))
        wm = ccfg.get("work_mode")
        target = {"heat": ccfg.get("work_heat"), "cool": ccfg.get("work_cool"),
                  "off": ccfg.get("work_off")}.get(cooling.get("hvac"))
        wst = hass.states.get(wm) if wm else None
        if wm and target and not refused and wst is not None and wst.state not in ("unavailable", "unknown") and wst.state != target:
            await step("cooling:workmode", _svc(hass, "select", "select_option",
                                               {"entity_id": wm, "option": target}))
        out["cooling"] = {k: cooling.get(k) for k in ("hvac", "running", "supply", "blocked")}
    # split units (airco per room ticked hvac_split): hvac mode + setpoint on the room's climate
    # entity; the setpoint itself is written in the zone loop above via split_sps
    sex = extras.get("split") or {}
    if sex:
        from moprecont.house import slug
        split_on = sex.get("on") or {}
        for r in (cfg.get("rooms") or []):
            if "hvac_split" not in (r.get("emitter_types") or []) or not r.get("climate"):
                continue
            zid = slug(r.get("name") or r.get("id"))
            clim = r["climate"]
            st = hass.states.get(clim)
            if st is None or st.state in ("unavailable", "unknown"):
                continue
            want = "cool" if split_on.get(zid) else "heat"
            if st.state != want and want in (st.attributes.get("hvac_modes") or []):
                await step(f"split:hvac:{zid}", _svc(hass, "climate", "set_hvac_mode",
                                                     {"entity_id": clim, "hvac_mode": want}))
                out.setdefault("split", {})[zid] = want
    # fan (write only on a real change >= 3 %)
    fex = extras.get("fan") or {}
    fcfg = (cfg.get("extras") or {}).get("fan") or {}
    if fex.get("level") is not None and fex.get("toggle_on", True) and fcfg.get("entity") \
            and _writable(hass, fcfg["entity"], out, "fan"):
        cur = fex.get("current")
        if cur is None or abs(float(cur) - float(fex["level"])) >= 3:
            await step("fan", _svc(hass, "fan", "set_percentage",
                                   {"entity_id": fcfg["entity"], "percentage": int(round(float(fex["level"])))}))
            out["fan"] = fex["level"]
    # blinds (fixed night/day transitions at once, free moves throttled in the decision)
    bex = extras.get("blinds") or {}
    bcfg = (cfg.get("extras") or {}).get("blinds") or {}
    if bex.get("position") is not None and bex.get("reason") != "handmatig bediend" and bcfg.get("entity"):
        cur = bex.get("current")
        covers = [e for e in bcfg.get("covers") or [bcfg["entity"]] if _writable(hass, e, out, "blinds")]
        if covers and (cur is None or abs(float(cur) - float(bex["position"])) >= 5):
            await step("blinds", _svc(hass, "cover", "set_cover_position",
                                      {"entity_id": covers, "position": int(round(float(bex["position"])))}))
            out["blinds"] = bex["position"]
    # home battery: only with 'Battery control' on (default off = the plan is shadow), never in fallback
    if act is not None:
        act["bat_sent"] = {}
    await _battery_write(hass, cfg, plan_summary.get("battery") or {}, out, step, fallback, act)
    sent = out.pop("battery_sent", {})
    if act is not None:
        act["bat_sent"] = sent
        if act.get("bat_resent"):
            out["battery_resent"] = act["bat_resent"]
    # supply setpoint (aanvoer) — bij een unavailable Tuya-number faalt dit los, de rest gaat door
    # summer / hand cooling or off: no heating writes (AppDaemon cool_heat_veto)
    heat_veto = bool(cooling.get("active"))
    sup_ent = cfg.get("supply_setpoint") if not heat_veto else None
    sup = plan_summary.get("sup_now")
    if sup_ent and sup is not None:
        sst = hass.states.get(sup_ent)
        lo = _f(sst.attributes.get("min")) if sst is not None else None
        hi = _f(sst.attributes.get("max")) if sst is not None else None
        sup = float(sup)
        if lo is not None:
            sup = max(lo, sup)
        if hi is not None:
            sup = min(hi, sup)
        out["supply"] = sup
        out["supply_writable"] = sst is not None and sst.state not in ("unavailable", "unknown")
        if _writable(hass, sup_ent, out, "supply"):
            await step("supply", _svc(hass, "number", "set_value", {"entity_id": sup_ent, "value": sup}))
        if act is not None:
            if out["supply_writable"] and "supply" not in (out.get("errors") or {}):
                act["last_supply_ok"] = sup
                act["wake_failures"] = 0
            else:
                act["pending_supply"] = sup        # restored by the wake procedure once it is back

    # master thermostat gate
    master = cfg.get("master") if not heat_veto else None
    if master and _writable(hass, master, out, "master"):
        mst = hass.states.get(master)
        meas = (plan_summary.get("measured") or {})
        ctrl_names = [z["name"] for z in zones]
        house_avg = sum((meas.get(n) if meas.get(n) is not None else 20.0) for n in ctrl_names) / max(len(ctrl_names), 1)
        # a thermostat without a reading (state 'unknown', attributes gone after a restart) used to
        # give None here and crash the whole write step - and with it the boiler write after it
        master_temp = _num(mst)
        if master_temp is None:
            master_temp = _num_attr(mst, "current_temperature")
        if master_temp is None:
            master_temp = house_avg
        gate = control.gate_decision(plan_summary.get("need_w") or 0.0,
                                     prev=_gate_state.get(entry.entry_id),
                                     gate_on_w=float(cfg.get("gate_on_w", 400)),
                                     gate_off_w=float(cfg.get("gate_off_w", 100)))
        veto = plan_summary.get("gate_veto")
        if gate == "on" and veto:
            gate = "off"                     # residents first: no heat into a house that is already warm
            out["gate_veto"] = veto
        if veto and act is not None and act.get("gate_veto") != veto:
            act.setdefault("events", []).append({"t": int(time.time()),
                                                 "text": f"Warmtepomp niet vrijgegeven: {veto}"})
        if act is not None:
            act["gate_veto"] = veto
        _gate_state[entry.entry_id] = gate
        ml = plan_summary.get("master_learn") or {}
        sp = control.master_setpoint(gate, master_temp, house_avg,
                                     offset=float(ml.get("margin") or cfg.get("master_offset", 0.8)))
        if ml.get("sweep") is not None:
            # learning session: master offset sweep above the highest planned zone setpoint, until the
            # release curve (x90) is known (AppDaemon learn_master_offset)
            zsp = [float(v.get("sp_now")) for v in (plan_summary.get("zones") or {}).values()
                   if v and v.get("sp_now") is not None]
            if zsp:
                sp = round(min(25.0, max(zsp) + float(ml["sweep"])), 1)
                gate = "learn"
        if sp is not None:
            out["master_sp"] = sp
            if act is not None:
                allowed, why = control.master_write_decision(
                    time.time(), act.setdefault("master_writes", {}),
                    quota=int(cfg.get("master_max_writes", 30)),
                    override_until_ts=float(act.get("master_override") or 0.0),
                    last_write_ts=float(act.get("master_last_write") or 0.0))
                if not allowed:
                    out["gate"] = gate
                    out["gate_skipped"] = why
                else:
                    # own write recorded before the call (see the zone writes above)
                    mctx = _own_context()
                    act.setdefault("zone_last_written", {})[master] = [float(sp), time.time(), getattr(mctx, "id", None)]
                    await step("master", _set_temperature(hass, master, sp, context=mctx))
                    if "master" not in (out.get("errors") or {}):   # a failed write must not block the retry
                        act["master_last_write"] = time.time()
                        act["master_writes"]["n"] = int(act["master_writes"].get("n", 0)) + 1
                    out["gate"] = gate
            else:
                await step("master", _set_temperature(hass, master, sp))
                out["gate"] = gate

    # DHW boiler: full price-rank plan + comfort floor + min_move throttle when configured
    # via extras.boiler, else the simple band fallback (control.boiler_target)
    bex2 = extras.get("boiler") or {}
    bcfg2 = (cfg.get("extras") or {}).get("boiler") or {}
    bent = bcfg2.get("entity") or (cfg.get("boiler") or {}).get("entity")
    # the Goals/Heating switch "HeatMind sets the boiler temperature" (and an own toggle in the
    # boiler block) decide whether HeatMind touches the boiler at all; it used to be ignored
    bsw = hass.states.get(ENT_BOILER)
    btog = bcfg2.get("toggle")
    boiler_on = (bsw is None or bsw.state == "on") and \
        (not btog or (hass.states.get(btog) is not None and hass.states.get(btog).state == "on"))
    if bent and not boiler_on:
        out["boiler_skipped"] = "boiler-schakelaar uit"
    # the engine planned the boiler but decided not to write this cycle (less than 0.5 K change, or
    # the write throttle): leave it. This used to fall through to the band fallback below and write
    # its minimum (45 °C) every such cycle, undoing the plan an hour at a time.
    held = bool(bex2) and not (bex2.get("allowed") and bex2.get("sp") is not None)
    if bent and held:
        out["boiler_held"] = bex2.get("reason")
    if bent and boiler_on and not held and _writable(hass, bent, out, "boiler"):
        if bex2 and bex2.get("allowed") and bex2.get("sp") is not None:
            target, why = bex2["sp"], bex2.get("reason")
        else:
            boiler = cfg.get("boiler") or {}
            tank = _num(hass.states.get(boiler.get("tank"))) if boiler.get("tank") else None
            target = control.boiler_target(boiler.get("bands") or [[1.01, boiler.get("min", 45.0)]],
                                           plan_summary.get("price") or 0.30, tank_temp=tank,
                                           comfort_floor_c=float(boiler.get("comfort_floor_c", 50.0)),
                                           very_cheap=float(boiler.get("very_cheap", 0.05)),
                                           min_c=float(boiler.get("min", 45.0)),
                                           max_c=float(boiler.get("max", 60.0)))
            why = "band fallback"
        bst = hass.states.get(bent)
        target = float(target)
        if bst is not None:   # clamp to the entity's own limits (number: min/max, water_heater: min_temp/max_temp)
            lo = _f(bst.attributes.get("min", bst.attributes.get("min_temp")))
            hi = _f(bst.attributes.get("max", bst.attributes.get("max_temp")))
            target = max(lo, target) if lo is not None else target
            target = min(hi, target) if hi is not None else target
        if bent.startswith("water_heater."):
            await step("boiler", _svc(hass, "water_heater", "set_temperature",
                                      {"entity_id": bent, "temperature": target}))
        else:
            await step("boiler", _svc(hass, bent.split(".", 1)[0] if bent.startswith("input_number.") else "number",
                                      "set_value", {"entity_id": bent, "value": target}))
        out["boiler"] = target
        out["boiler_reason"] = why
    # boost ('powerful') for the evening showers: on only while the deadline plan asks for it
    boost = bex2.get("boost") if isinstance(bex2.get("boost"), dict) else None
    if boost and boiler_on and boost.get("entity") and _writable(hass, boost["entity"], out, "boost"):
        await _apply_boost(hass, boost, out, step, act)
    # als er iets misging bij het schrijven: probeer de warmtepomp wakker te maken (los van de andere writes)
    if out.get("errors") and act is not None:
        try:
            await wake_heat_pump(hass, cfg, act, force=True)
        except Exception:
            pass
    return out
