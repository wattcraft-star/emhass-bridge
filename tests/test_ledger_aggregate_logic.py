#!/usr/bin/env python3
"""Wektory offline: jednoprzebiegowa agregacja ledgeru (równoważność z sum_records).

Uruchomienie:  python3 tests/test_ledger_aggregate_logic.py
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
_spec = importlib.util.spec_from_file_location("bridge_energy_ledger_agg", _PATH)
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


records: dict[str, dict] = {}
for day in range(1, 28):
    for hour in range(24):
        key = f"2026-12-{day:02d}T{hour:02d}"
        records[key] = el.statistics_record(
            key, 1.1, 0.2, 0.5863 if hour < 6 else 1.1123, 0.4
        )
        if day > 1:
            records[key]["cost"] = round(records[key]["cost"] + 0.0001 * hour, 4)

days, months = el.aggregate(records)
check("dni: liczba", len(days) == 27)
check("miesiące: liczba", len(months) == 1)

for day in sorted(days):
    a = days[day]
    b = el.sum_records(records, day)
    check(
        f"dzień {day}: import/koszt/przychód",
        (a.import_kwh, a.cost, a.revenue, a.export_kwh)
        == (b.import_kwh, b.cost, b.revenue, b.export_kwh),
    )
for month in sorted(months):
    a = months[month]
    b = el.sum_records(records, month)
    check(
        f"miesiąc {month}: import/koszt/przychód",
        (a.import_kwh, a.cost, a.revenue, a.export_kwh)
        == (b.import_kwh, b.cost, b.revenue, b.export_kwh),
    )

check("pusty zbior", el.aggregate({}) == ({}, {}))
print(f"\nPASSED {PASSED} assertions")
