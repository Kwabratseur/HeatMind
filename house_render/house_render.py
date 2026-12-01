#!/usr/bin/env python3
"""house_render.py — PROTOTYPE: generaliseerde huistekening uit huis.yaml.

Doel: een doorsnede van elk huis (1..n verdiepingen, punt- of platdak) genereren uit
huis.yaml (van house_discovery) plus een nieuw installatie.yaml, zonder handwerk.

Generatie in 4 lagen, elk met eigen onzekerheid:
  1. GEOMETRIE (vast): verdiepingen als banden, kamers als balken per band, breedte
     naar oppervlak_m2 (of gelijk), volgorde geoptimaliseerd op buren, dak uit
     installatie.yaml (punt|plat), zolder/installatie bovenaan.
  2. INSTALLATIE (uit installatie.yaml): warmtebron, boilervat/buffer, ventilatie op
     zolder; buitenunit rechts-achter, laadpaal+auto links (zoals bij Resident), PV op
     dak of bijgebouw, accu in bijgebouw of op zolder, zon met data.
  3. SENSOREN (uit huis.yaml): kamernaam + temperatuur, thermostaat- en radiator-
     glyph bij rol: controlled, sensor-dot bij uncontrolled. Elk label is een "slot"
     met het entity-id: de bestaande house.html-labelsmotor vult ze live.
  4. MUURPIJLEN (onzekerheid-gated): Q = UA_prior x dT tussen buren. De richting is
     altijd meetbaar (dT is een meting); alleen de grootte is een schatting. Daarom:
     - pijl alleen als |dT| > 0.5 K (drempel),
     - lijndikte x |Q|, opacity afhankelijk van trust (fit-kwaliteit),
     - UA-prior: binnenwand ~3 W/K per m breedte, vloer ~45 W/K per koppeling. Na de
       NC-fit vervang je de prior door de gefitte koppeling (die heeft de engine al).

Gebruik:  python3 house_render.py huis.yaml --installatie installatie.yaml
          --temperaturen temps.json --uitvoer huis.svg
"""
import json
import re
import sys


# ---------------------------------------------------------------- mini-YAML (prototype)
def _scalar(s):
    s = s.strip()
    if s in ("", "null", "~"):
        return None
    if (s.startswith("'") and s.endswith("'")) or (s.startswith('"') and s.endswith('"')):
        return s[1:-1]
    if s.startswith("[") and s.endswith("]"):
        inner = s[1:-1].strip()
        return [_scalar(x) for x in inner.split(",")] if inner else []
    try:
        return int(s)
    except ValueError:
        pass
    try:
        return float(s)
    except ValueError:
        pass
    if s in ("true", "false"):
        return s == "true"
    return s


def mini_yaml(text):
    """Parser voor het huis.yaml-subset: mappings, lijsten van mappings, scalars.
    Voldoende voor huis.yaml/installatie.yaml; in AppDaemon is `import yaml` al aanwezig."""
    regels = []
    for ruw in text.splitlines():
        line = re.sub(r"(^|\s)#.*", "", ruw).rstrip()
        if not line.strip():
            continue
        regels.append((len(line) - len(line.lstrip()), line.strip()))
    n = len(regels)

    def parse(i, indent, is_list):
        data = [] if is_list else {}
        while i < n:
            ind, s = regels[i]
            if ind < indent:
                return data, i
            if ind > indent:                      # diepere regels: horen bij het laatste lijstitem
                if is_list and data and isinstance(data[-1], dict):
                    sub, i = parse(i, ind, False)
                    data[-1].update(sub)
                else:
                    i += 1
                continue
            if s.startswith("- ") != is_list:
                return data, i
            m = re.match(r"(- )?(\w[\w\-]*):\s*(.*)", s)
            if is_list:
                rest = s[2:]
                m2 = re.match(r"(\w[\w\-]*):\s*(.*)", rest)
                if m2 and m2.group(2):
                    data.append({m2.group(1): _scalar(m2.group(2))})
                    i += 1
                elif m2:
                    item = {m2.group(1): None}
                    i += 1
                    if i < n and regels[i][0] > ind:
                        sub, i = parse(i, regels[i][0], False)
                        item.update(sub)
                    data.append(item)
                else:
                    data.append(_scalar(rest))
                    i += 1
            else:
                if not m:
                    i += 1
                    continue
                k, v = m.group(2), m.group(3)
                if v == "":
                    i += 1
                    if i < n and (regels[i][0] > ind or
                                  (regels[i][0] == ind and regels[i][1].startswith("- "))):
                        val, i = parse(i, regels[i][0], regels[i][1].startswith("- "))
                        data[k] = val
                    else:
                        data[k] = None
                else:
                    data[k] = _scalar(v)
                    i += 1
        return data, i

    data, _ = parse(0, 0, False)
    return data if isinstance(data, dict) else {}


