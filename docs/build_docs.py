"""Build docs/index.html: one self-contained page with the explanation, the flowcharts and the API reference.

Usage (from the mpc folder):
    python3 docs/build_docs.py              # uses the SVGs in docs/flowcharts
    python3 docs/build_docs.py --render     # first renders docs/flowcharts/*.mmd with mmdc (Mermaid CLI)

Everything in the API reference and the configuration reference is read from the code itself (ast), so it
stays in step with the modules: module, class and function docstrings, signatures, the DEFAULTS of the
engine with their comments, the defaults of the mixins, the sensors the engine publishes and the
mpc_command event. The explanatory chapters are written in sections.py next to this file."""
import ast
import html
import io
import os
import re
import subprocess
import sys
import tokenize
from datetime import date

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from sections import CHAPTERS, MODULE_ORDER  # noqa: E402

esc = html.escape


# ------------------------------------------------------------------------------------------------ helpers
def render_flowcharts():
    """Render every docs/flowcharts/*.mmd to SVG with the shared theme (needs mmdc on the PATH)."""
    fc = os.path.join(HERE, "flowcharts")
    for f in sorted(os.listdir(fc)):
        if f.endswith(".mmd"):
            src = os.path.join(fc, f)
            subprocess.run(["mmdc", "-i", src, "-o", src[:-4] + ".svg", "-c", os.path.join(fc, "_config.json"),
                            "-b", "transparent", "-q"], check=True)


def svg(name):
    """Inline SVG of a flowchart, with its XML prolog removed and a unique id prefix (several on one page)."""
    p = os.path.join(HERE, "flowcharts", name + ".svg")
    if not os.path.exists(p):
        return f'<p class="missing">Flowchart {esc(name)} ontbreekt: draai build_docs.py --render.</p>'
    s = open(p, encoding="utf-8").read()
    s = re.sub(r"<\?xml[^>]*>", "", s)
    s = s.replace('id="my-svg"', f'id="fc-{name}"').replace("#my-svg", f"#fc-{name}")
    return f'<figure class="fc"><div class="fcscroll">{s}</div></figure>'


def inline(text):
    """Docstring text to HTML: escaped, ``code`` and :func:`x` / :meth:`x` as code."""
    t = esc(text)
    t = re.sub(r"``(.+?)``", r"<code>\1</code>", t)
    t = re.sub(r":(?:func|meth|class):`~?([^`]+)`", r"<code>\1</code>", t)
    return t


def docstring_html(doc):
    """Render a Google-style docstring: paragraphs, Args / Returns / Raises as definition lists,
    and indented or numbered blocks as preformatted text."""
    if not doc:
        return '<p class="nodoc">Geen docstring.</p>'
    lines = doc.expandtabs().split("\n")
    out, para, i = [], [], 0

    def flush():
        if para:
            structured = sum(1 for x in para if re.match(r"^\s*[\w\[\]()_ ,.*'-]{1,24}:\s", x) or "  " in x.strip()
                             or re.search(r"[=·]\s*[\w(]", x) and len(para) > 1) >= 2
            if structured:
                out.append("<pre>" + esc("\n".join(para)) + "</pre>")
            else:
                out.append("<p>" + inline(" ".join(x.strip() for x in para)) + "</p>")
            para.clear()

    while i < len(lines):
        ln = lines[i]
        head = ln.strip()
        if head in ("Args:", "Arguments:", "Returns:", "Raises:", "Yields:", "Attributes:"):
            flush()
            label = {"Args:": "Parameters", "Arguments:": "Parameters", "Returns:": "Geeft terug",
                     "Raises:": "Fouten", "Yields:": "Levert", "Attributes:": "Attributen"}[head]
            i += 1
            items = []
            while i < len(lines) and (lines[i].startswith("    ") or not lines[i].strip()):
                if not lines[i].strip():
                    i += 1
                    if i < len(lines) and not lines[i].startswith("    "):
                        break
                    continue
                body = lines[i].strip()
                if head in ("Args:", "Arguments:", "Attributes:") and re.match(r"^[\w*]+(\s*\([^)]*\))?:", body) and not lines[i].startswith("        "):
                    name, rest = body.split(":", 1)
                    items.append([name.strip(), rest.strip()])
                elif items:
                    items[-1][1] += " " + body
                else:
                    items.append(["", body])
                i += 1
            dl = "".join(f"<dt>{esc(n)}</dt><dd>{inline(d)}</dd>" if n else f"<dd class='full'>{inline(d)}</dd>"
                         for n, d in items)
            out.append(f'<div class="sect"><h5>{label}</h5><dl>{dl}</dl></div>')
            continue
        if not head:
            flush()
            i += 1
            continue
        if ln.startswith("    ") or re.match(r"^\s*(\d+\.|-)\s", ln):
            flush()
            block = []
            while i < len(lines) and lines[i].strip() and (lines[i].startswith("    ") or re.match(r"^\s*(\d+\.|-)\s", lines[i]) or block):
                if not (lines[i].startswith("    ") or re.match(r"^\s*(\d+\.|-)\s", lines[i])) and block and not lines[i].startswith(" "):
                    break
                block.append(lines[i])
                i += 1
            out.append("<pre>" + esc("\n".join(block)) + "</pre>")
            continue
        para.append(ln)
        i += 1
    flush()
    return "\n".join(out)


