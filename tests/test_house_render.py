"""Offline test of the house render module: generates the section SVG and the
interactive overview for the example houses and checks structure and content.
Run from anywhere: python3 tests/test_house_render.py  (or via pytest).
"""
import json
import os
import sys
import xml.dom.minidom

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
MOD = os.path.join(ROOT, "house_render")
sys.path.insert(0, MOD)

from house_render import mini_yaml                    # noqa: E402
from house_render_v2 import doorsnede, sankey_data, SLOTS, ZONES    # noqa: E402
import build_overview                                 # noqa: E402


def _lees(name):
    with open(os.path.join(MOD, name), encoding="utf-8") as f:
        return f.read()


def _cromwijk():
    """The Cromwijk house sits at the package root (huis_cromwijk.yaml / huis_voorbeeld.yaml)."""
    for naam in ("huis_cromwijk.yaml", "huis_voorbeeld.yaml"):
        pad = os.path.join(ROOT, naam)
        if os.path.exists(pad):
            return pad
    raise FileNotFoundError("huis_cromwijk.yaml not found in the package root")


SNAP = json.loads(_lees("snapshot_example.json"))
INST = mini_yaml(_lees("installation_example.yaml"))
HUIS = mini_yaml(_lees(_cromwijk()))
APART = mini_yaml(_lees("house_apartment.yaml"))
INST_APART = mini_yaml(_lees("installation_apartment.yaml"))


def test_section_is_valid_svg_with_english_ui():
    svg = doorsnede(HUIS, INST, SNAP)
    xml.dom.minidom.parseString(svg)                      # geldige XML
    for tekst in ('id="section"', "House overview", "outside", "heat pump (garden)",
                  "into mass", "roof  Rc 3.0", "floor  Rc ~1.2", "walls  Rc ~1.3",
                  "sensor.hf_total_gains", "sensor.average_house_co2",
                  "DHW tank", "buffer tank", "manifold", "extract ventilation",
                  "supply via infiltration", "heat loss (measured, hf-*)",
                  "pill = click for details in Home Assistant"):
        assert tekst in svg, "missing in SVG: " + tekst
    # live tekstwaarden zijn zelf klikbaar (native HA-popup)
    for klik in ('class="klik" data-entity="sensor.garden_temperature"',
                 'class="klik" data-entity="sensor.hf_roof"',
                 'class="klik" data-entity="sensor.ventilation_rate"',
                 'class="klik" data-entity="sensor.hf_walls"',
                 "text.klik:hover"):
        assert klik in svg, "missing clickable value in SVG: " + klik
    # NL-teksten horen niet meer in de interface
    for oud in ("Huisoverzicht", "boilervat", "buffervat", "zonder regeling",
                "afzuigventilatie", "inlaat via infiltratie"):
        assert oud not in svg, "Dutch text left in SVG: " + oud
    return svg


def test_section_variants_render():
    for huis, inst, naam in ((APART, INST_APART, "apartment"),
                             (HUIS, INST, "cromwijk-balans")):
        inst2 = dict(inst)
        if naam == "cromwijk-balans":                     # variant: balanced ventilation
            inst2["ventilatie"] = "gebalanceerd"
            inst2["keukenafzuig"] = "centraal"
        svg = doorsnede(huis, inst2, SNAP)
        xml.dom.minidom.parseString(svg)
        assert 'id="section"' in svg


def test_live_slots_registered():
    svg = doorsnede(HUIS, INST, SNAP)
    assert SLOTS, "no live slots registered"
    assert ZONES.get("living", {}).get("t"), "living room not registered in ZONES"
    for i in range(len(SLOTS)):
        assert f'data-slot="{i}"' in svg, f"slot {i} missing in SVG"
    # kern-entiteiten die de live-engine vult (in de slot-tabel, niet in de SVG zelf)
    alle = {sl.get("e") for sl in SLOTS if sl.get("e")} |            {d for sl in SLOTS if sl.get("m") for d, _, _ in sl["m"]}
    for ent in ("sensor.hf_loss_living", "sensor.hf_total_gains", "sensor.hf_roof",
                "sensor.hf_ventilation", "sensor.hf_to_dhw",
                "sensor.tuya_heat_pump_local_d0xizu_water_tank_temperature",
                "sensor.tuya_heat_pump_local_d0xizu_machine_power"):
        assert ent in alle, "missing entity in slot table: " + ent
    # radiatorglow met klep-entity
    assert 'data-rad="switch' in svg, "radiator valve not wired to data-rad"
    return svg