def lijst(v):
    return [x for x in (v or []) if isinstance(x, dict)]


# ---------------------------------------------------------------- volgorde op buren
def ordenen(kamers, buren):
    """Kamers per band zodanig naast elkaar dat zoveel mogelijk buren een gedeelde
    wand krijgen (greedy pad-bouw)."""
    ids = [k["id"] for k in kamers]
    if not ids:
        return []
    graaf = {a: {b for b in ids if b in buren.get(a, [])} for a in ids}
    resterend = set(ids)
    # set-iteratie is hash-random per proces: sorteren maakt de volgorde deterministisch
    volgorde = [max(sorted(resterend), key=lambda a: len(graaf[a]))]
    resterend.discard(volgorde[0])
    while resterend:
        uiteinden = {volgorde[0], volgorde[-1]}
        kandidaten = [a for a in sorted(resterend) if graaf[a] & set(volgorde)]
        if not kandidaten:
            volgorde.append(min(sorted(resterend)))
            resterend.discard(volgorde[-1])
            continue
        kandidaten.sort(key=lambda a: (-len(graaf[a] & uiteinden), -len(graaf[a] & set(volgorde))))
        keuze = kandidaten[0]
        if keuze in graaf[volgorde[-1]]:
            volgorde.append(keuze)
        elif keuze in graaf[volgorde[0]]:
            volgorde.insert(0, keuze)
        else:
            volgorde.append(keuze)
        resterend.discard(keuze)
    return volgorde


# ---------------------------------------------------------------- SVG-hulpjes
C = {"bg": "#1C2630", "lijn": "#EAF0F4", "mute": "#9DB0BF", "warm": "#FF8A3D",
     "set": "#FFB27D", "fout": "#FF8F73", "zon": "#CFAE57", "lucht": "#8CCB9B",
     "vloer": "#F2C14E", "green": "#7FB6A6", "blue": "#7FB0C4"}


def radiator(x, y, aan=False):
    kleur = C["warm"] if aan else C["mute"]
    fins = "".join(f'<rect x="{x - 24 + 8 * i:.0f}" y="{y - 16}" width="4" height="26" fill="{kleur}"/>'
                   for i in range(7))
    return (f'<rect x="{x - 28}" y="{y - 20}" width="60" height="34" rx="3" fill="none" '
            f'stroke="{kleur}" stroke-width="2"/>' + fins)


def thermostaat(x, y, t=None):
    tekst = f"{t:.1f}" if isinstance(t, (int, float)) else ""
    return (f'<circle cx="{x}" cy="{y}" r="15" fill="none" stroke="{C["set"]}" stroke-width="2"/>'
            f'<text x="{x}" y="{y + 4}" text-anchor="middle" font-size="12" fill="{C["set"]}">{tekst}</text>')


def zonnepijl(x, y, w=None):
    wtxt = f"{w:.0f} W" if isinstance(w, (int, float)) else "… W"
    stralen = "".join(f'<line x1="{x}" y1="{y - 34}" x2="{x}" y2="{y - 44}" '
                      f'stroke="{C["zon"]}" stroke-width="3" transform="rotate({a} {x} {y})"/>'
                      for a in range(0, 360, 45))
    return (f'<circle cx="{x}" cy="{y}" r="26" fill="none" stroke="{C["zon"]}" stroke-width="3"/>' + stralen +
            f'<text x="{x - 100}" y="{y + 46}" text-anchor="middle" font-size="14" fill="{C["zon"]}">☀ {wtxt}</text>')


