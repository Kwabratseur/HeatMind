"""Helpers of the generated house picture (house_render_v2): lists and the order of the rooms on a floor."""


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
