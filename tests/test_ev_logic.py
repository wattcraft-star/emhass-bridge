#!/usr/bin/env python3
"""Wektory offline — czysta logika sterowania ładowarką (ev.py).

Uruchomienie:  python3 tests/test_ev_logic.py

Zakres: decyzja „włącz / wyłącz / nie rób nic" na podstawie planowanej mocy
i stanu encji ładowarki oraz warunek aktywnego sterowania.
"""
from __future__ import annotations

import importlib.util
import pathlib
import sys

sys.dont_write_bytecode = True  # testy nie zostawiają __pycache__ w drzewie

_HERE = pathlib.Path(__file__).resolve().parent
_EV_PATH = _HERE.parent / "custom_components" / "emhass_hoymiles_bridge" / "ev.py"

_spec = importlib.util.spec_from_file_location("bridge_ev_logic", _EV_PATH)
assert _spec is not None and _spec.loader is not None, _EV_PATH
ev = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = ev
_spec.loader.exec_module(ev)

PASSED = 0


def check(label: str, condition: bool) -> None:
    """Jedna asercja wektora z etykietą."""
    global PASSED
    if not condition:
        raise AssertionError(f"FAIL: {label}")
    PASSED += 1
    print(f"OK  {label}")


def test_a_plan_z_moc() -> None:
    """Sekcja A: plan przewiduje ładowanie."""
    check("A plan>0 i ladowarka off -> on", ev.desired_charger_state(7400.0, "off") == "on")
    check("A plan>0 i ladowarka juz on -> bez zmian", ev.desired_charger_state(7400.0, "on") is None)
    check("A plan>0 i ladowarka unavailable -> bez zmian", ev.desired_charger_state(7400.0, "unavailable") == "on")


def test_b_plan_bez_mocy() -> None:
    """Sekcja B: plan przewiduje postój."""
    check("B plan=0 i ladowarka on -> off", ev.desired_charger_state(0.0, "on") == "off")
    check("B plan=0 i ladowarka off -> bez zmian", ev.desired_charger_state(0.0, "off") is None)
    check("B plan ujemny (błąd planu) -> off", ev.desired_charger_state(-1.0, "on") == "off")


def test_c_brak_danych() -> None:
    """Sekcja C: brak planu albo brak encji — nic nie robimy."""
    check("C brak planu -> bez zmian", ev.desired_charger_state(None, "on") is None)
    check("C brak encji -> bez zmian", ev.desired_charger_state(7400.0, None) is None)
    check("C brak obu -> bez zmian", ev.desired_charger_state(None, None) is None)


def test_d_sterowanie() -> None:
    """Sekcja D: warunek aktywnego sterowania."""
    check("D auto on i encja -> sterujemy", ev.should_follow(True, "switch.ladowarka") is True)
    check("D auto off -> nie sterujemy", ev.should_follow(False, "switch.ladowarka") is False)
    check("D brak encji -> nie sterujemy", ev.should_follow(True, "") is False)
    check("D auto off i brak encji -> nie sterujemy", ev.should_follow(False, "") is False)


def test_e_limit_pradu() -> None:
    """Sekcja E: plan W → prąd A (clamp, zaokrąglenie w dół, próg minimum)."""
    check(
        "E 11 kW / 3F 230V → 15 A (w dół)",
        ev.planned_current_a(11000, phases=3, voltage=230, min_current_a=6, max_current_a=16)
        == 15.0,
    )
    check(
        "E 12 kW / 3F → max 16 A",
        ev.planned_current_a(12000, phases=3, voltage=230, min_current_a=6, max_current_a=16)
        == 16.0,
    )
    check(
        "E 5 kW / 3F → 7 A",
        ev.planned_current_a(5000, phases=3, voltage=230, min_current_a=6, max_current_a=16)
        == 7.0,
    )
    check(
        "E 4,0 kW / 3F → poniżej minimum → 0",
        ev.planned_current_a(4000, phases=3, voltage=230, min_current_a=6, max_current_a=16)
        == 0.0,
    )
    check(
        "E 4,2 kW / 3F → 6 A",
        ev.planned_current_a(4200, phases=3, voltage=230, min_current_a=6, max_current_a=16)
        == 6.0,
    )
    check(
        "E 7,4 kW / 1F 230V → 32 A",
        ev.planned_current_a(7400, phases=1, voltage=230, min_current_a=6, max_current_a=32)
        == 32.0,
    )
    check(
        "E 7,4 kW / 1F przy max 16 A → 16 A",
        ev.planned_current_a(7400, phases=1, voltage=230, min_current_a=6, max_current_a=16)
        == 16.0,
    )
    check(
        "E krok 2 A zaokrągla w dół",
        ev.planned_current_a(7200, phases=1, voltage=230, min_current_a=6, max_current_a=32, step_a=2)
        == 30.0,
    )
    check("E plan 0 → 0", ev.planned_current_a(0) == 0.0)
    check("E brak planu → 0", ev.planned_current_a(None) == 0.0)
    check("E plan ujemny → 0", ev.planned_current_a(-100) == 0.0)


def test_f_zapis_pradu() -> None:
    """Sekcja F: zapis prądu tylko przy realnej zmianie (ochrona EEPROM)."""
    check("F ten sam prąd → bez zapisu", ev.should_write_current(10, 10) is False)
    check("F różnica < 1 A → bez zapisu", ev.should_write_current(10, 10.9) is False)
    check("F różnica 1 A → zapis", ev.should_write_current(10, 11) is True)
    check("F nieznana wartość → zapis", ev.should_write_current("abc", 11) is True)
    check("F krok 2 A, różnica 1 A → bez zapisu", ev.should_write_current(10, 11, step_a=2) is False)
    check("F krok 2 A, różnica 2 A → zapis", ev.should_write_current(10, 12, step_a=2) is True)


def main() -> int:
    """Uruchom wszystkie sekcje."""
    sections = [
        ("A plan z moca", test_a_plan_z_moc),
        ("B plan bez mocy", test_b_plan_bez_mocy),
        ("C brak danych", test_c_brak_danych),
        ("D sterowanie", test_d_sterowanie),
        ("E limit prądu", test_e_limit_pradu),
        ("F zapis prądu", test_f_zapis_pradu),
    ]
    for name, func in sections:
        print(f"--- sekcja {name} ---")
        func()
    print(f"WEKTORY OK: {PASSED} asercji")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
