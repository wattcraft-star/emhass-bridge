"""Włączniki mostu (E2): uzbrojenie i auto-uzbrojenie.

Parytet z input_boolean (plik 3): stan przywracany po restarcie; uzbrojenie
jest dodatkowo wymuszane na OFF przez hub przy starcie HA (fail-safe).
"""
from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .const import (
    CONF_EV_AUTO,
    CONF_PRICE_FORECAST_ENABLED,
    CONF_PRICE_GUARD_ENABLED,
    CONF_PV_FORECAST_ENABLED,
    DEFAULT_PRICE_FORECAST_ENABLED,
    DOMAIN,
    ENTITY_ARMED,
    ENTITY_AUTO_ARM,
    ENTITY_DYNAMIC_FLOOR_SEND,
    ENTITY_EV_AUTO,
    ENTITY_IMPORT_GUARD_SWITCH,
    ENTITY_PRICE_GUARD_ENABLED,
    ENTITY_PV_FORECAST_ENABLED,
)
from .entity import BridgeEntity
from .hub import BridgeHub


class BridgeSwitchBase(BridgeEntity, SwitchEntity):
    """Baza włączników: nazwy tłumaczone (has_entity_name)."""

    _attr_has_entity_name = True


class BridgeSwitch(BridgeSwitchBase, RestoreEntity):
    """Włącznik o stanie przywracanym (parytet input_boolean)."""

    def __init__(
        self,
        hub: BridgeHub,
        *,
        translation_key: str,
        unique_id: str,
        icon: str,
        entity_id: str,
    ) -> None:
        super().__init__(hub)
        self._attr_translation_key = translation_key
        self._attr_unique_id = unique_id
        self.entity_id = entity_id
        self._attr_icon = icon
        self._is_on = False

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None:
            self._is_on = last.state == STATE_ON

    @property
    def is_on(self) -> bool:
        return self._is_on

    async def async_turn_on(self, **kwargs: Any) -> None:
        if not self._is_on:
            self._is_on = True
            self.async_write_ha_state()
            self.hub.notify()

    async def async_turn_off(self, **kwargs: Any) -> None:
        if self._is_on:
            self._is_on = False
            self.async_write_ha_state()
            self.hub.notify()


class BridgeImportGuardSwitch(BridgeSwitchBase):
    """Przełącznik ImportGuard (opcja wpisu; zawsze dostępny)."""

    _attr_translation_key = "import_guard"
    _attr_unique_id = "emhass_hm_bridge_import_guard_enabled"
    entity_id = ENTITY_IMPORT_GUARD_SWITCH
    _attr_icon = "mdi:transmission-tower-import"

    @property
    def is_on(self) -> bool:
        return self.hub.import_guard_enabled

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.hub.async_set_import_guard_enabled(True)
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.hub.async_set_import_guard_enabled(False)
        self.async_write_ha_state()


class BridgeEvAutoSwitch(BridgeSwitchBase):
    """Przełącznik: most steruje ładowarką według planu EMHASS.

    Stan trzymany jest w opcjach wpisu integracji (przetrwa restart).
    Wyłączony przełącznik oznacza, że most w ogóle nie dotyka ładowarki.
    """

    def __init__(self, hub: BridgeHub) -> None:
        super().__init__(hub)
        self._attr_translation_key = "ev_auto"
        self._attr_unique_id = "emhass_hm_bridge_ev_auto"
        self.entity_id = ENTITY_EV_AUTO
        self._attr_icon = "mdi:ev-station"

    @property
    def is_on(self) -> bool:
        return self.hub.ev_auto

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.hub.async_set_ev_option(CONF_EV_AUTO, True)
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.hub.async_set_ev_option(CONF_EV_AUTO, False)
        self.async_write_ha_state()


