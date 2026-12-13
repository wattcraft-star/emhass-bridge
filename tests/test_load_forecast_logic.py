#!/usr/bin/env python3
"""Wektory offline — pełnodobowa prognoza zużycia domu z EMHASS.

Uruchomienie:  python3 tests/test_load_forecast_logic.py

`load_forecast.py` jest czysty (bez importów Home Assistant), więc testujemy
go bezpośrednio. Najważniejsza cecha: część miniona jest odtwarzana z
migawki prognozy, nigdy z licznika energii.
"""
from __future__ import annotations

import importlib.util
import pathlib
import sys
from datetime import datetime, timedelta, timezone

sys.dont_write_bytecode = True  # testy nie zostawiają __pycache__ w drzewie

_HERE = pathlib.Path(__file__).resolve().parent
_ROOT = _HERE.parent / "custom_components" / "emhass_hoymiles_bridge"


def _load(name: str):
    """Wczytaj moduł integracji jako zwykły moduł."""
    spec = importlib.util.spec_from_file_location(name, _ROOT / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


lf = _load("load_forecast")

TZ = timezone(timedelta(hours=1))
DAY = datetime(2026, 11, 23, tzinfo=TZ)


def _slots(
    day: datetime,
    count: int,
    watts: float,
    *,
    start_hour: int = 0,
    start_minute: int = 0,
) -> list[dict]:
    """`count` półgodzinnych slotów prognozy."""
    moment = day.replace(hour=start_hour, minute=start_minute, second=0, microsecond=0)
    out = []
    for _ in range(count):
        out.append({"date": moment.isoformat(), "p_load_forecast": str(watts)})
        moment += timedelta(minutes=30)
    return out


def test_parse_slots() -> None:
    """Śmieć jest odrzucana, duplikaty rozwiązane, kolejność rosnąca."""
    raw = _slots(DAY, 3, 1000.0) + [
        {"date": "2026-11-23T01:00:00+01:00", "p_load_forecast": "999"},
        {"date": "nie-poprawna", "p_load_forecast": "123"},
        {"date": "2026-11-23T01:30:00+01:00", "p_load_forecast": "brak"},
        "nie słownik",
    ]
    slots = lf.parse_slots(raw)
    assert len(slots) == 3, slots
    assert [s.watts for s in slots] == [1000.0, 1000.0, 999.0]
    assert slots[-1].watts == 999.0  # ostatni wpis wygrywa duplikat
    assert slots[0].day.isoformat() == "2026-11-23"


def test_slot_energy() -> None:
    """1000 W przez pół godziny to 0,5 kWh."""
    slots = lf.parse_slots(_slots(DAY, 2, 1000.0))
    assert lf.slot_minutes(slots) == 30.0
    assert lf.energy_kwh(slots) == 1.0
    assert lf.energy_kwh([]) == 0.0


def test_build_today_is_forecast_only() -> None:
    """Część miniona z migawki 00:00, reszta z bieżącej prognozy."""
    midnight = _slots(DAY, 48, 1000.0)          # 24 kWh w całej dobie
    current = _slots(DAY, 11, 2000.0, start_hour=18, start_minute=30)  # 11 kWh
    result = lf.build_today(midnight, current, DAY.replace(hour=19))

    assert result["past_slots"] == 37, result      # 00:00–18:00
    assert result["future_slots"] == 11, result    # 18:30–23:30
    assert result["past_kwh"] == 18.5, result
    assert result["future_kwh"] == 11.0, result
    assert result["total_kwh"] == 29.5, result
    assert result["complete"] is True, result
    assert result["split_at"].startswith("2026-11-23T18:30:00"), result
    assert result["last_slot"].startswith("2026-11-23T23:30:00"), result


def test_split_at_is_stable_without_current_forecast() -> None:
    midnight = _slots(DAY, 48, 1000.0)
    early = lf.build_today(midnight, [], DAY.replace(hour=20, minute=11, second=5))
    late = lf.build_today(midnight, [], DAY.replace(hour=20, minute=29, second=55))
    assert early["split_at"] == "2026-11-23T20:30:00+01:00", early
    assert late["split_at"] == early["split_at"], late
    assert early["total_kwh"] == late["total_kwh"], (early, late)
    assert early["past_slots"] == 41, early  # 00:00–20:00 włącznie


def test_build_today_without_snapshot_is_incomplete() -> None:
    """Brak migawki → tylko reszta dnia i wyraźna flaga niepełności."""
    current = _slots(DAY, 11, 2000.0, start_hour=18, start_minute=30)
    result = lf.build_today([], current, DAY.replace(hour=19))
    assert result["total_kwh"] == 11.0, result
    assert result["past_slots"] == 0, result
    assert result["complete"] is False, result


def test_build_tomorrow() -> None:
    """Jutro = pełne 24 h z bieżącego horyzontu."""
    raw = _slots(DAY, 48, 1000.0) + _slots(
        DAY + timedelta(days=1), 48, 1500.0
    )
    result = lf.build_tomorrow(raw, DAY.replace(hour=19))
    assert result["day"] == "2026-11-24", result
    assert result["slots"] == 48, result
    assert result["total_kwh"] == 36.0, result
    assert result["complete"] is True, result

    partial = lf.build_tomorrow(
        _slots(DAY + timedelta(days=1), 24, 1500.0), DAY.replace(hour=19)
    )
    assert partial["complete"] is False, partial
    assert partial["total_kwh"] == 18.0, partial


def main() -> None:
    checks = [
        test_parse_slots,
        test_slot_energy,
        test_build_today_is_forecast_only,
        test_split_at_is_stable_without_current_forecast,
        test_build_today_without_snapshot_is_incomplete,
        test_build_tomorrow,
    ]
    for check in checks:
        check()
        print(f"OK  {check.__name__}")
    print(f"\n{len(checks)} testów logiki prognozy zużycia — wszystkie przeszły.")


if __name__ == "__main__":
    main()
