"""Klasyfikacja publikacji encji EMHASS — czysta logika, bez HA.

`confirmed` to ścisłe potwierdzenie: znacznik `last_updated` sondy jest
nowszy niż początek przeliczenia. `last_reported` służy wyłącznie do
opisu sytuacji, w której wartość sondy się nie zmieniła (np. `optim_status`
zostało „Optimal") — nie wystarcza do uznania treści za świeżą.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any


def classify_publication(
    *,
    exists: bool,
    state: str | None,
    last_updated: datetime | None,
    last_reported: datetime | None,
    fresh_after: datetime | None,
    call_ok: bool = True,
) -> dict[str, Any]:
    """Zwróć słownik `confirmed` / `status` / `note` dla wyniku przeliczenia."""
    if not call_ok:
        return {
            "confirmed": False,
            "status": "failed",
            "note": "wywołanie publish-data nie powiodło się",
        }
    if not exists:
        return {
            "confirmed": False,
            "status": "missing",
            "note": "brak encji sondy planu po publish-data",
        }
    if fresh_after is None:
        return {
            "confirmed": True,
            "status": "fresh",
            "note": "encja sondy istnieje (bez wymagania świeżości)",
        }
    if last_updated is not None and last_updated >= fresh_after:
        return {
            "confirmed": True,
            "status": "fresh",
            "note": "last_updated sondy jest nowszy niż przeliczenie",
        }
    return {
        "confirmed": False,
        "status": "marker_stale",
        "note": (
            f"wartość {state!r} bez zmiany — last_updated {last_updated}, "
            f"last_reported {last_reported}. Publikacja mogła nastąpić, "
            "ale znacznik zmiany nie potwierdza treści z tego przebiegu."
        ),
    }
