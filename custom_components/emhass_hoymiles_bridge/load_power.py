"""Czysta logika obciążenia domu bez zmiennych odbiorów (bez Home Assistant).

Most publikuje ``sensor.emhass_hm_bridge_power_load_no_var_loads``: od
``sensor.hoymiles_actual_load_power`` (W) odejmuje moc wybranych encji, np.
ładowarki EV, żeby EMHASS nie liczył tych samych odbiorów dwa razy (jako
obciążenie bazowe i jako obciążenie oddeferrable).

Encje źródłowe mogą podawać moc w W, kW lub MW. Wynik jest zawsze w watach
i nie schodzi poniżej zera (EMHASS ma ``load_negative: false``).
"""
from __future__ import annotations

import math
from typing import Any, Iterable, Sequence

# Mnożnik do watów dla typowych jednostek mocy.
POWER_UNIT_FACTORS = {
    "w": 1.0,
    "watt": 1.0,
    "watts": 1.0,
    "kw": 1000.0,
    "kilowatt": 1000.0,
    "kilowatts": 1000.0,
    "mw": 1_000_000.0,
    "megawatt": 1_000_000.0,
}


def to_watts(value: Any, unit: Any) -> float | None:
    """Wartość mocy w watach albo None (brak liczby / nieznana jednostka)."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number):
        return None
    factor = POWER_UNIT_FACTORS.get(str(unit or "W").strip().lower())
    if factor is None:
        return None
    return number * factor


def net_load_power(
    actual_w: Any,
    entries: Sequence[tuple[str, Any, Any]],
) -> tuple[float | None, list[dict[str, Any]]]:
    """(obciążenie netto W, szczegóły) po odjęciu wybranych odbiorów.

    :param actual_w: całkowite obciążenie domu w W (None = brak odczytu).
    :param entries: kolejne (entity_id, wartość, jednostka).
    :return: wynik nieujemny, zaokrąglony do 0,1 W; szczegóły per encja.
    """
    if actual_w is None:
        return None, []
    try:
        actual = float(actual_w)
    except (TypeError, ValueError):
        return None, []
    total = 0.0
    details: list[dict[str, Any]] = []
    for entity_id, value, unit in entries:
        watts = to_watts(value, unit)
        if watts is not None:
            total += watts
        details.append(
            {
                "entity": entity_id,
                "value": value,
                "unit": unit,
                "watts": None if watts is None else round(watts, 1),
                "used": watts is not None,
            }
        )
    return max(round(actual - total, 1), 0.0), details
