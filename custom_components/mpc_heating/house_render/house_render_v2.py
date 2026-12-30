#!/usr/bin/env python3
"""house_render_v2.py — generaliseerde huistekening + interactief overzicht (V2).

Uit huis.yaml (kamers, verdiepingen, buren, rollen) + installatie.yaml (installatie)
+ snapshot.json (live waarden) genereert dit:
  1. een verzorgde architecturale doorsnede als SVG (muurdikte, kozijnen,
     dakoversteek, vloerplaten, warmtekleur per kamer, radiatoren met gloed,
     thermostaten, pijlen: gemeten verliezen uit hf_* + muurwarmte uit dT),
  2. een zelfstandige HTML-pagina met tabs (doorsnede met zoom + sankey),
     tooltips per kamer en stromende leidingen,
  3. binnen het ontwerp: elk label is een slot dat in Home Assistant door de
     bestaande house.html-LABELS-motor live gevuld wordt.

Onzekerheid: muurpijlen zijn de enige geschatte tak (UA-prior x gemeten dT);
verliestakken zijn gemeten (hf_*). De sankey normaliseert de takken op de
gemeten balans en toont de ruwe waarden in de tooltip.
"""
import math
import re
from .house_render import lijst, ordenen

# ------------------------------------------------------------------ palet & hulpjes
BG, LIJN, MUTE = "#14181D", "#EAF0F4", "#9DB0BF"
WALL, SLAB = "#3B4955", "#46545F"
WARM, SETC, LOSS = "#FF8A3D", "#FFB27D", "#FF8F73"
AIR, WATER, ZONC, SLAGC, GREEN, BLUE = "#8CCB9B", "#7FB0C4", "#CFAE57", "#F2C14E", "#7FB6A6", "#7FB0C4"
INTERN = "#C9A0DC"   # paars: interne warmtestroom tussen kamers (teken in de pill = richting)

# live-slots: elk label dat in Home Assistant live meebeweegt registreert zich hier
SLOTS = []   # {"e": entity, "a": attribute?, "p": prefix?, "s": suffix?, "u": unit?, "d": decimalen?, "k": factor?, "m": multi?}
ZONES = {}   # {zone: {"t": temperatuur-entity, "rad": klep-entity}}
ZOOMS = []   # [(label, "x y w h")]: the zoom buttons for this house (one per floor)
EXISTING = set()   # entity ids that exist in HA; empty = unknown (no filtering)


def _real(ent):
    """The entity id when it exists in HA (or nothing is known), else None: a pill or value that
    points at a missing entity must not look clickable."""
    if not ent:
        return None
    return ent if (not EXISTING or ent in EXISTING) else None


def _slot(spec, klik=True):
    """Registreer een live slot en geef de attributen terug; klik=True maakt de tekst zelf klikbaar."""
    spec = {k: v for k, v in (spec or {}).items() if v}
    if spec.get("e") and not _real(spec["e"]):
        spec.pop("e")
    if spec.get("m"):
        spec["m"] = [m for m in spec["m"] if _real(m[0])]
        if not spec["m"]:
            spec.pop("m")
    if not spec.get("e") and not spec.get("m"):
        return ""
    SLOTS.append(spec)
    a = f' data-slot="{len(SLOTS) - 1}"'
    if klik and spec.get("e") and not spec.get("m"):
        a += f' class="klik" data-entity="{spec["e"]}"'
    return a


def warmte_kleur(t, tmin=18.0, tmax=25.0):
    """Kamerkleur op temperatuur: koel blauwgrijs -> warm amber (subtiel)."""
    f = max(0.0, min(1.0, (t - tmin) / (tmax - tmin))) if isinstance(t, (int, float)) else 0.5
    r = int(0x2B + f * (0x5F - 0x2B)); g = int(0x3A + f * (0x46 - 0x3A)); b = int(0x4A + f * (0x30 - 0x4A))
    return f"#{r:02X}{g:02X}{b:02X}"


def tekst(x, y, s, size=14, fill=LIJN, anchor="middle", weight="normal", extra=""):
    return (f'<text x="{x:.0f}" y="{y:.0f}" text-anchor="{anchor}" font-size="{size}" '
            f'fill="{fill}" font-weight="{weight}"{extra}>{s}</text>')


def pill(x, y, s, kleur=MUTE, w=None, entity=None, live=None):
    """Pill met waarde; klikbaar (HA-popup); met live ververst de pagina hem."""
    if not entity and isinstance(live, dict) and live.get("e") and not live.get("m"):
        entity = live["e"]
    entity = _real(entity)
    w = w or (len(s) * 7.6 + 16)
    klik = f' class="klik" data-entity="{entity}"' if entity else ""
    slot = _slot(live, klik=False) if live else ""
    return (f'<g{klik}{slot}><rect x="{x - w / 2:.0f}" y="{y - 13:.0f}" width="{w:.0f}" height="24" rx="10" '
            f'fill="rgba(20,24,29,.72)" stroke="{kleur}" stroke-opacity=".55"/>'
            + tekst(x, y + 5, s, 13, kleur, weight="600") + "</g>")


def radiator(x, y, aan=False, kid=None, ent=None):
    kleur = WARM if aan else "#55636E"
    rad = f' data-rad="{ent}"' if ent else ""
    verborg = "" if aan else ' style="display:none"'
    glow = (f'<circle cx="{x:.0f}" cy="{y - 4:.0f}" r="46" fill="url(#gloed)" class="glow"{rad}{verborg}/>'
            if (aan or ent) else "")
    fins = "".join(f'<rect x="{x - 22 + 7 * i:.0f}" y="{y - 13:.0f}" width="3.5" height="26" fill="{kleur}"/>'
                   for i in range(7))
    return (glow +
            f'<rect x="{x - 26:.0f}" y="{y - 16:.0f}" width="52" height="32" rx="3" fill="{BG}" '
            f'stroke="{kleur}" stroke-width="2"/>' + fins +
            f'<rect x="{x + 22:.0f}" y="{y - 22:.0f}" width="6" height="7" rx="2" fill="{kleur}"/>')


def thermostaat(x, y, sp=None, label=True):
    """Wall thermostat: rounded unit with a dial arc (and, in the legend, the setpoint above it)."""
    s = f"{sp:.1f}" if isinstance(sp, (int, float)) else "–"
    return (f'<rect x="{x - 15:.0f}" y="{y - 15:.0f}" width="30" height="30" rx="8" fill="{BG}" '
            f'stroke="{SETC}" stroke-width="2"/>'
            f'<path d="M{x - 8:.1f} {y + 5:.1f} A9 9 0 1 1 {x + 8:.1f} {y + 5:.1f}" fill="none" '
            f'stroke="{SETC}" stroke-width="2.2" stroke-linecap="round"/>'
            f'<line x1="{x:.0f}" y1="{y:.0f}" x2="{x + 5:.1f}" y2="{y - 5:.1f}" stroke="{SETC}" '
            f'stroke-width="2" stroke-linecap="round"/>'
            + (tekst(x, y - 24, s, 13, SETC, weight="600") if label else ""))


def cilinder(x, y, w, h, kleur, temp=None, coil=False, lvl_max=60.0):
    """Insulated storage cylinder: shell, domed ends, stratified fill up to the temperature,
    an optional heat-exchanger coil (DHW tank)."""
    r = w / 2
    out = [f'<rect x="{x - 5:.0f}" y="{y - 5:.0f}" width="{w + 10:.0f}" height="{h + 10:.0f}" rx="{r + 5:.0f}" '
           f'fill="#1A2027" stroke="#2F3944" stroke-width="2"/>',                  # insulation jacket
           f'<rect x="{x:.0f}" y="{y:.0f}" width="{w:.0f}" height="{h:.0f}" rx="{r:.0f}" fill="{BG}" '
           f'stroke="{kleur}" stroke-width="2.5"/>']
    if isinstance(temp, (int, float)):
        f = max(0.15, min(1.0, temp / lvl_max))
        hh = (h - 8) * f
        out.append(f'<rect x="{x + 4:.0f}" y="{y + 4 + (h - 8 - hh):.0f}" width="{w - 8:.0f}" height="{hh:.0f}" '
                   f'rx="{r - 4:.0f}" fill="url(#heetwater)" opacity=".85"/>')
    if coil:
        cy0 = y + h * 0.58
        d = " ".join(f"{'M' if i == 0 else 'L'}{x + 9 + (w - 18) * (i % 2):.0f} {cy0 + i * 7:.0f}" for i in range(6))
        out.append(f'<path d="{d}" fill="none" stroke="{SETC}" stroke-width="2" stroke-linejoin="round" opacity=".8"/>')
    for py in (y + 16, y + h - 16):                                             # ports
        out.append(f'<rect x="{x + w:.0f}" y="{py - 3:.0f}" width="9" height="6" rx="2" fill="{kleur}"/>')
    return "".join(out)


def ventilator(cx, cy, kleur, r=26):
    """Fan wheel: housing ring + three curved blades that spin together."""
    out = [f'<circle cx="{cx}" cy="{cy}" r="{r + 4}" fill="{BG}" stroke="{kleur}" stroke-width="2.5"/>',
           '<g class="wiek">']
    for a in (0, 120, 240):
        out.append(f'<path d="M{cx} {cy} C{cx + r * .23:.1f} {cy - r * .54:.1f} {cx + r * .85:.1f} {cy - r * .77:.1f} '
                   f'{cx + r:.1f} {cy - r * .31:.1f} C{cx + r * .7:.1f} {cy - r * .15:.1f} {cx + r * .31:.1f} {cy} {cx} {cy}Z" '
                   f'fill="{kleur}" opacity=".8" transform="rotate({a} {cx} {cy})"/>')
    out.append(f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="none"/></g>'
               f'<circle cx="{cx}" cy="{cy}" r="4.5" fill="{BG}" stroke="{kleur}" stroke-width="2"/>')
    return "".join(out)


def pomp(cx, cy, kleur):
    """Circulation pump symbol (circle with a triangle in the flow direction)."""
    return (f'<circle cx="{cx}" cy="{cy}" r="9" fill="{BG}" stroke="{kleur}" stroke-width="2"/>'
            f'<path d="M{cx - 4} {cy - 5} L{cx + 6} {cy} L{cx - 4} {cy + 5} Z" fill="{kleur}"/>')


def auto(x, y, kleur):
    """Side view of a car, bottom-left corner at (x, y)."""
    return (f'<path d="M{x} {y - 14} L{x + 4} {y - 26} Q{x + 8} {y - 30} {x + 16} {y - 30} L{x + 30} {y - 30} '
            f'L{x + 44} {y - 44} Q{x + 48} {y - 47} {x + 56} {y - 47} L{x + 92} {y - 47} Q{x + 100} {y - 47} {x + 106} {y - 41} '
            f'L{x + 120} {y - 28} L{x + 134} {y - 25} Q{x + 140} {y - 23} {x + 140} {y - 16} L{x + 140} {y - 10} '
            f'Q{x + 140} {y - 6} {x + 136} {y - 6} L{x + 4} {y - 6} Q{x} {y - 6} {x} {y - 10} Z" '
            f'fill="#1A2027" stroke="{kleur}" stroke-width="2.5" stroke-linejoin="round"/>'
            f'<path d="M{x + 36} {y - 30} L{x + 48} {y - 42} L{x + 72} {y - 42} L{x + 72} {y - 30} Z '
            f'M{x + 77} {y - 30} L{x + 77} {y - 42} L{x + 98} {y - 42} L{x + 110} {y - 30} Z" fill="{kleur}" opacity=".25"/>'
            + "".join(f'<circle cx="{x + cx}" cy="{y - 6}" r="11" fill="{BG}" stroke="{kleur}" stroke-width="2.5"/>'
                      f'<circle cx="{x + cx}" cy="{y - 6}" r="4" fill="{kleur}"/>' for cx in (30, 112)))


