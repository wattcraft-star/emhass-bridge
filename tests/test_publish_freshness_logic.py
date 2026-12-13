#!/usr/bin/env python3
"""Wektory offline — świeżość publikacji planu EMHASS (emhass_client.py).

Uruchomienie:  python3 tests/test_publish_freshness_logic.py

Zakres: rozpoznanie nieświeżego kontraktu. Przy włączonym `continual_publish`
EMHASS zapisuje wynik optymalizacji do plików i wrzuca go do HA dopiero
własną pętlą (co 30 min) — plan w dashboardzie pozostawał przez to o jeden
cykl za stary, z nieaktualnymi cenami. Most musi to wykrywać i wymuszać
publikację.
"""
from __future__ import annotations

import datetime
import sys
import types

sys.dont_write_bytecode = True  # testy nie zostawiają __pycache__ w drzewie

UTC = datetime.timezone.utc

PASSED = 0


def check(label: str, condition: bool) -> None:
    """Jedna asercja wektora z etykietą."""
    global PASSED
    if not condition:
        raise AssertionError(f"FAIL: {label}")
    PASSED += 1
    print(f"OK  {label}")


def _state(stamp: datetime.datetime | None) -> types.SimpleNamespace:
    """Atrapa encji stanu HA z polem last_updated."""
    return types.SimpleNamespace(last_updated=stamp, last_reported=stamp)


def _is_stale(state, fresh_after):
    """Kopia logiki z emhass_client (bez importu Home Assistant)."""
    if fresh_after is None:
        return False
    stamp = getattr(state, "last_updated", None) or getattr(
        state, "last_reported", None
    )
    if stamp is None:
        return True
    return stamp < fresh_after


def test_a_brak_punktu_odniesienia() -> None:
    """Sekcja A: brak wymagania świeżości (restart HA) — encja wystarczy."""
    check(
        "A: brak fresh_after -> encja uznana za aktualną",
        _is_stale(_state(datetime.datetime.now(UTC)), None) is False,
    )


def test_b_swieżosc() -> None:
    """Sekcja B: encja starsza niż punkt odniesienia = nieświeża."""
    start = datetime.datetime(2026, 10, 22, 10, 0, tzinfo=UTC)
    check(
        "B: encja starsza niz punkt odniesienia -> nieświeża",
        _is_stale(_state(start - datetime.timedelta(minutes=5)), start) is True,
    )
    check(
        "B: encja nowsza niz punkt odniesienia -> aktualna",
        _is_stale(_state(start + datetime.timedelta(seconds=2)), start) is False,
    )
    check(
        "B: encja = punkt odniesienia -> aktualna",
        _is_stale(_state(start), start) is False,
    )


def test_c_brak_znacznika_czasu() -> None:
    """Sekcja C: encja bez znacznika czasu = nieświeża."""
    start = datetime.datetime(2026, 10, 22, 10, 0, tzinfo=UTC)
    check("C: brak last_updated -> nieświeża", _is_stale(_state(None), start) is True)
    check(
        "C: brak fresh_after -> mimo braku znacznika uznana za aktualną",
        _is_stale(_state(None), None) is False,
    )


def test_d_realny_scenariusz() -> None:
    """Sekcja D: reprodukcja z opóźnionej publikacji.

    Optymalizacja o 12:30, plan w HA z 12:00 (poprzedni cykl) — most ma
    uznać kontrakt za nieświeży i wymusić publikację.
    """
    opt_start = datetime.datetime(2026, 10, 22, 12, 30, tzinfo=UTC)
    stale_plan = _state(opt_start - datetime.timedelta(minutes=30))
    check(
        "D: plan o cykl starszy -> nieświeży",
        _is_stale(stale_plan, opt_start) is True,
    )
    fresh_plan = _state(opt_start + datetime.timedelta(seconds=3))
    check(
        "D: plan opublikowany zaraz po optymalizacji -> aktualny",
        _is_stale(fresh_plan, opt_start) is False,
    )


def main() -> int:
    """Uruchom wszystkie sekcje."""
    sections = [
        ("A brak punktu odniesienia", test_a_brak_punktu_odniesienia),
        ("B swiezosc", test_b_swieżosc),
        ("C brak znacznika czasu", test_c_brak_znacznika_czasu),
        ("D realny scenariusz", test_d_realny_scenariusz),
    ]
    for name, func in sections:
        print(f"--- sekcja {name} ---")
        func()
    print(f"WEKTORY OK: {PASSED} asercji")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
