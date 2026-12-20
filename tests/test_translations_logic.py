#!/usr/bin/env python3
"""Wektory: klucze tłumaczeń encji mostu.

Uruchomienie:  python3 tests/test_translations_logic.py

Sprawdza statycznie (AST + JSON), że encje danej platformy mają
`_attr_translation_key`, klucze są unikalne i istnieją w `strings.json`
(EN) oraz `translations/pl.json` (PL).
"""
from __future__ import annotations

import ast
import json
import pathlib
import sys

sys.dont_write_bytecode = True

_HERE = pathlib.Path(__file__).resolve().parent
_ROOT = _HERE.parent / "custom_components" / "emhass_hoymiles_bridge"

# Platformy już zmigrowane: platforma -> liczba unikalnych kluczy.
PLATFORMS = {
    "binary_sensor": 6,
    "select": 1,
    "button": 1,
    "switch": 7,
    "number": 6,
    "sensor": 31,
}

PASSED = 0


def check(label: str, condition: bool) -> None:
    global PASSED
    if not condition:
        raise AssertionError(f"FAIL: {label}")
    PASSED += 1
    print(f"OK  {label}")


def source_keys(platform: str) -> list[str]:
    """Unikalne klucze tłumaczeń: przypisania i argumenty ``translation_key``."""
    path = _ROOT / f"{platform}.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found: set[str] = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Assign)
            and isinstance(node.value, ast.Constant)
            and any(
                (
                    isinstance(target, ast.Name)
                    and target.id == "_attr_translation_key"
                )
                or (
                    isinstance(target, ast.Attribute)
                    and target.attr == "_attr_translation_key"
                )
                for target in node.targets
            )
        ):
            found.add(str(node.value.value))
        if isinstance(node, ast.Call):
            for keyword in node.keywords:
                if (
                    keyword.arg == "translation_key"
                    and isinstance(keyword.value, ast.Constant)
                ):
                    found.add(str(keyword.value.value))
    return sorted(found)


def translation_names(path: pathlib.Path, platform: str) -> dict[str, str]:
    data = json.loads(path.read_text(encoding="utf-8"))
    section = ((data.get("entity") or {}).get(platform) or {})
    return {
        key: (value or {}).get("name")
        for key, value in section.items()
        if isinstance(value, dict)
    }


for platform, expected in PLATFORMS.items():
    keys = source_keys(platform)
    check(f"{platform}: liczba encji z translation_key", len(keys) == expected)
    en = translation_names(_ROOT / "strings.json", platform)
    pl = translation_names(_ROOT / "translations" / "pl.json", platform)
    for key in keys:
        check(f"{platform}.{key}: EN ma nazwę", bool(en.get(key)))
        check(f"{platform}.{key}: PL ma nazwę", bool(pl.get(key)))

print(f"\nPASSED {PASSED} assertions")