def test_sankey_categories_match_heat_flows():
    d = sankey_data(SNAP)
    namen = {b[0] for b in d["bronnen"]} | {t[0] for t in d["takken"]}
    for naam in ("Heat pump", "Internal electricity", "Sun through windows", "Persons",
                 "Thermal mass (discharge)",
                 "Windows & doors", "Ventilation", "Roof", "Floor / crawl space",
                 "Infiltration", "Roof windows", "Walls"):
        assert naam in namen, "missing sankey category: " + naam
    # opslag < 0 => massa als bron (ontlading), niet als tak
    assert not any(t[0].startswith("Thermal mass") for t in d["takken"])
    assert abs(d["tapwater"] - SNAP["hf"]["dhw"]) < 0.01
    return d


def test_overview_html_builds():
    svg = doorsnede(HUIS, INST, SNAP)
    html = build_overview.build_html(svg, SNAP, sankey_data(SNAP),
                                     ha_url=INST.get("ha_url", ""),
                                     slots=SLOTS, zones=ZONES)
    for tekst in ("House overview", ">Sankey<", ">Ground floor<",
                  ">Attic<", ">Upper floor<", "Thermal mass", "Windows & doors",
                  "sensor.hf_loss_living",
                  '<div id="ctl"></div>', "huis_bediening.js",
                  ">Info<", 'data-vb="14 58 356 340"',
                  "const SLOTD =", "const ZONES =", "setInterval(liveUpdate, 2000)",
                  "hass-more-info",
                  "getHass", '"ent":', "sensor.hf_gain_heating",
                  "sensor.garden_temperature", "input_number.solar_radiation",
                  'id="knop-sankey"', 'id="sankop"', "scrollTo", "scrollIntoView",
                  "pasKaartHoogte", "tekenSankey();"):
        assert tekst in html, "missing in HTML: " + tekst
    assert ">Section<" not in html, "old Section tab still present"
    assert 'id="sankeywrap" class="verberg"' not in html, "sankey must be visible below the section"
    # snapshot is embedded as JSON
    assert '"gain_heating": 1792.7' in html


def test_mobile_fixes():
    svg = doorsnede(HUIS, INST, SNAP)
    html = build_overview.build_html(svg, SNAP, sankey_data(SNAP),
                                     ha_url=INST.get("ha_url", ""),
                                     slots=SLOTS, zones=ZONES)
    # doorsnede en sankey passen op de telefoon op de breedte (geen fixed-width-crop in het mobiele blok)
    assert "#secwrap>svg{width:100%;min-width:0;height:auto;max-height:none}" in html
    assert "#sankeywrap>svg{width:100%;min-width:0;height:auto;max-height:none}" in html
    mobiel = html.split("@media (max-width:700px)", 1)[1][:600]
    assert "width:1100px" not in mobiel and "width:760px" not in mobiel, "old fixed-width mobile crop still present"
    # geen automatische zoom naar de begane grond meer op mobiel (overzicht past nu op de breedte)
    assert "on mobile start at the ground floor" not in html
    # verticale sankey: linten lopen door een eigen corridor, oude kruisende linten weg
    assert "corridor" in html, "vertical sankey corridor missing"
    assert "lintV" not in html, "old crossing ribbons still present"
    # kaarthoogte wordt ook op de telefoon begrensd op het zichtbare scherm
    assert "bars + f.clientWidth * ratio, avail" in html, "phone height cap missing"


def run():
    test_section_is_valid_svg_with_english_ui()
    test_section_variants_render()
    test_live_slots_registered()
    test_sankey_categories_match_heat_flows()
    test_overview_html_builds()
    test_mobile_fixes()
    print("house_render tests OK")


if __name__ == "__main__":
    run()