def vloerverwarming(x1, x2, y, aan=False):
    """Underfloor heating: a meandering pipe just above the floor of the room."""
    kleur = WARM if aan else "#55636E"
    n = max(3, int((x2 - x1) / 26))
    step = (x2 - x1) / n
    d = f"M{x1:.0f} {y:.0f}" + "".join(f" q{step / 2:.1f} {-8 if i % 2 else 8} {step:.1f} 0" for i in range(n))
    return f'<path d="{d}" fill="none" stroke="{kleur}" stroke-width="2.5" stroke-linecap="round"><title>underfloor heating</title></path>'


def convector(x, y, aan=False):
    kleur = WARM if aan else "#55636E"
    return (f'<rect x="{x - 26:.0f}" y="{y - 10:.0f}" width="52" height="20" rx="4" fill="{BG}" stroke="{kleur}" stroke-width="2"/>'
            + "".join(f'<line x1="{x - 18 + 9 * i:.0f}" y1="{y - 5:.0f}" x2="{x - 18 + 9 * i:.0f}" y2="{y + 5:.0f}" stroke="{kleur}" stroke-width="2"/>' for i in range(5))
            + '<title>convector</title>')


def airco_unit(x, y, kleur="#7FC8F8", label="split unit"):
    """Wall-mounted indoor unit (airco split or water fan coil) near the ceiling."""
    return (f'<rect x="{x - 34:.0f}" y="{y - 11:.0f}" width="68" height="22" rx="7" fill="{BG}" stroke="{kleur}" stroke-width="2"/>'
            f'<line x1="{x - 26:.0f}" y1="{y + 5:.0f}" x2="{x + 26:.0f}" y2="{y + 5:.0f}" stroke="{kleur}" stroke-width="1.5"/>'
            f'<title>{label}</title>')


def zonwering(x, y, n=1):
    """Blinds/sun screen on the facade window (n = covers in this room)."""
    kleur = "#E8C468"
    lam = "".join(f'<line x1="{x - 14:.0f}" y1="{y - 12 + 6 * i:.0f}" x2="{x + 14:.0f}" y2="{y - 12 + 6 * i:.0f}" stroke="{kleur}" stroke-width="2.5" stroke-linecap="round"/>' for i in range(4))
    return (f'<g><rect x="{x - 18:.0f}" y="{y - 18:.0f}" width="36" height="30" rx="3" fill="none" stroke="{kleur}" stroke-width="1.2" opacity=".6"/>{lam}'
            + (tekst(x + 22, y, f"×{n}", 11, kleur, "start") if n > 1 else "") + '<title>blinds</title></g>')


def radiator_passief(x, y, aan=False):
    """Radiator without a valve (follows the heating water): dashed, glows while the water flows."""
    kleur = WARM if aan else "#55636E"
    glow = f'<circle cx="{x:.0f}" cy="{y - 4:.0f}" r="40" fill="url(#gloed)" opacity=".7"/>' if aan else ""
    fins = "".join(f'<rect x="{x - 22 + 7 * i:.0f}" y="{y - 12:.0f}" width="3" height="24" fill="{kleur}" '
                   f'opacity=".8"/>' for i in range(7))
    return (glow + f'<rect x="{x - 26:.0f}" y="{y - 16:.0f}" width="52" height="32" rx="3" fill="{BG}" '
            f'stroke="{kleur}" stroke-width="2" stroke-dasharray="5 3"/>' + fins
            + tekst(x, y - 22, "no valve", 10, MUTE))


def pijl_intern(x1, y1, x2, y2, q):
    """Heat flow between two rooms: dotted purple arc, round dots, arrow at the receiving room."""
    lw = max(1.8, min(4.5, 1.8 + abs(float(q)) / 120.0))
    mx_, my_ = (x1 + x2) / 2 - (y2 - y1) * 0.25, (y1 + y2) / 2 - (x2 - x1) * 0.25
    d = f'M{x1:.0f} {y1:.0f} Q{mx_:.0f} {my_:.0f} {x2:.0f} {y2:.0f}'
    return (f'<path d="{d}" fill="none" stroke="#14181D" stroke-width="{lw + 3:.1f}" stroke-linecap="round" opacity=".6"/>'
            f'<path d="{d}" fill="none" stroke="{INTERN}" stroke-width="{lw:.1f}" stroke-linecap="round" '
            f'stroke-dasharray="0.1 {lw * 2.4:.1f}" class="intern"/>'
            f'<path d="{d}" fill="none" stroke="{INTERN}" stroke-width="{lw:.1f}" stroke-dasharray="0 999" '
            f'marker-end="url(#pijl)"/>')


def pijl_uit(x1, y1, x2, y2, q, cls="verlies"):
    """Heat loss to the outside: solid thick arrow through the wall with two heat waves at its tail."""
    lw = _lw(q) + 1.0
    hor = abs(x2 - x1) > abs(y2 - y1)
    waves = ""
    for k in (0, 1):
        if hor:
            wx = x1 + (x2 - x1) * (0.15 + 0.2 * k)
            waves += (f'<path d="M{wx:.0f} {y1 - 14:.0f} q4 4 0 8 q-4 4 0 8" fill="none" stroke="{LOSS}" '
                      f'stroke-width="1.6" opacity=".7"/>')
        else:
            wy = y1 + (y2 - y1) * (0.15 + 0.2 * k)
            waves += (f'<path d="M{x1 - 14:.0f} {wy:.0f} q4 -4 8 0 q4 4 8 0" fill="none" stroke="{LOSS}" '
                      f'stroke-width="1.6" opacity=".7"/>')
    return (f'<path d="M{x1:.0f} {y1:.0f} L{x2:.0f} {y2:.0f}" fill="none" stroke="#14181D" stroke-width="{lw + 4:.1f}" '
            f'stroke-linecap="round" opacity=".7"/>'
            f'<path class="{cls}" d="M{x1:.0f} {y1:.0f} L{x2:.0f} {y2:.0f}" fill="none" stroke="{LOSS}" '
            f'stroke-width="{lw:.1f}" stroke-linecap="round" marker-end="url(#pijl)"/>' + waves)


def pijl_hor(x1, x2, y, kleur, lw=2.5, cls=""):
    """Horizontal flow arrow: a gentle arc with a halo underneath so it reads on any room colour."""
    c = f' class="{cls}"' if cls else ""
    d = f'M{x1:.0f} {y:.0f} Q{(x1 + x2) / 2:.0f} {y - 10:.0f} {x2:.0f} {y:.0f}'
    return (f'<path d="{d}" fill="none" stroke="#14181D" stroke-width="{lw + 3:.1f}" stroke-linecap="round" opacity=".7"/>'
            f'<path{c} d="{d}" fill="none" stroke="{kleur}" stroke-width="{lw:.1f}" stroke-linecap="round" '
            f'marker-end="url(#pijl)"/>')


def pijl_vert(x, y1, y2, kleur, lw=2.5, cls=""):
    c = f' class="{cls}"' if cls else ""
    d = f'M{x:.0f} {y1:.0f} Q{x - 10:.0f} {(y1 + y2) / 2:.0f} {x:.0f} {y2:.0f}'
    return (f'<path d="{d}" fill="none" stroke="#14181D" stroke-width="{lw + 3:.1f}" stroke-linecap="round" opacity=".7"/>'
            f'<path{c} d="{d}" fill="none" stroke="{kleur}" stroke-width="{lw:.1f}" stroke-linecap="round" '
            f'marker-end="url(#pijl)"/>')


def _lw(q):
    """Arrow width by flow size: thin for a few W, thick for ~1 kW."""
    return max(1.6, min(6.0, 1.6 + abs(float(q)) / 180.0))


# ------------------------------------------------------------------ de doorsnede
STATUS_ENT = "sensor.mpc_heating_status"   # HeatMind's own status sensor: the heat balance lives there


def infoblok(huis, inst, snap):
    """Left column, clear of the house: the heat balance now and the building envelope.

    Only real data: the snapshot of HeatMind's heat-flow model and the label values from the
    control settings. A row is clickable only when a real entity is behind it (the heat-balance
    rows open HeatMind's status sensor; price, ventilation and outside their own sensors).
    """
    hf = snap.get("hf", {})
    T = snap.get("T", {})
    binnen = [v for k, v in T.items() if k != "buiten" and isinstance(v, (int, float))]
    dT = snap.get("delta_t")
    if dT is None and binnen and T.get("buiten") is not None:
        dT = sum(binnen) / len(binnen) - T["buiten"]
    co2 = [v for v in snap.get("co2", {}).values() if v]
    X, W = 16, 272
    el = []

    def kaart(y, h, titel):
        el.append(f'<rect x="{X}" y="{y}" width="{W}" height="{h}" rx="12" fill="#1A2027" '
                  f'stroke="#2A323C" stroke-width="1.5"/>')
        el.append(tekst(X + 16, y + 26, titel, 13, MUTE, "start", "600"))

    def rij(y, icoon, lab, wrd, kleur=LIJN, ent=None, live=None):
        ent = _real(ent)
        el.append((f'<g class="klik" data-entity="{ent}">' if ent else "<g>")
                  + tekst(X + 18, y, icoon, 13, kleur, "start")
                  + tekst(X + 40, y, lab, 12.5, MUTE, "start")
                  + tekst(X + W - 16, y, wrd, 14, kleur, "end", "600", extra=_slot(live, klik=False) if live else "")
                  + "</g>")

    # ---- heat balance now
    kaart(84, 222, "Heat balance now")
    st = STATUS_ENT
    rij(132, "↓", "gains in", f"{hf.get('gains', 0):,.0f} W", WARM, st)
    rij(156, "↑", "losses out", f"{hf.get('losses', 0):,.0f} W", LOSS, st)
    sto = hf.get("storage", 0) or 0
    rij(180, "◐", "into the mass" if sto >= 0 else "from the mass", f"{abs(sto):,.0f} W", ZONC, st)
    rij(204, "Δ", "inside − outside", f"{dT:.1f} K" if dT is not None else "–", LIJN, st)
    rij(228, "≋", "ventilation", f"{snap.get('vent', 0):.0f} m³/h", AIR, inst.get("ent_vent"),
        {"e": inst.get("ent_vent"), "u": " m³/h"})
    rij(252, "●", "CO₂ (mean)", f"{sum(co2) / len(co2):,.0f} ppm" if co2 else "–", INTERN)
    rij(276, "€", "electricity", f"{snap.get('prijs', 0):.3f} /kWh", LIJN, inst.get("ent_prijs"),
        {"e": inst.get("ent_prijs"), "s": " /kWh", "d": 3})

    # ---- envelope: label value and the loss right now
    kaart(318, 200, "Envelope")
    y = 368
    for naam, sleutel, hfkey in (("walls", "rc_muren", "walls"), ("roof", "rc_dak", "roof"),
                                 ("floor", "rc_vloer", "floor"), ("windows", "u_ramen", "windows")):
        lab = inst.get(sleutel)
        q = hf.get(hfkey)
        if lab is None and not q:
            continue
        unit = "U" if sleutel == "u_ramen" else "Rc"
        lt = f"{unit} {float(lab):.1f}" if lab is not None else f"{unit} not set"
        el.append(tekst(X + 18, y, naam, 13, LIJN, "start", "600"))
        el.append(tekst(X + 96, y, lt, 12.5, ZONC if lab is not None else MUTE, "start"))
        el.append(tekst(X + W - 16, y, f"{q:,.0f} W" if q else "–", 13, LOSS, "end", "600"))
        if q and dT:
            el.append(tekst(X + W - 16, y + 16, f"≈ {q / dT:,.0f} W/K", 10.5, MUTE, "end"))
        y += 34
    el.append(tekst(X + 16, 506, "label values: Configure → The building", 10.5, "#66727D", "start"))

    # ---- plant: what the config flow says is installed (check it against the picture)
    rows = inst.get("plant_rows") or []
    if rows:
        def wrap(w):                               # long value: own lines under the label, split at commas
            if len(w) <= 22:
                return []
            out, cur = [], ""
            for part in w.split(", "):
                nxt = f"{cur}, {part}" if cur else part
                if cur and len(nxt) > 34:
                    out.append(cur + ",")
                    cur = part
                else:
                    cur = nxt
            return out + [cur]
        lines = sum(1 + len(wrap(w)) for _l, w, _o in rows)
        kaart(530, 56 + 22 * lines, "Plant (from the config flow)")
        y = 576
        for lab, wrd, ok in rows:
            el.append(tekst(X + 18, y, lab, 12, MUTE, "start"))
            col = LIJN if ok else "#66727D"
            wl = wrap(wrd)
            if wl:
                for ln in wl:
                    y += 22
                    el.append(tekst(X + 30, y, ln, 12, col, "start", "600"))
            else:
                el.append(tekst(X + W - 16, y, wrd, 12.5, col, "end", "600"))
            y += 22
        el.append(tekst(X + 16, y + 4, "change: Configure → The building / Rooms / Devices", 10.5, "#66727D", "start"))
    return el


