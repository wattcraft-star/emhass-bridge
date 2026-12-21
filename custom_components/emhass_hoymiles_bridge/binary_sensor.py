"""Encje binary_sensor mostu (E2): znacznik zapisu i konflikt automatyki."""
from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import (
    DOMAIN,
    ENTITY_CONTROL_CONFLICT,
    ENTITY_IMPORT_GUARD,
    ENTITY_OFFGRID,
    ENTITY_PRICE_GUARD,
    ENTITY_PLAN_LIMIT,
    ENTITY_WRITE_ACTIVE,
    ENTITY_WRITE_BLOCKED,
    RAW_EMS_BACKUP_SOC_READBACK,
    RAW_EMS_MAXIMUM_DISCHARGE_POWER_READBACK,
    RAW_EPS_MODE_READBACK,
    RAW_PV_ISLAND_MODE_READBACK,
)
from .entity import BridgeEntity
from .hub import BridgeHub


def _number(value: Any) -> float | None:
    """Stan encji jako liczba (None dla unknown/unavailable)."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


class BridgeBinarySensorBase(BridgeEntity, BinarySensorEntity):
    """Baza binary_sensorów: nazwy tłumaczone, entity_id ustawiane jawnie."""

    _attr_has_entity_name = True


class BridgeOffGridBinarySensor(BridgeBinarySensorBase):
    """'EMHASS HM Bridge Off-Grid' — potwierdzona awaria sieci / praca wyspowa."""

    _attr_translation_key = "offgrid"
    _attr_unique_id = "emhass_hm_bridge_offgrid"
    entity_id = ENTITY_OFFGRID
    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_icon = "mdi:transmission-tower-off"
    # Zmienne atrybuty nie trafiają do recordera (tylko stan zmienia się rzadko).
    _unrecorded_attributes = frozenset(
        {
            "zrodlo",
            "od",
            "ostatni_sygnal",
            "sygnaly",
            "waga",
            "eps_polityka",
            "eps_akcja",
            "eps_powod",
            "hardware_mode",
            "eps_mode",
            "pv_island",
            "backup_soc",
            "discharge_rb",
        }
    )

    @property
    def is_on(self) -> bool:
        return self.hub.offgrid_emergency

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        state = self.hub.offgrid_state
        decision = self.hub.eps_decision
        base = {
            "eps_polityka": self.hub.eps_safety_mode,
            "eps_akcja": decision.action,
            "eps_powod": decision.reason,
            # Migawka rejestrów EPS/backup w chwili bieżącej (bez zapisów).
            "hardware_mode": self.hub.hardware_mode_state(),
            "eps_mode": _number(
                self.hub.get_state(self.hub.raw_entity(RAW_EPS_MODE_READBACK))
            ),
            "pv_island": _number(
                self.hub.get_state(self.hub.raw_entity(RAW_PV_ISLAND_MODE_READBACK))
            ),
            "backup_soc": _number(
                self.hub.get_state(self.hub.raw_entity(RAW_EMS_BACKUP_SOC_READBACK))
            ),
            "discharge_rb": _number(
                self.hub.get_state(
                    self.hub.raw_entity(RAW_EMS_MAXIMUM_DISCHARGE_POWER_READBACK)
                )
            ),
        }
        if state is None:
            return {"zrodlo": None, "od": None, "sygnaly": [], "waga": 0, **base}
        return {
            "zrodlo": state.source,
            "od": state.since,
            "ostatni_sygnal": state.last_marker_at,
            "sygnaly": list(state.markers),
            "waga": state.severity,
            **base,
        }


class BridgeImportGuardBinarySensor(BridgeBinarySensorBase):
    """'ImportGuard' — epizod pilnowania poboru z sieci (diagnostyka)."""

    _attr_translation_key = "import_guard"
    _attr_unique_id = "emhass_hm_bridge_import_guard"
    entity_id = ENTITY_IMPORT_GUARD
    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_icon = "mdi:transmission-tower-import"
    _unrecorded_attributes = frozenset(
        {
            "import_w",
            "prog_w",
            "zapas_w",
            "akcja",
            "powod",
            "powrot",
            "wyzwolenia",
            "akcja_wykonana",
        }
    )

    @property
    def is_on(self) -> bool:
        return self.hub.import_guard_active

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        state = self.hub.import_guard_state
        threshold = self.hub.import_guard_threshold_w
        imported = self.hub.import_now_w()
        return {
            "import_w": imported,
            "prog_w": threshold,
            "zapas_w": (
                round(min(max(threshold - imported, 0.0), threshold), 1)
                if imported is not None and threshold > 0
                else None
            ),
            "eksport_w": (
                round(-imported, 1)
                if imported is not None and imported < 0
                else 0.0
            ),
            "akcja": state.last_action,
            "powod": state.last_reason,
            "powrot": state.last_restore,
            "wyzwolenia": state.trigger_count,
            "akcja_wykonana": self.hub.import_guard_action,
        }


class BridgeWriteActiveBinarySensor(BridgeBinarySensorBase):
    """'EMHASS HM Bridge Write Active' — read-only podgląd znacznika transakcji."""

    _attr_translation_key = "write_active"
    _attr_unique_id = "emhass_hm_bridge_write_active"
    entity_id = ENTITY_WRITE_ACTIVE
    _attr_icon = "mdi:pencil-lock-outline"

    @property
    def is_on(self) -> bool:
        return self.hub.write_active


class BridgeControlConflictBinarySensor(BridgeBinarySensorBase):
    """'Hoymiles EMS Control Conflict' — id bez zmian (plik 2)."""

    _attr_translation_key = "control_conflict"
    _attr_unique_id = "hoymiles_ems_control_conflict"
    entity_id = ENTITY_CONTROL_CONFLICT
    _attr_icon = "mdi:alert-octagon-outline"

    @property
    def is_on(self) -> bool:
        return self.hub.conflict_on

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "balancing_active": self.hub.balancing_active,
            "emhass_write_active": self.hub.write_active,
        }


class BridgePlanLimitBinarySensor(BridgeBinarySensorBase):
    """'EMHASS HM Bridge Plan Limit' — plan przekracza dobowy budżet zapisów.

    Stan `on` = prognoza zapisów na dobę jest większa niż bezpiecznik G.
    Atrybuty pokazują plan, budżet, nadwyżkę i to, czy powiadomienie poszło.
    """

    _attr_translation_key = "plan_limit"
    _attr_unique_id = "emhass_hm_bridge_plan_limit"
    entity_id = ENTITY_PLAN_LIMIT
    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_icon = "mdi:alert-octagon"

    @property
    def available(self) -> bool:
        """Brak sensora planu = stan nieznany, nie fałszywe „OK"."""
        return self.hub.planned_writes is not None

    @property
    def is_on(self) -> bool:
        planned = self.hub.planned_writes
        return planned is not None and planned > self.hub.daily_budget

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        planned = self.hub.planned_writes
        budget = self.hub.daily_budget
        rated_kw = self.hub.inverter_rated_power_kw or 10.0
        return {
            "zapisy_planowane": planned,
            "budzet_dobowy": budget,
            "nadwyzka": (
                None if planned is None else max(0, planned - budget)
            ),
            "zapisy_dzis": self.hub.writes_today,
            "bramka_e_s": self.hub.fuse_cadence_s,
            "histereza_mocy_w": round(
                rated_kw * 1000.0 * self.hub.power_deadband_pp / 100.0, 1
            ),
            "powiadomiono": self.hub.plan_limit_notified,
        }


