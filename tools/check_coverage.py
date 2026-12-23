"""Fail when a module of the integration has less test coverage than asked.

    python3 -m coverage json -o coverage.json && python3 tools/check_coverage.py coverage.json 95
"""
import json
import sys

path, least = sys.argv[1], float(sys.argv[2])
with open(path, encoding="utf-8") as fh:
    files = json.load(fh)["files"]
if not files:
    sys.exit("no coverage data")
low = {f: v["summary"]["percent_covered"] for f, v in files.items() if v["summary"]["percent_covered"] <= least}
for f, pct in sorted(low.items(), key=lambda kv: kv[1]):
    print(f"{pct:5.1f} %  {f}")
sys.exit(f"{len(low)} of {len(files)} modules at or below {least:g} %" if low else 0)