def signature(node):
    """Readable signature of a function node."""
    a = ast.unparse(node.args)
    ret = f" -> {ast.unparse(node.returns)}" if node.returns else ""
    return f"{node.name}({a}){ret}"


def comments_by_line(src):
    """Trailing comment text per line number of a source file."""
    out = {}
    for tok in tokenize.generate_tokens(io.StringIO(src).readline):
        if tok.type == tokenize.COMMENT:
            out[tok.start[0]] = tok.string.lstrip("#").strip()
    return out


def dict_reference(path, varname):
    """Keys of a module-level dict literal with their value and comment (same line or the line above)."""
    src = open(path, encoding="utf-8").read()
    tree = ast.parse(src)
    com = comments_by_line(src)
    rows = []
    for n in tree.body:
        if isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == varname for t in n.targets) \
                and isinstance(n.value, ast.Dict):
            for k, v in zip(n.value.keys, n.value.values):
                key = ast.literal_eval(k)
                val = ast.get_source_segment(src, v)
                if len(val) > 90:
                    val = val[:87] + "…"
                lines = src.splitlines()
                c = com.get(k.lineno) or (com.get(v.end_lineno) if v.end_lineno != k.lineno else None)
                if not c:
                    block, ln = [], k.lineno - 1
                    while ln >= 1 and lines[ln - 1].strip().startswith("#"):
                        block.insert(0, lines[ln - 1].strip().lstrip("#").strip())
                        ln -= 1
                    c = " ".join(block)
                rows.append((key, val, c or ""))
    return rows


def published_entities():
    """Sensors the engine publishes (from the set_state calls) with their friendly name."""
    seen = {}
    for f in sorted(os.listdir(ROOT)):
        if not f.endswith(".py"):
            continue
        src = open(os.path.join(ROOT, f), encoding="utf-8").read()
        for m in re.finditer(r'set_state\(\s*f?"(sensor\.[a-z0-9_{}\[\]\'"]+)"', src):
            ent = m.group(1).replace("{zone['id']}", "<zone>").replace("{key}", "<key>")
            near = src[m.end(): m.end() + 400]
            fn = re.search(r'"friendly_name":\s*f?"([^"]+)"', near)
            name = fn.group(1) if fn else ""
            name = name.replace("{zone['name']}", "<zone>").replace("{name}", "<naam>")
            name = re.sub(r"\{[^}]+\}", "…", name)
            seen.setdefault(ent, (name, f))
    return sorted(seen.items())


def api_reference():
    """HTML of the API reference: every module, class, method and function with its docstring."""
    parts, toc = [], []
    files = [f for f in MODULE_ORDER if os.path.exists(os.path.join(ROOT, f))]
    for f in files:
        src = open(os.path.join(ROOT, f), encoding="utf-8").read()
        tree = ast.parse(src)
        mid = "api-" + f[:-3]
        toc.append((mid, f))
        parts.append(f'<section class="mod" id="{mid}"><h3><code>{esc(f)}</code></h3>'
                     f'<div class="moddoc">{docstring_html(ast.get_docstring(tree))}</div>')
        for n in tree.body:
            if isinstance(n, ast.ClassDef):
                bases = ", ".join(ast.unparse(b) for b in n.bases)
                parts.append(f'<div class="cls" id="{mid}-{n.name}"><h4><span class="kw">class</span> '
                             f'<code>{esc(n.name)}</code>{f"<small>({esc(bases)})</small>" if bases else ""}</h4>'
                             f'{docstring_html(ast.get_docstring(n))}')
                for m in n.body:
                    if isinstance(m, ast.FunctionDef):
                        parts.append(func_html(m, mid + "-" + n.name, method=True))
                parts.append("</div>")
            elif isinstance(n, ast.FunctionDef):
                parts.append(func_html(n, mid))
        parts.append("</section>")
    return "\n".join(parts), toc


