"""Czysta logika sterowania ładowarką według planu EMHASS.

Moduł nie zna Home Assistant — operuje na liczbach i napisach, dzięki czemu
da się go przetestować offline (jak `plan.py`, `prices.py`, `setters.py`).

Plan ładowania to obciążenie oddeferrable w EMHASS-ie:
  * `sensor.p_deferrable0`       — planowana moc ładowania w bieżącym kroku,
  * `sensor.p_deferrable0_state` — stan polecenia ładowania (off/on/variable).

Most włącza encję ładowarki, gdy plan przewiduje ładowanie, i wyłącza ją
przy postoju. Gdy użytkownik wyłączy sterowanie automatyczne, most nie dotyka
ładowarki w ogóle.
"""
from __future__ import annotations

import math
from typing import Any

STATE_ON = "on"
STATE_OFF = "off"

# Plan mocy poniżej tej wartości (W) to postój.
POWER_ON_THRESHOLD_W = 0.0


def desired_charger_state(
    planned_power: float | None,
    current_state: str | None,
) -> str | None:
    """Jak ustawić ładowarkę.

    :param planned_power: planowana moc ładowania w watach (`None` = brak
        odczytu planu — wtedy nic nie robimy).
    :param current_state: stan encji ładowarki (`None` = encja nie istnieje).
    :return: ``"on"``, ``"off"`` albo ``None`` (nic nie zmieniaj).
    """
    if planned_power is None or current_state is None:
        return None
    if planned_power > POWER_ON_THRESHOLD_W:
        return None if current_state == STATE_ON else STATE_ON
    return STATE_OFF if current_state == STATE_ON else None


def should_follow(auto: bool, charger_entity: str) -> bool:
    """Czy most ma sterować ładowarką w tej chwili."""
    return bool(auto) and bool(charger_entity)


def should_write_current(
    current_value: Any, target_a: float, step_a: float = 1.0
) -> bool:
    """Czy zapisać prąd: tylko przy realnej zmianie (ochrona EEPROM ładowarki).

    Nieznana wartość bieżąca → True (trzeba ustawić), ale runtime i tak
    pomija encję niedostępną.
    """
    try:
        current = float(current_value)
    except (TypeError, ValueError):
        return True
    return abs(float(target_a) - current) >= max(float(step_a), 0.1)


def system_voltage(phases: float, voltage_per_phase: float) -> float:
    """Napięcie zastępcze mocy: liczba faz × napięcie fazowe [V]."""
    return max(float(phases) * float(voltage_per_phase), 1.0)


def planned_current_a(
    planned_power_w: float | None,
    *,
    phases: float = 1,
    voltage: float = 230,
    min_current_a: float = 6,
    max_current_a: float = 16,
    step_a: float = 1,
) -> float:
    """Prąd ładowania [A] dla planowanej mocy; 0 = wyłącz ładowanie.

    P = fazy × napięcie × I. Gdy plan nie osiąga mocy minimalnej ładowarki,
    zwracamy 0 (lepiej nie ładować niż przekroczyć plan). Wartość jest
    zaokrąglana **w dół** do kroku ładowarki i ograniczona do [min, max].
    """
    if planned_power_w is None:
        return 0.0
    try:
        power = float(planned_power_w)
    except (TypeError, ValueError):
        return 0.0
    if power <= 0:
        return 0.0
    raw = power / system_voltage(phases, voltage)
    minimum = max(float(min_current_a), 0.0)
    maximum = max(float(max_current_a), minimum)
    if raw < minimum:
        return 0.0
    step = float(step_a) if step_a else 1.0
    stepped = math.floor(raw / step) * step
    return max(minimum, min(stepped, maximum))