def wp_buiten(x, y, label="warmtepomp"):
    return (f'<rect x="{x}" y="{y - 56}" width="64" height="58" rx="6" fill="none" stroke="{C["green"]}" stroke-width="2.5"/>'
            f'<circle cx="{x + 32}" cy="{y - 27}" r="16" fill="none" stroke="{C["green"]}" stroke-width="2"/>'
            f'<path d="M{x + 32} {y - 43} L{x + 32} {y - 11} M{x + 16} {y - 27} L{x + 48} {y - 27}" '
            f'stroke="{C["green"]}" stroke-width="2"/>'
            f'<text x="{x + 32}" y="{y + 8}" text-anchor="middle" font-size="13" fill="{C["mute"]}">{label}</text>')


def auto_met_paal(x, y):
    return (f'<rect x="{x}" y="{y - 40}" width="86" height="24" rx="10" fill="none" stroke="{C["blue"]}" stroke-width="2.5"/>'
            f'<rect x="{x + 18}" y="{y - 52}" width="44" height="14" rx="6" fill="none" stroke="{C["blue"]}" stroke-width="2"/>'
            f'<circle cx="{x + 20}" cy="{y - 14}" r="7" fill="none" stroke="{C["blue"]}" stroke-width="2"/>'
            f'<circle cx="{x + 66}" cy="{y - 14}" r="7" fill="none" stroke="{C["blue"]}" stroke-width="2"/>'
            f'<rect x="{x - 26}" y="{y - 78}" width="14" height="46" rx="3" fill="none" stroke="{C["blue"]}" stroke-width="2.5"/>'
            f'<path d="M{x - 19} {y - 60} q0 14 14 14" fill="none" stroke="{C["blue"]}" stroke-width="2.5"/>'
            f'<text x="{x + 40}" y="{y + 8}" text-anchor="middle" font-size="13" fill="{C["mute"]}">EV + laadpaal</text>')


def bijgebouw_met_pv(x, y, accu=False):
    pv = "".join(f'<rect x="{x + 12 + 36 * i}" y="{y - 108}" width="30" height="16" fill="none" '
                 f'stroke="{C["zon"]}" stroke-width="2" transform="skewX(-16)"/>' for i in range(2))
    acc = (f'<rect x="{x + 22}" y="{y - 66}" width="40" height="26" rx="4" fill="none" stroke="{C["green"]}" stroke-width="2"/>'
           f'<text x="{x + 42}" y="{y - 49}" text-anchor="middle" font-size="10" fill="{C["green"]}">kWh</text>') if accu else ""
    return (f'<rect x="{x}" y="{y - 80}" width="110" height="80" fill="none" stroke="{C["mute"]}" stroke-width="2"/>'
            + pv + acc + f'<text x="{x + 55}" y="{y + 12}" text-anchor="middle" font-size="13" fill="{C["mute"]}">schuur: PV'
            + (" + accu" if accu else "") + "</text>")


