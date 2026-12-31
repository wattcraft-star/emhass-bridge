#!/usr/bin/env python3
"""Wektory offline: inkrementalny indeks ledgeru (równoważność z agregacją).

Uruchomienie:  python3 tests/test_ledger_index_logic.py
"""
from __future__ import annotations

import importlib.util
import pathlib
import sys
from datetime import datetime, timedelta, timezone

sys.dont_write_bytecode = True

_HERE = pathlib.Path(__file__).resolve().parent
_PATH = (
    _HERE.parent / "custom_components" / "emhass_hoymiles_bridge" / "energy_ledger.py"
)
_spec = importlib.util.spec_from_file_location("bridge_energy_ledger_idx", _PATH)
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
index = el.LedgerIndex()
for day in range(1, 28):
    for hour in range(24):
        key = f"2026-12-{day:02d}T{hour:02d}"
        rec = el.statistics_record(
            key, 1.2345, 0.1111, 0.5863 if hour < 6 else 1.1123, 0.4
        )
        records[key] = rec
        el.index_add(index, key, rec)
        # Symulacja zamknięcia godziny średnią ceną (settle_hour).
        settled = el.settle_hour(rec)
        el.index_replace(index, key, rec, settled)
        records[key] = settled

expected_days = {day: el.sum_records(records, day) for day in sorted({k[:10] for k in records})}
expected_months = {month: el.sum_records(records, month) for month in sorted({k[:7] for k in records})}
check("dni: liczba", set(index.days) == set(expected_days))
check("miesiące: liczba", set(index.months) == set(expected_months))
for day in sorted(expected_days):
    got = el.index_delta(index.days[day])
    want = expected_days[day]
    check(
        f"dzień {day}: zgodność inkrementalna",
        (got.import_kwh, got.export_kwh, got.cost, got.revenue)
        == (want.import_kwh, want.export_kwh, want.cost, want.revenue),
    )
for month in sorted(expected_months):
    got = el.index_delta(index.months[month])
    want = expected_months[month]
    check(
        f"miesiąc {month}: zgodność inkrementalna",
        (got.import_kwh, got.export_kwh, got.cost, got.revenue)
        == (want.import_kwh, want.export_kwh, want.cost, want.revenue),
    )

built = el.index_from_records(records)
check("rebuild z rekordów == indeks inkrementalny", built.days == index.days)
check("jakość: godziny", el.index_quality(index, "2026-12")["godziny"] == 648)
check("jakość: ok", el.index_quality(index, "2026-12")["jakosc"] == 100)
check("jakość: pokrycie", el.index_quality(index, "2026-12")["pokrycie"] == 100)
print(f"\nPASSED {PASSED} assertions")
