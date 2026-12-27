#!/usr/bin/env python3
"""Wektory offline: trwałe statystyki EEPROM (bez HA).

Uruchomienie:  python3 tests/test_eeprom_stats_logic.py
"""
from __future__ import annotations

import importlib.util
import pathlib
import sys
from datetime import date

sys.dont_write_bytecode = True

_HERE = pathlib.Path(__file__).resolve().parent
_PATH = (
    _HERE.parent
    / "custom_components"
    / "emhass_hoymiles_bridge"
    / "eeprom_stats.py"
)
_spec = importlib.util.spec_from_file_location("bridge_eeprom_stats", _PATH)
assert _spec is not None and _spec.loader is not None, _PATH
es = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = es
_spec.loader.exec_module(es)

PASSED = 0


def check(cond: bool, label: str) -> None:
    global PASSED
    assert cond, label
    PASSED += 1
    print(f"PASS: {label}")


# 1) archiwizacja idempotentna (wielokrotne zapisanie tego samego dnia)
days = es.archive_day({}, "2026-12-26", 4)
days = es.archive_day(days, "2026-12-26", 4)
check(days == {"2026-12-26": 4}, "archiwizacja dnia jest idempotentna")
days = es.archive_day(days, "2026-12-26", 0)
check(days == {}, "dzień bez zapisów nie zajmuje miejsca")
check(es.archive_day(days, "bad-date", 5) == {}, "zła data ignorowana")

# 2) pusty magazyn: brak tempa i brak ostrzeżenia
empty = es.summarize({}, "2026-12-27", 20)
check(empty["tempo_dobowe"] is None, "brak historii -> brak tempa")
check(empty["ostrzezenie"] is False, "brak historii -> brak ostrzeżenia")
check(empty["prog_ostrzezenia"] == 14.0, "próg = 70% budżetu (14.0)")

# 3) za mało próbek (< 3 dni) nie wywołuje ostrzeżenia
short = es.archive_day({}, "2026-12-26", 20)
short = es.archive_day(short, "2026-12-27", 20)
s = es.summarize(short, "2026-12-27", 20)
check(s["tempo_dobowe"] is None, "2 dni próbek < min_samples -> brak tempa")
check(s["ostrzezenie"] is False, "za krótka historia nie ostrzega")

# 4) realne tempo dobowe z uwzględnieniem dni bez zapisów + ostrzeżenie
hist = {}
for day, count in [
    ("2026-11-28", 2),
    ("2026-11-29", 0),
    ("2026-11-30", 18),
    ("2026-12-01", 16),
    ("2026-12-02", 15),
    ("2026-12-03", 17),
]:
    if count:
        hist = es.archive_day(hist, day, count)
s = es.summarize(hist, "2026-12-03", 20)
# okno 30 dni, pierwszy dzień 28.11 -> 6 dni kalendarzowych, suma 68
check(s["dni_probek"] == 6, "okno liczy dni kalendarzowe od pierwszego zapisu")
check(s["tempo_dobowe"] == 11.33, "tempo = 68 / 6 = 11.33/dobę")
check(s["ostrzezenie"] is False, "11.33 < 14 -> bez ostrzeżenia")

# 5) tempo powyżej progu -> ostrzeżenie (9 dni, 128 zapisów = 14.22/dobę)
fast = es.archive_day(hist, "2026-12-04", 20)
fast = es.archive_day(fast, "2026-12-05", 20)
fast = es.archive_day(fast, "2026-12-06", 20)
s = es.summarize(fast, "2026-12-06", 20)
check(s["tempo_dobowe"] == 14.22, "tempo = 128 / 9 = 14.22/dobę")
check(s["ostrzezenie"] is True, "wysokie tempo dobowe włącza ostrzeżenie")
check(s["dzis"] == 20, "dzis = bieżący licznik")
check(s["lacznie"] == 128, "łącznie sumuje całą historię")

# 6) bieżący (niezarchiwizowany) licznik dnia nadpisuje archiwum tego dnia
s = es.summarize(hist, "2026-12-03", 20, today_count=6)
check(s["dzis"] == 6, "today_count ustawia dzis")
check(s["miesiac"] == 37, "today_count nadpisuje 03.12 w miesiącu (16+15+6)")
check(s["rok"] == 57, "rok sumuje też listopad (2+18+16+15+6)")

# 7) porównania miesięczne i roczne + delta %
compare = es.archive_day({}, "2025-12-10", 10)
compare = es.archive_day(compare, "2026-11-10", 10)
compare = es.archive_day(compare, "2026-12-10", 15)
s = es.summarize(compare, "2026-12-15", 20)
check(s["miesiac"] == 15 and s["miesiac_poprzedni"] == 10, "miesiąc vs poprzedni")
check(s["miesiac_delta_pct"] == 50.0, "delta miesięczna +50%")
check(s["rok"] == 25 and s["rok_poprzedni"] == 10, "rok vs poprzedni")
check(s["rok_delta_pct"] == 150.0, "delta roczna +150%")

# 8) pruning do okna YoY
many = {f"2024-01-{d:02d}": 1 for d in range(1, 29)}
many["2026-12-26"] = 3
pruned = es.prune(many, "2026-12-27", 400)
check(len(pruned) == 1 and pruned["2026-12-26"] == 3, "prune usuwa rekordy starsze niż 400 dni")
check(es.prune({"bad": 5, "2026-12-26": 2}, "2026-12-27") == {"2026-12-26": 2}, "prune pomija błędne klucze")

# 9) przywrócony licznik z innego dnia (restart po północy)
s = es.summarize(hist, "2026-12-04", 20, today_count=4, today_iso="2026-12-03")
check(s["dzis"] == 0, "bieżący dzień (04.12) nie dostaje licznika z 03.12")
check(s["miesiac"] == 35, "licznik z 03.12 nadal liczy się do miesiąca (16+15+4)")

print(f"\nALL OK ({PASSED} asercji)")