def _drop_none(v):
    if isinstance(v, dict):
        return {k: _drop_none(x) for k, x in v.items() if x is not None}
    if isinstance(v, list):
        return [_drop_none(x) for x in v]
    return v


def doorsnede(huis, inst, snap):
    # values that are not known yet (a sensor without state right after setup) arrive as None:
    # drop them so every .get(key, default) below falls back instead of failing to format None
    snap = _drop_none(snap or {})
    SLOTS.clear()
    ZONES.clear()
    ent = lambda k: inst.get("ent_" + k)
    kamers = lijst(huis.get("kamers"))
    verdiepingen = sorted(lijst(huis.get("verdiepingen")), key=lambda v: v.get("niveau") or 0)
    buren = {k["id"]: (k.get("buren") or []) for k in kamers}
    T, SP, RH, CO2, RAD, HFL = (snap.get(k, {}) for k in ("T", "sp", "rh", "co2", "rad", "hf_loss"))
    DAK = inst.get("dak", "punt")

    # the house widens with the busiest floor (about 200 px per room), the canvas with it
    _per_floor = {}
    for k in kamers:
        _per_floor[k.get("verdieping")] = _per_floor.get(k.get("verdieping"), 0) + 1
    X0 = 330
    X1 = X0 + max(935, 205 * max(_per_floor.values() or [1]))
    CW = X1 + 335
    BAND, ZOLDER_H = 252, 168
    dakhoogte = 285 if DAK == "punt" else 52
    # with the plant in a room the attic is just the space under the pitched roof: no separate strip,
    # the top floor's ceiling is the attic floor, the fan sits central under the ridge and the roof is lower
    ROOF_ATTIC = DAK == "punt" and bool(inst.get("plant_room")) and \
        inst.get("plant_room") in {k.get("id") for k in kamers}
    saved = 0
    if ROOF_ATTIC:
        saved = ZOLDER_H + (dakhoogte - 230)
        ZOLDER_H, dakhoogte = 0, 230
    # three floors fit the default canvas; every extra floor makes it one band taller (from the bottom
    # up the house grows, so everything is shifted down instead of running off the top)
    extra = max(0, len(verdiepingen) - 3) * BAND
    bodem = 1299 + extra - saved
    H = 1540 + extra - saved
    banden, y = [], bodem
    for v in verdiepingen:
        banden.append((v, y - BAND, y))
        y -= BAND
    zolder_top = y - ZOLDER_H
    ZOOMS.clear()
    ZOOMS.append(("Overview", f"0 0 {CW} {H}"))
    ZOOMS.append(("Info", "6 74 292 720"))
    if ROOF_ATTIC:
        ZOOMS.append(("Attic", f"300 {zolder_top - dakhoogte - 40:.0f} {X1 - 205:.0f} {dakhoogte + 100:.0f}"))
    else:
        ZOOMS.append(("Attic", f"300 {zolder_top - 40:.0f} {X1 - 205:.0f} {ZOLDER_H + 120:.0f}"))
    _names = {0: "Ground floor", 1: "First floor", 2: "Second floor", 3: "Third floor"}
    for v, top, bot in reversed(banden):
        lvl = int(v.get("niveau") or 0)
        ZOOMS.append((_names.get(lvl, f"Floor {lvl}"), f"300 {top - 60:.0f} {X1 - 205:.0f} {BAND + 120:.0f}"))
    if DAK == "punt":
        dak_top = zolder_top - dakhoogte
    else:
        dak_top = zolder_top - dakhoogte

    el = []
    el.append(f'<rect width="{CW}" height="{H}" fill="{BG}"/>')

    # titelbalk
    el.append(tekst(24, 34, "HeatMind · house", 15, MUTE, "start", "600"))
    el.append(tekst(24, 58, f'from your HeatMind configuration · snapshot {snap.get("tijd", "")}', 12.5, "#66727D", "start"))
    el.append(tekst(CW - 24, 34, f'outside {T.get("buiten", 0):.1f} °C', 24, LIJN, "end", "600",
                    extra=_slot({"p": "outside ", "e": ent("buiten"), "s": " °C", "d": 1})))
    el.append(tekst(CW - 24, 58, f'⚡ {snap.get("prijs", 0):.3f} €/kWh', 13, MUTE, "end",
                    extra=_slot({"p": "⚡ ", "e": ent("prijs"), "s": " €/kWh", "d": 3})))

    # grond & bodem
    el.append(f'<rect x="0" y="{bodem}" width="{CW}" height="16" fill="{SLAB}"/>'
              f'<rect x="{X0}" y="{bodem}" width="{X1 - X0}" height="16" fill="url(#beton)"/>')
    for i in range(0, CW, 26):
        el.append(f'<line x1="{i}" y1="{bodem + 16}" x2="{i - 18}" y2="{bodem + 52}" stroke="#2A323C" stroke-width="3"/>')
    el.append(f'<line x1="0" y1="{bodem + 52}" x2="{CW}" y2="{bodem + 52}" stroke="#2A323C" stroke-width="2"/>')

    # dak
    if DAK == "punt":
        el.append(f'<path d="M{X0 - 42} {zolder_top} L{(X0 + X1) / 2} {dak_top} L{X1 + 42} {zolder_top}" '
                  f'fill="none" stroke="{LIJN}" stroke-width="6" stroke-linejoin="round"/>')
        el.append(f'<path d="M{X0 - 26} {zolder_top - 8} L{(X0 + X1) / 2} {dak_top + 14} L{X1 + 26} {zolder_top - 8}" '
                  f'fill="none" stroke="{WALL}" stroke-width="3" stroke-dasharray="9 6" opacity=".8"/>')
    else:
        el.append(f'<rect x="{X0 - 42}" y="{dak_top}" width="{X1 - X0 + 84}" height="46" fill="{SLAB}" '
                  f'stroke="{LIJN}" stroke-width="4"/>')
    if inst.get("pv") == "dak":
        if DAK == "punt":
            # panels lie on the (south) slope: rotated along the roof line, just above it
            xm, xr = (X0 + X1) / 2, X1 + 42
            ang = math.degrees(math.atan2(zolder_top - dak_top, xr - xm))
            for i in range(3):
                f = 0.22 + 0.22 * i
                cx = xm + f * (xr - xm)
                cy = dak_top + f * (zolder_top - dak_top) - 12
                el.append(f'<rect x="{cx - 48:.0f}" y="{cy - 7:.0f}" width="96" height="14" rx="3" fill="#2B2A1F" '
                          f'stroke="{ZONC}" stroke-width="2.5" transform="rotate({ang:.1f} {cx:.0f} {cy:.0f})"><title>solar panels</title></rect>')
        else:
            for i in range(3):
                el.append(f'<rect x="{X0 + 170 + 130 * i}" y="{dak_top - 18}" width="96" height="14" rx="3" fill="#2B2A1F" '
                          f'stroke="{ZONC}" stroke-width="2.5" transform="rotate(-12 {X0 + 218 + 130 * i} {dak_top - 11})"><title>solar panels</title></rect>')

    # schil: muren met dikte, vloerplaten
    D = 14
    el.append(f'<rect x="{X0}" y="{zolder_top}" width="{X1 - X0}" height="{bodem - zolder_top}" '
              f'fill="none" stroke="{WALL}" stroke-width="{2 * D}"/>')
    el.append(f'<rect x="{X0}" y="{zolder_top}" width="{X1 - X0}" height="{bodem - zolder_top}" '
              f'fill="none" stroke="{LIJN}" stroke-width="1.6" opacity=".9"/>')
    for i, (v, top, bot) in enumerate(banden):
        # every floor is a concrete mass in the model (the heavy node of that floor)
        el.append(f'<rect x="{X0}" y="{top - 13:.0f}" width="{X1 - X0}" height="22" fill="#56636E"/>'
                  f'<rect x="{X0}" y="{top - 13:.0f}" width="{X1 - X0}" height="22" fill="url(#beton)"/>')
    # the heavy node of floor i is the slab it stands on: the ground slab for the ground floor,
    # the slab at the top of the floor below for the others
    _nm = {0: "ground floor", 1: "1st floor", 2: "2nd floor", 3: "3rd floor"}
    MASSLAB = [(X0 + 40, bodem - 1 if i == 0 else banden[i - 1][1] - 13,
                _nm.get(int(v.get("niveau") or i), f"floor {i}")) for i, (v, top, bot) in enumerate(banden)]

    # kamers per band
    pos = {}
    for v, top, bot in banden:
        ks = [k for k in kamers if k.get("verdieping") == v["id"]]
        volgorde = ordenen(ks, buren)
        ks = sorted(ks, key=lambda k: volgorde.index(k["id"]))
        # the plant room holds the equipment: give it at least a fair share of the floor's width
        breedtes = [max(70.0, float(k.get("oppervlak_m2") or 42)) for k in ks]
        if inst.get("plant_room") in [k["id"] for k in ks] and len(ks) > 1:
            i_p = [k["id"] for k in ks].index(inst["plant_room"])
            breedtes[i_p] = max(breedtes[i_p], 0.8 * sum(b for j, b in enumerate(breedtes) if j != i_p) / (len(ks) - 1))
        som = sum(breedtes)
        x = X0 + D
        for k, b in zip(ks, breedtes):
            w = (X1 - X0 - 2 * D) * b / som
            pos[k["id"]] = (x, top + 8, x + w, bot - 2, k)
            x += w

    # zolderinstallatie (alléén wat er volgens installatie.yaml echt staat)
    zy = zolder_top + 24
    VENT = inst.get("ventilatie", "gebalanceerd")
    WP_POS = inst.get("warmtepomp", "tuin")
    WP_AAN = bool(snap.get("wp", {}).get("p"))
    # the heat pump only charges the buffer / DHW tank; the house is fed from the manifold by the
    # circulation pump. So the distribution runs while water flows (flow entity), or, without one,
    # while any radiator asks for heat — independent of whether the heat pump itself runs.
    _flow = snap.get("cv_flow")
    DIST_AAN = bool(_flow) if _flow is not None else any(bool(v) for v in (snap.get("rad") or {}).values())
    # the plant (indoor unit, tanks, manifold) is drawn in the attic strip; with a plant room it is
    # moved and scaled into that room afterwards (one <g transform>), and the pipes follow it
    PLANT_ROOM = inst.get("plant_room") if inst.get("plant_room") in pos else None
    BRON = inst.get("warmtebron", "warmtepomp")
    BINNEN_LABEL = {"warmtepomp": "heat pump", "split": "heat pump (indoor)", "cv": "gas boiler",
                    "elektrisch": "electric boiler", "stadsverwarming": "district heating",
                    "ventilatie_wp": "ventilation heat pump"}.get(BRON, "heat pump")
    _plant_i0 = len(el)
    BRANDT = BRON in ("cv", "elektrisch", "stadsverwarming")       # no compressor, no fan: a cabinet that is on or off
    src = snap.get("source") or {}
    if BRANDT:
        WP_AAN = bool(src.get("running"))
        zx = X0 + 46
        verf = WARM if WP_AAN else MUTE
        el.append(f'<rect x="{zx}" y="{zy}" width="168" height="86" rx="8" fill="{BG}" stroke="{verf}" stroke-width="2.5"/>')
        if BRON == "cv":                 # a flame
            el.append(f'<path d="M{zx + 40} {zy + 66} C{zx + 20} {zy + 66} {zx + 20} {zy + 46} {zx + 32} {zy + 36} C{zx + 33} {zy + 44} '
                      f'{zx + 38} {zy + 44} {zx + 38} {zy + 20} C{zx + 50} {zy + 28} {zx + 62} {zy + 44} {zx + 58} {zy + 54} '
                      f'C{zx + 55} {zy + 63} {zx + 49} {zy + 66} {zx + 40} {zy + 66}Z" fill="{verf if WP_AAN else "none"}" '
                      f'stroke="{verf}" stroke-width="2"/>')
        elif BRON == "elektrisch":       # an element
            el.append(f'<path d="M{zx + 18} {zy + 43} h6 l5 -16 l9 32 l9 -32 l9 32 l5 -16 h4" fill="none" stroke="{verf}" stroke-width="3" stroke-linejoin="round"/>')
        else:                            # an exchanger: heat comes in from the street
            el.append(f'<path d="M{zx + 18} {zy + 30} h20 l8 12 l-8 12 h-20 M{zx + 64} {zy + 30} h-10 l-8 12 l8 12 h10" fill="none" stroke="{verf}" stroke-width="3" stroke-linejoin="round"/>')
        st = STATUS_ENT
        wat = {"cv": "gas", "elektrisch": "power", "stadsverwarming": "heat"}[BRON]
        el.append(tekst(zx + 74, zy + 30, BINNEN_LABEL, 13, verf, "start", "600"))
        el.append(tekst(zx + 74, zy + 50, f'{wat} {src.get("in_w") or 0:.0f} W', 13, MUTE, "start",
                        extra=_slot({"p": f"{wat} ", "e": st, "a": "live.source.in_w", "s": " W"})))
        el.append(tekst(zx + 74, zy + 68, f'gives {src.get("heat_w") or 0:.0f} W', 13, MUTE, "start",
                        extra=_slot({"p": "gives ", "e": st, "a": "live.source.heat_w", "s": " W"})))
    # warmtepomp binnenshuis (alleen als hij daar ook echt staat)
    elif WP_POS == "zolder":
        zx = X0 + 46
        el.append(f'<rect x="{zx}" y="{zy}" width="168" height="86" rx="8" fill="{BG}" stroke="{GREEN}" stroke-width="2.5"/>')
        el.append(f'<circle cx="{zx + 40}" cy="{zy + 43}" r="22" fill="none" stroke="{GREEN}" stroke-width="2.5"/>')
        for a in range(0, 360, 120):
            el.append(f'<path d="M{zx + 40} {zy + 43} L{zx + 40 + 18 * _cos(a):.1f} {zy + 43 + 18 * _sin(a):.1f}" '
                      f'stroke="{GREEN}" stroke-width="2" fill="none" transform="rotate({a} {zx + 40} {zy + 43})"/>')
        el.append(tekst(zx + 84, zy + 34, BINNEN_LABEL, 13, GREEN, "start", "600"))
        el.append(tekst(zx + 84, zy + 52, f'{snap.get("wp", {}).get("p", 0):.0f} W · {snap.get("wp", {}).get("hz", 0):.0f} Hz', 13, MUTE, "start",
                        extra=_slot({"m": [(ent("wp"), 0, " W"), (ent("hz"), 0, " Hz")]})))
        el.append(tekst(zx + 84, zy + 70, f'flow {snap.get("wp", {}).get("outlet", 0):.0f} °C', 13, MUTE, "start",
                        extra=_slot({"p": "flow ", "e": ent("aanvoer"), "s": " °C"})))
    # boilervat (tapwater)
    tx = X0 + 230
    if inst.get("boilervat", True):
        tank = snap.get("wp", {}).get("tank")
        el.append(cilinder(tx, zy - 6, 56, 118, LOSS, tank, coil=True))
        el.append(tekst(tx + 28, zy + 36, f'{tank:.0f}°' if isinstance(tank, (int, float)) else "–", 14, LIJN,
                        weight="600", extra=_slot({"e": ent("tank"), "s": "°"})))
        if WP_POS == "zolder":           # the indoor unit sits left of the tank: label underneath
            el.append(tekst(tx + 28, zy + 128, "hot water", 12, MUTE))
        else:
            el.append(tekst(tx - 12, zy + 60, "hot water", 12, MUTE, "end"))
    # buffervat (verwarmingsbuffer)
    vat_x = None
    if inst.get("buffer", False):
        tx2 = tx + 140
        buf = snap.get("wp", {}).get("buffer")
        buf_e = ent("buffer") or ent("aanvoer")
        if not isinstance(buf, (int, float)):
            buf = snap.get("wp", {}).get("outlet")
        el.append(cilinder(tx2, zy - 6, 56, 118, WARM, buf))
        el.append(tekst(tx2 + 28, zy + 36, f'{buf:.0f}°' if isinstance(buf, (int, float)) else "–", 14, LIJN,
                        weight="600", extra=_slot({"e": buf_e, "s": "°"})))
        el.append(tekst(tx2 - 12, zy + 60, "buffer", 12, MUTE, "end"))
        vat_x = tx2 + 56
    elif inst.get("boilervat", True):
        vat_x = tx + 56
    # verdeler
    mx = (vat_x + 84) if vat_x else X0 + 380
    n_out = max(2, min(6, sum(1 for k in kamers if k.get("rol") == "controlled")))
    for hy, kl in ((zy + 40, WARM if DIST_AAN else "#6B5A4E"), (zy + 58, WATER if DIST_AAN else "#46586B")):
        el.append(f'<rect x="{mx}" y="{hy - 6}" width="96" height="12" rx="6" fill="{BG}" stroke="{kl}" stroke-width="2.2"/>')
        for i in range(n_out):
            sx_ = mx + 12 + i * (72 / max(n_out - 1, 1))
            el.append(f'<line x1="{sx_:.0f}" y1="{hy + 6}" x2="{sx_:.0f}" y2="{hy + 13}" stroke="{kl}" stroke-width="2.2"/>')
    el.append(pomp(mx - 18, zy + 46, WARM if DIST_AAN else "#6B5A4E"))
    el.append(tekst(mx + 48, zy + 94, "manifold + pump", 12.5, MUTE))
    # korte aanvoer/retour tussen vat en verdeler
    if vat_x:
        el.append(f'<path class="pipe{" aan" if DIST_AAN else ""}" d="M{vat_x:.0f} {zy + 46:.0f} L{mx:.0f} {zy + 46:.0f}" fill="none" '
                  f'stroke="{WARM if DIST_AAN else "#4A5761"}" stroke-width="3" marker-end="url(#pijl)"/>')
        el.append(f'<path class="pipe{" aan" if DIST_AAN else ""}" d="M{mx + 12:.0f} {zy + 62:.0f} L{vat_x:.0f} {zy + 62:.0f}" fill="none" '
                  f'stroke="{WATER if DIST_AAN else "#46586B"}" stroke-width="3" marker-end="url(#pijl)"/>')
    if WP_POS == "zolder":
        el.append(f'<path class="pipe{" aan" if WP_AAN else ""}" d="M{zx + 168} {zy + 50:.0f} L{tx:.0f} {zy + 50:.0f}" fill="none" '
                  f'stroke="{GREEN if WP_AAN else "#4A5761"}" stroke-width="3" marker-end="url(#pijl)"/>')
    # plant room: scale the block (attic coordinates) into the chosen room, keep a mapper for the pipes
    PM = lambda x, y: (x, y)
    if PLANT_ROOM:
        bx0 = (X0 + 40) if WP_POS == "zolder" else (tx - 92)
        bx1, by0, by1 = mx + 110, zy - 14, zy + (132 if WP_POS == "zolder" else 104)
        rx1, ry1, rx2, ry2, _k = pos[PLANT_ROOM]
        ax0, ay0, ax1, ay1 = rx1 + 8, ry1 + 34, rx2 - 8, ry2 - 8       # under the room name
        sc = min((ax1 - ax0) / (bx1 - bx0), (ay1 - ay0) / (by1 - by0), 1.0)
        ox = ax0 + ((ax1 - ax0) - sc * (bx1 - bx0)) / 2 - sc * bx0
        oy = ay1 - sc * (by1 - by0) - sc * by0
        PM = lambda x, y, _s=sc, _ox=ox, _oy=oy: (_ox + _s * x, _oy + _s * y)
        grp = el[_plant_i0:]
        del el[_plant_i0:]
        PLANT_SVG = f'<g class="plant" transform="translate({ox:.1f} {oy:.1f}) scale({sc:.3f})">' + "".join(grp) + "</g>"
    else:
        PLANT_SVG = None

    for kid, (x1, y1, x2, y2, k) in pos.items():
        zone = kid
        ZONES[zone] = {"t": k.get("temperatuur"), "rad": k.get("klep")}
        t = T.get(zone)
        controlled = k.get("rol") == "controlled"
        kleur = warmte_kleur(t) if t is not None else "#232B33"
        el.append(f'<rect class="kamer" data-zone="{zone}" data-naam="{k.get("naam", kid)}" '
                  f'data-entity="{k.get("temperatuur") or ""}" x="{x1:.0f}" '
                  f'y="{y1:.0f}" width="{x2 - x1:.0f}" height="{y2 - y1:.0f}" rx="4" fill="{kleur}" '
                  f'fill-opacity=".9" stroke="{"#EAF0F4" if controlled else MUTE}" '
                  f'stroke-width="2"{" stroke-dasharray=\"8 6\"" if not controlled else ""}/>')
        cx = (x1 + x2) / 2
        el.append(tekst(cx, y1 + 26, k.get("naam", kid), 17, LIJN, weight="600"))
        ts = f"{t:.1f}°" if t is not None else "–"
        el.append(f'<g class="klik" data-entity="{k.get("temperatuur") or ""}"{_slot({"e": k.get("temperatuur"), "s": "°", "d": 1}, klik=False)}>'
                  f'<rect x="{cx - 54:.0f}" y="{y1 + 40:.0f}" width="108" height="42" rx="21" '
                  f'fill="rgba(20,24,29,.72)" stroke="{LIJN}" stroke-opacity=".3"/>'
                  + tekst(cx, y1 + 70, ts, 26, LIJN, weight="700") + "</g>")
        if controlled:
            el.append(pill(cx, y1 + 100, f'set {SP.get(zone, 0):.1f}', SETC, entity=k.get("climate"),
                           live={"e": k.get("climate"), "a": "temperature", "p": "set ", "d": 1}))
        elif not k.get("temperatuur"):
            el.append(pill(cx, y1 + 100, "no sensor · estimated", MUTE))
        else:
            el.append(pill(cx, y1 + 100, "no control", MUTE))
        if RH.get(zone) is not None:
            el.append(pill(cx, y1 + 126, f"RH {RH[zone]:.0f}%", "#B9C7D3", entity=k.get("vocht"),
                           live={"e": k.get("vocht"), "p": "RH ", "u": "%"}))
        if CO2.get(zone):
            el.append(pill(cx, y1 + 152, f"CO₂ {CO2[zone]:.0f} ppm", "#C9A0DC", entity=k.get("co2"),
                           live={"e": k.get("co2"), "p": "CO₂ ", "u": " ppm"}))
        types = list(k.get("emitter_types") or ["radiator"])
        if controlled:
            el.append(thermostaat(x1 + (x2 - x1) * 0.28, y2 - 40, SP.get(zone), label=False))
            aan = bool(RAD.get(zone))
            if "radiator" in types or not any(t in types for t in ("convector", "floor", "hvac_split", "hvac_water")):
                el.append(radiator(x2 - 52, y2 - 26, aan, kid, ent=k.get("klep")))
            elif "convector" in types:
                el.append(convector(x2 - 52, y2 - 20, aan))
            if "convector" in types and "radiator" in types:
                el.append(convector(x2 - 120, y2 - 20, aan))
            if "floor" in types:
                el.append(vloerverwarming(x1 + 8, x2 - 8, y2 - 5, aan))
            if "hvac_split" in types:
                el.append(airco_unit(x2 - 50, y2 - 112))
            if "hvac_water" in types:
                el.append(airco_unit(x2 - 50, y2 - (140 if "hvac_split" in types else 112), "#F2A65A", "fan coil (water)"))
        else:
            if k.get("temperatuur"):
                el.append(f'<circle cx="{cx:.0f}" cy="{y2 - 36:.0f}" r="6" fill="{MUTE}"/>')
            if k.get("passief"):
                el.append(radiator_passief(x2 - 52, y2 - 30, DIST_AAN))
        if k.get("blinds"):
            el.append(zonwering(x1 + 30, y1 + 58, len(k["blinds"])))
        # gemeten verliespijl door de gevel
        q = HFL.get(zone)
        aan_gevel = x1 <= X0 + D + 3 or x2 >= X1 - D - 3          # only a room on the facade loses sideways
        if isinstance(q, (int, float)) and q > 20 and aan_gevel:
            links = x1 < (X0 + X1) / 2
            ax = x1 - 2 if links else x2 + 2
            bx = x1 - 58 if links else x2 + 58
            yy = y1 + (y2 - y1) * 0.45
            el.append(pijl_uit(ax, yy, bx, yy, q))
            el.append(pill((ax + bx) / 2, y1 + (y2 - y1) * 0.45 - 18, f'{q:.0f} W', LOSS))
        # kozijn op de gevel die de kamer raakt
        if x1 <= X0 + D + 3:
            kx = x1 - 7
        elif x2 >= X1 - D - 3:
            kx = x2 - 7
        else:
            kx = None
        if kx is not None:
            el.append(f'<rect x="{kx:.0f}" y="{y1 + (y2 - y1) * 0.3:.0f}" width="14" '
                      f'height="{(y2 - y1) * 0.4:.0f}" fill="{BG}" stroke="{MUTE}" stroke-width="1.5"/>')
            el.append(f'<line x1="{kx + 7:.0f}" y1="{y1 + (y2 - y1) * 0.3 + 3:.0f}" x2="{kx + 7:.0f}" '
                      f'y2="{y1 + (y2 - y1) * 0.3 + (y2 - y1) * 0.4 - 3:.0f}" stroke="{MUTE}" stroke-width="1"/>')

    # verwarmingsleidingen: aanvoer en retour als gepaarde ringleiding vlak
    # onder de vloerplaten van elke verdieping; per radiator wordt een setje
    # (aanvoer + retour) van de ring getakt, zoals in een echte woning; de
    # stijgleidingen lopen als paar door de linkerwand en raken zo de ring
    # van elke verdieping.
    x_rijs_a, x_rijs_r = X0 + 30, X0 + 42
    zonevan = lambda kid: kid
    for v, top, bot in banden:
        rrs = [(x2, y2, bool(RAD.get(zonevan(kid))))
               for kid, (x1, y1, x2, y2, k) in pos.items()
               if k.get("verdieping") == v["id"] and k.get("rol") == "controlled"]
        if not rrs:
            continue
        main_y, ret_y = top + 14, top + 26
        band_aan = any(aan for _, _, aan in rrs)
        ka = WARM if band_aan else "#4A5761"
        kr = WATER if band_aan else "#46586B"
        anim = "pipe aan" if band_aan else "pipe"
        op = 0.95 if band_aan else 0.55
        x_max = max(x2 for x2, _, _ in rrs) - 52
        el.append(f'<path class="{anim}" d="M{x_rijs_a:.0f} {main_y:.0f} L{x_max:.0f} {main_y:.0f}" fill="none" '
                  f'stroke="{ka}" stroke-width="3" stroke-dasharray="10 7" opacity="{op}"/>')
        el.append(f'<path class="{anim}" d="M{x_rijs_r:.0f} {ret_y:.0f} L{x_max + 14:.0f} {ret_y:.0f}" fill="none" '
                  f'stroke="{kr}" stroke-width="3" stroke-dasharray="10 7" opacity="{op}"/>')
        for x2, y2, aan in rrs:
            rx = x2 - 52
            ka1 = WARM if aan else "#4A5761"
            kr1 = WATER if aan else "#46586B"
            el.append(f'<path class="{"pipe aan" if aan else "pipe"}" d="M{rx:.0f} {main_y:.0f} L{rx:.0f} {y2 - 46:.0f}" '
                      f'fill="none" stroke="{ka1}" stroke-width="3" stroke-dasharray="10 7" opacity="{0.95 if aan else 0.55}" '
                      f'marker-end="url(#pijl)"/>')
            el.append(f'<path class="{"pipe aan" if aan else "pipe"}" d="M{rx + 14:.0f} {y2 - 8:.0f} L{rx + 14:.0f} {ret_y:.0f}" '
                      f'fill="none" stroke="{kr1}" stroke-width="3" stroke-dasharray="10 7" opacity="{0.95 if aan else 0.55}"/>')
    # stijgleidingen tussen verdeler en de laagste verdieping (door de vloer)
    laag_top = banden[0][1]
    if PLANT_ROOM:
        (ma_x, ma_y), (mr_x, mr_y) = PM(mx + 20, zy + 60), PM(mx + 72, zy + 60)
        cy_a, cy_r = pos[PLANT_ROOM][1] + 4, pos[PLANT_ROOM][1] + 16      # along the plant room's ceiling
        hoog_top = banden[-1][1]
        el.append(f'<path class="pipe{" aan" if DIST_AAN else ""}" d="M{ma_x:.0f} {ma_y:.0f} L{ma_x:.0f} {cy_a:.0f} '
                  f'L{x_rijs_a:.0f} {cy_a:.0f} M{x_rijs_a:.0f} {hoog_top + 14:.0f} L{x_rijs_a:.0f} {laag_top + 14:.0f}" fill="none" '
                  f'stroke="{WARM if DIST_AAN else "#4A5761"}" stroke-width="3" stroke-dasharray="10 7" opacity="{0.95 if DIST_AAN else 0.55}"/>')
        el.append(f'<path class="pipe{" aan" if DIST_AAN else ""}" d="M{x_rijs_r:.0f} {laag_top + 26:.0f} L{x_rijs_r:.0f} {hoog_top + 26:.0f} '
                  f'M{x_rijs_r:.0f} {cy_r:.0f} L{mr_x:.0f} {cy_r:.0f} L{mr_x:.0f} {mr_y:.0f}" fill="none" '
                  f'stroke="{WATER if DIST_AAN else "#46586B"}" stroke-width="3" stroke-dasharray="10 7" opacity="{0.95 if DIST_AAN else 0.55}" '
                  f'marker-end="url(#pijl)"/>')
        el.append(PLANT_SVG)                      # on top of the room fill
    else:
        vloer_y = zolder_top + ZOLDER_H - 2
        el.append(f'<path class="pipe{" aan" if DIST_AAN else ""}" d="M{mx + 20:.0f} {zy + 60:.0f} L{mx + 20:.0f} {vloer_y:.0f} '
                  f'L{x_rijs_a:.0f} {vloer_y:.0f} L{x_rijs_a:.0f} {laag_top + 14:.0f}" fill="none" '
                  f'stroke="{WARM if DIST_AAN else "#4A5761"}" stroke-width="3" stroke-dasharray="10 7" opacity="{0.95 if DIST_AAN else 0.55}"/>')
        el.append(f'<path class="pipe{" aan" if DIST_AAN else ""}" d="M{x_rijs_r:.0f} {laag_top + 26:.0f} L{x_rijs_r:.0f} {vloer_y + 12:.0f} '
                  f'L{mx + 72:.0f} {vloer_y + 12:.0f} L{mx + 72:.0f} {zy + 60:.0f}" fill="none" '
                  f'stroke="{WATER if DIST_AAN else "#46586B"}" stroke-width="3" stroke-dasharray="10 7" opacity="{0.95 if DIST_AAN else 0.55}" '
                  f'marker-end="url(#pijl)"/>')

    # warmtestromen tussen buren (prior x dT, native hf.flows als die er zijn): álle paren tekenen
    HFL2 = snap.get("hf", {}).get("flows") or {}
    for k in kamers:
        for b in (k.get("buren") or []):
            if b not in pos or k["id"] not in pos or b <= k["id"]:
                continue
            z1, z2 = k["id"], b
            t1, t2 = T.get(z1), T.get(z2)
            if not (isinstance(t1, (int, float)) and isinstance(t2, (int, float))):
                continue
            pa, pb = sorted((z1, z2))
            fent = f"sensor.mpc_heating_hf_flow_{pa}_{pb}"
            if f"{z1}>{z2}" in HFL2:
                q = float(HFL2[f"{z1}>{z2}"])
            elif f"{z2}>{z1}" in HFL2:
                q = -float(HFL2[f"{z2}>{z1}"])
            else:
                q = None
            x1a, y1a, x2a, y2a, _ = pos[k["id"]]
            x1b, y1b, x2b, y2b, _ = pos[b]
            if abs(y1a - y1b) < 5:
                if abs(x2a - x1b) < 6:
                    xm = x2a
                elif abs(x1a - x2b) < 6:
                    xm = x1a
                else:
                    xm = (x1a + x2a + x1b + x2b) / 4
                if q is None:
                    q = 3.0 * min(x2a - x1a, 120) * (t1 - t2)
                kleur = INTERN
                # q > 0: heat from z1 to z2. The arrow points away from z1, whichever side z1 is on.
                d = 1 if x1a < x1b else -1
                if q < 0:
                    d = -d
                # low in the wall, under the set/RH pills and above the radiators
                yh = y2a - 78
                el.append(pijl_intern(xm - 28 * d, yh + 18, xm + 28 * d, yh + 18, q))
                el.append(pill(xm, yh, f"⇄ {abs(q):.0f} W", kleur,
                               entity=fent, live={"e": fent, "u": " W"}))
            else:
                # rooms on different floors: the arrow crosses the floor they share (the top of the
                # lower room), over the part of the width where both rooms overlap
                ym = max(y1a, y1b)
                lo, hi = max(x1a, x1b), min(x2a, x2b)
                xm = (lo + hi) / 2 if hi > lo else ((x1a + x2a) / 2 + (x1b + x2b) / 2) / 2
                if q is None:
                    q = 45.0 * (t1 - t2)
                kleur = INTERN
                d = 1 if y1a < y1b else -1          # +1: z1 is the upper room (heat goes down)
                if q < 0:
                    d = -d
                el.append(pijl_intern(xm, ym - 18 * d, xm, ym + 18 * d, q))
                el.append(pill(xm + 44, ym - 2, f"⇅ {abs(q):.0f} W", kleur,
                               entity=fent, live={"e": fent, "u": " W"}))

    # per-kamer warmteverlies naar buiten (ambient): pijl omhoog uit de kamer
    t_buiten = T.get("buiten")
    for kid, (x1a, y1a, x2a, y2a, _k) in pos.items():
        z = zonevan(kid)
        if isinstance(HFL.get(z), (int, float)) and HFL.get(z) > 20 and (x1a <= X0 + D + 3 or x2a >= X1 - D - 3):
            continue                     # already shown as the facade arrow: one loss per room
        fl = HFL.get(kid) or HFL.get(z)
        if fl is None:
            t = T.get(z)
            env = next((float(k.get("envelope") or 0.0) for k in kamers if k["id"] == kid), 0.0)
            if isinstance(t, (int, float)) and isinstance(t_buiten, (int, float)):
                fl = env * (t - t_buiten)
        if not isinstance(fl, (int, float)) or abs(fl) < 1:
            continue
        if y1a > banden[-1][1] + 12:
            continue                     # only the top floor loses upwards (to the attic / roof)
        xm = (x1a + x2a) / 2
        el.append(pijl_uit(xm, y1a + 4, xm, y1a - 44, fl))
        el.append(pill(xm + 30, y1a - 34, f"{fl:+.0f} W", LOSS))

    # ventilatie volgens installatie.yaml: rechte kanalen in de stijl van de
    # leidingen maar met eigen kleur en ritme; afzuig in keuken + badkamer,
    # en bij balansventilatie ook een aanvoerkanaal naar de droge kamers.
    LUCHT, VERS = AIR, "#9BB4E0"
    fx = X1 - 150
    fcy = zy + 44
    duct_y = fcy
    if ROOF_ATTIC:                       # central under the ridge; ducts run just above the attic floor
        fx, fcy = (X0 + X1) / 2, zolder_top - 74
        duct_y = zolder_top - 22
    ty0 = (fcy + 2) if ROOF_ATTIC else (zy + 92)       # labels left of the unit under the roof
    tx0, tanc = (fx - 60, "end") if ROOF_ATTIC else (fx, "middle")
    el.append(f'<rect x="{fx - 44}" y="{fcy - 30}" width="88" height="60" rx="10" fill="#1A2027" '
              f'stroke="{LUCHT}" stroke-width="2.5"/>')
    el.append(ventilator(fx, fcy, LUCHT, 20))
    if VENT == "gebalanceerd":
        el.append(tekst(tx0, ty0, f'balanced ventilation {snap.get("vent", 0):.0f} m³/h', 13, LUCHT, tanc,
                        extra=_slot({"p": "balanced ventilation ", "e": ent("vent"), "u": " m³/h"})))
    elif VENT == "mechanisch":
        el.append(tekst(tx0, ty0, f'extract ventilation {snap.get("vent", 0):.0f} m³/h', 13, LUCHT, tanc,
                        extra=_slot({"p": "extract ventilation ", "e": ent("vent"), "u": " m³/h"})))
        el.append(tekst(tx0, ty0 + 18, 'supply via infiltration', 12, MUTE, tanc))
    else:
        el.append(tekst(tx0, ty0, 'decentral ventilation', 13, LUCHT, tanc))
    KEU_A = inst.get("keukenafzuig", "centraal")
    def _wet(kid):        # wet rooms get the extract grilles (kitchen, bathroom, toilet, laundry)
        nm = f'{kid} {pos[kid][4].get("naam", "")}'.lower()
        return re.search(r"kitchen|keuken|bath|bad|douche|shower|toilet|\bwc\b|laundry|was", nm) is not None
    afzuigers = [kid for kid in pos if _wet(kid)
                 and not (re.search(r"kitchen|keuken", f'{kid} {pos[kid][4].get("naam", "")}'.lower())
                          and KEU_A == "buiten")]
    aanvoerders = [kid for kid in pos if VENT == "gebalanceerd"
                   and pos[kid][4].get("rol") == "controlled" and not _wet(kid)]
    x_schacht = X1 - 28
    x_schacht2 = fx - 90
    for kids, kleur, richting in ((afzuigers, LUCHT, "afzuig"), (aanvoerders, VERS, "aanvoer")):
        sx_k = x_schacht if richting == "afzuig" else x_schacht2
        for v, top, bot in banden:
            for kid in kids:
                if pos[kid][4].get("verdieping") != v["id"]:
                    continue
                x1c, y1c, x2c, y2c, kc = pos[kid]
                cxc = (x1c + x2c) / 2
                # rooster in het plafond van de kamer
                el.append(f'<rect x="{cxc - 16:.0f}" y="{top + 36}" width="32" height="8" rx="3" fill="none" '
                          f'stroke="{kleur}" stroke-width="1.8"/>')
                if richting == "afzuig":
                    el.append(f'<path class="lucht" d="M{cxc:.0f} {top + 40} L{sx_k:.0f} {top + 40}" fill="none" '
                              f'stroke="{kleur}" stroke-width="2.5" marker-end="url(#pijl)"/>')
                else:
                    el.append(f'<path class="lucht" d="M{sx_k:.0f} {top + 40} L{cxc:.0f} {top + 40} L{cxc:.0f} {top + 38}" '
                              f'fill="none" stroke="{kleur}" stroke-width="2.5" marker-end="url(#pijl)"/>')
        # schacht van de laagste betrokken verdieping naar de unit
        banden_kids = [(top, bot) for v, top, bot in banden
                       if any(pos[kid][4].get("verdieping") == v["id"] for kid in kids)]
        if banden_kids:
            top_l = min(t for t, _ in banden_kids)
            if richting == "afzuig":
                el.append(f'<path class="lucht" d="M{sx_k:.0f} {top_l + 40:.0f} L{sx_k:.0f} {duct_y:.0f} '
                          f'L{fx + 20:.0f} {duct_y:.0f}{f" L{fx + 20:.0f} {fcy + 30:.0f}" if ROOF_ATTIC else ""}" '
                          f'fill="none" stroke="{kleur}" stroke-width="2.5" marker-end="url(#pijl)"/>')
            else:
                el.append(f'<path class="lucht" d="M{fx - 20:.0f} {fcy + 30 if ROOF_ATTIC else fcy:.0f} '
                          f'L{fx - 20:.0f} {duct_y:.0f} L{sx_k:.0f} {duct_y:.0f} '
                          f'L{sx_k:.0f} {top_l + 40:.0f}" fill="none" stroke="{kleur}" stroke-width="2.5" '
                          f'marker-end="url(#pijl)"/>')
    # keukenafzuigkap: eigen kanaal door de gevel naar buiten
    if KEU_A == "buiten":
        for kid in pos:
            if zonevan(kid) != "kitchen":
                continue
            x1k, y1k, x2k, y2k, kk = pos[kid]
            rechts = x2k >= X1 - D - 4
            links = x1k <= X0 + D + 4 and not rechts
            if not (rechts or links):
                continue
            topk = next((t for v, t, b in banden if kk.get("verdieping") == v["id"]), None)
            if topk is None:
                continue
            hx = (x2k - 46) if rechts else (x1k + 46)
            sgn = 1 if rechts else -1
            # de kap zelf (trapezium aan het plafond, tegen de gevel)
            el.append(f'<path d="M{hx - 30:.0f} {topk + 34} L{hx + 30:.0f} {topk + 34} '
                      f'L{hx + 18:.0f} {topk + 18} L{hx - 18:.0f} {topk + 18} Z" fill="{BG}" '
                      f'stroke="{LUCHT}" stroke-width="2"/>')
            # kanaal door de gevel + rooster + stromingspijl naar buiten
            muurx = (x2k + D + 16) if rechts else (x1k - D - 26)
            el.append(f'<path class="lucht" d="M{hx + 30 * sgn:.0f} {topk + 26} L{muurx:.0f} {topk + 26}" '
                      f'fill="none" stroke="{LUCHT}" stroke-width="2.5" marker-end="url(#pijl)"/>')
            el.append(f'<rect x="{muurx - 4 * sgn:.0f}" y="{topk + 16}" width="10" height="20" rx="2" fill="none" '
                      f'stroke="{LUCHT}" stroke-width="1.8"/>')
            el.append(pijl_hor(muurx + 10 * sgn, muurx + 34 * sgn, topk + 26, LUCHT, 2.5, "lucht"))
            el.append(tekst(hx - 44 * sgn, topk + 52, "kitchen hood", 12, LUCHT,
                            "end" if rechts else "start"))
    # afzuigkanaal naar de dakkap, recht boven de unit
    kapx = fx
    if DAK == "punt":
        yr = dak_top + (kapx - (X0 + X1) / 2) * dakhoogte / ((X1 - X0) / 2)
    else:
        yr = dak_top + 18
    el.append(f'<path d="M{kapx - 24} {yr + 26:.0f} L{kapx} {yr:.0f} L{kapx + 24} {yr + 26:.0f}" '
              f'fill="none" stroke="{LUCHT}" stroke-width="3"/>')
    el.append(f'<path class="lucht" d="M{kapx} {fcy - 22:.0f} L{kapx} {yr + 28:.0f}" fill="none" '
              f'stroke="{LUCHT}" stroke-width="3" marker-end="url(#pijl)"/>')
    el.append(pill(kapx, yr - 30, f'ventilation {snap.get("hf", {}).get("vent", 0):.0f} W', LUCHT,
                   entity=ent("vent")) if ROOF_ATTIC else
              pill(kapx - 100, yr + 40, f'ventilation {snap.get("hf", {}).get("vent", 0):.0f} W', LUCHT,
                   entity=ent("vent")))
    # inlaat via infiltratie (alleen bij afzuigventilatie): pijlen door de gevel
    if VENT == "mechanisch":
        ks_g = [(pos[kid][0], pos[kid][2]) for kid in pos
                if pos[kid][4].get("verdieping") == banden[0][0]["id"]]
        if ks_g:
            gx1, gx2 = min(a for a, _ in ks_g), max(b for _, b in ks_g)
            yg = banden[0][2] - 26
            el.append(pijl_hor(gx1 - 58, gx1 - 4, yg, LUCHT, 3, "lucht"))
            el.append(pijl_hor(gx2 + 58, gx2 + 4, yg, LUCHT, 3, "lucht"))
            el.append(pill(gx1 - 30, yg - 22, "supply (infiltration)", LUCHT))

    # warmtepomp in de tuin (of op zolder: dan staat het blok daarboven)
    if inst.get("buitendeel", inst.get("warmtebron") in ("warmtepomp", "hybride", None) and WP_POS != "zolder"):
        bx, by = X1 + 96, bodem
        el.append(f'<rect x="{bx}" y="{by - 150}" width="90" height="140" rx="10" fill="{BG}" stroke="{GREEN}" stroke-width="3"/>')
        fcx, fcy0 = bx + 45, by - 85
        el.append(f'<circle cx="{fcx}" cy="{fcy0}" r="32" fill="none" stroke="{GREEN}" stroke-width="2.5"/>')
        el.append('<g class="wiek">')            # three curved fan blades, spinning together
        for a in (0, 120, 240):
            el.append(f'<path d="M{fcx} {fcy0} C{fcx + 6} {fcy0 - 14} {fcx + 22} {fcy0 - 20} {fcx + 26} {fcy0 - 8} '
                      f'C{fcx + 18} {fcy0 - 4} {fcx + 8} {fcy0} {fcx} {fcy0}Z" fill="{GREEN}" opacity=".75" '
                      f'transform="rotate({a} {fcx} {fcy0})"/>')
        el.append(f'<circle cx="{fcx}" cy="{fcy0}" r="27" fill="none"/></g>')
        el.append(f'<circle cx="{fcx}" cy="{fcy0}" r="5" fill="{BG}" stroke="{GREEN}" stroke-width="2"/>')
        for gy in (by - 140, by - 132, by - 32, by - 24):
            el.append(f'<line x1="{bx + 14}" y1="{gy}" x2="{bx + 76}" y2="{gy}" stroke="{GREEN}" stroke-width="1.5" opacity=".5"/>')
        wp = snap.get("wp", {})
        el.append(pill(bx + 45, by - 184, f'{wp.get("p", 0):.0f} W · {wp.get("hz", 0):.0f} Hz', GREEN,
                       entity=ent("wp"), live={"m": [(ent("wp"), 0, " W"), (ent("hz"), 0, " Hz")]}))
        el.append(tekst(bx + 45, by - 156, "heat pump (garden)", 13, GREEN, weight="600"))
        # aanvoer (wp -> vat) en retour (vat -> wp): onderaan de unit, buiten
        # langs de muur, over de zoldervloer en VANONDER in het vat
        vat_c = (tx2 + 28) if inst.get("buffer", False) else (tx + 28)
        gy = bodem - 5
        lx_a, lx_r = X1 + 56, X1 + 68
        ka = WARM if WP_AAN else "#4A5761"
        kr = WATER if WP_AAN else "#46586B"
        if PLANT_ROOM:
            (va_x, va_y), (vr_x, vr_y) = PM(vat_c - 10, zy + 114), PM(vat_c + 10, zy + 114)
            ya, yr_ = va_y + 6, vr_y + 14
            el.append(f'<path class="pipe{" aan" if WP_AAN else ""}" d="M{bx + 30:.0f} {by - 10:.0f} L{bx + 30:.0f} {gy:.0f} '
                      f'L{lx_a:.0f} {gy:.0f} L{lx_a:.0f} {ya:.0f} L{va_x:.0f} {ya:.0f} L{va_x:.0f} {va_y:.0f}" fill="none" '
                      f'stroke="{ka}" stroke-width="3" stroke-dasharray="10 7" opacity="{0.95 if WP_AAN else 0.55}" marker-end="url(#pijl)"/>')
            el.append(f'<path class="pipe{" aan" if WP_AAN else ""}" d="M{vr_x:.0f} {vr_y:.0f} L{vr_x:.0f} {yr_:.0f} L{lx_r:.0f} {yr_:.0f} '
                      f'L{lx_r:.0f} {gy:.0f} L{bx + 50:.0f} {gy:.0f} L{bx + 50:.0f} {by - 10:.0f}" fill="none" '
                      f'stroke="{kr}" stroke-width="3" stroke-dasharray="10 7" opacity="{0.95 if WP_AAN else 0.55}" marker-end="url(#pijl)"/>')
        else:
            el.append(f'<path class="pipe{" aan" if WP_AAN else ""}" d="M{bx + 30:.0f} {by - 10:.0f} L{bx + 30:.0f} {gy:.0f} '
                      f'L{lx_a:.0f} {gy:.0f} L{lx_a:.0f} {zy + 124:.0f} L{vat_c - 10:.0f} {zy + 124:.0f} '
                      f'L{vat_c - 10:.0f} {zy + 114:.0f}" fill="none" stroke="{ka}" stroke-width="3" '
                      f'stroke-dasharray="10 7" opacity="{0.95 if WP_AAN else 0.55}" marker-end="url(#pijl)"/>')
            el.append(f'<path class="pipe{" aan" if WP_AAN else ""}" d="M{vat_c + 10:.0f} {zy + 114:.0f} L{vat_c + 10:.0f} {zy + 136:.0f} '
                      f'L{lx_r:.0f} {zy + 136:.0f} L{lx_r:.0f} {gy:.0f} L{bx + 50:.0f} {gy:.0f} L{bx + 50:.0f} {by - 10:.0f}" '
                      f'fill="none" stroke="{kr}" stroke-width="3" stroke-dasharray="10 7" opacity="{0.95 if WP_AAN else 0.55}" '
                      f'marker-end="url(#pijl)"/>')

    # tapwater: eigen circuit omhoog vanuit het boilervat
    if inst.get("boilervat", True) and snap.get("hf", {}).get("dhw", 0) > 100 and not PLANT_ROOM:
        if DAK == "punt":
            el.append(pijl_vert(tx + 28, zy - 10, zolder_top - 22, WATER, 3.5))
            el.append(pill(tx + 28, zolder_top - 34, f'hot water {snap["hf"]["dhw"]:.0f} W', WATER,
                       entity=ent("tank")))
        else:
            el.append(pijl_vert(tx + 28, zy - 10, dak_top + 12, WATER, 3.5))
            el.append(pill(tx + 28, dak_top - 12, f'hot water {snap["hf"]["dhw"]:.0f} W', WATER,
                       entity=ent("tank")))

    # EV + laadpaal links
    if inst.get("ev", True):
        evx, evy = X0 - 300, bodem
        el.append(auto(evx, evy, BLUE))
        px = evx + 170                                # charge post with a bolt
        el.append(f'<rect x="{px}" y="{evy - 104}" width="22" height="104" rx="5" fill="#1A2027" stroke="{BLUE}" stroke-width="2.5"/>'
                  f'<path d="M{px + 13} {evy - 92} L{px + 6} {evy - 78} L{px + 12} {evy - 78} L{px + 8} {evy - 66} '
                  f'L{px + 17} {evy - 82} L{px + 11} {evy - 82} Z" fill="{BLUE}"/>')
        el.append(f'<path class="kabel" d="M{px} {evy - 56} C{px - 18} {evy - 56} {px - 26} {evy - 40} {evx + 128} {evy - 30}" '
                  f'fill="none" stroke="{BLUE}" stroke-width="3" stroke-dasharray="9 7"/>')
        el.append(pill(evx + 70, evy - 66, f'EV {snap.get("ev", 0) / 1000:.1f} kW', BLUE, entity=ent("ev"),
                       live={"e": ent("ev"), "k": 0.001, "p": "EV ", "u": " kW", "d": 1}))

    # schuur met PV (en accu wanneer aanwezig)
    if inst.get("pv") == "bijgebouw":
        sx, sy = X1 + 195, bodem
        el.append(f'<rect x="{sx}" y="{sy - 118}" width="130" height="118" fill="{BG}" stroke="{MUTE}" stroke-width="2"/>')
        el.append(f'<path d="M{sx - 8} {sy - 118} L{sx + 65} {sy - 152} L{sx + 138} {sy - 118}" fill="none" '
                  f'stroke="{MUTE}" stroke-width="2.5"/>')
        for i in range(3):
            el.append(f'<rect x="{sx + 12 + 40 * i}" y="{sy - 138}" width="34" height="13" rx="2" fill="none" '
                      f'stroke="{ZONC}" stroke-width="2" transform="rotate(-13 {sx + 30 + 40 * i} {sy - 132})"/>')
        el.append(pill(sx + 65, sy - 88, f'PV {snap.get("pv", 0):.0f} W', ZONC, entity=ent("pv"),
                       live={"e": ent("pv"), "p": "PV ", "u": " W"}))
        if inst.get("batterij") == "bijgebouw":
            bt = snap.get("battery") or {}
            soc, pw, cut = bt.get("soc_pct"), bt.get("power_w") or 0, bool(bt.get("backup"))
            edge = "#E2675A" if cut else GREEN
            el.append(f'<rect x="{sx + 24}" y="{sy - 66}" width="82" height="44" rx="6" fill="{BG}" stroke="{edge}" stroke-width="2"><title>battery</title></rect>')
            if soc is not None:
                # charge level as a fill, the decision as an arrow (up = charging)
                fw = max(0.0, min(1.0, float(soc) / 100.0)) * 78
                el.append(f'<rect x="{sx + 26}" y="{sy - 64}" width="{fw:.0f}" height="40" rx="5" fill="{edge}" opacity=".22"/>')
                arrow = "▲" if pw > 50 else "▼" if pw < -50 else "■"
                el.append(tekst(sx + 65, sy - 48, f"{float(soc):.0f} %", 13, edge, weight="700"))
                el.append(tekst(sx + 65, sy - 30, f"{arrow} {abs(pw) / 1000:.1f} kW" if abs(pw) > 50 else "hold", 10.5, edge))
            else:
                el.append(tekst(sx + 65, sy - 42, "battery", 13, GREEN, weight="600"))
            if cut:
                el.append(pill(sx + 65, sy - 168, "ON BACKUP", "#E2675A"))
        else:
            el.append(f'<rect x="{sx + 24}" y="{sy - 66}" width="82" height="44" rx="6" fill="none" stroke="{GREEN}" '
                      f'stroke-width="1.5" stroke-dasharray="6 5" opacity=".6"/>')
            el.append(tekst(sx + 65, sy - 42, "battery (planned)", 10, MUTE))

    # zon
    zxpos, zypos = 1450, 120
    el.append(f'<circle cx="{zxpos}" cy="{zypos}" r="34" fill="{ZONC}" opacity=".12"/>')
    el.append(f'<circle cx="{zxpos}" cy="{zypos}" r="26" fill="{ZONC}" opacity=".85"/>')
    for a in range(0, 360, 45):
        el.append(f'<line x1="{zxpos}" y1="{zypos - 38}" x2="{zxpos}" y2="{zypos - 50}" stroke="{ZONC}" '
                  f'stroke-width="3.5" stroke-linecap="round" transform="rotate({a} {zxpos} {zypos})"/>')
    el.append(tekst(zxpos, zypos + 78, f'{snap.get("zon", {}).get("house", 0):.0f} W', 15, ZONC, weight="600",
                    extra=_slot({"e": ent("zon"), "u": " W"})))

    # zolder als bufferzone-label
    if ROOF_ATTIC:
        el.append(tekst(X0 + 150, zolder_top - 24, "attic", 13, MUTE, "start"))
    else:
        el.append(tekst(X0 + 24, zolder_top + 22, "attic" if PLANT_ROOM else "attic / plant", 13, MUTE, "start"))

    # floor-mass labels on top of the slabs (the model has one heavy node per floor)
    for mx_, my_, nr in MASSLAB:
        el.append(f'<rect x="{mx_ - 6}" y="{my_ + 3}" width="150" height="16" rx="8" fill="#14181D" opacity=".75"/>')
        el.append(tekst(mx_ + 69, my_ + 15, f"thermal mass · {nr}", 10.5, "#C5D0D9"))

    # legenda
    ly = H - 136
    el.append(f'<line x1="24" y1="{ly - 22}" x2="{CW - 24}" y2="{ly - 22}" stroke="#2A323C" stroke-width="2"/>')
    el.append(radiator(60, ly, False))
    el.append(tekst(104, ly + 5, "radiator (glow = heat demand)", 14, MUTE, "start"))
    el.append(thermostaat(360, ly, 21.5, label=False))
    el.append(tekst(388, ly + 5, "thermostat", 14, MUTE, "start"))
    el.append(f'<circle cx="590" cy="{ly - 4}" r="6" fill="{MUTE}"/>')
    el.append(tekst(606, ly + 5, "sensor only", 14, MUTE, "start"))
    el.append(pijl_uit(760, ly - 4, 816, ly - 4, 200, cls=""))
    el.append(tekst(828, ly + 5, "heat loss to outside", 14, MUTE, "start"))
    el.append(pijl_intern(1000, ly - 4, 1056, ly - 4, 100))
    el.append(tekst(1068, ly + 5, "⇄ flow between rooms", 14, MUTE, "start"))
    el.append(radiator_passief(1260, ly, False).replace("no valve", ""))
    el.append(tekst(1300, ly + 5, "radiator without valve · dashed room = no thermostat", 14, MUTE, "start"))
    el.append(f'<path class="pipe aan" d="M24 {ly + 34} L80 {ly + 34}" fill="none" stroke="{WARM}" stroke-width="3" stroke-dasharray="10 7"/>')
    el.append(tekst(92, ly + 39, "supply (along the ceiling, flows on heat demand)", 14, MUTE, "start"))
    el.append(f'<path class="pipe aan" d="M560 {ly + 34} L616 {ly + 34}" fill="none" stroke="{WATER}" stroke-width="3" stroke-dasharray="10 7"/>')
    el.append(tekst(628, ly + 39, "return (back along the floor)", 14, MUTE, "start"))
    el.append(pijl_hor(900, 956, ly + 30, LUCHT))
    el.append(tekst(970, ly + 39, "supply via infiltration", 14, MUTE, "start"))
    el.append(f'<path class="lucht" d="M24 {ly + 68} L80 {ly + 68}" fill="none" stroke="{LUCHT}" stroke-width="3"/>')
    el.append(tekst(92, ly + 73, "air duct (extract, to the unit)", 14, MUTE, "start"))
    el.append(f'<path class="lucht" d="M460 {ly + 68} L516 {ly + 68}" fill="none" stroke="{VERS}" stroke-width="3"/>')
    el.append(tekst(528, ly + 73, "fresh air (balanced ventilation only)", 14, MUTE, "start"))
    el.append(tekst(950, ly + 73, "pill = click for details in Home Assistant", 14, MUTE, "start"))
    el.append(vloerverwarming(24, 80, ly + 102, False))
    el.append(tekst(92, ly + 107, "underfloor heating", 14, MUTE, "start"))
    el.append(convector(300, ly + 100, False))
    el.append(tekst(336, ly + 107, "convector", 14, MUTE, "start"))
    el.append(airco_unit(500, ly + 100))
    el.append(tekst(544, ly + 107, "airco split", 14, MUTE, "start"))
    el.append(airco_unit(720, ly + 100, "#F2A65A", "fan coil (water)"))
    el.append(tekst(764, ly + 107, "fan coil (water)", 14, MUTE, "start"))
    el.append(zonwering(960, ly + 100))
    el.append(tekst(988, ly + 107, "blinds", 14, MUTE, "start"))

    el.extend(infoblok(huis, inst, snap))

    duct = []
    for e in el:
        if e.startswith('<path class="lucht"'):
            m = re.search(r' d="([^"]+)"', e)
            k = re.search(r' stroke="([^"]+)"', e)
            if m and k:
                duct.append(f'<path class="kanaal" d="{m.group(1)}" fill="none" stroke="{k.group(1)}" '
                            f'stroke-width="11" opacity=".16"/>')
        duct.append(e)
    el = duct
    body = "\n".join(el)
    defs = (f'<defs><marker id="pijl" viewBox="0 0 12 12" refX="8" refY="6" markerWidth="4.5" markerHeight="4.5" '
            f'orient="auto-start-reverse" markerUnits="strokeWidth"><path d="M1 1.5 L10 6 L1 10.5 Q3.5 6 1 1.5 z" '
            f'fill="context-stroke"/></marker>'
            f'<radialGradient id="gloed"><stop offset="0" stop-color="{WARM}" stop-opacity=".55"/>'
            f'<stop offset="1" stop-color="{WARM}" stop-opacity="0"/></radialGradient>'
            f'<pattern id="beton" width="10" height="10" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">'
            f'<line x1="0" y1="0" x2="0" y2="10" stroke="#7A8894" stroke-width="1.6"/></pattern>'
            f'<linearGradient id="heetwater" x1="0" y1="0" x2="0" y2="1">'
            f'<stop offset="0" stop-color="{LOSS}"/><stop offset="1" stop-color="{WATER}"/></linearGradient>'
            '<style>.pipe.aan,.kabel,.lucht,.verlies{animation:stroom 1.05s linear infinite}'
            '@keyframes stroom{to{stroke-dashoffset:-17}}'
            '.lucht{stroke-dasharray:3 7;stroke-linecap:round}'
            '.kanaal{stroke-linecap:round;stroke-linejoin:round}'
            '.intern{animation:stroom 1.6s linear infinite}'
            '.verlies{stroke-dasharray:12 9}'
            '.glow{animation:puls 2.4s ease-in-out infinite}'
            '@keyframes puls{0%,100%{opacity:.9}50%{opacity:.45}}'
            '.wiek{transform-origin:center;transform-box:fill-box;animation:draai 4s linear infinite}'
            '@keyframes draai{to{transform:rotate(360deg)}}'
            '.kamer,.klik{cursor:pointer}text.klik:hover{opacity:.65}</style></defs>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {CW} {H}" '
            f'font-family="Verdana,DejaVu Sans,sans-serif" id="section">{defs}{body}</svg>')


