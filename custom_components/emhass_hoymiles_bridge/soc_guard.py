"""Zabezpieczenie SOC przed rozładowaniem poniżej podłogi — czysta logika.

Most nie powinien przy niskim SOC wyłączać ładowania ani rozładowywać
baterii. Powinien natomiast pozwolić na zapis, który zwiększa ładowanie
(`grid_charge`) albo zatrzymuje rozładowanie (`grid_discharge → self_use`).

Histereza i opóźnienie chronią przed chwilowym błędem odczytu SOC
(np. skok 17 % → 0 %): bramka aktywuje się po 30 s ciągłego stanu poniżej
podłogi i zwalnia dopiero powyżej `floor + 2 pp`.
"""
from __future__ import annotations

GUARD_CONFIRM_S = 30.0
GUARD_RELEASE_PP = 2.0


class SocGuard:
    """Stan bramki SOC z potwierdzeniem czasowym i histerezą."""

    def __init__(self) -> None:
        self._low_since: float | None = None
        self._active = False
        self._primed = False

    @property
    def active(self) -> bool:
        return self._active

    def update(self, soc: float | None, floor: float, now: float) -> bool:
        """Zaktualizuj stan na podstawie odczytu SOC. Zwraca `active`."""
        if soc is None or soc < 0:
            # Brak wiarygodnego SOC nie może sam zablokować sterowania —
            # `compute_plan` i tak daje wtedy `standby` (brak zapisów).
            self._low_since = None
            self._active = False
            return False
        if not self._primed:
            # Pierwszy odczyt po starcie: jeśli SOC jest już poniżej podłogi,
            # aktywujemy bramkę od razu — restart nie powinien dawać mostowi
            # 30 s okna, w którym wyłącza ręczne ładowanie przy 3–7 % SOC.
            self._primed = True
            if soc < floor:
                self._active = True
                self._low_since = now
            return self._active
        if self._active:
            if soc >= floor + GUARD_RELEASE_PP:
                self._active = False
                self._low_since = None
            return self._active
        if soc < floor:
            if self._low_since is None:
                self._low_since = now
            elif now - self._low_since >= GUARD_CONFIRM_S:
                self._active = True
        else:
            self._low_since = None
        return self._active


def write_allowed(*, desired_mode: str, hw_mode: str, guard_active: bool) -> bool:
    """Czy zapis jest dozwolony przy aktywnej bramce SOC."""
    if not guard_active:
        return True
    if desired_mode == "grid_charge":
        return True
    if desired_mode == "self_use" and hw_mode == "grid_discharge":
        return True
    return False
