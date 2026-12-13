"""Wspólna baza encji mostu (E2): jedno urządzenie + odświeżanie z huba."""
from __future__ import annotations

from typing import Any

from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity

from .const import DOMAIN, NAME
from .hub import BridgeHub


class BridgeEntity(Entity):
    """Baza: grupowanie pod urządzeniem mostu i sygnał odświeżenia huba.

    `_attr_has_entity_name = False`. Encje podają pełne `entity_id`
    (stałe ENTITY_* z const.py) jako sugestię rejestracji — HA nie dokleja
    wtedy prefiksu nazwy urządzenia (poprawka 2026-10-18; bez tego HA
    2026.10 składał id z nazwy urządzenia i nazwy encji).
    Patrz docs/E0_DESIGN.md §3a/§5.
    """

    _attr_has_entity_name = False
    _attr_should_poll = False

    def __init__(self, hub: BridgeHub) -> None:
        self.hub = hub
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, hub.entry.entry_id)},
            name=NAME,
        )
        self._attrs_key: dict[str, Any] | None = None
        self._attrs_cache: dict[str, Any] = {}

    def stable_attrs(
        self, attrs: dict[str, Any], volatile: set[str]
    ) -> dict[str, Any]:
        """Zwróć atrybuty tylko przy zmianie treści — bez churnu w recorderze.

        HA pomija `state_changed`, gdy stan i atrybuty są identyczne
        (`homeassistant/core.py`: `same_state and same_attr`). Pola z
        `volatile` (znaczniki czasu/wieku) nie biorą udziału w porównaniu,
        więc tick 60 s nie zapisuje wiersza, gdy decyzja mostu stoi.
        """
        key = {k: v for k, v in attrs.items() if k not in volatile}
        if key == self._attrs_key:
            return self._attrs_cache
        self._attrs_key = key
        self._attrs_cache = attrs
        return attrs

    async def async_added_to_hass(self) -> None:
        """Podłącz do sygnału huba."""
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(self.hass, self.hub.signal, self._handle_update)
        )

    @callback
    def _handle_update(self) -> None:
        """Zapisz przeliczony stan po sygnale huba."""
        self.async_write_ha_state()
