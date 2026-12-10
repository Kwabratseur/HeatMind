"""Every workflow file must parse as YAML - an unquoted colon in a step name
('name: generate (auto: ...)') makes GitHub reject the whole file and every run
dies in 0s with 'workflow file issue'.

Run:  python3 tests/test_hacs_workflows.py   (needs pyyaml)
"""
import glob
import os

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def test_all_workflow_files_parse():
    files = sorted(glob.glob(os.path.join(ROOT, ".github", "workflows", "*.yml")))
    assert files, "no workflow files found"
    bad = []
    for f in files:
        try:
            yaml.safe_load(open(f, encoding="utf-8"))
        except yaml.YAMLError as e:
            bad.append(f"{os.path.basename(f)}: {str(e).splitlines()[0]}")
    assert not bad, "invalid workflow YAML: " + "; ".join(bad)


if __name__ == "__main__":
    test_all_workflow_files_parse()
    print("OK")