def func_html(n, prefix, method=False):
    """One function or method in the API reference (nested helpers listed underneath)."""
    priv = n.name.startswith("_") and not n.name.startswith("__")
    nested = [c for c in ast.walk(n) if isinstance(c, ast.FunctionDef) and c is not n]
    sub = ""
    if nested:
        sub = '<details class="nested"><summary>Hulpfuncties binnen deze functie</summary>' + "".join(
            f'<div class="fn inner"><div class="sig"><code>{esc(signature(c))}</code></div>{docstring_html(ast.get_docstring(c))}</div>'
            for c in nested) + "</details>"
    deco = "".join(f'<span class="deco">@{esc(ast.unparse(d))}</span> ' for d in n.decorator_list)
    return (f'<div class="fn{" priv" if priv else ""}" id="{prefix}-{n.name}"><div class="sig">{deco}<code>{esc(signature(n))}</code></div>'
            f'{docstring_html(ast.get_docstring(n))}{sub}</div>')


def coverage():
    """(documented, total) over all modules, functions and classes."""
    tot = doc = 0
    for f in os.listdir(ROOT):
        if f.endswith(".py"):
            t = ast.parse(open(os.path.join(ROOT, f), encoding="utf-8").read())
            nodes = [t] + [n for n in ast.walk(t) if isinstance(n, (ast.FunctionDef, ast.ClassDef))]
            tot += len(nodes)
            doc += sum(1 for n in nodes if ast.get_docstring(n))
    return doc, tot


# ------------------------------------------------------------------------------------------------ page
CSS = """
:root { --bg:#1C2630; --panel:#22303B; --line:#33434F; --grid:#2B3944; --mute:#8FA5B4; --txt:#EAF0F4;
        --plan:#FF8A3D; --pred:#B79CE0; --green:#8CCB9B; --sp:#CFAE57; --water:#4FB3D9; }
* { box-sizing: border-box; }
html { scroll-behavior: smooth; scroll-padding-top: 12px; }
body { margin:0; background:var(--bg); color:var(--txt); font:14px/1.55 Verdana, "DejaVu Sans", sans-serif; }
a { color: var(--water); }
code, pre { font-family: "DejaVu Sans Mono", Menlo, Consolas, monospace; font-size: 12.5px; }
code { background:#2C3B47; padding:1px 5px; border-radius:4px; }
pre { background:#16202a; border:1px solid var(--line); border-radius:6px; padding:10px 12px; overflow-x:auto; white-space:pre; }
.layout { display:grid; grid-template-columns: 250px minmax(0, 1fr); max-width: 1320px; margin: 0 auto; }
nav { position: sticky; top: 0; align-self: start; height: 100vh; overflow-y: auto; padding: 22px 14px 30px 18px; border-right: 1px solid var(--line); font-size: 13px; }
nav h1 { font-size: 16px; margin: 0 0 4px; }
nav p { color: var(--mute); font-size: 12px; margin: 0 0 14px; }
nav a { display:block; color: var(--txt); text-decoration:none; padding: 3px 0; }
nav a:hover { color: var(--plan); }
nav .sub a { padding-left: 12px; color: var(--mute); font-size: 12.5px; }
nav .grp { margin-top: 14px; color: var(--mute); font-size: 11.5px; }
main { padding: 22px 30px 60px; min-width: 0; }
main > section { max-width: 980px; }
h2 { font-size: 20px; margin: 42px 0 8px; padding-top: 4px; border-top: 1px solid var(--line); padding-top: 18px; }
h2:first-child { margin-top: 0; border-top: 0; padding-top: 0; }
h3 { font-size: 15.5px; margin: 26px 0 6px; }
p, li { max-width: 78ch; }
.lead { font-size: 15px; color: #d6e0e7; }
.fc { margin: 14px 0 18px; background: var(--panel); border-radius: 8px; padding: 12px; }
.fcscroll { overflow-x: auto; }
.fc svg { display:block; max-width: 100%; height: auto; margin: 0 auto; }
.fc.wide svg { min-width: 760px; }
figcaption { color: var(--mute); font-size: 12px; margin-top: 6px; }
table { border-collapse: collapse; width: 100%; font-size: 12.5px; margin: 8px 0 16px; }
th { text-align:left; color: var(--mute); font-weight: 400; border-bottom: 1px solid var(--line); padding: 6px 8px; }
td { border-bottom: 1px solid var(--grid); padding: 6px 8px; vertical-align: top; }
td code { white-space: normal; word-break: break-word; }
.cfg td:first-child code { white-space: nowrap; word-break: normal; } .cfg td:nth-child(2) { max-width: 260px; }
.tblwrap { overflow-x: auto; }
.note { color: var(--mute); font-size: 12.5px; }
.mod { margin-top: 26px; }
.mod > h3 { font-size: 17px; border-bottom: 1px solid var(--line); padding-bottom: 6px; }
.moddoc { background: var(--panel); border-radius: 8px; padding: 6px 14px; margin-bottom: 10px; }
.cls { border-left: 3px solid var(--plan); padding-left: 14px; margin: 18px 0; }
.cls h4 { margin: 4px 0; font-size: 15px; } .cls h4 small { color: var(--mute); font-weight: 400; margin-left: 6px; font-size: 12px; }
.kw { color: var(--plan); font-weight: 400; font-size: 13px; }
.fn { border-top: 1px solid var(--grid); padding: 10px 0 4px; }
.fn .sig code { background: none; padding: 0; color: #f3c9a8; font-size: 13px; white-space: pre-wrap; word-break: break-word; }
.fn.priv .sig code { color: #c8b9e6; }
.fn p { margin: 4px 0; }
.deco { color: var(--mute); font-family: monospace; font-size: 12px; }
.sect h5 { margin: 8px 0 2px; color: var(--mute); font-weight: 400; font-size: 12px; }
.sect dl { display: grid; grid-template-columns: minmax(90px, max-content) 1fr; gap: 2px 14px; margin: 0; }
.sect dt { font-family: monospace; font-size: 12.5px; color: var(--green); }
.sect dd { margin: 0; } .sect dd.full { grid-column: 1 / -1; }
.nodoc { color: var(--sp); }
details.nested { margin: 4px 0 6px; } details.nested summary { color: var(--mute); font-size: 12.5px; cursor: pointer; }
.fn.inner { margin-left: 14px; }
.kpi { display:flex; flex-wrap: wrap; gap: 10px; margin: 10px 0 0; }
.kpi div { background: var(--panel); border-radius: 8px; padding: 8px 12px; } .kpi b { display:block; font-size: 17px; }
.kpi span { color: var(--mute); font-size: 12px; }
.menu { display:none; }
@media (max-width: 860px) {
  .layout { grid-template-columns: 1fr; }
  nav { position: static; height: auto; border-right: 0; border-bottom: 1px solid var(--line); padding: 14px 16px; }
  nav .toc { display: none; } nav.open .toc { display: block; }
  .menu { display:inline-block; margin-top: 6px; background: none; border: 1px solid var(--line); color: var(--txt); border-radius: 14px; padding: 4px 12px; font: inherit; font-size: 12.5px; }
  main { padding: 16px 16px 50px; }
  .sect dl { grid-template-columns: 1fr; } .sect dt { margin-top: 4px; }
}
@media print { nav { display:none; } .layout { display:block; } .fc { break-inside: avoid; } }
"""


