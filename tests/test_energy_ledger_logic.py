#!/usr/bin/env python3
"""Wektory offline: bilans energii i kosztów (bez HA).

Uruchomienie:  python3 tests/test_energy_ledger_logic.py
"""
from __future__ import annotations

import importlib.util
import pathlib
import sys

sys.dont_write_bytecode = True

_HERE = pathlib.Path(__file__).resolve().parent
_PATH = (
    _HERE.parent / "custom_components" / "emhass_hoymiles_bridge" / "energy_ledger.py"
)
_spec = importlib.util.spec_from_file_location("bridge_energy_ledger", _PATH)
assert _spec is not None and _spec.loader is not None, _PATH
el = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = el
_spec.loader.exec_module(el)

PASSED = 0


def check(label: str, condition: bool) -> None:
    global PASSED
    if not condition:
        raise AssertionError(f"FAIL: {label}")
    PASSED += 1
    print(f"OK  {label}")


check("przyrost licznika", el.counter_delta(10.0, 12.5) == 2.5)
check("reset licznika = bieżąca wartość", el.counter_delta(12.5, 0.5) == 0.5)
check("brak danych → 0", el.counter_delta(None, 5) == 0.0)

delta = el.settle(2.0, 0.0, 1.0, 0.5)
check("koszt importu", delta.cost == 2.0)
check("brak przychodu bez eksportu", delta.revenue == 0.0)
check("netto", delta.net == -2.0)

delta = el.settle(0.0, 4.0, 1.0, 0.5)
check("przychód z eksportu", delta.revenue == 2.0)

delta = el.settle(1.0, 1.0, 0.0, None)
check("cena 0/None nie tworzy kosztu", delta.cost == 0.0 and delta.revenue == 0.0)

check("ujemny przyrost ignorowany", el.settle(-1.0, -2.0, 1.0, 1.0).net == 0.0)

total = el.add(el.settle(1.0, 0.0, 2.0, 0.0), el.settle(0.0, 1.0, 2.0, 1.0))
check("suma bilansu", total.import_kwh == 1.0 and total.cost == 2.0 and total.revenue == 1.0)

check("ten sam dzień", not el.day_changed("2026-12-20", "2026-12-20"))
check("nowy dzień", el.day_changed("2026-12-19", "2026-12-20"))
check("brak dnia → nowy", el.day_changed(None, "2026-12-20"))

print(f"\nPASSED {PASSED} assertions")
