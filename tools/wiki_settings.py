"""Write docs/wiki/Settings.md: every form field of HeatMind with its explanation, taken from the
texts of the forms themselves (strings.json), so the wiki can never lag behind the integration.

    python3 tools/wiki_settings.py           write the page
    python3 tools/wiki_settings.py --check   fail when the page is out of date (tests/test_docs.py)
"""
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PKG = os.path.join(ROOT, "custom_components", "mpc_heating")
PAGE = os.path.join(ROOT, "docs", "wiki", "Settings.md")

# the forms in the order of the Configure menu: (step, where to find it)
FORMS = [("room", "Rooms → Add room / Edit room"), ("house", "The building"), ("heating", "Heating and hot water"),
         ("heating_details", "Heating and hot water → the heat source"), ("energy", "Energy"),
         ("weather", "Weather and ventilation"), ("presence", "Presence"), ("backup", "Power failure and storm"),
         ("dev_fan", "Devices → Fan / ventilation"), ("dev_blinds", "Devices → Blinds"),
         ("dev_cooling", "Devices → Cooling"), ("dev_boiler", "Devices → Boiler (DHW)"),
         ("dev_battery", "Devices → Home battery"), ("dev_ev", "Devices → Electric car"),
         ("dev_price_model", "Devices → Price model"), ("extras", "Devices → Raw JSON (all settings)"),
         ("control", "Control settings"), ("outlook", "7-day outlook")]
CHOICES = {"driver": "battery_driver"}          # fields whose list of choices has another name

INTRO = """# All settings

Every field of the HeatMind forms with its explanation, in English as Home Assistant shows it
(Dutch is there too). Open them with **Settings → Devices & services → HeatMind → Configure**; the
wizard of a new installation shows the first seven. A form only asks what fits your heat source, so you will
not see every field of this page. Empty fields are fine: HeatMind works with what
you have and says on the Health page what would help.

*Generated from the form texts by `tools/wiki_settings.py`; do not edit this page by hand.* The keys
behind the fields are in the [Configuration reference](Configuration-reference.md), the switches and
sliders for daily use under [Entities](Entities.md).
"""


def _cell(text):
    return str(text).replace("|", "\\|").replace("\n", " ").strip()


def _table(form, selectors):
    rows = ["| Setting | Explanation |", "|---|---|"]
    for key, label in form.get("data", {}).items():
        text = form.get("data_description", {}).get(key, "")
        options = selectors.get(CHOICES.get(key, key), {}).get("options")
        if options:
            text += " *Choices: " + "; ".join(options.values()) + ".*"
        rows.append(f"| {_cell(label)} | {_cell(text)} |")
    return rows


def page():
    with open(os.path.join(PKG, "strings.json"), encoding="utf-8") as fh:
        strings = json.load(fh)
    steps, out = strings["options"]["step"], [INTRO]
    for step, where in FORMS:
        form = steps[step]
        out += [f"## {where}", ""]
        # the parts of a description with a value filled in by the form say nothing here
        text = [p for p in form.get("description", "").split("\n\n") if p and "{" not in p]
        if text:
            out += ["\n\n".join(text), ""]
        if form.get("data"):
            out += _table(form, strings["selector"]) + [""]
        for section in form.get("sections", {}).values():
            out += [f"**{section['name']}**", ""] + _table(section, strings["selector"]) + [""]
    text = "\n".join(out).rstrip("\n") + "\n"
    return text.replace("{example}", '`{"fan": {"entity": "fan.ventilation"}}`')


def missing_forms():
    """Forms with fields that this page leaves out on purpose or by accident."""
    with open(os.path.join(PKG, "strings.json"), encoding="utf-8") as fh:
        steps = json.load(fh)["options"]["step"]
    choose = {"edit_room", "remove_room", "scan_house", "companions"}      # pick something from a list, no settings
    return {k for k, v in steps.items() if v.get("data") or v.get("sections")} - {s for s, _ in FORMS} - choose


if __name__ == "__main__":
    if "--check" in sys.argv:
        with open(PAGE, encoding="utf-8") as fh:
            sys.exit(0 if fh.read() == page() else "docs/wiki/Settings.md is out of date: run python3 tools/wiki_settings.py")
    with open(PAGE, "w", encoding="utf-8") as fh:
        fh.write(page())
    print(f"{PAGE}: {page().count(chr(10))} lines")
