"""Encje przycisków mostu — ręczne wyzwalanie optymalizacji EMHASS."""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import DOMAIN, ENTITY_RECALCULATE_MPC
from .entity import BridgeEntity
from .hub import BridgeHub

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Rejestracja przycisków mostu."""
    hub: BridgeHub = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([BridgeRecalculateMpcButton(hub)])


class BridgeRecalculateMpcButton(BridgeEntity, ButtonEntity):
    """'EMHASS HM Bridge Przelicz MPC' — jedna optymalizacja EMHASS.

    Woła dokładnie ten sam klient co usługa `run_optimization`, więc
    obowiązują te same warstwy: prognoza cen, publikacja encji planu i
    odświeżenie `plan profit`. Przycisk nie omija antyfloodingu mostu —
    gdy optymalizacja jest w toku albo w backoffie, wynik to pokaże.
    """

    _attr_has_entity_name = True
    _attr_translation_key = "recalculate_mpc"
    _attr_unique_id = "emhass_hm_bridge_recalculate_mpc"
    entity_id = ENTITY_RECALCULATE_MPC
    _attr_icon = "mdi:calculator-variant"

    def __init__(self, hub: BridgeHub) -> None:
        super().__init__(hub)
        self._last_result: dict[str, Any] | None = None
        self._last_result_at: datetime | None = None
        self._running = False

    async def async_press(self) -> None:
        """Nie blokuj websocketu — optymalizacja trwa nawet 90 s."""
        if self._running:
            _LOGGER.debug("Przelicz MPC: poprzednie wywołanie jeszcze trwa")
            return
        self._running = True
        self.hass.async_create_task(self._async_run())

    async def _async_run(self) -> None:
        """Wywołaj optymalizację i zapisz wynik jako atrybuty encji."""
        client = self.hub.emhass_client
        try:
            if client is None:
                result: dict[str, Any] = {
                    "result": "unavailable",
                    "reason": "klient EMHASS nie jest gotowy",
                }
            else:
                result = await client.async_run_optimization()
        except Exception as err:  # noqa: BLE001 — błąd ma być widoczny w atrybutach
            result = {"result": "error", "reason": str(err)}
            _LOGGER.warning("Przelicz MPC: błąd optymalizacji: %s", err)
        finally:
            self._running = False

        self._last_result = result
        self._last_result_at = dt_util.utcnow()
        self.async_write_ha_state()

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Wynik ostatniego przeliczenia (bezpośrednio z klienta EMHASS)."""
        attributes: dict[str, Any] = {}
        if self._last_result:
            attributes.update(self._last_result)
        attributes["last_result_at"] = (
            self._last_result_at.isoformat() if self._last_result_at else None
        )
        return attributes