class BridgePvForecastSwitch(BridgeSwitchBase):
    """Przełącznik: czy wysyłać prognozę PV do EMHASS.

    Stan trzymany jest w opcjach wpisu integracji (przetrwa restart).
    Wyłączony przełącznik oznacza, że EMHASS sam liczy prognozę PV
    (weather_forecast_method).
    """

    def __init__(self, hub: BridgeHub) -> None:
        super().__init__(hub)
        self._attr_translation_key = "pv_forecast"
        self._attr_unique_id = "emhass_hm_bridge_pv_forecast_enabled"
        self.entity_id = ENTITY_PV_FORECAST_ENABLED
        self._attr_icon = "mdi:solar-power-variant"

    @property
    def is_on(self) -> bool:
        return self.hub.pv_forecast_enabled

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.hub.async_set_pv_forecast_option(True)
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.hub.async_set_pv_forecast_option(False)
        self.async_write_ha_state()


class BridgeDynamicFloorSendSwitch(BridgeSwitch):
    """Włącznik: czy wysyłać dynamiczną podłogę SOC do EMHASS.

    Stan trzymany jest w RestoreEntity (jak `armed`/`auto_arm`). Kliknięcie
    nie zapisuje opcji wpisu, więc nie wywołuje przeładowania integracji.
    Wyłączony oznacza, że most nie nadpisuje parametrów baterii w
    payloadcie i lokalnie stosuje statyczną podłogę z number.
    """

    def __init__(self, hub: BridgeHub) -> None:
        super().__init__(
            hub,
            translation_key="dynamic_floor_send",
            unique_id="emhass_hm_bridge_dynamic_soc_floor_send",
            icon="mdi:battery-sync-outline",
            entity_id=ENTITY_DYNAMIC_FLOOR_SEND,
        )


class BridgeLearPriceForecastSwitch(BridgeSwitchBase):
    """Przełącznik: prognoza cen LEAR (D+1).

    Gdy włączony, most próbuje użyć LEAR jako pierwszego źródła ogona
    ceny sprzedaży (RCE) na jutro.
    """

    def __init__(self, hub: BridgeHub) -> None:
        super().__init__(hub)
        self._attr_translation_key = "lear_price_forecast"
        self._attr_unique_id = "emhass_hm_bridge_lear_price_forecast_enabled"
        self.entity_id = "switch.emhass_hm_bridge_lear_price_forecast_enabled"
        self._attr_icon = "mdi:chart-line"

    @property
    def is_on(self) -> bool:
        return self.hub.price_forecast_enabled

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.hub.async_set_price_forecast_option(True)
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.hub.async_set_price_forecast_option(False)
        self.async_write_ha_state()


class BridgePriceGuardSwitch(BridgeSwitchBase):
    """Włącza blokadę epizodów po cenie (domyślnie wyłączona)."""

    def __init__(self, hub: BridgeHub) -> None:
        super().__init__(hub)
        self._attr_translation_key = "price_guard"
        self._attr_unique_id = "emhass_hm_bridge_price_guard"
        self.entity_id = ENTITY_PRICE_GUARD_ENABLED
        self._attr_icon = "mdi:cash-off"

    @property
    def is_on(self) -> bool:
        return self.hub.price_guard_enabled

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.hub.async_set_price_guard_option(CONF_PRICE_GUARD_ENABLED, True)
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.hub.async_set_price_guard_option(CONF_PRICE_GUARD_ENABLED, False)
        self.async_write_ha_state()


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Rejestracja włączników mostu (+ referencje dla huba)."""
    hub: BridgeHub = hass.data[DOMAIN][entry.entry_id]
    armed = BridgeSwitch(
        hub,
        translation_key="armed",
        unique_id="emhass_hm_bridge_armed",
        icon="mdi:shield-lock",
        entity_id=ENTITY_ARMED,
    )
    auto_arm = BridgeSwitch(
        hub,
        translation_key="auto_arm",
        unique_id="emhass_hm_bridge_auto_arm",
        icon="mdi:shield-sync-outline",
        entity_id=ENTITY_AUTO_ARM,
    )
    hub.armed_switch = armed
    hub.auto_arm_switch = auto_arm
    dynamic_floor_send = BridgeDynamicFloorSendSwitch(hub)
    hub.dynamic_floor_send_switch = dynamic_floor_send
    async_add_entities(
        [
            armed,
            auto_arm,
            BridgeImportGuardSwitch(hub),
            BridgeEvAutoSwitch(hub),
            BridgePvForecastSwitch(hub),
            dynamic_floor_send,
            BridgeLearPriceForecastSwitch(hub),
            BridgePriceGuardSwitch(hub),
        ]
    )
