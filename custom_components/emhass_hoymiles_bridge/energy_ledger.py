"""Czysta logika bilansu energii i kosztów (bez Home Assistant)."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class LedgerDelta:
    """Przyrost bilansu w jednym kroku."""

    import_kwh: float = 0.0
    export_kwh: float = 0.0
    cost: float = 0.0
    revenue: float = 0.0

    @property
    def net(self) -> float:
        """Wynik pieniężny: przychód minus koszt."""
        return round(self.revenue - self.cost, 4)


def _number(value: object) -> float | None:
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _price(value: object) -> float:
    number = _number(value)
    return number if number is not None and number > 0 else 0.0


def counter_delta(previous: object, current: object) -> float:
    """Przyrost licznika kWh; spadek oznacza reset licznika (nowa doba)."""
    prev = _number(previous)
    cur = _number(current)
    if prev is None or cur is None or cur < 0:
        return 0.0
    return cur if cur < prev else cur - prev


def settle(
    import_delta_kwh: object,
    export_delta_kwh: object,
    buy_price: object,
    sell_price: object,
) -> LedgerDelta:
    """Wyceń przyrost importu i eksportu (ceny w PLN/kWh)."""
    imported = max(_number(import_delta_kwh) or 0.0, 0.0)
    exported = max(_number(export_delta_kwh) or 0.0, 0.0)
    return LedgerDelta(
        import_kwh=round(imported, 4),
        export_kwh=round(exported, 4),
        cost=round(imported * _price(buy_price), 4),
        revenue=round(exported * _price(sell_price), 4),
    )


def add(left: LedgerDelta, right: LedgerDelta) -> LedgerDelta:
    """Suma dwóch przyrostów bilansu."""
    return LedgerDelta(
        import_kwh=round(left.import_kwh + right.import_kwh, 4),
        export_kwh=round(left.export_kwh + right.export_kwh, 4),
        cost=round(left.cost + right.cost, 4),
        revenue=round(left.revenue + right.revenue, 4),
    )


def day_changed(stored_day: object, today: object) -> bool:
    """Czy licznik dobowy pochodzi z innego dnia."""
    return str(stored_day or "") != str(today or "")
