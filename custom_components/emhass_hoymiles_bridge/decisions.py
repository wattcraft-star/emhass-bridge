"""Bufor ostatnich decyzji EMS — czysta logika, bez HA."""
from __future__ import annotations

from typing import Any

MAX_DECISIONS = 10


def append_decision(buffer: list[dict[str, Any]], entry: dict[str, Any]) -> bool:
    """Dodaj decyzję na początek bufora. Zwraca False przy pominięciu duplikatu.

    Porównujemy wyzwalacz, akcję i powód — ten sam powód zgłaszany co tick
    60 s nie powinien zapchać historii ani wywoływać zapisu encji.
    """
    if buffer:
        last = buffer[0]
        if (
            last.get("wyzwalacz"),
            last.get("akcja"),
            last.get("powod"),
        ) == (
            entry.get("wyzwalacz"),
            entry.get("akcja"),
            entry.get("powod"),
        ):
            last["czas"] = entry.get("czas")
            return False
    buffer.insert(0, entry)
    del buffer[MAX_DECISIONS:]
    return True
