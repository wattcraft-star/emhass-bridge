"""Twarda podłoga SOC mostu (E2).

Parytet z input_number (plik 2): zakresy i wartości domyślne 1:1; stan
przywracany po restarcie.
"""
from __future__ import annotations

from collections.abc import Callable
from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from . import plan as logic
from .const import (
    CONF_DAILY_BUDGET,
    CONF_FUSE_CADENCE_S,
    CONF_POWER_DEADBAND_PP,
    CONF_PRICE_GUARD_MAX_BUY,
    CONF_PRICE_GUARD_MIN_SELL,
    DAILY_BUDGET_MAX,
    DAILY_BUDGET_MIN,
    DAILY_BUDGET_STEP,
    DOMAIN,
    ENTITY_DAILY_BUDGET,
    ENTITY_FUSE_CADENCE,
    ENTITY_POWER_DEADBAND,
    ENTITY_PRICE_GUARD_MAX_BUY,
    ENTITY_PRICE_GUARD_MIN_SELL,
    ENTITY_SOC_FLOOR,
    FUSE_CADENCE_MAX,
    FUSE_CADENCE_MIN,
    FUSE_CADENCE_STEP,
    POWER_DEADBAND_MAX,
    POWER_DEADBAND_MIN,
    POWER_DEADBAND_STEP,
    PRICE_GUARD_MAX_BUY_MAX,
    PRICE_GUARD_MAX_BUY_MIN,
    PRICE_GUARD_MIN_SELL_MAX,
    PRICE_GUARD_MIN_SELL_MIN,
    PRICE_GUARD_STEP,
    SOC_FLOOR_DEFAULT,
    SOC_FLOOR_MAX,
    SOC_FLOOR_MIN,
    SOC_FLOOR_STEP,
)
from .entity import BridgeEntity
from .hub import BridgeHub


class BridgeNumberBase(BridgeEntity, NumberEntity):
    """Baza pól liczbowych: nazwy tłumaczone (has_entity_name)."""

    _attr_has_entity_name = True


class BridgeNumber(BridgeNumberBase, RestoreEntity):
    """Pole liczbowe mostu (tryb box, stan przywracany)."""

    _attr_mode = NumberMode.BOX

    def __init__(
        self,
        hub: BridgeHub,
        *,
        translation_key: str,
        unique_id: str,
        icon: str,
        minimum: float,
        maximum: float,
        step: float,
        unit: str,
        default: float,
        entity_id: str,
    ) -> None:
        super().__init__(hub)
        self._attr_translation_key = translation_key
        self._attr_unique_id = unique_id
        self.entity_id = entity_id
        self._attr_icon = icon
        self._attr_native_min_value = minimum
        self._attr_native_max_value = maximum
        self._attr_native_step = step
        self._attr_native_unit_of_measurement = unit
        self._value = default

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None:
            parsed = logic.to_float(last.state, None)
            if parsed is not None:
                self._value = min(
                    max(parsed, self._attr_native_min_value),
                    self._attr_native_max_value,
                )

    @property
    def native_value(self) -> float:
        return self._value

    async def async_set_native_value(self, value: float) -> None:
        self._value = float(value)
        self.async_write_ha_state()
        self.hub.notify()


