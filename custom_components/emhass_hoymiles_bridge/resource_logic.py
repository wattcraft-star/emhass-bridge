"""Czysta logika zasobów Lovelace (bez Home Assistant).

Decyduje, co zrobić z listą zasobów, żeby w kolekcji był dokładnie jeden
wpis naszego modułu JS: utworzyć, zaktualizować adres/typ albo usunąć
duplikaty. Nie dotyka innych zasobów użytkownika.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Sequence

CONF_ID = "id"
CONF_URL = "url"
CONF_TYPE = "type"
RESOURCE_TYPE_MODULE = "module"


@dataclass(frozen=True)
class ResourceSyncPlan:
    """Plan zmian w kolekcji zasobów Lovelace."""

    create: bool = False
    update_id: str | None = None
    update_payload: dict[str, Any] | None = None
    delete_ids: tuple[str, ...] = ()


def _path(url: Any) -> str:
    """Ścieżka zasobu bez parametrów cache-busting."""
    return str(url or "").partition("?")[0]


def is_legacy_resource(
    url: Any, legacy_paths: Sequence[str], canonical_url: str
) -> bool:
    """Czy zasób to stary adres naszego modułu (do usunięcia po migracji)."""
    path = _path(url)
    canonical = _path(canonical_url)
    return path != canonical and path in {_path(item) for item in legacy_paths}


def plan_resource_sync(
    items: Sequence[Mapping[str, Any]] | None,
    url: str,
    resource_type: str = RESOURCE_TYPE_MODULE,
) -> ResourceSyncPlan:
    """Zaplanuj zmiany dla jednego zarządzanego adresu URL.

    Kanoniczny wpis to ten z dokładnym `url` i właściwym typem; jeśli go nie
    ma, bierzemy pierwszy wpis o tej samej ścieżce. Pozostałe duplikaty
    usuwamy. Inne zasoby pozostają nietknięte.
    """
    managed: list[Mapping[str, Any]] = []
    for item in items or ():
        if not isinstance(item, Mapping):
            continue
        if _path(item.get(CONF_URL)) != _path(url):
            continue
        if not isinstance(item.get(CONF_ID), str):
            continue
        managed.append(item)

    canonical = next(
        (
            item
            for item in managed
            if item.get(CONF_URL) == url and item.get(CONF_TYPE) == resource_type
        ),
        None,
    )
    if canonical is None and managed:
        canonical = managed[0]
    if canonical is None:
        return ResourceSyncPlan(create=True)

    canonical_id = str(canonical[CONF_ID])
    update: dict[str, Any] | None = None
    if canonical.get(CONF_URL) != url or canonical.get(CONF_TYPE) != resource_type:
        update = {"url": url, "res_type": resource_type}
    deletes = tuple(
        str(item[CONF_ID])
        for item in managed
        if str(item[CONF_ID]) != canonical_id
    )
    return ResourceSyncPlan(
        update_id=canonical_id if update else None,
        update_payload=update,
        delete_ids=deletes,
    )
