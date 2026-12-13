"""Wybór funkcji celu EMHASS (`costfun`) — czysta logika, bez HA.

Moduł czyta krótkie wektory cen z payloadu zbudowanego przez `prices.py`
i zwraca wartość do wysłania jako `costfun` w `naive-mpc-optim`.

Tryby:
* `keep`    — nie wysyłamy `costfun`, EMHASS używa konfiguracji add-onu,
* `auto`    — wybór przy każdym przeliczeniu (skok RCE / sezon),
* `cost` / `profit` / `self-consumption` — wybór ręczny.

Wzorzec auto (za `ha-smart-storage-ems`):
* skok cen sprzedaży w najbliższych slotach: `max_sell > 1,6 × avg_sell`
  oraz `max_sell > 1,2 × buy_at_max` → `profit`,
* miesiąc IV–IX → `self-consumption`,
* w przeciwnym razie `cost`.
"""
from __future__ import annotations

from datetime import date, datetime
from typing import Any, Mapping, Sequence

KEEP = "keep"
AUTO = "auto"
COST = "cost"
PROFIT = "profit"
SELF_CONSUMPTION = "self-consumption"

COST_FUNCTIONS = (KEEP, AUTO, COST, PROFIT, SELF_CONSUMPTION)
SUMMER_MONTHS = (4, 5, 6, 7, 8, 9)
NEAR_SLOTS = 4


def _first_values(series: Any, count: int = NEAR_SLOTS) -> list[float]:
    """Pierwsze `count` wartości z wektora cen (dict znacznik→cena albo lista)."""
    values: list[float] = []
    if isinstance(series, Mapping):
        source = [series[key] for key in sorted(series)[:count]]
    elif isinstance(series, Sequence) and not isinstance(series, (str, bytes)):
        source = list(series[:count])
    else:
        source = []
    for item in source:
        try:
            values.append(float(item))
        except (TypeError, ValueError):
            continue
    return values


def resolve_cost_function(
    buy_prices: Any,
    sell_prices: Any,
    selected: str,
    *,
    now: datetime | date | None = None,
) -> tuple[str | None, str]:
    """Zwróć `(costfun, powód)`. `None` oznacza: nie wysyłaj parametru."""
    if selected not in COST_FUNCTIONS:
        selected = KEEP
    if selected == KEEP:
        return None, "bez zmian — EMHASS używa konfiguracji add-onu"
    if selected != AUTO:
        return selected, "wybór ręczny"

    sells = _first_values(sell_prices)
    buys = _first_values(buy_prices)
    if sells and buys:
        average = sum(sells) / len(sells)
        peak = max(sells)
        index = sells.index(peak)
        buy_at_peak = buys[min(index, len(buys) - 1)]
        if average > 0 and peak > average * 1.6 and peak > 1.2 * buy_at_peak:
            return (
                PROFIT,
                f"skok RCE: sprzedaż {peak:.2f} > 1,6×śr {average:.2f} "
                f"i > 1,2×zakup {buy_at_peak:.2f}",
            )

    month = (now or datetime.now()).month
    if month in SUMMER_MONTHS:
        return SELF_CONSUMPTION, f"miesiąc {month} — autokonsumpcja PV"
    return COST, f"miesiąc {month} — minimalizacja kosztu zakupu"
