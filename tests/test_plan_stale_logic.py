#!/usr/bin/env python3
"""Wektory offline — proweniencja planu (`plan_stale`) i świeżość publikacji.

Uruchomienie:  python3 tests/test_plan_stale_logic.py

Zakres: czysta logika z `custom_components/emhass_hoymiles_bridge/plan.py`.

Kontekst: wiek danych z EMHASS (`age_max_s`) mierzy **kiedy** opublikowano
kontrakt. Nie wykrywa jednak sytuacji, w której publikacja jest świeża, a
treść planu pochodzi ze starszego przebiegu optymalizacji (EMHASS zapisuje
wynik optymalizacji do plików i wrzuca go do HA własną pętlą `continual_publish`,
więc publikacja bywa o cykl późniejsza niż sam przebieg). Dlatego most
prowadzi osobny sygnał: wiek treści względem ostatniej optymalizacji.

Uwaga o znacznikach czasu HA 2026.10 (`homeassistant/core.py`, klasa `State`):
`last_reported` = moment **publikacji** (przesuwa się przy każdym ponownym
zapisie, nawet gdy wartość się nie zmienia), `last_updated` = moment **zmiany**
stanu lub atrybutów, `last_changed` = moment zmiany wartości. Encja o stałej
wartości (np. `optim_status` = „Optimal") ma `last_updated` zamrożone na
pierwszej publikacji — dlatego wieku danych **nie** liczy się z `last_updated`.
"""
from __future__ import annotations

import importlib.util
import pathlib
import sys

sys.dont_write_bytecode = True  # testy nie zostawiają __pycache__ w drzewie

_HERE = pathlib.Path(__file__).resolve().parent
_PLAN_PATH = (
    _HERE.parent / "custom_components" / "emhass_hoymiles_bridge" / "plan.py"
)

_spec = importlib.util.spec_from_file_location("bridge_plan_stale_logic", _PLAN_PATH)
assert _spec is not None and _spec.loader is not None, _PLAN_PATH
plan = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = plan
_spec.loader.exec_module(plan)

PASSED = 0


def check(label: str, condition: bool) -> None:
    """Jedna asercja wektora z etykietą."""
    global PASSED
    if not condition:
        raise AssertionError(f"FAIL: {label}")
    PASSED += 1
    print(f"OK  {label}")


def _input(**overrides):
    """PlanInput z poprawnym (świeżym) kontraktem — wartości domyślne."""
    base = dict(
        p_batt_raw="-7500.00",
        soc_batt_raw="60.0",
        p_grid_raw="-38.73",
        optim_raw="Optimal",
        age_max_s=60.0,
        soc_now_raw="55.0",
        hw_mode="grid_charge",
        max_charge_current_a=100.0,
        max_discharge_current_a=100.0,
        battery_voltage_v=51.2,
        bms_data_fresh=True,
    )
    base.update(overrides)
    return plan.PlanInput(**base)


def test_a_plan_aktualny() -> None:
    """Sekcja A: plan z bieżącego przebiegu — brak powodu `plan_stale`."""
    result = plan.compute_plan(_input(plan_age_s=10.0, optim_known=True))
    check(
        "A: plan z ostatniej optymalizacji -> brak plan_stale w detail",
        "plan_stale" not in result.detail,
    )
    check(
        "A: plan z ostatniej optymalizacji -> stan zgodny z planem",
        result.state == "grid_charge",
    )
    check(
        "A: wiek treści raportowany w atrybutach",
        result.plan_age_s == 10,
    )
    reasons = plan.status_reasons(
        _input(plan_age_s=10.0, optim_known=True), conflict_on=False
    )
    check(
        "A: brak powodu plan_stale w statusie",
        not any(r.startswith("plan_stale") for r in reasons),
    )


def test_b_plan_starszy() -> None:
    """Sekcja B: treść starsza niż ostatnia optymalizacja -> `plan_stale`."""
    result = plan.compute_plan(_input(plan_age_s=301.0, optim_known=True))
    check(
        "B: plan starszy niz ostatnia optymalizacja -> stan grid_charge (nie standby)",
        result.state == "grid_charge",
    )
    check(
        "B: plan starszy niz ostatnia optymalizacja -> detail z wiekiem",
        result.detail == "plan_stale:301s",
    )
    reasons = plan.status_reasons(
        _input(plan_age_s=301.0, optim_known=True), conflict_on=False
    )
    check(
        "B: powod plan_stale w statusie",
        "plan_stale:5min" in reasons,
    )
    check(
        "B: wiek tresci raportowany w atrybutach",
        result.plan_age_s == 301,
    )