def _cos(a):
    import math
    return math.cos(math.radians(a - 90))


def _sin(a):
    import math
    return math.sin(math.radians(a - 90))


# ------------------------------------------------------------------ sankey-data
def sankey_data(snap):
    """Thermische sankey met DEZELFDE categorieen als heat_flows.py (het origineel):
    bronnen: gain_heating/gain_electric/gain_solar/gain_people + massa-ontlading;
    verliezen: muren/ramen/dak/dakramen/vloer/ventilatie/infiltratie + massa-opslag;
    tapwater (hf_to_dhw) als aparte baan.

    Wat de balans overhoudt splitst moprecont sinds 1.32 (heatflows.split_rest): wat binnen een dag terugkomt zit in vloeren,
    muren en meubels (stored), stroom die de kamers niet verwarmt (outside) en wat echt niemand kan plaatsen (unexplained).
    Met een oudere moprecont telt alles als opslag. De pagina herhaalt dit elke minuut uit de statussensor: sankeyLanes()
    in build_overview.py moet dezelfde banen geven."""
    hf = snap.get("hf", {})
    opslag = hf["stored"] if hf.get("stored") is not None else hf.get("storage", 0)
    elders, onbekend = hf.get("outside") or 0, hf.get("unexplained") or 0
    water = hf.get("gain_water") or 0          # what the water still gives while the heat pump stands still
    bronnen = [
        ("Heating (radiators)", hf.get("gain_heating", 0) - water, "#FF8A3D"),
        ("Heating water (stored heat)", water, "#C9764F"),
        ("Internal electricity", hf.get("gain_electric", 0), "#7FB0C4"),
        ("Sun through windows", hf.get("gain_solar", 0), "#F7C948"),
        ("Persons", hf.get("gain_people", 0), "#C9A0DC"),
    ]
    if onbekend < 0:
        bronnen.append(("Unexplained", -onbekend, "#66727D"))
    if opslag < 0:
        bronnen.append(("Thermal mass (discharge)", -opslag, "#8A97A3"))
    # the fitted RC model has one facade conductance (walls + windows + infiltration) and one roof
    # conductance (roof + roof windows): the AppDaemon split categories are only shown when filled
    takken = [
        ("Facade (walls, windows, infiltration)", hf.get("walls", 0), "#B08898"),
        ("Ventilation", hf.get("vent", 0), "#5FA8C7"),
        ("Roof", hf.get("roof", 0), "#C98A5F"),
        ("Floor / crawl space", hf.get("floor", 0), "#9A8F7A"),
        ("Windows & doors", hf.get("windows", 0), "#E0705F"),
        ("Infiltration", hf.get("infil", 0), "#7F95A8"),
        ("Roof windows", hf.get("roofwin", 0), "#E09A6F"),
        ("Appliances outside the rooms", elders, "#7FB0C4"),
        ("Unexplained", onbekend, "#66727D"),
    ]
    takken = [t for t in takken if (t[1] or 0) > 0.5]
    bronnen = [b for b in bronnen if (b[1] or 0) > 0.5 or b[0] in ("Heating (radiators)", "Sun through windows")]
    if opslag > 0:
        takken.append(("Thermal mass (stored)", opslag, "#8A97A3"))
    # the heat balance has no entity per lane: every lane opens HeatMind's status sensor (where it lives)
    ent = {k: STATUS_ENT for k in ("Heating (radiators)", "Internal electricity", "Sun through windows", "Persons",
                                   "Ventilation", "Roof", "Floor / crawl space", "Walls",
                                   "Facade (walls, windows, infiltration)", "Hot water", "gains", "losses", "storage",
                                   "Heating water (stored heat)", "Appliances outside the rooms", "Unexplained", "status")}
    ent = {k: v for k, v in ent.items() if _real(v)}
    cv = {"hp_out": hf.get("hp_out"), "buffer": hf.get("cv_buffer")}
    return {"cv": cv, "bronnen": bronnen, "takken": takken, "tapwater": hf.get("dhw", 0),
            "balans": {"gains": hf.get("gains", 0), "verliezen": hf.get("losses", 0), "opslag": opslag},
            "tijd": snap.get("tijd", ""), "ent": ent}
