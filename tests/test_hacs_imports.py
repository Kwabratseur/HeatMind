"""Guard test: every custom_components/mpc_heating module must import the names it uses as
decorators (e.g. @callback) — a missing import only surfaces at runtime on the HA host as
'Config flow could not be loaded: Invalid handler specified' (NameError during import).
AST-level, so no Home Assistant needed.

Run:  python3 tests/test_hacs_imports.py
"""
import ast
import os

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.join(os.path.dirname(HERE), "custom_components", "mpc_heating")


def _imported_names(tree):
    names = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            names.update(a.asname or a.name.split(".")[0] for a in n.names)
        elif isinstance(n, ast.ImportFrom):
            names.update(a.asname or a.name for a in n.names)
    return names


def _decorator_names(tree):
    out = set()
    for n in ast.walk(tree):
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            for d in n.decorator_list:
                if isinstance(d, ast.Name):
                    out.add(d.id)
                elif isinstance(d, ast.Attribute):
                    out.add(d.attr)
    return out


def test_decorators_are_imported():
    problems = []
    for fn in sorted(os.listdir(PKG)):
        if not fn.endswith(".py"):
            continue
        path = os.path.join(PKG, fn)
        tree = ast.parse(open(path, encoding="utf-8").read())
        imported = _imported_names(tree)
        for dec in _decorator_names(tree):
            if dec not in imported and dec not in dir(__builtins__):
                problems.append(f"{fn}: @{dec} not imported")
    assert not problems, "missing decorator imports: " + "; ".join(problems)


def test_all_modules_parse():
    for sub in ("", "core"):
        d = os.path.join(PKG, sub) if sub else PKG
        for fn in sorted(os.listdir(d)):
            if fn.endswith(".py"):
                ast.parse(open(os.path.join(d, fn), encoding="utf-8").read())


if __name__ == "__main__":
    for name, f in sorted({k: v for k, v in globals().items() if k.startswith("test_")}.items()):
        f()
        print(f"  ok {name}")
    print("test_hacs_imports: alle tests geslaagd")