def test_c_tolerancja() -> None:
    """Sekcja C: tolerancja — plan wciąż uznawany za aktualny."""
    result = plan.compute_plan(_input(plan_age_s=300.0, optim_known=True))
    check(
        "C: plan na granicy tolerancji -> nie jest starszy",
        "plan_stale" not in result.detail,
    )
    result = plan.compute_plan(_input(plan_age_s=301.0, optim_known=True))
    check(
        "C: plan tuz za granica tolerancji -> starszy",
        result.detail == "plan_stale:301s",
    )


def test_d_brak_wiedzy_o_optymalizacji() -> None:
    """Sekcja D: most nie zna ostatniej optymalizacji — brak fałszywego alarmu."""
    result = plan.compute_plan(_input(plan_age_s=99999.0, optim_known=False))
    check(
        "D: brak wiedzy o optymalizacji -> brak plan_stale",
        "plan_stale" not in result.detail,
    )
    check(
        "D: brak wiedzy o optymalizacji -> stan zgodny z planem",
        result.state == "grid_charge",
    )
    reasons = plan.status_reasons(
        _input(plan_age_s=99999.0, optim_known=False), conflict_on=False
    )
    check(
        "D: brak wiedzy o optymalizacji -> brak powodu w statusie",
        not any(r.startswith("plan_stale") for r in reasons),
    )


def test_e_kolejnosc_powodow() -> None:
    """Sekcja E: `plan_stale` nie zasłania powodu braku kontraktu."""
    reasons = plan.status_reasons(
        _input(
            p_batt_raw="unavailable",
            plan_age_s=500.0,
            optim_known=True,
        ),
        conflict_on=False,
    )
    check(
        "E: brak kontraktu -> powod contract_missing",
        "contract_missing" in reasons,
    )
    check(
        "E: brak kontraktu nie zglasza plan_stale (kontrakt nie istnieje)",
        not any(r.startswith("plan_stale") for r in reasons),
    )


def test_f_plan_stale_nie_zglasza_nieczytelnego_statusu() -> None:
    """Sekcja F: przy czytelnym kontrakcie `plan_stale` dochodzi obok `optim_status`."""
    reasons = plan.status_reasons(
        _input(
            optim_raw="Optimal",
            plan_age_s=500.0,
            optim_known=True,
        ),
        conflict_on=False,
    )
    check("F: plan_stale zglaszany", "plan_stale:8min" in reasons)
    check(
        "F: poprawny optim_status nie jest zglaszany razem z plan_stale",
        not any(r.startswith("optim_status") for r in reasons),
    )


def test_g_atrybuty() -> None:
    """Sekcja G: atrybuty — plan bez zmian (parytet aurory 1.5.8), status z wiekiem."""
    result = plan.compute_plan(_input(plan_age_s=123.0, optim_known=True))
    attrs = plan.plan_attributes(result)
    check(
        "G: klucze atrybutow planu bez zmian (parytet aurory 1.5.8)",
        list(attrs)
        == [
            "detail",
            "emhass_fresh",
            "emhass_age_s",
            "power_percent",
            "charge_stop_soc",
            "discharge_stop_soc",
            "soc_now",
            "p_batt_w",
            "p_grid_w",
        ],
    )
    status_attrs = plan.status_attributes(result, ["plan_stale:123s"])
    check(
        "G: atrybut plan_age_s w encji statusu",
        status_attrs["plan_age_s"] == 120,
    )
    check(
        "G: wiek publikacji i wiek tresci w encji statusu",
        status_attrs["contract_age_s"] == 60
        and status_attrs["reasons"] == ["plan_stale:123s"],
    )


def test_h_stan_planu_niezalezny() -> None:
    """Sekcja H: `plan_stale` nie zmienia `emhass_fresh` (to osobny sygnał)."""
    result = plan.compute_plan(_input(plan_age_s=500.0, optim_known=True))
    check(
        "H: emhass_fresh opisuje wiek publikacji, nie proweniencje",
        result.emhass_fresh is True,
    )
    check("H: wiek publikacji nadal raportowany", result.emhass_age_s == 60)


def main() -> int:
    """Uruchom wszystkie sekcje."""
    sections = [
        ("A plan aktualny", test_a_plan_aktualny),
        ("B plan starszy", test_b_plan_starszy),
        ("C tolerancja", test_c_tolerancja),
        ("D brak wiedzy o optymalizacji", test_d_brak_wiedzy_o_optymalizacji),
        ("E kolejnosc powodow", test_e_kolejnosc_powodow),
        ("F powody obok siebie", test_f_plan_stale_nie_zglasza_nieczytelnego_statusu),
        ("G atrybuty", test_g_atrybuty),
        ("H niezaleznosc sygnalow", test_h_stan_planu_niezalezny),
    ]
    for name, func in sections:
        print(f"--- sekcja {name} ---")
        func()
    print(f"WEKTORY OK: {PASSED} asercji")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
