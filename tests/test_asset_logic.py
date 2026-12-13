#!/usr/bin/env python3
"""Wektory offline: instalator pakietów YAML mostu (bez HA).

Uruchomienie:  python3 tests/test_asset_logic.py
"""
from __future__ import annotations

import importlib.util
import pathlib
import sys

sys.dont_write_bytecode = True

_HERE = pathlib.Path(__file__).resolve().parent
_PATH = (
    _HERE.parent / "custom_components" / "emhass_hoymiles_bridge" / "asset_logic.py"
)

_spec = importlib.util.spec_from_file_location("bridge_asset_logic", _PATH)
assert _spec is not None and _spec.loader is not None, _PATH
al = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = al
_spec.loader.exec_module(al)

PASSED = 0


def check(label: str, condition: bool) -> None:
    global PASSED
    if not condition:
        raise AssertionError(f"FAIL: {label}")
    PASSED += 1
    print(f"OK  {label}")


SRC = al.sha256_text("wersja 1")

check("hash jest stabilny", al.sha256_text("abc") == al.sha256_text("abc"))

check(
    "brak pliku → zapisz",
    al.decide_asset_action(
        exists=False, existing_hash=None, managed_hash=None, source_hash=SRC
    ).action
    == al.WRITE,
)
check(
    "identyczny → zostaw",
    al.decide_asset_action(
        exists=True, existing_hash=SRC, managed_hash=None, source_hash=SRC
    ).action
    == al.KEEP,
)
check(
    "zarządzany i niezmieniony → aktualizuj",
    al.decide_asset_action(
        exists=True, existing_hash="stary", managed_hash="stary", source_hash=SRC
    ).action
    == al.WRITE,
)
check(
    "zarządzany, ale zmieniony → konflikt",
    al.decide_asset_action(
        exists=True, existing_hash="zmiana", managed_hash="stary", source_hash=SRC
    ).action
    == al.CONFLICT,
)
check(
    "obcy plik → własność użytkownika",
    al.decide_asset_action(
        exists=True, existing_hash="obcy", managed_hash=None, source_hash=SRC
    ).action
    == al.KEEP_USER,
)
check(
    "obcy plik z overwrite → zapisz",
    al.decide_asset_action(
        exists=True,
        existing_hash="obcy",
        managed_hash=None,
        source_hash=SRC,
        overwrite=True,
    ).action
    == al.WRITE,
)

check(
    "packages: !include_dir_named",
    al.packages_enabled("homeassistant:\n  packages: !include_dir_named packages\n"),
)
check("packages: na poziomie głównym", al.packages_enabled("packages: !include_dir_merge_named packages"))
check("zakomentowane packages nie liczy się", not al.packages_enabled("# packages: !include_dir_named packages"))
check("brak packages", not al.packages_enabled("default_config:\nfrontend:\n"))
check(
    "pusta konfiguracja",
    not al.packages_enabled(""),
)

print(f"\nPASSED {PASSED} assertions")
