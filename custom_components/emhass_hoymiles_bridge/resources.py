"""Synchronizacja zasobu Lovelace przez żywą kolekcję (tryb storage).

Nie edytuje `.storage/lovelace_resources` bezpośrednio: używa tego samego
obiektu kolekcji, którego używa websocket API Lovelace, więc pamięć i
odroczony zapis pozostają spójne.
"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from .resource_logic import is_legacy_resource, plan_resource_sync

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)

# Stare adresy modułu: po zmianie nazwy pliku zasób Lovelace zostaje
# wskazany na nieistniejący URL, więc sprzątamy go przy migracji.
_LEGACY_RESOURCE_PATHS = (
    "/emhass_hoymiles_bridge_frontend/hoymiles-rce-chart-card.bridge.js",
    "/local/hoymiles-rce-chart-card.bridge.js",
)


async def async_sync_frontend_resource(hass: "HomeAssistant", url: str) -> bool:
    """Dodaj/zaktualizuj nasz zasób Lovelace. False = brak trybu storage.

    Zwraca True także wtedy, gdy nic nie było do zmiany (zasób już jest).
    """
    try:
        from homeassistant.components.lovelace.const import (
            CONF_RESOURCE_TYPE_WS,
            LOVELACE_DATA,
            MODE_STORAGE,
        )
    except ImportError:  # pragma: no cover - zależy od wersji HA
        return False

    lovelace = hass.data.get(LOVELACE_DATA)
    if lovelace is None or lovelace.resource_mode != MODE_STORAGE:
        return False
    resources = getattr(lovelace, "resources", None)
    if resources is None:
        return False

    # Publiczna ścieżka odczytu ładuje leniwą kolekcję przed inspekcją.
    await resources.async_get_info()
    items = list(resources.async_items())
    plan = plan_resource_sync(items, url)
    if plan.update_id is not None:
        await resources.async_update_item(
            plan.update_id, dict(plan.update_payload or {})
        )
    for resource_id in plan.delete_ids:
        await resources.async_delete_item(resource_id)
    if plan.create:
        await resources.async_create_item(
            {"url": url, CONF_RESOURCE_TYPE_WS: "module"}
        )
    # Po utworzeniu kanonicznego wpisu usuń stare adresy modułu.
    for item in items:
        if not isinstance(item, dict):
            continue
        item_url = str(item.get("url") or "")
        canonical_base = url.partition("?")[0]
        # Stare adresy modułu oraz duplikaty tego samego adresu bez ?v=.
        # `plan.update_id` to wpis, który właśnie zaktualizowaliśmy do
        # kanonicznego URL-a — nie wolno go usuwać na podstawie starej listy.
        duplicate = (
            item.get("id") != plan.update_id
            and item_url != url
            and item_url.partition("?")[0] == canonical_base
        )
        if not duplicate and not is_legacy_resource(
            item_url, _LEGACY_RESOURCE_PATHS, url
        ):
            continue
        resource_id = item.get("id")
        if isinstance(resource_id, str):
            await resources.async_delete_item(resource_id)
    return True
