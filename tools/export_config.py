#!/usr/bin/env python3
"""Export the built-in DEFAULTS of the MPC modules as an apps.yaml block.

Use this BEFORE updating to a code version whose DEFAULTS changed (for example after
the public demo defaults landed): run it against the OLD module files, paste the
output into your own apps.yaml, and your installation keeps its own configuration
instead of inheriting the demo defaults.

Usage:
    python3 tools/export_config.py                          # current modules next to the repo root
    python3 tools/export_config.py --engine /tmp/old_mpc_engine.py --price /tmp/old_mpc_price.py

Output: a ready-to-paste apps.yaml fragment with the mpc_engine block (incl. zones,
fan, blinds, cooling) plus the price_model and boiler blocks. stdlib + PyYAML only.
"""
import argparse
import ast
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def extract(path, name):
    """The literal dict assigned to ``name`` at module level of ``path``."""
    tree = ast.parse(open(path, encoding="utf-8").read())
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == name for t in node.targets):
            return ast.literal_eval(node.value)
    raise SystemExit(f"FOUT: geen {name} = {...} gevonden in {path}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--engine", default=os.path.join(ROOT, "mpc_engine.py"), help="pad naar mpc_engine.py")
    ap.add_argument("--price", default=os.path.join(ROOT, "mpc_price.py"), help="pad naar mpc_price.py")
    args = ap.parse_args()

    import yaml
    engine = extract(args.engine, "DEFAULTS")
    price = extract(args.price, "PRICE_DEFAULTS")
    boiler = extract(args.price, "DHW_DEFAULTS")
    out = {"mpc_engine": engine, "price_model": price, "boiler": boiler}
    # keep mpc_engine first and readable; nested blocks stay inside it
    print("# Gegenereerd door tools/export_config.py — plak dit in je apps.yaml (bovenop of i.p.v. het mpc_engine-blok).")
    print("# house_file: huis.yaml laat je zones/rooms uit je eigen huis.yaml komen; vul hier evt. zones in als fallback.")
    sys.stdout.write(yaml.safe_dump(out, sort_keys=False, allow_unicode=True, default_flow_style=False, width=120))


if __name__ == "__main__":
    main()