class BridgeTuningNumber(BridgeNumberBase):
    """Parametr zapisu EEPROM mostu, edytowalny w każdej chwili.

    Wartość jest opcją wpisu integracji: ta sama, którą ustawia config flow.
    Zapis działa natychmiast (bez przeładowania mostu).
    """

    _attr_mode = NumberMode.BOX

    def __init__(
        self,
        hub: BridgeHub,
        *,
        translation_key: str,
        unique_id: str,
        icon: str,
        minimum: float,
        maximum: float,
        step: float,
        unit: str,
        option_key: str,
        value_getter: Callable[[], float],
        entity_id: str,
    ) -> None:
        super().__init__(hub)
        self._attr_translation_key = translation_key
        self._attr_unique_id = unique_id
        self.entity_id = entity_id
        self._attr_icon = icon
        self._attr_native_min_value = minimum
        self._attr_native_max_value = maximum
        self._attr_native_step = step
        self._attr_native_unit_of_measurement = unit
        self._option_key = option_key
        self._value_getter = value_getter

    @property
    def native_value(self) -> float:
        """Aktualna wartość z opcji wpisu (wspólna z config flow)."""
        return self._value_getter()

    async def async_set_native_value(self, value: float) -> None:
        clamped = min(
            max(float(value), self._attr_native_min_value),
            self._attr_native_max_value,
        )
        await self.hub.async_set_tuning_option(self._option_key, clamped)
        self.async_write_ha_state()


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Rejestracja pól mostu (+ referencja podłogi SOC dla huba)."""
    hub: BridgeHub = hass.data[DOMAIN][entry.entry_id]
    floor = BridgeNumber(
        hub,
        translation_key="soc_floor",
        unique_id="emhass_hm_bridge_soc_floor_percent",
        icon="mdi:battery-lock",
        minimum=SOC_FLOOR_MIN,
        maximum=SOC_FLOOR_MAX,
        step=SOC_FLOOR_STEP,
        unit="%",
        default=SOC_FLOOR_DEFAULT,
        entity_id=ENTITY_SOC_FLOOR,
    )
    hub.soc_floor_number = floor
    deadband = BridgeTuningNumber(
        hub,
        translation_key="power_deadband",
        unique_id="emhass_hm_bridge_power_deadband",
        icon="mdi:speedometer",
        minimum=POWER_DEADBAND_MIN,
        maximum=POWER_DEADBAND_MAX,
        step=POWER_DEADBAND_STEP,
        unit="%",
        option_key=CONF_POWER_DEADBAND_PP,
        value_getter=lambda: hub.power_deadband_pp,
        entity_id=ENTITY_POWER_DEADBAND,
    )
    cadence = BridgeTuningNumber(
        hub,
        translation_key="fuse_cadence",
        unique_id="emhass_hm_bridge_fuse_cadence",
        icon="mdi:timer-lock-outline",
        minimum=FUSE_CADENCE_MIN,
        maximum=FUSE_CADENCE_MAX,
        step=FUSE_CADENCE_STEP,
        unit="s",
        option_key=CONF_FUSE_CADENCE_S,
        value_getter=lambda: hub.fuse_cadence_s,
        entity_id=ENTITY_FUSE_CADENCE,
    )
    budget = BridgeTuningNumber(
        hub,
        translation_key="daily_budget",
        unique_id="emhass_hm_bridge_daily_budget",
        icon="mdi:counter",
        minimum=DAILY_BUDGET_MIN,
        maximum=DAILY_BUDGET_MAX,
        step=DAILY_BUDGET_STEP,
        unit="zapisy",
        option_key=CONF_DAILY_BUDGET,
        value_getter=lambda: hub.daily_budget,
        entity_id=ENTITY_DAILY_BUDGET,
    )
    min_sell = BridgeTuningNumber(
        hub,
        translation_key="price_guard_min_sell",
        unique_id="emhass_hm_bridge_price_guard_min_sell",
        icon="mdi:cash-minus",
        minimum=PRICE_GUARD_MIN_SELL_MIN,
        maximum=PRICE_GUARD_MIN_SELL_MAX,
        step=PRICE_GUARD_STEP,
        unit="PLN/kWh",
        option_key=CONF_PRICE_GUARD_MIN_SELL,
        value_getter=lambda: hub.price_guard_min_sell,
        entity_id=ENTITY_PRICE_GUARD_MIN_SELL,
    )
    max_buy = BridgeTuningNumber(
        hub,
        translation_key="price_guard_max_buy",
        unique_id="emhass_hm_bridge_price_guard_max_buy",
        icon="mdi:cash-plus",
        minimum=PRICE_GUARD_MAX_BUY_MIN,
        maximum=PRICE_GUARD_MAX_BUY_MAX,
        step=PRICE_GUARD_STEP,
        unit="PLN/kWh",
        option_key=CONF_PRICE_GUARD_MAX_BUY,
        value_getter=lambda: hub.price_guard_max_buy,
        entity_id=ENTITY_PRICE_GUARD_MAX_BUY,
    )
    async_add_entities(
        [
            floor,
            deadband,
            cadence,
            budget,
            min_sell,
            max_buy,
        ]
    )