def build():
    """Assemble docs/index.html."""
    api, api_toc = api_reference()
    doc, tot = coverage()
    ctx = {"svg": svg, "esc": esc, "dict_reference": dict_reference, "ROOT": ROOT,
           "published": published_entities, "coverage": (doc, tot)}
    body, toc = [], []
    for cid, title, fn in CHAPTERS:
        body.append(f'<section id="{cid}"><h2>{esc(title)}</h2>{fn(ctx)}</section>')
        toc.append((cid, title))
    body.append(f'<section id="api"><h2>API-referentie</h2><p class="note">Uit de code gelezen: docstrings in Google-stijl '
                f'(Engels, zoals de code). Paars = interne hulpfunctie. {doc} van {tot} modules, klassen en functies '
                f'gedocumenteerd.</p>{api}</section>')
    nav = "".join(f'<a href="#{i}">{esc(t)}</a>' for i, t in toc)
    nav += '<div class="grp">API-referentie</div><div class="sub">' + "".join(
        f'<a href="#{i}"><code>{esc(f)}</code></a>' for i, f in api_toc) + "</div>"
    page = f"""<!doctype html><html lang="nl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>MPC verwarming – documentatie</title>
<style>{CSS}</style></head><body><div class="layout">
<nav id="nav"><h1>MPC verwarming</h1><p>Documentatie · {date.today().isoformat()}</p>
<button class="menu" onclick="document.getElementById('nav').classList.toggle('open')">Inhoud</button>
<div class="toc">{nav}</div></nav>
<main>{''.join(body)}</main></div></body></html>"""
    out = os.path.join(HERE, "index.html")
    with open(out, "w", encoding="utf-8") as f:
        f.write(page)
    return out, len(page), doc, tot


if __name__ == "__main__":
    if "--render" in sys.argv:
        render_flowcharts()
    path, size, doc, tot = build()
    print(f"{path}: {size / 1024:.0f} kB, docstrings {doc}/{tot}")
