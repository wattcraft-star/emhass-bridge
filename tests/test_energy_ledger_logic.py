#!/usr/bin/env python3
"""Wektory offline: bilans energii i kosztów (bez HA).

Uruchomienie:  python3 tests/test_energy_ledger_logic.py
"""
from __future__ import annotations

import importlib.util
import pathlib
import sys
from datetime import datetime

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

moment = datetime(2026, 12, 20, 14, 35)
check("klucz godziny", el.hour_key(moment) == "2026-12-20T14")

record = el.empty_record("2026-12-20T14")
record = el.add_flow(record, el.settle(1.0, 0.0, 2.0, 0.0), 2.0, 0.0)
record = el.add_flow(record, el.settle(0.5, 1.0, 2.0, 1.0), 2.0, 1.0)
check("rekord: import", record["import_kwh"] == 1.5)
check("rekord: eksport", record["export_kwh"] == 1.0)
check("rekord: koszt ze średniej ceny", record["cost"] == 3.0)
# Średnia ceny liczona tylko z próbek z ceną > 0 (brakująca/zerowa nie rozcieńcza).
check("rekord: przychód ze średniej ceny", record["revenue"] == 1.0)

settled = el.settle_hour(record)
check("settle_hour: znacznik final", settled["final"] is True)
check("settle_hour: nie zmienia wyceny", settled["cost"] == record["cost"])
reopened = el.add_flow(settled, el.settle(0.0, 0.0, 3.0, 0.0), 3.0, 0.0)
check("późny przyrost otwiera godzinę", reopened["final"] is False)
check("późny przyrost zmienia średnią", reopened["cost"] > settled["cost"])

offline = el.add_flow(
    el.empty_record("2026-12-20T16"),
    el.settle(1.0, 0.0, 1.0, 0.0),
    1.0,
    0.0,
    grid_connected=False,
)
check("status: offline bez sieci", offline["status"] == "offline")
mixed = el.add_flow(
    offline, el.settle(1.0, 0.0, 1.0, 0.0), 1.0, 0.0, grid_connected=True
)
check("status: partial po powrocie sieci", mixed["status"] == "partial")
check("settle zachowuje status", el.settle_hour(mixed)["status"] == "partial")
legacy = el.upgrade_record(
    {
        "hour": "2026-12-01T10",
        "import_kwh": 1.0,
        "export_kwh": 0.0,
        "cost": 1.0,
        "revenue": 0.0,
        "samples": 2,
        "buy_sum": 2.0,
        "sell_sum": 0.0,
        "final": True,
    }
)
check("migracja v2: status ok", legacy["status"] == "ok")

cheap = el.add_flow(
    el.empty_record("2026-12-20T17"),
    el.settle(2.0, 0.0, 0.5, 0.0),
    0.5,
    0.0,
    cheap_threshold=1.0,
)
check(
    "tania strefa: cały import tani",
    cheap["cheap_import_kwh"] == 2.0 and cheap["peak_import_kwh"] == 0.0,
)
peak = el.add_flow(
    el.empty_record("2026-12-20T18"),
    el.settle(2.0, 0.0, 1.5, 0.0),
    1.5,
    0.0,
    cheap_threshold=1.0,
)
check(
    "droga strefa: cały import drogi",
    peak["peak_import_kwh"] == 2.0 and peak["cheap_import_kwh"] == 0.0,
)
battery = el.add_flow(
    el.empty_record("2026-12-20T19"),
    el.settle(0.0, 0.0, 0.0, 0.0),
    0.0,
    0.0,
    battery_charge_kwh=1.5,
    battery_discharge_kwh=2.5,
)
check(
    "bateria w rekordzie",
    battery["battery_charge_kwh"] == 1.5
    and battery["battery_discharge_kwh"] == 2.5,
)

records = {
    "2026-12-20T14": record,
    "2026-12-20T15": el.add_flow(
        el.empty_record("2026-12-20T15"), el.settle(0.0, 2.0, 0.0, 0.5), 0.0, 0.5
    ),
    "2026-11-01T10": el.add_flow(
        el.empty_record("2026-11-01T10"), el.settle(1.0, 0.0, 1.0, 0.0)
    ),
}
day = el.sum_records(records, "2026-12-20")
check("suma dnia: koszt", day.cost == 3.0)
check("suma dnia: przychód", day.revenue == 2.0)
month = el.sum_records(records, "2026-12")
check("suma miesiąca", month.cost == 3.0 and month.revenue == 2.0)

pruned = el.prune(records, datetime(2027, 1, 5), months=13)
check("prune zostawia 13 miesięcy", "2026-11-01T10" in pruned)
check("prune usuwa stare", "2025-11-01T10" not in pruned)

check("oszczędność baterii dodatnia", el.battery_savings(2.0, 3.0, 1.0, 0.5) == 2.0)
check("oszczędność baterii ujemna", el.battery_savings(3.0, 1.0, 0.2, 1.0) == -2.8)
check("oszczędność baterii: brak danych", el.battery_savings(None, None, None, None) == 0.0)

coverage = el.add_flow(
    el.empty_record("2026-12-20T20"), el.settle(1.0, 0.0, 1.0, 0.0), 1.0, 0.0, now_epoch=1000
)
coverage = el.add_flow(
    coverage, el.settle(1.0, 0.0, 1.0, 0.0), 1.0, 0.0, now_epoch=1060
)
check("pokrycie: 60 s", coverage["coverage_s"] == 60.0)
check("pokrycie: bez off-gridu", coverage["offgrid_s"] == 0.0)
gap = el.add_flow(
    el.empty_record("2026-12-20T21"), el.settle(1.0, 0.0, 1.0, 0.0), 1.0, 0.0,
    grid_connected=False, now_epoch=1000,
)
gap = el.add_flow(
    gap, el.settle(1.0, 0.0, 1.0, 0.0), 1.0, 0.0,
    grid_connected=False, now_epoch=1030,
)
check("off-grid: 30 s", gap["offgrid_s"] == 30.0)
check("off-grid: status offline", gap["status"] == "offline")
no_price = el.add_flow(
    el.empty_record("2026-12-20T22"), el.settle(1.0, 0.0, 0.0, 0.0), 0.0, 0.0
)
check("brak ceny: licznik", no_price["missing_price_samples"] == 1)
check("brak ceny: status partial", no_price["status"] == "partial")

stats = el.statistics_record("2026-12-20T10", 2.0, 1.0, 1.0, 0.5, 1.0, 0.5)
check("statystyki: koszt", stats["cost"] == 2.0)
check("statystyki: przychód", stats["revenue"] == 0.5)
check(
    "statystyki: bateria",
    stats["battery_charge_kwh"] == 1.0 and stats["battery_discharge_kwh"] == 0.5,
)
check(
    "statystyki: zamknięta godzina",
    stats["final"] is True and stats["coverage_s"] == 3600.0,
)
merged = el.merge_statistics(
    {"2026-12-20T10": el.empty_record("2026-12-20T10")},
    {"2026-12-20T10": stats},
)
check("scalanie: statystyka wygrywa", merged["2026-12-20T10"]["cost"] == 2.0)
check(
    "scalanie: pomija niezamknięte",
    el.merge_statistics({}, {"2026-12-20T10": el.empty_record("2026-12-20T10")}) == {},
)

print(f"\nPASSED {PASSED} assertions")
