"""Czysta logika trwałych statystyk zapisów EEPROM (bez Home Assistant).

Zainspirowane projektem jannowakk/ha-smart-storage-ems (licencja AGPL-3.0).
Archiwizuje dobowe liczniki potwierdzonych bloków zapisu i wylicza realne
tempo dobowego zużycia EEPROM oraz porównania miesięczne i roczne.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any

DEFAULT_KEEP_DAYS = 400
DEFAULT_RATE_WINDOW = 30
DEFAULT_WARN_RATIO = 0.7
DEFAULT_MIN_SAMPLES = 3


def _parse_day(value: object) -> date | None:
    """Data ISO albo obiekt date; None przy błędzie."""
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None


def _as_count(value: object) -> int:
    """Nieujemna liczba całkowita z dowolnej wartości liczbowej."""
    try:
        return max(0, int(float(value)))
    except (TypeError, ValueError):
        return 0


def archive_day(days: dict[str, int], day_iso: str, count: int) -> dict[str, int]:
    """Zapisz stan licznika dla jednego dnia (idempotentne nadpisanie).

    `count` to pełny dorobek danego dnia (nie przyrost), więc wielokrotne
    archiwizowanie tego samego dnia nie podwaja statystyki. Dni bez zapisów
    nie zajmują miejsca w magazynie.
    """
    parsed = _parse_day(day_iso)
    if parsed is None:
        return dict(days)
    out = dict(days)
    key = parsed.isoformat()
    amount = _as_count(count)
    if amount > 0:
        out[key] = amount
    else:
        out.pop(key, None)
    return out


def prune(
    days: dict[str, int], today: date | str, keep_days: int = DEFAULT_KEEP_DAYS
) -> dict[str, int]:
    """Zostaw tylko dni z ostatnich `keep_days` (do porównania YoY)."""
    anchor = _parse_day(today)
    if anchor is None:
        return dict(days)
    cutoff = anchor - timedelta(days=max(1, int(keep_days)))
    out: dict[str, int] = {}
    for key, raw in days.items():
        parsed = _parse_day(key)
        amount = _as_count(raw)
        if parsed is not None and parsed >= cutoff and amount > 0:
            out[parsed.isoformat()] = amount
    return out


def normalize_days(
    raw: Any, today: date | str, keep_days: int = DEFAULT_KEEP_DAYS
) -> dict[str, int]:
    """Oczyść i przytnij słownik dni wczytany z magazynu HA Store."""
    if not isinstance(raw, dict):
        return {}
    clean = {
        str(key): _as_count(value)
        for key, value in raw.items()
        if _parse_day(key) is not None
    }
    return prune(clean, today, keep_days)


def _delta_pct(current: int, previous: int) -> float | None:
    """Zmiana procentowa względem poprzedniego okresu; None gdy brak bazy."""
    if previous <= 0:
        return None
    return round((current - previous) * 100.0 / previous, 1)


def summarize(
    days: dict[str, int],
    today: date | str,
    budget: int,
    *,
    today_count: int = 0,
    today_iso: str | None = None,
    rate_window: int = DEFAULT_RATE_WINDOW,
    warn_ratio: float = DEFAULT_WARN_RATIO,
    min_samples: int = DEFAULT_MIN_SAMPLES,
) -> dict[str, Any]:
    """Podsumowanie zapisów EEPROM i ocena realnego tempa dobowego.

    `today_count` to bieżący (jeszcze niezarchiwizowany) licznik dnia
    wskazywanego przez `today_iso` — domyślnie dzisiejszego. Tempo dobowego
    liczymy po **dniach kalendarzowych** (dni bez zapisów też się liczą),
    żeby oddawać rzeczywiste zużycie EEPROM, a nie tylko dni aktywne.
    """
    anchor = _parse_day(today)
    if anchor is None:
        anchor = date.today()
    live_day = _parse_day(today_iso) if today_iso else anchor
    if live_day is None:
        live_day = anchor

    merged = {
        key: _as_count(amount)
        for key, amount in days.items()
        if _parse_day(key) is not None
    }
    live_amount = _as_count(today_count)
    if live_amount > 0:
        merged[live_day.isoformat()] = live_amount

    cur_month = anchor.strftime("%Y-%m")
    prev_year = anchor.year - 1
    prev_month_date = (anchor.replace(day=1) - timedelta(days=1))
    prev_month = prev_month_date.strftime("%Y-%m")

    month = month_prev = year = year_prev = total = 0
    for key, amount in merged.items():
        total += amount
        if key[:7] == cur_month:
            month += amount
        elif key[:7] == prev_month:
            month_prev += amount
        if key[:4] == str(anchor.year):
            year += amount
        elif key[:4] == str(prev_year):
            year_prev += amount

    window = max(1, int(rate_window))
    window_start = anchor - timedelta(days=window - 1)
    first_day = min((_parse_day(key) for key in merged), default=None)
    effective_start = max(first_day, window_start) if first_day else window_start
    n_days = (anchor - effective_start).days + 1
    window_total = sum(
        amount
        for key, amount in merged.items()
        if (parsed := _parse_day(key)) is not None
        and effective_start <= parsed <= anchor
    )

    rate: float | None = None
    if first_day is not None and n_days >= max(1, int(min_samples)):
        rate = round(window_total / n_days, 2)

    threshold = round(max(1, int(budget)) * float(warn_ratio), 2)
    return {
        "dzis": merged.get(anchor.isoformat(), 0),
        "miesiac": month,
        "miesiac_poprzedni": month_prev,
        "miesiac_delta_pct": _delta_pct(month, month_prev),
        "rok": year,
        "rok_poprzedni": year_prev,
        "rok_delta_pct": _delta_pct(year, year_prev),
        "lacznie": total,
        "tempo_dobowe": rate,
        "prog_ostrzezenia": threshold,
        "ostrzezenie": rate is not None and rate > threshold,
        "dni_probek": n_days if rate is not None else 0,
        "okno_dni": window,
    }
