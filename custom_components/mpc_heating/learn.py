"""Learn-excitation (learn_auto) for the HACS integration — pure decision logic.

When trust is high and the daily probe budget remains, one zone gets a small setpoint
offset for a while to excite the system, so the fit keeps learning. The AppDaemon app does
this with learn_probe_target/learn_auto_scale/learn_auto_budget; this is the pure decision
function (the engine applies the offset and records the probe).
"""


def decide_probe(now, track, zone_ids, cfg):
    """Return (zone_index, delta_k) for one probe now, or None.

    cfg keys: learn_auto (bool), learn_auto_scale, learn_auto_budget (fraction of day),
    learn_probe_target (K spread to excite towards), probe_min_hours (min interval).
    """
    if not cfg.get("learn_auto", False):
        return None
    alpha = track.get("alpha_mean")
    if alpha is None or alpha < 0.8:
        return None
    last = (track.get("probes") or {}).get("last")
    min_h = float(cfg.get("probe_min_hours", 6)) * 3600
    if last is not None and now - last < min_h:
        return None
    used = (track.get("probes") or {}).get("used_today", 0.0)
    budget = float(cfg.get("learn_auto_budget", 0.15))
    if used >= budget:
        return None
    # pick the zone with the lowest authority that is still trusted, to learn most there
    alphas = track.get("alpha") or [1.0] * len(zone_ids)
    z = int(min(range(len(zone_ids)), key=lambda i: alphas[i]))
    scale = float(cfg.get("learn_auto_scale", 0.25))
    target = float(cfg.get("learn_probe_target", 40))
    delta = round(scale * target / 100.0, 2) * (1 if z % 2 == 0 else -1)
    return z, delta


def register_probe(track, now, cfg):
    """Record that a probe fired now; returns the updated track dict."""
    probes = track.setdefault("probes", {})
    probes["last"] = now
    day = now // 86400
    if probes.get("day") != day:
        probes["day"] = day
        probes["used_today"] = 0.0
    probes["used_today"] = probes.get("used_today", 0.0) + float(cfg.get("probe_cost", 0.01))
    return track
