#!/usr/bin/env python3
"""Wektory offline — spójność importów integracji.

Uruchomienie:  python3 tests/test_imports_logic.py

`py_compile` sprawdza składnię, ale **nie** sprawdza, czy nazwa
zaimportowana z modułu rodzeństwa w ogóle istnieje. Błąd taki wybucha
dopiero przy starcie Home Assistant (ImportError przy ładowaniu
integracji) — czyli w najgorszym możliwym momencie. Ten test wyłapuje
go offline.
"""
from __future__ import annotations

import ast
import pathlib
import sys

sys.dont_write_bytecode = True

_HERE = pathlib.Path(__file__).resolve().parent
_PKG = _HERE.parent / "custom_components" / "emhass_hoymiles_bridge"

PASSED = 0


def check(label: str, condition: bool) -> None:
    """Jedna asercja wektora z etykietą."""
    global PASSED
    if not condition:
        raise AssertionError(f"FAIL: {label}")
    PASSED += 1
    print(f"OK  {label}")


def module_exports(path: pathlib.Path) -> set[str]:
    """Nazwy publiczne modułu (definicje i przypisania na poziomie modułu)."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: set[str] = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    names.add(target.id)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                names.add(alias.asname or alias.name.split(".")[0])
    return names


# ---------------------------------------------------------------- eksport
exports: dict[str, set[str]] = {
    path.stem: module_exports(path) for path in sorted(_PKG.glob("*.py"))
}
check("moduły integracji przejrzane", len(exports) >= 10)

# ------------------------------------------------------- importy rodzeństwa
for path in sorted(_PKG.glob("*.py")):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if not isinstance(node, ast.ImportFrom) or node.level != 1:
            continue
        module = node.module or ""
        if module not in exports:
            continue
        for alias in node.names:
            name = alias.name
            ok = name in exports[module]
            check(
                f"{path.stem}: `from .{module} import {name}` — nazwa istnieje",
                ok,
            )

# ------------------------------------------- brak odwołań do nieistniejących
# funkcji własnych w każdym module (literówki w wywołaniach).
for path in sorted(_PKG.glob("*.py")):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    defined = exports[path.stem]
    used: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            used.add(node.id)
        elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            used.add(node.value.id)
    # wyłączamy nazwy z innych zakresów (importy, builtins, atrybuty)
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                imported.add(alias.asname or alias.name)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                imported.add(alias.asname or alias.name.split(".")[0])
    local_calls = {
        name
        for name in used
        if name not in imported
        and name not in defined
        and not name.startswith("__")
        and name
        not in {
            "print", "len", "max", "min", "sum", "round", "sorted", "str", "float",
            "int", "bool", "list", "dict", "set", "frozenset", "tuple", "range",
            "type", "isinstance",
            "enumerate", "ValueError", "KeyError", "Exception", "ImportError",
            "AttributeError", "TypeError", "IndexError", "StopIteration",
            "NotImplementedError", "RuntimeError", "ZeroDivisionError", "OSError",
            "True", "False", "None", "self", "cls", "super", "getattr", "setattr",
            "hasattr", "any", "all", "zip", "map", "filter", "reversed", "abs",
            "repr", "id", "hash", "iter", "next", "format", "callable", "vars", "property", "staticmethod", "classmethod", "TimeoutError", "object", "bytes",
        }
    }
    # nazwy lokalne przypisane w module (np. z=..., out=...) — pomijamy
    assigned: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            assigned.add(node.id)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            assigned.add(node.name)
            for arg in node.args.args + node.args.kwonlyargs:
                assigned.add(arg.arg)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            assigned.add(node.name)
        elif isinstance(node, ast.comprehension):
            for sub in ast.walk(node.target):
                if isinstance(sub, ast.Name):
                    assigned.add(sub.id)
        elif isinstance(node, ast.Lambda):
            for arg in node.args.args:
                assigned.add(arg.arg)
    local_calls -= assigned
    if local_calls:
        print(f"   -> {path.stem}: {sorted(local_calls)}")
    check(
        f"{path.stem}: brak odwołań do niezdefiniowanych nazw",
        not local_calls,
    )

print(f"\nPASSED {PASSED} assertions")
