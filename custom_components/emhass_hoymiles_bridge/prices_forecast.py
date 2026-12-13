"""Czysta logika prognozy cen z zewnętrznych API i profili tygodniowych.

Moduł jest testowalny offline — bez importów Home Assistant.
Warstwa HTTP (pobieranie z rdn.jest.pro) jest w emhass_client.py.

Źródła ogona:
  - rdn.jest.pro: prognoza RDN (proxy RCE), ~16 dni, bez klucza API
  - same_weekday: ceny z tego samego dnia tygodnia sprzed tygodnia
  - typical_day: mediana z ostatnich 3 dni (z prices.py)
  - hold_last: ostatnia znana cena (z prices.py)

LEAR (rce_forecast) jest źródłem wewnętrznym — próbuje się pierwszy dla D+1,
jeśli jest włączony i dostępny. Nie jest częścią tego modułu.
"""

from __future__ import annotations

import logging
import math

_LOGGER = logging.getLogger(__name__)

from datetime import datetime, timedelta, timezone, tzinfo
from statistics import median
from typing import Any, Callable, Mapping, Sequence

from .prices import PROFILE_SLOT_MIN

WEEKDAY_PROFILE_WEEKS = 1


# ---------------------------------------------------------------------------
# Normalizacja prognozy rdn.jest.pro
# ---------------------------------------------------------------------------


def normalize_rdn_forecast(
    raw: Any,
    *,
    now: datetime,
    horizon_h: float,
    tz: tzinfo,
    step_min: int = PROFILE_SLOT_MIN,
) -> list[dict[str, Any]]:
    """Odpowiedź rdn.jest.pro → posortowana lista {start, end, buy, sell}.

    rdn.jest.pro zwraca:
    {
      "predictions": {
        "2026-10-27T00:00:00Z": {
          "avg_price": {"value": 455.3, "confidence": 0.81, ...},
          "min_price": {"value": 430.1, ...},
          "max_price": {"value": 502.7, ...}
        }
      }
    }

    Konwersja: PLN/MWh → PLN/kWh (÷1000). RDN traktujemy jako proxy RCE.
    Zwracamy tylko sloty z przyszłości (start >= now).
    """
    if not isinstance(raw, Mapping):
        return []
    predictions = raw.get("predictions")
    if not isinstance(predictions, Mapping):
        return []

    horizon_end = now + timedelta(hours=horizon_h)
    out: list[dict[str, Any]] = []

    for ts_raw, data in predictions.items():
        if not isinstance(data, Mapping):
            continue
        start = _parse_iso(ts_raw)
        if start is None:
            continue
        if start < now - timedelta(minutes=1):
            continue
        if start > horizon_end:
            continue

        avg = data.get("avg_price")
        if not isinstance(avg, Mapping):
            continue
        value = _to_float(avg.get("value"))
        if value is None:
            continue
        price = value / 1000.0  # PLN/MWh → PLN/kWh

        end = start + timedelta(minutes=step_min)
        out.append({
            "start": start,
            "end": end,
            "buy": price,
            "sell": price,
        })

    out.sort(key=lambda e: e["start"])
    return out


def _parse_iso(value: Any) -> datetime | None:
    """Parsuje znacznik ISO-8601 (UTC) → aware datetime."""
    if not isinstance(value, str):
        return None
    try:
        # Obsługa 'Z' na końcu
        if value.endswith("Z"):
            value = value[:-1] + "+00:00"
        dt = datetime.fromisoformat(value)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except (ValueError, TypeError):
        return None


def _to_float(value: Any) -> float | None:
    """Konwersja na float (None przy błędzie)."""
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# Profil z tego samego dnia tygodnia sprzed tygodnia
# ---------------------------------------------------------------------------


def build_same_weekday_profile(
    samples: Sequence[tuple[datetime, float]],
    target_date: datetime,
    tz: tzinfo,
    *,
    weeks: int = WEEKDAY_PROFILE_WEEKS,
) -> dict[int, float]:
    """Profil cenowy z tego samego dnia tygodnia, `weeks` tygodni wstecz.

    Bierze ceny z dnia (target_date - weeks*7 dni) i buduje profil
    slot doby → cena. Jeśli brak danych dla tego dnia, próbuje
    weeks+1, weeks+2, ... (max 4 tygodnie wstecz).

    `samples` — historia sensora ceny: pary (znacznik aware, cena).
    """
    target_dow = target_date.weekday()
    now = target_date

    for w in range(1, 5):
        lookback_date = target_date - timedelta(weeks=w)
        if lookback_date.weekday() != target_dow:
            continue
        # Zbierz ceny z tego dnia
        day_start = lookback_date.replace(hour=0, minute=0, second=0, microsecond=0)
        day_end = day_start + timedelta(days=1)

        collected: dict[int, list[float]] = {}
        for ts, price in samples:
            if price is None:
                continue
            if day_start <= ts < day_end:
                local = ts.astimezone(tz)
                key = local.hour * 4 + local.minute // PROFILE_SLOT_MIN
                collected.setdefault(key, []).append(float(price))

        if collected:
            return {
                key: float(median(values)) for key, values in collected.items()
            }

    return {}


# ---------------------------------------------------------------------------
# Day-aware filling
# ---------------------------------------------------------------------------
