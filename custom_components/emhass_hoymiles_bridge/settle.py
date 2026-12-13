"""Decyzja o odroczeniu oceny transakcji EMS — czysta logika, bez HA."""
from __future__ import annotations


def settle_decision(
    first_at: float | None,
    now: float,
    delay: float,
    max_wait: float,
) -> tuple[bool, float, float]:
    """Zwróć `(wykonaj teraz, opóźnienie, pierwszy_czas)`.

    Kolejne wyzwalacze w oknie resetują timer (zwracane opóźnienie jest
    pełne), ale `max_wait` gwarantuje, że ocena nie będzie odkładana
    w nieskończoność przy częstych zmianach encji.
    """
    if first_at is None:
        return False, delay, now
    if now - first_at >= max_wait:
        return True, 0.0, first_at
    return False, delay, first_at
