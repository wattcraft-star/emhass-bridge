"""Prognoza zużycia domu (LOAD) z EMHASS — czysta logika.

Moduł nie importuje Home Assistant, więc jest testowalny offline
(`tests/test_load_forecast_logic.py`). Warstwa odczytu stanów jest w `hub.py`.

Dane wejściowe to atrybut `forecasts` z `sensor.p_load_forecast`:

    [{"date": "2026-11-23T18:30:00+01:00", "p_load_forecast": "2274.0"}, ...]

Sloty są półgodzinne, więc energia slotu = moc × 0,5 h / 1000.

Prognoza „dziś” jest **w całości prognozą**: część doby, która już minęła,
odtwarzamy z migawki prognozy z początku doby (rejestrator zapisuje atrybut
`forecasts` przy każdym stanie), a resztę bierzemy z bieżącej prognozy.
Licznik zużycia nie jest używany — również jako fallback.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Iterable, Sequence

# Domyślna rozdzielczość slotu (minuty), gdy nie da się jej wyliczyć z danych.
DEFAULT_SLOT_MINUTES = 30.0
# Sensowne granice wyliczonej rozdzielczości — chronią przed śmieciem w danych.
MIN_SLOT_MINUTES = 5.0
MAX_SLOT_MINUTES = 60.0
MINUTES_PER_DAY = 24.0 * 60.0


@dataclass(frozen=True)
class Slot:
    """Pojedynczy slot prognozy: początek slotu i moc średnia w watach."""

    start: datetime
    watts: float

    @property
    def day(self) -> date:
        """Data lokalna slotu (offset pochodzi z EMHASS)."""
        return self.start.date()


def parse_slots(raw: Iterable[Any] | None) -> list[Slot]:
    """Atrybut `forecasts` → posortowane sloty (bez duplikatów i śmieci)."""
    by_start: dict[datetime, Slot] = {}
    for item in raw or []:
        if not isinstance(item, dict):
            continue
        value = item.get("p_load_forecast")
        if value is None:
            value = item.get("value")
        try:
            start = _parse_when(item.get("date") or item.get("start"))
            watts = float(value)
        except (TypeError, ValueError):
            continue
        by_start[start] = Slot(start=start, watts=watts)
    return [by_start[key] for key in sorted(by_start)]


def _parse_when(value: Any) -> datetime:
    """Data slotu (ISO 8601) → datetime z offsetem.

    Brak offsetu traktujemy jako czas lokalny procesu — tak samo robi
    `datetime.astimezone()` dla daty bez strefy.
    """
    if isinstance(value, datetime):
        moment = value
    else:
        text = str(value or "").strip()
        if not text:
            raise ValueError("brak daty slotu")
        moment = datetime.fromisoformat(text.replace("Z", "+00:00"))
    if moment.tzinfo is None:
        moment = moment.astimezone()
    return moment


def slot_minutes(slots: Sequence[Slot]) -> float:
    """Rozdzielczość slotów (minuty) — mediana odstępów, z granicami."""
    starts = sorted({slot.start for slot in slots})
    deltas = sorted(
        (later - earlier).total_seconds() / 60.0
        for earlier, later in zip(starts, starts[1:])
        if (later - earlier).total_seconds() > 0
    )
    if not deltas:
        return DEFAULT_SLOT_MINUTES
    middle = deltas[len(deltas) // 2]
    return min(max(middle, MIN_SLOT_MINUTES), MAX_SLOT_MINUTES)


def energy_kwh(slots: Sequence[Slot], minutes: float | None = None) -> float:
    """Energia slotów w kWh (moc średnia × czas trwania)."""
    if not slots:
        return 0.0
    step = slot_minutes(slots) if minutes is None else minutes
    return sum(slot.watts for slot in slots) * step / 60.0 / 1000.0


def build_today(
    midnight_raw: Iterable[Any] | None,
    current_raw: Iterable[Any] | None,
    now: datetime,
) -> dict[str, Any]:
    """Pełnodobowa prognoza na dziś: migawka z 00:00 + bieżąca reszta dnia.

    Granica części to początek pierwszego slotu bieżącej prognozy — dzięki
    temu żaden slot nie jest liczony dwa razy ani pominięty. Gdy bieżącej
    prognozy brakuje, granicą jest `now`.
    """
    day = now.date()
    midnight = _day_slots(parse_slots(midnight_raw), day)
    current = _day_slots(parse_slots(current_raw), day)

    midnight_step = slot_minutes(midnight)
    current_step = slot_minutes(current)
    if current:
        boundary = current[0].start
    else:
        # Brak bieżącej prognozy (np. zaraz po restarcie EMHASS): górna granica
        # najbliższego slotu zamiast `now` z mikrosekundami. Zbiór slotów
        # przed granicą jest ten sam, ale atrybut `split_at` nie zmienia się
        # przy każdym odczycie — HA nie zapisuje wtedy identycznego stanu.
        boundary = now.replace(minute=0, second=0, microsecond=0) + timedelta(
            minutes=((now.minute // 30) + 1) * 30
        )

    past = [slot for slot in midnight if slot.start < boundary]
    future = [slot for slot in current if slot.start >= boundary]

    past_kwh = energy_kwh(past, midnight_step)
    future_kwh = energy_kwh(future, current_step)
    covered_minutes = len(past) * midnight_step + len(future) * current_step
    tolerance = max(midnight_step, current_step)

    first = past[0].start if past else (future[0].start if future else None)
    last = future[-1].start if future else (past[-1].start if past else None)
    return {
        "day": day.isoformat(),
        "total_kwh": round(past_kwh + future_kwh, 3),
        "past_kwh": round(past_kwh, 3),
        "future_kwh": round(future_kwh, 3),
        "past_slots": len(past),
        "future_slots": len(future),
        "slot_minutes": current_step,
        "complete": covered_minutes >= MINUTES_PER_DAY - tolerance,
        "first_slot": first.isoformat() if first else None,
        "last_slot": last.isoformat() if last else None,
        "split_at": boundary.isoformat() if boundary else None,
    }


def build_tomorrow(
    current_raw: Iterable[Any] | None,
    now: datetime,
) -> dict[str, Any]:
    """Prognoza na cały kolejny dzień (bieżący horyzont EMHASS)."""
    day = now.date() + timedelta(days=1)
    slots = _day_slots(parse_slots(current_raw), day)
    step = slot_minutes(slots)
    covered_minutes = len(slots) * step
    return {
        "day": day.isoformat(),
        "total_kwh": round(energy_kwh(slots, step), 3),
        "slots": len(slots),
        "slot_minutes": step,
        "complete": bool(slots) and covered_minutes >= MINUTES_PER_DAY - step,
        "first_slot": slots[0].start.isoformat() if slots else None,
        "last_slot": slots[-1].start.isoformat() if slots else None,
    }


def _day_slots(slots: Sequence[Slot], day: date) -> list[Slot]:
    """Sloty należące do wskazanej daty lokalnej."""
    return [slot for slot in slots if slot.day == day]
