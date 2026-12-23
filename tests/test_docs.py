"""The documentation keeps up with the code: every version in the changelog, every setting and action
in the wiki, and no broken links. (Entities: tests/ha/test_texts.py, against a real Home Assistant.)

Run:  python3 tests/test_docs.py
"""
import glob
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PKG = os.path.join(ROOT, "custom_components", "mpc_heating")
WIKI = os.path.join(ROOT, "docs", "wiki")
sys.path.insert(0, os.path.join(ROOT, "tools"))
import wiki_settings  # noqa: E402


def _read(*path):
    with open(os.path.join(ROOT, *path), encoding="utf-8") as fh:
        return fh.read()


def _strings():
    return json.loads(_read("custom_components", "mpc_heating", "strings.json"))


def test_changelog_has_every_version():
    major, minor, patch = (int(x) for x in json.loads(_read("custom_components", "mpc_heating", "manifest.json"))["version"].split("."))
    log = _read("CHANGELOG.md")
    heads = [int(m) for m in re.findall(rf"^## v{major}\.(\d+)\b", log, re.M)]
    assert heads[0] == minor, f"CHANGELOG.md starts with v{major}.{heads[0]}, the manifest says v{major}.{minor}"
    gaps = [f"v{major}.{m}" for m in range(31, minor) if m not in heads]
    assert not gaps, f"CHANGELOG.md has no section for {gaps}"
    if patch:
        section = log[log.index(f"## v{major}.{minor}"):].split("\n## ")[0]
        assert f"v{major}.{minor}.{patch}" in section, f"CHANGELOG.md does not say what v{major}.{minor}.{patch} fixes"


def test_every_setting_is_in_the_wiki():
    assert not wiki_settings.missing_forms(), f"forms without a place on the settings page: {wiki_settings.missing_forms()}"
    assert _read("docs", "wiki", "Settings.md") == wiki_settings.page(), "run python3 tools/wiki_settings.py"


def test_every_action_is_in_the_wiki():
    page = _read("docs", "wiki", "Actions.md")
    rows = {m.group(1): m.group(0) for m in re.finditer(r"^\| `mpc_heating\.(\w+)` \|.*$", page, re.M)}
    services = _strings()["services"]
    assert set(rows) == set(services), set(rows) ^ set(services)
    for name, service in services.items():
        missing = [f for f in service.get("fields", {}) if f != "entry_id" and f"`{f}`" not in rows[name]]
        assert not missing, f"Actions.md, {name}: fields {missing}"
    assert "`entry_id`" in page


def _anchor(heading):
    """The anchor GitHub gives a heading."""
    return re.sub(r"[^\w\- ]", "", heading.strip().lower()).replace(" ", "-")


def test_wiki_links_work():
    pages = {os.path.basename(p): _read(os.path.relpath(p, ROOT)) for p in glob.glob(os.path.join(WIKI, "*.md"))}
    anchors = {p: {_anchor(h) for h in re.findall(r"^#+ (.*)$", text, re.M)} for p, text in pages.items()}
    bad = []
    for page, text in pages.items():
        for target in re.findall(r"\]\(([^)\s]+)\)", text):
            if target.startswith(("http://", "https://")):
                inside = re.match(r"https://raw\.githubusercontent\.com/Kwabratseur/HeatMind/release/(.+)", target)
                if inside and not os.path.exists(os.path.join(ROOT, inside.group(1))):
                    bad.append((page, target))
                continue
            name, _, anchor = target.partition("#")
            if name and name not in pages and not os.path.exists(os.path.join(WIKI, name)):
                bad.append((page, target))
            elif anchor and anchor not in anchors.get(name or page, ()):
                bad.append((page, target))
    assert not bad, f"broken links: {bad}"
    lost = [p for p in pages if p not in ("_Sidebar.md", "Home.md") and f"({p})" not in pages["_Sidebar.md"]]
    assert not lost, f"pages without a link in the sidebar: {lost}"


def test_the_quality_list_names_files_that_exist():
    text = _read("custom_components", "mpc_heating", "quality_scale.yaml")
    gone = [f for f in re.findall(r"\b((?:tests|tools)/[\w/]+\.py)", text) if not os.path.exists(os.path.join(ROOT, f))]
    assert not gone, gone


if __name__ == "__main__":
    for name, fn in sorted({k: v for k, v in globals().items() if k.startswith("test_")}.items()):
        fn()
        print(f"  ok {name}")
