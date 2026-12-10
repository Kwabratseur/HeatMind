#!/usr/bin/env python3
"""Generate a release/version card PNG in the HeatMind dashboard UI style.

Shows the version of each involved component (dashboard, HeatMind integration, moprecont engine)
with its changelog since a base version, so an end user sees which combination they need.

Usage:
    python3 tools/version_card.py spec.json out.png

Spec JSON:
{
  "title": "HeatMind release card",
  "subtitle": "...",
  "products": [
    {"name": "heatmind-dashboard", "version": "v1.10.17", "since": "v1.10.16",
     "accent": "#FF8A3D", "items": ["..."], "highlight": ["..."]}
  ],
  "footer": "..."
}

Colors follow the dashboard's CSS variables (www/house pages): bg #1C2630, panel #232F3B,
txt #EAF0F4, mute #8FA5B4, accent plan #FF8A3D, price #8CCB9B.
"""
import json
import sys

from PIL import Image, ImageDraw, ImageFont

BG = "#1C2630"
PANEL = "#232F3B"
PANEL_EDGE = "#2B3944"
TXT = "#EAF0F4"
MUTE = "#8FA5B4"
ACCENT = "#FF8A3D"
GOOD = "#8CCB9B"

W = 1200
PAD = 36


def font(size, bold=False):
    return ImageFont.load_default(size=size)


def wrap(draw, text, fnt, width):
    words, lines, cur = text.split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if draw.textlength(t, font=fnt) <= width:
            cur = t
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def render(spec, out):
    f_title = font(40)
    f_sub = font(24)
    f_name = font(30)
    f_ver = font(26)
    f_head = font(22)
    f_item = font(22)
    f_foot = font(22)

    # measure
    tmp = Image.new("RGB", (W, 10))
    d0 = ImageDraw.Draw(tmp)
    sections = []
    for p in spec["products"]:
        items = [("hl" if it in p.get("highlight", []) else "it", it) for it in p.get("items", [])]
        lines = []
        for kind, it in items:
            for ln in wrap(d0, ("* " if kind == "it" else "> ") + it, f_item, W - 2 * PAD - 260):
                lines.append((kind, ln))
        sections.append((p, lines))

    header_h = 150
    panel_pad = 22
    line_h = 30
    head_h = 64
    footer_h = 70
    panel_hs = [head_h + (len(lines) * line_h if lines else line_h) + 2 * panel_pad for _, lines in sections]
    gap = 18
    H = header_h + sum(panel_hs) + gap * (len(sections) - 1) + footer_h + PAD

    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)

    # header
    d.ellipse([PAD, 44, PAD + 44, 88], fill=ACCENT)
    d.text((PAD + 60, 46), spec.get("title", "HeatMind release card"), font=f_title, fill=TXT)
    if spec.get("subtitle"):
        d.text((PAD + 62, 100), spec["subtitle"], font=f_sub, fill=MUTE)

    y = header_h
    for (p, lines), ph in zip(sections, panel_hs):
        accent = p.get("accent", ACCENT)
        d.rounded_rectangle([PAD, y, W - PAD, y + ph], radius=14, fill=PANEL, outline=PANEL_EDGE, width=2)
        d.text((PAD + panel_pad, y + 14), p["name"], font=f_name, fill=TXT)
        vtxt = p["version"] + (f'  (changes since {p["since"]})' if p.get("since") else "")
        vw = d.textlength(vtxt, font=f_ver)
        d.rounded_rectangle([W - PAD - panel_pad - vw - 24, y + 12, W - PAD - panel_pad, y + 52],
                            radius=10, fill=accent)
        d.text((W - PAD - panel_pad - vw - 12, y + 16), vtxt, font=f_ver, fill="#1C2630")
        yy = y + head_h
        if not lines:
            d.text((PAD + panel_pad, yy), "no changes", font=f_item, fill=MUTE)
            yy += line_h
        for kind, ln in lines:
            col = GOOD if kind == "hl" else TXT
            if kind == "it":
                col = MUTE
            d.text((PAD + panel_pad, yy), ln, font=f_item, fill=col)
            yy += line_h
        y += ph + gap

    if spec.get("footer"):
        d.line([PAD, H - footer_h + 8, W - PAD, H - footer_h + 8], fill=PANEL_EDGE, width=2)
        d.text((PAD, H - footer_h + 20), spec["footer"], font=f_foot, fill=MUTE)

    img.save(out)
    print(f"wrote {out} ({W}x{H})")


if __name__ == "__main__":
    spec = json.load(open(sys.argv[1], encoding="utf-8"))
    render(spec, sys.argv[2])
