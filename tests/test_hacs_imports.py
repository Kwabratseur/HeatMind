"""Guard test: every custom_components/mpc_heating module must import the names it uses as
decorators (e.g. @callback) — a missing import only surfaces at runtime on the HA host as
'Config flow could not be loaded: Invalid handler specified' (NameError during import).
AST-level, so no Home Assistant needed.

Run:  python3 tests/test_hacs_imports.py
"""
import builtins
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
            if dec not in imported and not hasattr(builtins, dec):
                problems.append(f"{fn}: @{dec} not imported")
    assert not problems, "missing decorator imports: " + "; ".join(problems)


def test_all_modules_parse():
    for sub in ("", "house_render"):   # the engine (core/) lives in moprecont
        d = os.path.join(PKG, sub) if sub else PKG
        for fn in sorted(os.listdir(d)):
            if fn.endswith(".py"):
                ast.parse(open(os.path.join(d, fn), encoding="utf-8").read())


def test_menu_options_have_step_handlers():
    """async_show_menu dispatches each menu option to async_step_<option>; a missing
    handler crashes the flow on the host with UnknownStep ('Invalid handler specified'
    style popup). Guard it in CI."""
    problems = []
    for fn in sorted(os.listdir(PKG)):
        if not fn.endswith(".py"):
            continue
        tree = ast.parse(open(os.path.join(PKG, fn), encoding="utf-8").read())
        for cls in [n for n in ast.walk(tree) if isinstance(n, ast.ClassDef)]:
            methods = {n.name for n in cls.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
            for n in ast.walk(cls):
                if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                        and n.func.attr == "async_show_menu"):
                    for kw in n.keywords:
                        if kw.arg == "menu_options" and isinstance(kw.value, (ast.List, ast.Tuple)):
                            for elt in kw.value.elts:
                                if isinstance(elt, ast.Constant):
                                    step = f"async_step_{elt.value}"
                                    if step not in methods:
                                        problems.append(f"{fn}:{cls.name}: menu option '{elt.value}' -> {step} ontbreekt")
    assert not problems, "menu options zonder step handler: " + "; ".join(problems)


if __name__ == "__main__":
    for name, f in sorted({k: v for k, v in globals().items() if k.startswith("test_")}.items()):
        f()
        print(f"  ok {name}")
    print("test_hacs_imports: alle tests geslaagd")


def test_package_init_does_not_import_stdlib_time_as_time():
    """The integration has a 'time' platform (time.py). Home Assistant imports it as
    custom_components.mpc_heating.time, which sets the attribute 'time' on the package - the namespace
    of __init__.py - so a module-level 'import time' there is replaced by the platform and
    time.time() fails (it broke the outlook_now service)."""
    import ast
    import os
    src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                            "custom_components", "mpc_heating", "__init__.py")).read()
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.Import):
            for a in node.names:
                assert not (a.name == "time" and (a.asname or "time") == "time"), "use 'import time as _time'"
