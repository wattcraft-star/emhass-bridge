"""Selekty mostu (E2): funkcja celu EMHASS."""
from __future__ import annotations

from typing import Any

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import costfun as costfun_logic
from .const import DOMAIN, ENTITY_COST_FUNCTION
from .entity import BridgeEntity
from .hub import BridgeHub


class BridgeCostFunctionSelect(BridgeEntity, SelectEntity, RestoreEntity):
    """Funkcja celu EMHASS (`costfun`) wybierana w locie.

    `keep` oznacza: most nie wysyła parametru i EMHASS używa własnej
    konfiguracji. Wybór jest przywracany po restarcie z RestoreEntity —
    nie zapisujemy go w opcjach wpisu, żeby nie przeładowywać integracji.
    """

    _attr_has_entity_name = True
    _attr_translation_key = "cost_function"
    _attr_unique_id = "emhass_hm_bridge_cost_function"
    entity_id = ENTITY_COST_FUNCTION
    _attr_icon = "mdi:function-variant"
    _attr_options = list(costfun_logic.COST_FUNCTIONS)

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None and last.state in self._attr_options:
            self.hub.set_cost_function(last.state)

    @property
    def current_option(self) -> str:
        return self.hub.cost_function

    async def async_select_option(self, option: str) -> None:
        """Zmień tryb bez przeładowania wpisu — dotyczy kolejnego MPC."""
        if self.hub.set_cost_function(option):
            self.async_write_ha_state()

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Ostatni faktycznie użyty costfun i powód wyboru."""
        client = self.hub.emhass_client
        last = getattr(client, "last_costfun", None) if client else None
        return {
            "active_cost_function": (last or {}).get("value"),
            "reason": (last or {}).get("reason"),
            "resolved_at": (last or {}).get("at"),
        }


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Rejestracja selektów mostu."""
    hub: BridgeHub = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        [
            BridgeCostFunctionSelect(hub),
        ]
    )
