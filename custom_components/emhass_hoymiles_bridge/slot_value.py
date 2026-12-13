"""Wybór wartości z wektora EMHASS według znacznika czasu — czysta logika.

EMHASS publikuje np. `battery_scheduled_power` jako listę
`{"date": "...+01:00", "p_batt_forecast": -1100}`. Stan sensora to wartość
pierwszego slotu i bywa aktualizowany o sekundy przed/po całej tablicy —
dlatego decyzję o zapisie opieramy na słocie wybranym po `date`.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any, Iterable, Mapping


def value_at(
    rows: Iterable[Any] | None,
    now: datetime,
    value_key: str,
    *,
    date_key: str = "date",
) -> Any | None:
    """Wartość ostatniego slotu, który już się rozpoczął (`date <= now`)."""
    best_time: float | None = None
    best_value: Any | None = None
    now_ts = now.timestamp()
    for row in rows or []:
        if not isinstance(row, Mapping):
            continue
        try:
            moment = datetime.fromisoformat(str(row.get(date_key, "")).replace("Z", "+00:00"))
            stamp = moment.timestamp()
        except (TypeError, ValueError):
            continue
        if stamp > now_ts:
            continue
        if best_time is None or stamp >= best_time:
            best_time = stamp
            best_value = row.get(value_key)
    return best_value