# ---------------------------------------------------------------- de tekening
def render(huis, inst=None, temps=None, trust=0.6):
    inst = inst or {}
    temps = temps or {}
    kamers = lijst(huis.get("kamers"))
    verdiepingen = sorted(lijst(huis.get("verdiepingen")), key=lambda v: v.get("niveau") or 0)
    kamers_per_v = {v["id"]: [k for k in kamers if k.get("verdieping") == v["id"]] for v in verdiepingen}
    buren = {k["id"]: (k.get("buren") or []) for k in kamers}

    X0, X1 = 360, 1240
    BAND = 235
    ZOLDER_H = 175
    DAK = inst.get("dak", "punt")

    n = len(verdiepingen)
    H = 80 + n * BAND + ZOLDER_H + (300 if DAK == "punt" else 90) + 60
    grond = H - 80
    banden = []
    y = grond
    for v in verdiepingen:
        banden.append((v, y - BAND, y))
        y -= BAND
    zolder_top = y - ZOLDER_H

    el = []
    el.append(f'<rect width="1600" height="{H}" fill="{C["bg"]}"/>')
    el.append(f'<line x1="0" y1="{grond}" x2="1600" y2="{grond}" stroke="{C["mute"]}" stroke-width="3"/>')

    if DAK == "punt":
        el.append(f'<path d="M{X0} {zolder_top} L{(X0 + X1) / 2} {zolder_top - 290} L{X1} {zolder_top}" '
                  f'fill="none" stroke="{C["lijn"]}" stroke-width="4"/>')
    else:
        el.append(f'<rect x="{X0 - 14}" y="{zolder_top - 44}" width="{X1 - X0 + 28}" height="44" fill="none" '
                  f'stroke="{C["lijn"]}" stroke-width="4"/>')
    if inst.get("pv") == "dak":
        for i in range(3):
            el.append(f'<rect x="{X0 + 150 + 120 * i}" y="{zolder_top - 70}" width="86" height="16" fill="none" '
                      f'stroke="{C["zon"]}" stroke-width="2" transform="skewX(-32)"/>')
    el.append(f'<rect x="{X0}" y="{zolder_top}" width="{X1 - X0}" height="{grond - zolder_top}" fill="none" '
              f'stroke="{C["lijn"]}" stroke-width="4"/>')

    # zolder: installatie
    zx = X0 + 40
    bron = inst.get("warmtebron", "warmtepomp")
    onderdelen = {"gasketel": "gasketel", "elboiler": "el. boiler", "combiketel": "combi-ketel",
                  "hybride": "hybride ketel", "warmtepomp": "warmtepomp binnen"}.get(bron, bron)
    el.append(f'<rect x="{zx}" y="{zolder_top + 34}" width="{len(onderdelen) * 9 + 36}" height="46" rx="6" '
              f'fill="none" stroke="{C["warm"]}" stroke-width="2.5"/>')
    el.append(f'<text x="{zx + 18}" y="{zolder_top + 63}" font-size="15" fill="{C["warm"]}">{onderdelen}</text>')
    if inst.get("boilervat"):
        el.append(f'<rect x="{zx + 270}" y="{zolder_top + 26}" width="44" height="68" rx="18" fill="none" '
                  f'stroke="{C["fout"]}" stroke-width="2.5"/>')
        el.append(f'<text x="{zx + 292}" y="{zolder_top + 63}" text-anchor="middle" font-size="11" fill="{C["fout"]}">vat</text>')
    if inst.get("buffer"):
        el.append(f'<rect x="{zx + 340}" y="{zolder_top + 26}" width="40" height="68" rx="18" fill="none" '
                  f'stroke="{C["vloer"]}" stroke-width="2.5"/>')
        el.append(f'<text x="{zx + 360}" y="{zolder_top + 63}" text-anchor="middle" font-size="11" fill="{C["vloer"]}">buf</text>')
    if inst.get("ventilatie"):
        naam = {"gebalanceerd": "balans-vent.", "mechanisch": "mech. ventilatie",
                "decentraal": "decentrale vent."}.get(inst["ventilatie"], "ventilatie")
        el.append(f'<circle cx="{zx + 560}" cy="{zolder_top + 60}" r="20" fill="none" stroke="{C["lucht"]}" stroke-width="2.5"/>')
        el.append(f'<path d="M{zx + 548} {zolder_top + 60} L{zx + 572} {zolder_top + 60} M{zx + 560} {zolder_top + 48} '
                  f'L{zx + 560} {zolder_top + 72}" stroke="{C["lucht"]}" stroke-width="2"/>')
        el.append(f'<text x="{zx + 560}" y="{zolder_top + 102}" text-anchor="middle" font-size="12" fill="{C["lucht"]}">{naam}</text>')

    # kamers per band, volgorde op buren, breedte op oppervlak
    pos = {}
    for v, top, bot in banden:
        ks = kamers_per_v[v["id"]]
        volgorde = ordenen(ks, buren)
        ks_sorted = sorted(ks, key=lambda k: volgorde.index(k["id"]))
        breedtes = [max(80.0, float(k.get("oppervlak_m2") or 40)) for k in ks_sorted]
        som = sum(breedtes)
        x = X0 + (X1 - X0) * 0.5 * (1 - som / som)
        x = X0
        for k, b in zip(ks_sorted, breedtes):
            w = (X1 - X0) * b / som
            pos[k["id"]] = (x, top, x + w, bot)
            x += w
    for kid, (x1, y1, x2, y2) in pos.items():
        k = next(k for k in kamers if k["id"] == kid)
        controlled = k.get("rol") == "controlled"
        stroke = C["lijn"] if controlled else C["mute"]
        dash = "" if controlled else ' stroke-dasharray="7 5"'
        el.append(f'<rect x="{x1:.0f}" y="{y1:.0f}" width="{x2 - x1:.0f}" height="{y2 - y1:.0f}" '
                  f'fill="none" stroke="{stroke}" stroke-width="2.5"{dash}/>')
        t = temps.get(kid)
        groot = f"{t:.1f}" if isinstance(t, (int, float)) else "…"
        el.append(f'<text x="{(x1 + x2) / 2:.0f}" y="{y1 + 34:.0f}" text-anchor="middle" font-size="17" '
                  f'fill="{C["lijn"]}" font-weight="600">{k.get("naam", kid)}</text>')
        el.append(f'<text x="{(x1 + x2) / 2:.0f}" y="{y1 + 64:.0f}" text-anchor="middle" font-size="23" '
                  f'fill="{C["lijn"]}" font-weight="600">{groot}</text>')
        el.append(f'<text x="{(x1 + x2) / 2:.0f}" y="{y1 + 86:.0f}" text-anchor="middle" font-size="12" '
                  f'fill="{C["mute"]}">{k.get("temperatuur") or "sensor"}</text>')
        if controlled:
            el.append(thermostaat((x1 + x2) / 2 - 60, y2 - 34, temps.get(kid)))
            el.append(radiator((x1 + x2) / 2 + 46, y2 - 28))
            el.append(f'<text x="{(x1 + x2) / 2 + 46:.0f}" y="{y2 - 64:.0f}" text-anchor="middle" font-size="10" '
                      f'fill="{C["mute"]}">{k.get("klep") or k.get("climate")}</text>')
        else:
            el.append(f'<circle cx="{(x1 + x2) / 2:.0f}" cy="{y2 - 34:.0f}" r="6" fill="{C["mute"]}"/>')

    # leidingen naar de verdeler op zolder
    verdeler_y = zolder_top + 120
    el.append(f'<line x1="{X0 + 60}" y1="{verdeler_y}" x2="{X1 - 60}" y2="{verdeler_y}" stroke="{C["warm"]}" stroke-width="3" opacity="0.55"/>')
    for kid, (x1, y1, x2, y2) in pos.items():
        k = next(k for k in kamers if k["id"] == kid)
        if k.get("rol") == "controlled":
            el.append(f'<line x1="{(x1 + x2) / 2 + 46:.0f}" y1="{y2 - 44:.0f}" x2="{(x1 + x2) / 2 + 46:.0f}" '
                     f'y2="{verdeler_y}" stroke="{C["warm"]}" stroke-width="2" opacity="0.4"/>')

    # buitenwereld
    el.append(auto_met_paal(X0 - 150, grond))
    el.append(wp_buiten(X1 + 40, grond))
    if inst.get("pv") == "bijgebouw":
        el.append(bijgebouw_met_pv(X1 + 140, grond, accu=inst.get("batterij") == "bijgebouw"))
    if inst.get("batterij") == "zolder":
        el.append(f'<rect x="{X1 - 130}" y="{zolder_top + 26}" width="52" height="62" rx="6" fill="none" '
                  f'stroke="{C["green"]}" stroke-width="2.5"/><text x="{X1 - 104}" y="{zolder_top + 62}" '
                  f'text-anchor="middle" font-size="10" fill="{C["green"]}">accu</text>')
    el.append(zonnepijl(1460, 90, inst.get("pv_w")))

    # muurpijlen tussen buren
    UA_WAND_PER_M = 3.0
    UA_VLOER = 45.0
    for k in kamers:
        for b in (k.get("buren") or []):
            kid = k["id"]
            if b not in pos or kid not in pos or b <= kid:
                continue
            t1, t2 = temps.get(kid), temps.get(b)
            if not (isinstance(t1, (int, float)) and isinstance(t2, (int, float))):
                continue
            dt = t1 - t2
            if abs(dt) < 0.5:
                continue
            x1, y1, x2, y2 = pos[kid]
            bx1, by1, bx2, by2 = pos[b]
            if abs(y1 - by1) < 5:
                if abs(x2 - bx1) < 5:
                    xm, ym = x2, (y1 + y2) / 2
                elif abs(x1 - bx2) < 5:
                    xm, ym = x1, (y1 + y2) / 2
                else:
                    continue
                q = UA_WAND_PER_M * min(x2 - x1, 120) * dt
                lw = max(1.5, min(6.0, abs(q) / 40))
                op = min(0.9, 0.25 + abs(dt) * 0.35) * trust
                kleur = C["fout"] if q > 0 else C["blue"]
                el.append(f'<line x1="{xm - 26:.0f}" y1="{ym:.0f}" x2="{xm + 26:.0f}" y2="{ym:.0f}" '
                          f'stroke="{kleur}" stroke-width="{lw:.1f}" opacity="{op:.2f}" marker-end="url(#pijl)"/>')
                el.append(f'<text x="{xm:.0f}" y="{ym - 12:.0f}" text-anchor="middle" font-size="12" '
                          f'fill="{kleur}" opacity="{op:.2f}">{q:+.0f} W</text>')
            elif abs((x1 + x2) / 2 - (bx1 + bx2) / 2) < 140:
                ym = min(y1, by1)
                xm = ((x1 + x2) / 2 + (bx1 + bx2) / 2) / 2
                q = UA_VLOER * dt
                lw = max(1.5, min(6.0, abs(q) / 25))
                op = min(0.9, 0.25 + abs(dt) * 0.35) * trust
                kleur = C["fout"] if q > 0 else C["blue"]
                el.append(f'<line x1="{xm:.0f}" y1="{ym + 26:.0f}" x2="{xm:.0f}" y2="{ym - 26:.0f}" '
                          f'stroke="{kleur}" stroke-width="{lw:.1f}" opacity="{op:.2f}" marker-end="url(#pijl)"/>')
                el.append(f'<text x="{xm + 34:.0f}" y="{ym + 4:.0f}" font-size="12" '
                          f'fill="{kleur}" opacity="{op:.2f}">{q:+.0f} W</text>')

    body = "\n".join(el)
    defs = ('<defs><marker id="pijl" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="5" '
            'markerHeight="5" orient="auto-start-reverse"><path d="M0 0 L10 5 L0 10 z" '
            'fill="context-stroke"/></marker></defs>')
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1600 {H}" '
            f'font-family="Verdana,DejaVu Sans,sans-serif">{defs}{body}</svg>')


def main():
    args = sys.argv[1:]
    huis_path = args[0] if args else "huis.yaml"
    inst, temps = {}, {}
    if "--installatie" in args:
        d = mini_yaml(open(args[args.index("--installatie") + 1]).read())
        inst = d.get("installatie", d)
    if "--temperaturen" in args:
        temps = json.loads(open(args[args.index("--temperaturen") + 1]).read())
    if "--dak" in args:
        inst["dak"] = args[args.index("--dak") + 1]
    uit = args[args.index("--uitvoer") + 1] if "--uitvoer" in args else "huis.svg"
    huis = mini_yaml(open(huis_path).read())
    svg = render(huis, inst, temps)
    open(uit, "w").write(svg)
    print(f"{uit}: {len(svg)} bytes")


if __name__ == "__main__":
    main()