class BridgeWriteBlockedBinarySensor(BridgeBinarySensorBase):
    """'EMHASS HM Bridge Zapis Zablokowany' — powody braku zapisu do EMS.

    Stan `on` = most **nie zapisuje** i wiadomo dlaczego (bramka A–G albo
    nieudany seter). Atrybuty: wynik ostatniej transakcji, lista powodów,
    tryb docelowy, dane budżetu i kadencji.
    """

    _attr_translation_key = "write_blocked"
    _attr_unique_id = "emhass_hm_bridge_write_blocked"
    entity_id = ENTITY_WRITE_BLOCKED
    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_icon = "mdi:lock-alert"

    @property
    def is_on(self) -> bool:
        return bool(self.hub.write_status.get("blocked"))

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        status = self.hub.write_status
        return self.stable_attrs(
            {
                "wynik": status.get("result"),
                "powody": status.get("reasons", []),
                "tryb_docelowy": status.get("desired_mode"),
                "potrzeba_zapisu": status.get("needs_write"),
                "sprawdzono": status.get("checked_at"),
                "zapisy": status.get("writes", []),
                "zapisy_dzis": self.hub.writes_today,
                "budzet_dobowy": self.hub.daily_budget,
                "bramka_e_s": self.hub.fuse_cadence_s,
                "ostatni_potwierdzony_zapis": self.hub.last_write_confirmed.isoformat()
                if self.hub.last_write_confirmed
                else None,
                "kotwica_kadencji": self.hub.last_write.isoformat()
                if self.hub.last_write
                else None,
                "nastepna_proba_po": self.hub.next_attempt_after.isoformat()
                if self.hub.next_attempt_after
                else None,
            },
            {"sprawdzono"},
        )


class BridgePriceGuardBinarySensor(BridgeBinarySensorBase):
    """'Price Guard' — aktywna blokada epizodu po cenie."""

    _attr_translation_key = "price_guard"
    _attr_unique_id = "emhass_hm_bridge_price_guard"
    entity_id = ENTITY_PRICE_GUARD
    _attr_icon = "mdi:cash"

    @property
    def is_on(self) -> bool:
        return self.hub.price_guard_state()["block"] is not None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        state = self.hub.price_guard_state()
        return self.stable_attrs(
            {
                "block": state["block"],
                "reason": state["reason"],
                "buy_price": state["buy"],
                "sell_price": state["sell"],
                "slot_start": state["slot"],
                "source": self.hub.price_sensor,
                "enabled": self.hub.price_guard_enabled,
                "min_sell": self.hub.price_guard_min_sell,
                "max_buy": self.hub.price_guard_max_buy,
            },
            set(),
        )


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Rejestracja binary_sensorów mostu."""
    hub: BridgeHub = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        [
            BridgeWriteActiveBinarySensor(hub),
            BridgeOffGridBinarySensor(hub),
            BridgeImportGuardBinarySensor(hub),
            BridgeControlConflictBinarySensor(hub),
            BridgePlanLimitBinarySensor(hub),
            BridgeWriteBlockedBinarySensor(hub),
            BridgePriceGuardBinarySensor(hub),
        ]
    )
