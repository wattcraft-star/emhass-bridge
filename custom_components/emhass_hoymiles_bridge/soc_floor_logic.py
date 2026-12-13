"""Czysta logika dynamicznej podłogi SOC mostu EMHASS↔Hoymiles.

Żadnych zależności od Home Assistant — encje czyta i ważuje ``hub.py``,
ta logika dostaje już znormalizowane liczby. Wzór zimowy to wariant
jannowakk/ha-smart-storage-ems z własną bazą z encji mostu:

    zima:  max(baza, 35% + clamp(-temp/20, 0, 1) * 15 pp)
    lato:  baza

Wynik jest o 5 pp niższy niż u jannowakk w całym zakresie mrozu.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

WINTER_MONTHS = (10, 11, 12, 1, 2, 3)

TEMP_MIN_C = -40.0
TEMP_MAX_C = 60.0
TEMP_MAX_AGE_S = 1800.0          # czujnik: 30 min
WEATHER_TEMP_MAX_AGE_S = 21600.0  # encja weather.*: 6 h

SUNNY_MIN_KWH = 0.5
SUNNY_MIN_POWER_W = 100.0
DARK_RATIO = 0.35
DARK_MIN_KWH = 0.5

WINTER_BASE_PP = 35.0
FROST_SPAN_PP = 15.0
FROST_TEMP_SPAN_C = 20.0
EARLY_ALERT_PP = 30.0
ACTIVE_ALERT_PP = 35.0
FROST_ALERT_PP = 5.0
FLOOR_CAP_PP = 55.0
ROUND_STEP_PP = 0.5
DEFAULT_BASE_PP = 17.0


def to_float(value: Any, default: float | None = None) -> float | None:
    """Liczba z dowolnej wartości encji albo `default`."""
    if isinstance(value, bool):
        return default
    try:
        result = float(value)
    except (TypeError, ValueError):
        return default
    return result if result == result and abs(result) != float("inf") else default


def valid_temperature(
    value: Any, *, age_s: float | None = None, weather: bool = False
) -> bool:
    """Czy odczyt temperatury nadaje się do wzoru."""
    temp = to_float(value, None)
    if temp is None or not TEMP_MIN_C <= temp <= TEMP_MAX_C:
        return False
    if age_s is None:
        return True
    limit = WEATHER_TEMP_MAX_AGE_S if weather else TEMP_MAX_AGE_S
    return 0.0 <= age_s <= limit


def pick_temperature(
    entries: Sequence[Mapping[str, Any]],
) -> tuple[float | None, str | None, str]:
    """Wybierz pierwszą ważną temperaturę z listy (fallback łańcuchowy).

    `entries`: słowniki ``entity_id``, ``value``, opcjonalnie ``age_s``
    i ``weather``. Zwraca ``(wartość, entity_id, powód)``.
    """
    for entry in entries:
        value = to_float(entry.get("value"), None)
        age = to_float(entry.get("age_s"), None)
        weather = bool(entry.get("weather"))
        if not valid_temperature(value, age_s=age, weather=weather):
            continue
        return value, str(entry.get("entity_id") or ""), "temperatura"
    return None, None, "brak_waznej_temperatury"


def alert_level(
    entity_id: str, friendly_name: str = "", companion_exists: bool = False
) -> str:
    """„early" (30%) / „active" (35%) dla encji ostrzeżenia.

    Gdy encja nie ma bliźniaka i nie niesie słowa „aktywne", traktujemy ją
    jako aktywną — konserwatywny wyższy próg.
    """
    text = f"{entity_id} {friendly_name}".lower()
    if "aktywne" in text or "active" in text:
        return "active"
    return "early" if companion_exists else "active"


def compute_dynamic_floor(
    *,
    base: float | None = DEFAULT_BASE_PP,
    temp: float | None = None,
    pv_today: float | None = None,
    pv_tomorrow: float | None = None,
    pv_now: float | None = None,
    month: int = 1,
    alert_early: bool = False,
    alert_active: bool = False,
    frost_alert: bool = False,
) -> dict[str, Any]:
    """Wylicz podłogę SOC i diagnostykę dla jednego cyklu."""
    baza = to_float(base, DEFAULT_BASE_PP) or DEFAULT_BASE_PP
    today = to_float(pv_today, 0.0) or 0.0
    tomorrow = to_float(pv_tomorrow, None)
    moc = to_float(pv_now, 0.0) or 0.0

    sunny = today >= SUNNY_MIN_KWH and moc >= SUNNY_MIN_POWER_W
    winter = month in WINTER_MONTHS or not sunny
    dark = tomorrow is None or tomorrow < max(DARK_RATIO * today, DARK_MIN_KWH)

    frost = 0.0
    if temp is not None:
        frost = max(0.0, min(1.0, (0.0 - temp) / FROST_TEMP_SPAN_C))

    floor = baza
    if winter:
        floor = max(baza, WINTER_BASE_PP + frost * FROST_SPAN_PP)
    if dark:
        floor = max(floor, ACTIVE_ALERT_PP)
    if alert_early:
        floor = max(floor, EARLY_ALERT_PP)
    if alert_active:
        floor = max(floor, ACTIVE_ALERT_PP)
    if frost_alert:
        floor += FROST_ALERT_PP

    floor = min(max(floor, baza), FLOOR_CAP_PP)
    floor = round(floor / ROUND_STEP_PP) * ROUND_STEP_PP

    reasons: list[str] = []
    if winter:
        reasons.append("zima")
        if frost > 0:
            reasons.append(f"mróz:-{frost * FROST_TEMP_SPAN_C:.1f}C")
    else:
        reasons.append("lato")
    if dark:
        reasons.append("ciemne_jutro")
    if alert_early:
        reasons.append("ostrzezenie")
    if alert_active:
        reasons.append("alert_aktywny")
    if frost_alert:
        reasons.append("alert_mrozu")
    if floor >= FLOOR_CAP_PP:
        reasons.append("cap")

    formula_parts = [f"baza {baza:g}"]
    if winter:
        formula_parts.append(f"zima 35+{frost * FROST_TEMP_SPAN_C:.1f}/20*15")
    else:
        formula_parts.append("lato baza")
    if dark:
        formula_parts.append("jutro < max(0,35*dziś, 0,5) -> 35")
    if alert_early:
        formula_parts.append("ostrzeżenie -> 30")
    if alert_active:
        formula_parts.append("alert -> 35")
    if frost_alert:
        formula_parts.append("alert mrozu +5")
    formula_parts.append(f"cap {FLOOR_CAP_PP:g}")
    formula_parts.append(f"wynik {floor:g}")

    return {
        "floor": float(round(floor, 1)),
        "base": float(baza),
        "winter": bool(winter),
        "sunny": bool(sunny),
        "dark": bool(dark),
        "frost_factor": float(round(frost, 3)),
        "pv_today_kwh": float(round(today, 3)),
        "pv_tomorrow_kwh": None if tomorrow is None else float(round(tomorrow, 3)),
        "reason": ", ".join(reasons),
        "formula": "; ".join(formula_parts),
    }
