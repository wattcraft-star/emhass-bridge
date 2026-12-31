"""Encje sensor mostu — warstwa odczytu (E2; parytet z plikami 2 i 3)."""
from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.util import dt as dt_util
from datetime import timedelta

from . import pep_price_source
from . import plan as logic
from . import prices
from .const import (
    DOMAIN,
    ENTITY_PEP_PRICE_FORECAST,
    ENTITY_PEP_SELL_PRICE,
    CONF_PEP_BUY_SENSOR,
    CONF_PEP_RCEM_SENSOR,
    CONF_PEP_SELL_SENSOR,
    CONF_SELL_PRICE_FIXED,
    CONF_SELL_PRICE_MODE,
    CONF_SELL_PRICE_BUY_FACTOR,
    CONF_BUY_PRICE_MODE,
    CONF_BUY_PRICE_MARGIN,
    CONF_BUY_PRICE_MULTIPLIER,
    DEFAULT_BUY_PRICE_MODE,
    DEFAULT_BUY_PRICE_MARGIN,
    DEFAULT_BUY_PRICE_MULTIPLIER,
    DEFAULT_PEP_RCEM_SENSOR,
    DEFAULT_SELL_PRICE_FIXED,
    DEFAULT_SELL_PRICE_MODE,
    DEFAULT_SELL_PRICE_BUY_FACTOR,
    BUY_MODE_AUTO,
    SELL_MODE_RCEM,
    ENTITY_ACTUAL_LOAD_POWER,
    ENTITY_CONTRACT_VALIDATION,
    ENTITY_DECISIONS,
    ENTITY_CONTROL_OWNER,
    ENTITY_EMS_HARDWARE_MODE,
    ENTITY_EV_POWER,
    ENTITY_POWER_LOAD_NO_VAR_LOADS,
    ENTITY_FORECAST_LOAD_TODAY,
    ENTITY_FORECAST_LOAD_TOMORROW,
    ENTITY_LAST_WRITE,
    ENTITY_LAST_WRITE_CONFIRMED,
    ENTITY_PHYSICAL_RESPONSE,
    ENTITY_DYNAMIC_FLOOR,
    ENTITY_PLAN,
    ENTITY_PLAN_TIMELINE,
    ENTITY_PRICE_STATUS,
    ENTITY_STATUS,
    ENTITY_WRITES_TODAY,
    ENTITY_ESP_WRITES_TOTAL,
    ENTITY_EEPROM_STATS,
    ENTITY_WRITES_TOTAL,
    ENTITY_PLANNED_WRITES,
    ENTITY_PLANNED_BATTERY_ENERGY,
    ENTITY_PLANNED_BATTERY_CYCLES,
    ENTITY_BATTERY_CYCLES,
    ENTITY_PLAN_CURRENT_SLOT_PROFIT,
    ENTITY_PLAN_HORIZON_PROFIT,
    ENTITY_PLAN_24H_PROFIT,
    EVENT_PHYSICAL_RESPONSE,
    RAW_EMS_CONTROL_READBACK_GENERATION,
    RAW_EMS_FORCE_CHARGE_SOC_READBACK,
    RAW_EMS_FORCE_DISCHARGE_SOC_READBACK,
    RAW_EMS_MAXIMUM_CHARGE_POWER_READBACK,
    RAW_EMS_MAXIMUM_DISCHARGE_POWER_READBACK,
    RAW_EMS_MODE_READBACK_CODE,
)
from . import energy_ledger
from .entity import BridgeEntity
from .hub import BridgeHub


def _as_float(value: Any) -> float | None:
    """Stan encji jako liczba (None gdy nie jest liczbą)."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


class BridgePlanSensor(BridgeEntity, SensorEntity):
    """'EMHASS HM Bridge Plan' — stan + pełny zestaw atrybutów (plik 3)."""

    _attr_translation_key = "plan"
    _attr_has_entity_name = True
    _attr_unique_id = "emhass_hm_bridge_plan"
    entity_id = ENTITY_PLAN
    _attr_icon = "mdi:brain"

    @property
    def native_value(self) -> str:
        """Tryb realizowany przez most (zatrzask epizodu), nie stan chwilowy slotu.

        Plan EMHASS jest przeliczany co 15 min, a jego bieżący slot potrafi
        zmienić tryb między przeliczeniami (charge → self_use → charge).
        Most trzyma tryb epizodu (zatrzask), więc encja pokazuje tryb
        faktycznie realizowany; stan surowego slotu jest w atrybucie
        `slot_planu`.
        """
        latch = self.hub.mode_latch
        if latch is not None and latch.mode:
            return latch.mode
        return self.hub.plan().state

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        plan = self.hub.plan()
        attributes = logic.plan_attributes(plan)
        latch = self.hub.mode_latch
        attributes["slot_planu"] = plan.state
        attributes["epizod"] = latch.mode if latch is not None else ""
        attributes["progu_epizodu"] = latch.stop if latch is not None else -1.0
        # Kontrakt atrybutów (aurora 1.5.8) pozostaje 1:1 — zamrażamy tylko
        # cztery wartości live, które zmieniały się przy każdym ticku 60 s.
        return self.stable_attrs(
            attributes,
            {"emhass_age_s", "soc_now", "p_batt_w", "p_grid_w"},
        )


class BridgePlanTimelineSensor(BridgeEntity, SensorEntity):
    """Trajektoria planu EMHASS — kolejne bloki czasowe (kontrakt aurora).

    Format kanoniczny z 1.5.8: stan `current`/`stale` + atrybut `slots`
    (lista bloków: starts_at, ends_at, selected_action, selected_policy).
    """

    _attr_translation_key = "plan_timeline"
    _attr_has_entity_name = True
    _attr_unique_id = "emhass_hm_bridge_plan_timeline"
    entity_id = ENTITY_PLAN_TIMELINE
    _attr_icon = "mdi:timeline-clock-outline"
    # `slots` to duża, zmienna migawka planu (>16 KB, limit recordera).
    # Atrybut zostaje w stanie runtime dla dashboardu, tylko nie trafia
    # do bazy historii.
    _unrecorded_attributes = frozenset({"slots"})

    @property
    def native_value(self) -> str:
        """`current` gdy kontrakt jest świeży, inaczej `stale`."""
        return "current" if self.hub.plan().emhass_fresh else "stale"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        blocks = self.hub.plan_timeline()
        result = self.hub.plan()
        return {
            "built_at": self.hub.timeline_built_at_iso,
            "slots": blocks,
            "count": len(blocks),
            "horizon_h": self.hub.horizon_h,
            "plan_state": result.state,
            "emhass_fresh": result.emhass_fresh,
        }


class BridgeStatusSensor(BridgeEntity, SensorEntity):
    """'EMHASS HM Bridge Status' — 'ready' / 'degraded:<powody>' (decyzja 4)."""

    _attr_translation_key = "status"
    _attr_has_entity_name = True
    _attr_unique_id = "emhass_hm_bridge_status"
    entity_id = ENTITY_STATUS
    _attr_icon = "mdi:heart-pulse"

    @property
    def native_value(self) -> str:
        return logic.status_state(self.hub.status_reasons())

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        attrs = logic.status_attributes(self.hub.plan(), self.hub.status_reasons())
        attrs["firmware_prefix"] = self.hub.firmware_prefix
        return self.stable_attrs(attrs, {"contract_age_s", "plan_age_s"})


class BridgeLastWriteSensor(BridgeEntity, SensorEntity, RestoreEntity):
    """'EMHASS HM Bridge Ostatnia Próba Transakcji' — kotwica kadencji.

    Znacznik przesuwa się **na początku transakcji**, więc wskazuje próbę,
    która niekoniecznie została potwierdzona odczytem zwrotnym. Służy
    jako kotwica bramki E (kadencji). Ostatni **potwierdzony** zapis:
    `sensor.emhass_hm_bridge_last_write_confirmed`.
    """

    _attr_translation_key = "last_write"
    _attr_has_entity_name = True
    _attr_unique_id = "emhass_hm_bridge_last_write"
    entity_id = ENTITY_LAST_WRITE
    _attr_icon = "mdi:clock-check-outline"
    _attr_device_class = SensorDeviceClass.TIMESTAMP

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None and last.state not in logic.INVALID_STATES:
            parsed = dt_util.parse_datetime(last.state)
            if parsed is not None:
                self.hub.last_write = parsed

    @property
    def native_value(self) -> Any:
        return self.hub.last_write


class BridgeLastWriteConfirmedSensor(BridgeEntity, SensorEntity, RestoreEntity):
    """'EMHASS HM Bridge Ostatni Potwierdzony Zapis' — zapis, który dotarł.

    Ustawiany dopiero po potwierdzeniu zapisu odczytem zwrotnym (setter
    zwrócił `verified`). Przetrwa restart HA (RestoreEntity).
    """

    _attr_translation_key = "last_write_confirmed"
    _attr_has_entity_name = True
    _attr_unique_id = "emhass_hm_bridge_last_write_confirmed"
    entity_id = ENTITY_LAST_WRITE_CONFIRMED
    _attr_icon = "mdi:check-decagram-outline"
    _attr_device_class = SensorDeviceClass.TIMESTAMP

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None and last.state not in logic.INVALID_STATES:
            parsed = dt_util.parse_datetime(last.state)
            if parsed is not None:
                self.hub.last_write_confirmed = parsed

    @property
    def native_value(self) -> Any:
        return self.hub.last_write_confirmed


class BridgeWritesTodaySensor(BridgeEntity, SensorEntity, RestoreEntity):
    """'EMHASS HM Bridge Writes Today' — licznik transakcji dobowej (G)."""

    _attr_translation_key = "writes_today"
    _attr_has_entity_name = True
    _attr_unique_id = "emhass_hm_bridge_writes_today"
    entity_id = ENTITY_WRITES_TODAY
    _attr_icon = "mdi:counter"

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None and last.state not in logic.INVALID_STATES:
            parsed = logic.to_float(last.state, None)
            if parsed is not None:
                # Licznik dobowy: nie dziedzicz wczorajszej wartości po
                # restarcie (reset o 00:05 mógł się nie wykonać). Dzień
                # licznika jest zapisany w atrybutach; starsze stany bez
                # atrybutu oceniamy po dacie ostatniej aktualizacji.
                today = dt_util.now().date().isoformat()
                last_day = last.attributes.get("writes_day")
                # Stany sprzed migracji nie niosą dnia licznika: zerujemy
                # jednorazowo, żeby nie dziedziczyć wczorajszej wartości.
                same_day = last_day == today
                if not same_day and last_day and parsed is not None and parsed > 0:
                    # Licznik z poprzedniego dnia (restart po północy) trafia
                    # do trwałego archiwum EEPROM, zanim go wyzerujemy.
                    self.hass.async_create_task(
                        self.hub.async_archive_writes_day(last_day, int(parsed))
                    )
                self.hub.writes_today = int(parsed) if same_day else 0
                self.hub.writes_day = today
                self.hass.async_create_task(
                    self.hub.async_check_eeprom_warning()
                )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Dzień, którego dotyczy licznik (do odtworzenia po restarcie)."""
        return {"writes_day": self.hub.writes_day}

    @property
    def native_value(self) -> int:
        return self.hub.writes_today


class BridgeWritesTotalSensor(BridgeEntity, SensorEntity, RestoreEntity):
    """'EMHASS HM Bridge Writes Total' — licznik całkowity transakcji (G)."""

    _attr_translation_key = "writes_total"
    _attr_has_entity_name = True
    _attr_unique_id = "emhass_hm_bridge_writes_total"
    entity_id = ENTITY_WRITES_TOTAL
    _attr_icon = "mdi:counter"

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None and last.state not in logic.INVALID_STATES:
            parsed = logic.to_float(last.state, None)
            if parsed is not None:
                self.hub.writes_total = int(parsed)

    @property
    def native_value(self) -> int:
        return self.hub.writes_total


class BridgeEspWritesTotalSensor(BridgeEntity, SensorEntity, RestoreEntity):
    """'EMHASS HM Bridge ESP Writes Total' — kumulatywny licznik wszystkich
    zapisów do EEPROM falownika (EMS + balansowanie + ręczne).

    Źródło: encja ESPHome `ems_counter_dispatched_writes` (ems_guard.h).
    Obsługuje reset ESP (spadek wartości → poprzednia sesja dodawana do
    akumulatora). Przeżywa restart HA (RestoreEntity). Gdy ESP jest offline,
    pokazuje ostatnią znaną wartość.
    """

    _attr_translation_key = "esp_writes_total"
    _attr_has_entity_name = True
    _attr_unique_id = "emhass_hm_bridge_esp_writes_total"
    entity_id = ENTITY_ESP_WRITES_TOTAL
    _attr_icon = "mdi:counter"
    _attr_state_class = SensorStateClass.TOTAL_INCREASING

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None and last.state not in logic.INVALID_STATES:
            parsed = logic.to_float(last.state, None)
            if parsed is not None:
                self.hub.esp_writes_accumulated = int(parsed)

    @property
    def native_value(self) -> int:
        return self.hub.esp_writes_total()


class BridgeEepromStatsSensor(BridgeEntity, SensorEntity):
    """'EMHASS HM Bridge Statystyki EEPROM' — trwałe tempo i porównania.

    Stan to realne tempo zapisów na dobę z okna 30 dni (dni bez zapisów
    też się liczą); atrybuty niosą Dziś, Miesiąc/Rok z porównaniami,
    Łącznie, próg ostrzeżenia i flagę przekroczenia.
    """

    _attr_translation_key = "eeprom_stats"
    _attr_has_entity_name = True
    _attr_unique_id = "emhass_hm_bridge_eeprom_stats"
    entity_id = ENTITY_EEPROM_STATS
    _attr_icon = "mdi:chart-histogram"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = "zapisów/dobę"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return self.hub.eeprom_summary()

    @property
    def native_value(self) -> float | None:
        return self.hub.eeprom_summary().get("tempo_dobowe")


class BridgePlannedWritesSensor(BridgeEntity, SensorEntity):
    """'EMHASS HM Bridge Planowane zapisy EEPROM (24h)'.

    Symuluje transakcje mostu na planie EMHASS i liczy **bloki EEPROM**
    (4300–4306), które powstałyby w ciągu 24 h od pierwszego slotu. Każdy
    seter (moc, próg SOC, tryb) to osobny zapis całego bloku, więc wynik
    jest liczbą bloków, nie transakcji. Próg SOC jest zatrzaskiwany przy
    wejściu w epizod (wariant B) — dryf celu w trakcie epizodu nie liczy się
    jako zapis. Bramka E jest modelowana przez `fuse_cadence_s`.
    Nie uwzględnia bramki G — to prognoza zużycia, którą bramka G porównuje
    z budżetem dobowym.
    """

    _attr_translation_key = "planned_writes"
    _attr_has_entity_name = True
    _attr_unique_id = "emhass_hm_bridge_planned_writes"
    entity_id = ENTITY_PLANNED_WRITES
    _attr_icon = "mdi:counter"
    _attr_native_unit_of_measurement = "zapis/dobę"
    _attr_state_class = SensorStateClass.MEASUREMENT

    def _readback(self, key: str) -> float | None:
        """Bieżący readback rejestru EMS (None gdy encja nie jest liczbą)."""
        return _as_float(self.hub.get_state(self.hub.raw_entity(key)))

    @property
    def native_value(self) -> int | None:
        hub = self.hub
        return logic.planned_write_blocks(
            hub.plan_input(),
            cadence_s=hub.fuse_cadence_s,
            power_deadband_pp=hub.power_deadband_pp,
            charge_pp_rb=self._readback(RAW_EMS_MAXIMUM_CHARGE_POWER_READBACK),
            discharge_pp_rb=self._readback(
                RAW_EMS_MAXIMUM_DISCHARGE_POWER_READBACK
            ),
            charge_stop_rb=self._readback(RAW_EMS_FORCE_CHARGE_SOC_READBACK),
            discharge_stop_rb=self._readback(
                RAW_EMS_FORCE_DISCHARGE_SOC_READBACK
            ),
        )

    def _power_deadband_w(self) -> float:
        """Próg zmiany mocy [W] z histerezy mostu (POWER_DEADBAND_PP procentów znamionowej)."""
        rated_kw = self.hub.inverter_rated_power_kw or 10.0
        return rated_kw * 1000.0 * self.hub.power_deadband_pp / 100.0

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        slots = self.hub.plan_timeline() or []
        # Ogranicz do jednej doby (24 h) od pierwszego slotu
        first_start = dt_util.parse_datetime(slots[0]["starts_at"]) if slots else None
        if first_start is not None:
            cutoff = first_start + timedelta(hours=24)
            slots = [
                s
                for s in slots
                if dt_util.parse_datetime(s["starts_at"]) is not None
                and dt_util.parse_datetime(s["starts_at"]) < cutoff
            ]
        raw_changes = 0
        deadband_w = self._power_deadband_w()
        for i in range(1, len(slots)):
            prev = slots[i - 1]
            curr = slots[i]
            mode_changed = prev.get("bridge_mode") != curr.get("bridge_mode")
            power_changed = abs(
                float(curr.get("power_w") or 0) - float(prev.get("power_w") or 0)
            ) > deadband_w
            if mode_changed or power_changed:
                raw_changes += 1

        return {
            "sloty": len(slots),
            "zmiany_planu": raw_changes,
            "zapisy_planowane": self.native_value or 0,
            "bramka_e_s": self.hub.fuse_cadence_s,
            "budzet_dobowy": self.hub.daily_budget,
            "histereza_mocy_w": round(deadband_w, 1),
            "moc_znamionowa_kw": self.hub.inverter_rated_power_kw,
        }




class BridgePlannedBatteryEnergySensor(BridgeEntity, SensorEntity):
    """'EMHASS HM Bridge Planowana energia baterii (24h)'.

    Sumuje energię ładowania i rozładowania magazynu z planu EMHASS
    w oknie 24h od pierwszego slotu. Energia = power_w × 0,5 h / 1000.
    Dane z hub.battery_plan_24h() — spójne z sensorem cykli.
    """

    _attr_translation_key = "planned_battery_energy"
    _attr_has_entity_name = True
    _attr_unique_id = "emhass_hm_bridge_planned_battery_energy"
    entity_id = ENTITY_PLANNED_BATTERY_ENERGY
    _attr_icon = "mdi:battery"
    _attr_native_unit_of_measurement = "kWh"
    _attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self) -> float:
        return self.hub.battery_plan_24h().get("total_kwh", 0.0)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        d = self.hub.battery_plan_24h()
        return {
            "charge_kwh": d.get("charge_kwh", 0.0),
            "discharge_kwh": d.get("discharge_kwh", 0.0),
            "total_kwh": d.get("total_kwh", 0.0),
            "sloty": d.get("sloty", 0),
        }


class BridgePlannedBatteryCyclesSensor(BridgeEntity, SensorEntity):
    """'EMHASS HM Bridge Planowane cykle baterii (24h)'.

    EFC (Equivalent Full Cycles) = energia rozładowana / pojemność użyteczna.
    Zgodnie z definicją: 10 kWh bateria oddająca 5 kWh = 0,5 cyklu.
    Dane z hub.battery_plan_24h() — spójne z sensorem energii.
    """

    _attr_translation_key = "planned_battery_cycles"
    _attr_has_entity_name = True
    _attr_unique_id = "emhass_hm_bridge_planned_battery_cycles"
    entity_id = ENTITY_PLANNED_BATTERY_CYCLES
    _attr_icon = "mdi:battery-sync"
    _attr_native_unit_of_measurement = "cykle"
    _attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self) -> float:
        return self.hub.battery_plan_24h().get("cycles", 0.0)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        d = self.hub.battery_plan_24h()
        return {
            "battery_capacity_kwh": d.get("battery_capacity_kwh", 0.0),
            "usable_kwh": d.get("usable_kwh", 0.0),
            "dod": d.get("dod", 0.0),
            "charge_kwh": d.get("charge_kwh", 0.0),
            "discharge_kwh": d.get("discharge_kwh", 0.0),
            "total_kwh": d.get("total_kwh", 0.0),
            "planned_cycles": d.get("cycles", 0.0),
            "sloty": d.get("sloty", 0),
        }


class BridgeBatteryCyclesSensor(BridgeEntity, SensorEntity):
    """'EMHASS HM Bridge Cykle baterii (skumulowane)'.

    Liczba cykli liczona jak w liczniku BMS: energia rozładowana ÷
    pojemność użyteczna (pojemność × DoD 0,8) + offset cykli sprzed
    instalacji. Falownik liczy energię od zera, BMS od fabryki — bez
    offsetu wynik byłby zaniżony o naładowanie magazynu przy zakupie.
    """
    _attr_translation_key = "battery_cycles"
    _attr_has_entity_name = True
    _attr_unique_id = "emhass_hm_bridge_battery_cycles"
    entity_id = ENTITY_BATTERY_CYCLES
    _attr_icon = "mdi:battery-sync"
    _attr_native_unit_of_measurement = "cykle"
    _attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self) -> float:
        return self.hub.battery_cycles()["cycles"]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        d = self.hub.battery_cycles()
        return {
            "energy_sensor": self.hub.battery_energy_sensor,
            "capacity_sensor": self.hub.battery_capacity_sensor,
            "energy_kwh": d.get("energy_kwh"),
            "capacity_kwh": d.get("capacity_kwh"),
            "usable_kwh": d.get("usable_kwh"),
            "dod": d.get("dod"),
            "cycles_since_install": d.get("cycles_since_install"),
            "offset": d.get("offset"),
        }


class BridgeForecastLoadTodaySensor(BridgeEntity, SensorEntity):
    """'EMHASS HM Bridge Prognoza zużycia domu (dziś)'.

    Pełna doba wyłącznie z prognozy EMHASS: część miniona z migawki z 00:00
    (rejestrator), reszta z bieżącej prognozy. Licznik nie jest używany.
    """

    _attr_translation_key = "forecast_load_today"
    _attr_has_entity_name = True
    _attr_unique_id = "emhass_hm_bridge_forecast_load_today"
    entity_id = ENTITY_FORECAST_LOAD_TODAY
    _attr_icon = "mdi:home-lightning-bolt-outline"
    _attr_native_unit_of_measurement = "kWh"
    _attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def _forecast(self) -> dict[str, Any]:
        return self.hub.forecast_load()["today"]

    @property
    def native_value(self) -> float:
        return self._forecast.get("total_kwh", 0.0)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        data = self.hub.forecast_load()
        today = data["today"]
        return {
            "day": today.get("day"),
            "past_kwh": today.get("past_kwh", 0.0),
            "future_kwh": today.get("future_kwh", 0.0),
            "past_slots": today.get("past_slots", 0),
            "future_slots": today.get("future_slots", 0),
            "complete": today.get("complete", False),
            "slot_minutes": today.get("slot_minutes"),
            "first_slot": today.get("first_slot"),
            "last_slot": today.get("last_slot"),
            "split_at": today.get("split_at"),
            "source_entity": data.get("source_entity"),
            "forecast_as_of": data.get("forecast_as_of"),
            "snapshot_at": data.get("snapshot_at"),
            "snapshot_error": data.get("snapshot_error"),
        }


class BridgeForecastLoadTomorrowSensor(BridgeEntity, SensorEntity):
    """'EMHASS HM Bridge Prognoza zużycia domu (jutro)'.

    Pełny kolejny dzień z bieżącego horyzontu prognozy EMHASS (48 slotów).
    """

    _attr_translation_key = "forecast_load_tomorrow"
    _attr_has_entity_name = True
    _attr_unique_id = "emhass_hm_bridge_forecast_load_tomorrow"
    entity_id = ENTITY_FORECAST_LOAD_TOMORROW
    _attr_icon = "mdi:home-lightning-bolt-outline"
    _attr_native_unit_of_measurement = "kWh"
    _attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def _forecast(self) -> dict[str, Any]:
        return self.hub.forecast_load()["tomorrow"]

    @property
    def native_value(self) -> float:
        return self._forecast.get("total_kwh", 0.0)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        data = self.hub.forecast_load()
        tomorrow = data["tomorrow"]
        return {
            "day": tomorrow.get("day"),
            "slots": tomorrow.get("slots", 0),
            "complete": tomorrow.get("complete", False),
            "slot_minutes": tomorrow.get("slot_minutes"),
            "first_slot": tomorrow.get("first_slot"),
            "last_slot": tomorrow.get("last_slot"),
            "source_entity": data.get("source_entity"),
            "forecast_as_of": data.get("forecast_as_of"),
        }


class BridgeContractValidationSensor(BridgeEntity, SensorEntity):
    """'EMHASS HM Bridge Walidacja kontraktu'.

    Stan agregowany i wyniki semantycznej walidacji encji kontraktu.
    Błędy krytyczne wstrzymują zapisy przez bramkę `h:contract_invalid`.
    """

    _attr_translation_key = "contract_validation"
    _attr_has_entity_name = True
    _attr_unique_id = "emhass_hm_bridge_contract_validation"
    entity_id = ENTITY_CONTRACT_VALIDATION
    _attr_icon = "mdi:shield-check"

    def __init__(self, hub: Any) -> None:
        super().__init__(hub)
        self._last_signature: tuple[Any, ...] | None = None

    @callback
    def _handle_update(self) -> None:
        """Pisz stan tylko przy realnej zmianie wyniku walidacji.

        Domyślny `BridgeEntity._handle_update` zapisuje przy każdym sygnale
        huba (co 5–60 s). Atrybuty zawierają żywe stany sprawdzanych encji,
        więc po restarcie EMHASS dawało to burst dziesiątek zapisów.
        """
        data = self.hub.contract_validation()
        signature = (
            data["status"],
            tuple(
                (item.get("key"), item.get("status"), item.get("issue"))
                for item in data["critical"]
            ),
        )
        if signature == self._last_signature:
            return
        self._last_signature = signature
        self.async_write_ha_state()

    @property
    def native_value(self) -> str:
        return self.hub.contract_validation()["status"]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        data = self.hub.contract_validation()
        # Bez znacznika czasu: ten sam wynik jest deduplikowany przez HA,
        # więc sensor nie zapisuje się przy każdym sygnale huba (co 5–60 s).
        return {
            "bloki_krytyczne": data["critical"],
            "wyniki": data["results"],
        }


class BridgeDecisionsSensor(BridgeEntity, SensorEntity):
    """Historia decyzji EMS i podsumowanie ostatniego przeliczenia EMHASS."""

    _attr_translation_key = "decisions"
    _attr_has_entity_name = True
    _attr_unique_id = "emhass_hm_bridge_decisions"
    entity_id = ENTITY_DECISIONS
    _attr_icon = "mdi:history"

    def __init__(self, hub: Any) -> None:
        super().__init__(hub)
        self._last_signature: tuple[Any, ...] | None = None

    @callback
    def _handle_update(self) -> None:
        """Pisz tylko przy nowej decyzji albo zmianie podsumowania EMHASS."""
        # Bez `czas`: duplikat decyzji odświeża znacznik w buforze, ale nie
        # jest nową decyzją — nie powinien powodować zapisu encji.
        signature = (
            tuple(
                (
                    entry.get("wyzwalacz"),
                    entry.get("akcja"),
                    entry.get("powod"),
                )
                for entry in self.hub.decisions()
            ),
            tuple(
                sorted(
                    self.hub.last_emhass_result().items(),
                    key=lambda item: str(item[0]),
                )
            ),
        )
        if signature == self._last_signature:
            return
        self._last_signature = signature
        self.async_write_ha_state()

    @property
    def native_value(self) -> str:
        decisions = self.hub.decisions()
        return str(decisions[0]["akcja"]) if decisions else "brak"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "ostatnie_decyzje": self.hub.decisions(),
            "emhass_summary": self.hub.last_emhass_result(),
        }


class BridgePlannedProfitCurrentSlotSensor(BridgeEntity, SensorEntity):
    """'EMHASS HM Bridge Planowany zysk bieżącego slotu'.

    Zysk (cost_profit) z bieżącego slotu planu EMHASS — slotu, który
    obejmuje aktualny czas. Wartość w PLN za 30-minutowy slot.
    Dane z API EMHASS (/api/v1/plan) przez hub.plan_profit_slots.
    """

    _attr_translation_key = "planned_profit_current_slot"
    _attr_has_entity_name = True
    _attr_unique_id = "emhass_hm_bridge_planned_profit_current_slot"
    entity_id = ENTITY_PLAN_CURRENT_SLOT_PROFIT
    _attr_icon = "mdi:cash"
    _attr_native_unit_of_measurement = "PLN"
    _attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self) -> float | None:
        slots = self.hub.plan_profit_slots
        if not slots:
            return None
        now = dt_util.now()
        for slot in slots:
            start = dt_util.parse_datetime(slot.get("timestamp", ""))
            if start is None:
                continue
            # Slot trwa 30 min; koniec to następny slot lub start + 30 min
            end = start + timedelta(minutes=30)
            if start <= now < end:
                return round(float(slot.get("cost_profit") or 0.0), 2)
        # Jeśli nie znaleziono bieżącego slotu (np. poza horyzontem),
        # zwróć pierwszy slot w przyszłości.
        for slot in slots:
            start = dt_util.parse_datetime(slot.get("timestamp", ""))
            if start is not None and start >= now:
                return round(float(slot.get("cost_profit") or 0.0), 2)
        return None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        slots = self.hub.plan_profit_slots or []
        now = dt_util.now()
        current = None
        for slot in slots:
            start = dt_util.parse_datetime(slot.get("timestamp", ""))
            if start is None:
                continue
            end = start + timedelta(minutes=30)
            if start <= now < end:
                current = slot
                break
        if current is None and slots:
            current = slots[0]
        return {
            "timestamp": current.get("timestamp") if current else None,
            "cost_profit": float(current.get("cost_profit") or 0.0) if current else 0.0,
            "unit_load_cost": float(current.get("unit_load_cost") or 0.0) if current else 0.0,
            "unit_prod_price": float(current.get("unit_prod_price") or 0.0) if current else 0.0,
            "p_grid": float(current.get("P_grid") or 0.0) if current else 0.0,
            "p_batt": float(current.get("P_batt") or 0.0) if current else 0.0,
            "soc_opt": float(current.get("SOC_opt") or 0.0) if current else 0.0,
        }


class BridgePlannedProfitHorizonSensor(BridgeEntity, SensorEntity):
    """'EMHASS HM Bridge Planowany zysk horyzontu'.

    Suma cost_profit ze wszystkich slotów planu EMHASS — szacowany
    całkowity zysk na horyzont optymalizacji (zazwyczaj 51 h).
    Dane z API EMHASS (/api/v1/plan) przez hub.plan_profit_slots.
    """

    _attr_translation_key = "planned_profit_horizon"
    _attr_has_entity_name = True
    _attr_unique_id = "emhass_hm_bridge_planned_profit_horizon"
    entity_id = ENTITY_PLAN_HORIZON_PROFIT
    _attr_icon = "mdi:cash-multiple"
    _attr_native_unit_of_measurement = "PLN"
    _attr_state_class = SensorStateClass.TOTAL

    @property
    def native_value(self) -> float | None:
        slots = self.hub.plan_profit_slots
        if not slots:
            return None
        total = 0.0
        for slot in slots:
            total += float(slot.get("cost_profit") or 0.0)
        return round(total, 2)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        slots = self.hub.plan_profit_slots or []
        total = 0.0
        positive = 0.0
        negative = 0.0
        for slot in slots:
            profit = float(slot.get("cost_profit") or 0.0)
            total += profit
            if profit > 0:
                positive += profit
            elif profit < 0:
                negative += profit
        return {
            "sloty": len(slots),
            "zysk_calkowity": round(total, 4),
            "zysk_dodatni": round(positive, 4),
            "strata_ujemna": round(negative, 4),
            "first_slot": slots[0].get("timestamp") if slots else None,
            "last_slot": slots[-1].get("timestamp") if slots else None,
        }


class BridgePlannedProfit24hSensor(BridgeEntity, SensorEntity):
    """'EMHASS HM Bridge Planowany zysk (24 h)'.

    Suma cost_profit ze slotów planu EMHASS w oknie 24 h od pierwszego
    slotu — szacowany całkowity zysk/koszt na dobę. Dane z API EMHASS
    (/api/v1/plan) przez hub.plan_profit_slots.
    """

    _attr_translation_key = "planned_profit_24h"
    _attr_has_entity_name = True
    _attr_unique_id = "emhass_hm_bridge_planned_profit_24h"
    entity_id = ENTITY_PLAN_24H_PROFIT
    _attr_icon = "mdi:cash-clock"
    _attr_native_unit_of_measurement = "PLN"
    _attr_state_class = SensorStateClass.TOTAL

    def _slots_24h(self) -> list[dict[str, Any]]:
        slots = self.hub.plan_profit_slots or []
        if not slots:
            return []
        first = dt_util.parse_datetime(slots[0].get("timestamp", ""))
        if first is None:
            return slots
        cutoff = first + timedelta(hours=24)
        out = []
        for slot in slots:
            start = dt_util.parse_datetime(slot.get("timestamp", ""))
            if start is not None and start < cutoff:
                out.append(slot)
        return out if out else slots

    @property
    def native_value(self) -> float | None:
        slots = self._slots_24h()
        if not slots:
            return None
        total = 0.0
        for slot in slots:
            total += float(slot.get("cost_profit") or 0.0)
        return round(total, 2)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        slots = self._slots_24h()
        total = 0.0
        positive = 0.0
        negative = 0.0
        for slot in slots:
            profit = float(slot.get("cost_profit") or 0.0)
            total += profit
            if profit > 0:
                positive += profit
            elif profit < 0:
                negative += profit
        return {
            "sloty": len(slots),
            "zysk_calkowity": round(total, 4),
            "zysk_dodatni": round(positive, 4),
            "strata_ujemna": round(negative, 4),
            "first_slot": slots[0].get("timestamp") if slots else None,
            "last_slot": slots[-1].get("timestamp") if slots else None,
        }


class BridgeHardwareModeSensor(BridgeEntity, SensorEntity):
    """'Hoymiles EMS Hardware Mode' — id bez zmian; availability z readbacków."""

    _attr_translation_key = "hardware_mode"
    _attr_has_entity_name = True
    _attr_unique_id = "hoymiles_ems_hardware_mode"
    entity_id = ENTITY_EMS_HARDWARE_MODE
    _attr_icon = "mdi:state-machine"

    @property
    def available(self) -> bool:
        return self.hub.hardware_mode_available()

    @property
    def native_value(self) -> str:
        return self.hub.hardware_mode_state()

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        # stable_attrs: `readback_generation` rośnie nieustannie — poza
        # porównaniem stanu, żeby nie generować zapisów do recordera przy
        # każdym odczycie, gdy `state` się nie zmienia.
        return self.stable_attrs(
            {
                "raw_code": self.hub.get_state(
                    self.hub.raw_entity(RAW_EMS_MODE_READBACK_CODE)
                ),
                "readback_generation": self.hub.get_state(
                    self.hub.raw_entity(RAW_EMS_CONTROL_READBACK_GENERATION)
                ),
            },
            volatile={"readback_generation"},
        )


class BridgeActualLoadPowerSensor(BridgeEntity, SensorEntity):
    """'Hoymiles Actual Load Power' — id bez zmian; suma dodatnich faz."""

    _attr_translation_key = "actual_load_power"
    _attr_has_entity_name = True
    _attr_unique_id = "hoymiles_actual_load_power"
    entity_id = ENTITY_ACTUAL_LOAD_POWER
    _attr_icon = "mdi:home-lightning-bolt-outline"
    _attr_native_unit_of_measurement = "W"
    _attr_device_class = SensorDeviceClass.POWER
    _attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def available(self) -> bool:
        return self.hub.actual_load_power() is not None

    @property
    def native_value(self) -> int | None:
        return self.hub.actual_load_power()

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {
            "source_registers": "2169 (Overview Load Active Power)",
            "fallback_registers": "2170 + 2171 + 2172",
            "excludes_inverter_self_consumption": True,
        }


class BridgeControlOwnerSensor(BridgeEntity, SensorEntity):
    """'Hoymiles EMS Control Owner' — id bez zmian; atrybut owner_code."""

    _attr_translation_key = "control_owner"
    _attr_has_entity_name = True
    _attr_unique_id = "hoymiles_ems_control_owner"
    entity_id = ENTITY_CONTROL_OWNER
    _attr_icon = "mdi:account-cog-outline"

    @property
    def native_value(self) -> str:
        state, _ = logic.control_owner(
            self.hub.balancing_active, self.hub.write_active
        )
        return state

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        _, code = logic.control_owner(self.hub.balancing_active, self.hub.write_active)
        return {
            "owner_code": code,
            "ems_mode": self.hub.hardware_mode_state(),
            "conflict": self.hub.conflict_on,
        }


class BridgePhysicalResponseSensor(BridgeEntity, SensorEntity):
    """Odpowiedź fizyczna weryfikatora — karmiona zdarzeniem (nazwa bez zmian)."""

    _attr_translation_key = "physical_response"
    _attr_has_entity_name = True
    _attr_unique_id = "hoymiles_parallel_aggregate_physical_response"
    entity_id = ENTITY_PHYSICAL_RESPONSE
    _attr_icon = "mdi:transmission-tower-export"

    def __init__(self, hub: BridgeHub) -> None:
        super().__init__(hub)
        self._state: str | None = None
        self._attrs: dict[str, Any] = {}

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(
            self.hass.bus.async_listen(
                EVENT_PHYSICAL_RESPONSE, self._handle_event
            )
        )

    @callback
    def _handle_event(self, event: Event) -> None:
        self._state, self._attrs = logic.parse_physical_response(event.data)
        self.async_write_ha_state()

    @property
    def native_value(self) -> str | None:
        return self._state

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return self._attrs


class BridgePepPriceMixin:
    """Wspólny odczyt konfiguracji i stanów PEP dla obu syntetycznych sensów."""

    def _buy_state(self):
        entry = self.hub.entry
        entity_id = entry.options.get(
            CONF_PEP_BUY_SENSOR, entry.data.get(CONF_PEP_BUY_SENSOR, "")
        )
        return self.hass.states.get(str(entity_id)) if entity_id else None

    def _sell_state(self):
        entry = self.hub.entry
        entity_id = entry.options.get(
            CONF_PEP_SELL_SENSOR, entry.data.get(CONF_PEP_SELL_SENSOR, "")
        )
        return self.hass.states.get(str(entity_id)) if entity_id else None

    def _sell_mode(self) -> str:
        entry = self.hub.entry
        value = entry.options.get(
            CONF_SELL_PRICE_MODE,
            entry.data.get(CONF_SELL_PRICE_MODE, DEFAULT_SELL_PRICE_MODE),
        )
        return pep_price_source.sell_mode_normalize(value)

    def _buy_mode(self) -> str:
        entry = self.hub.entry
        value = entry.options.get(
            CONF_BUY_PRICE_MODE,
            entry.data.get(CONF_BUY_PRICE_MODE, DEFAULT_BUY_PRICE_MODE),
        )
        return pep_price_source.buy_mode_normalize(value)

    def _buy_margin(self) -> float:
        entry = self.hub.entry
        value = entry.options.get(
            CONF_BUY_PRICE_MARGIN,
            entry.data.get(CONF_BUY_PRICE_MARGIN, DEFAULT_BUY_PRICE_MARGIN),
        )
        parsed = prices.to_float(value)
        return 0.0 if parsed is None else parsed

    def _buy_multiplier(self) -> float:
        entry = self.hub.entry
        value = entry.options.get(
            CONF_BUY_PRICE_MULTIPLIER,
            entry.data.get(CONF_BUY_PRICE_MULTIPLIER, DEFAULT_BUY_PRICE_MULTIPLIER),
        )
        parsed = prices.to_float(value)
        return 1.23 if parsed is None or parsed <= 0 else parsed

    def _fixed_price(self) -> float | None:
        entry = self.hub.entry
        mode = self._sell_mode()
        if mode == SELL_MODE_RCEM:
            entity_id = entry.options.get(
                CONF_PEP_RCEM_SENSOR,
                entry.data.get(CONF_PEP_RCEM_SENSOR, DEFAULT_PEP_RCEM_SENSOR),
            )
            state = self.hass.states.get(str(entity_id)) if entity_id else None
            return prices.to_float(getattr(state, "state", None))
        value = entry.options.get(
            CONF_SELL_PRICE_FIXED,
            entry.data.get(CONF_SELL_PRICE_FIXED, DEFAULT_SELL_PRICE_FIXED),
        )
        return prices.to_float(value)

    def _sell_buy_factor(self) -> float:
        entry = self.hub.entry
        value = entry.options.get(
            CONF_SELL_PRICE_BUY_FACTOR,
            entry.data.get(
                CONF_SELL_PRICE_BUY_FACTOR, DEFAULT_SELL_PRICE_BUY_FACTOR
            ),
        )
        parsed = prices.to_float(value)
        return DEFAULT_SELL_PRICE_BUY_FACTOR if parsed is None else parsed

    def _combined(self):
        buy_state = self._buy_state()
        sell_state = self._sell_state()
        key = (
            id(buy_state),
            getattr(buy_state, "last_updated", None),
            id(sell_state),
            getattr(sell_state, "last_updated", None),
            self._sell_mode(),
            self._fixed_price(),
            self._buy_mode(),
            self._buy_margin(),
            self._buy_multiplier(),
            self._sell_buy_factor(),
        )
        cached = getattr(self, "_combined_cache", None)
        if cached is not None and cached[0] == key:
            return cached[1]
        result = pep_price_source.build_combined_forecast(
            buy_state,
            sell_state,
            sell_mode=key[4],
            fixed_price=key[5],
            buy_mode=key[6],
            buy_margin=key[7],
            buy_multiplier=key[8],
            sell_buy_factor=key[9],
        )
        self._combined_cache = (key, result)
        return result

    @staticmethod
    def _public_metadata(meta: Any) -> dict[str, Any]:
        """Metadane bez wewnętrznych kluczy guardu (nie duplikujemy mapy)."""
        return {
            key: value
            for key, value in dict(meta or {}).items()
            if not str(key).startswith("guard_")
        }


class BridgePepPriceForecastSensor(BridgePepPriceMixin, BridgeEntity, SensorEntity):
    """Syntetyczny sensor cenowy zgodny z kontraktem ``forecast`` mostu."""

    _attr_translation_key = "pep_price_forecast"
    _attr_has_entity_name = True
    _attr_unique_id = "emhass_hm_bridge_pep_price_forecast"
    entity_id = ENTITY_PEP_PRICE_FORECAST
    _attr_icon = "mdi:cash-clock"
    _attr_native_unit_of_measurement = "PLN/kWh"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_should_poll = False
    # Recorder nie zapisuje dużego atrybutu forecast (antyflood).
    _unrecorded_attributes = frozenset(
        {"forecast", "metadata", "guard_sell_by_start", "sell_tail_by_start"}
    )

    @property
    def available(self) -> bool:
        return self._buy_state() is not None

    @property
    def native_value(self) -> float | None:
        slots, _ = self._combined()
        if not slots:
            return None
        buy, _ = pep_price_source.current_prices(slots, dt_util.now())
        return buy

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        slots, meta = self._combined()
        return {
            "forecast": slots,
            "metadata": self._public_metadata(meta),
            # Cena sprzedaży dla guardu — niezależna od sell_price_mode.
            "guard_sell_by_start": meta.get("guard_sell_by_start", {}),
            # Ogon ceny sprzedaży do horyzontu (RDN/LEAR/profile) — tylko
            # do wyświetlania, guard go nie używa.
            "sell_tail_by_start": self.hub.sell_tail_by_start,
        }


class BridgePepSellPriceSensor(BridgePepPriceMixin, BridgeEntity, SensorEntity):
    """Syntetyczny sensor ceny sprzedaży z atrybutem ``sale_mode``."""

    _attr_translation_key = "pep_sell_price"
    _attr_has_entity_name = True
    _attr_unique_id = "emhass_hm_bridge_pep_sell_price"
    entity_id = ENTITY_PEP_SELL_PRICE
    _attr_icon = "mdi:cash-plus"
    _attr_native_unit_of_measurement = "PLN/kWh"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_should_poll = False
    _unrecorded_attributes = frozenset({"metadata"})

    @property
    def available(self) -> bool:
        return True

    @property
    def native_value(self) -> float | None:
        slots, _ = self._combined()
        if not slots:
            return None
        _, sell = pep_price_source.current_prices(slots, dt_util.now())
        return sell

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        mode = self._sell_mode()
        attrs = {
            "sale_mode": mode,
            "metadata": self._public_metadata(self._combined()[1]),
        }
        if mode == pep_price_source.SELL_MODE_NONE:
            attrs["reason"] = (
                "sell_price_mode=none — most nie wysyła prod_price_forecast, "
                "więc nie ma bieżącej ceny sprzedaży"
            )
        return attrs


class BridgePriceStatusSensor(BridgeEntity, SensorEntity):
    """'EMHASS HM Bridge Price Status' — stan warstwy cen (E10)."""

    _attr_translation_key = "price_status"
    _attr_has_entity_name = True
    _attr_unique_id = "emhass_hm_bridge_price_status"
    entity_id = ENTITY_PRICE_STATUS
    _attr_icon = "mdi:cash-multiple"

    @property
    def native_value(self) -> str:
        """Stan warstwy cen: ok - <źródło> / degraded:<powód> / disabled."""
        reasons = self._reasons()
        if reasons:
            return "degraded:" + ",".join(reasons)
        return f"ok - {self.status_source}"

    def _reasons(self) -> list[str]:
        """Powody degradacji warstwy cen."""
        reasons: list[str] = []
        client = self.hub.emhass_client
        if client is None:
            return ["client_missing"]
        sensor_id = client.price_sensor
        if not sensor_id:
            return ["price_sensor_unset"]
        state = self.hass.states.get(sensor_id)
        if state is None:
            reasons.append("price_sensor_missing")
            return reasons
        if state.attributes.get("forecast") is None:
            reasons.append("no_forecast_attribute")
            return reasons
        entries = prices.normalize_forecast(state.attributes.get("forecast"))
        if not entries:
            reasons.append("forecast_empty")
            return reasons
        # Najpierw sprawdź coverage po ogonie (z ostatniego przebiegu optymalizacji),
        # bo ogon może wypełnić lukę w surowych danych cenowych.
        report = getattr(client, "last_price_report", {}) or {}
        if report:
            coverage_status = report.get("coverage")
            missing_h = report.get("missing_h", 0.0)
            # `tail_filled` = surowa prognoza była krótka, ale ogon został
            # wypełniony (taryfa EMHASS / rdn.jest.pro) i plan ma pełne
            # pokrycie. To nie jest degradacja.
            if coverage_status in ("full", "tail_filled"):
                return reasons
            # Gdy strona zakupu jest obsługiwana przez taryfę EMHASS-a
            # (`buy_tail_source = "emhass_tariff"`, czyli sell wyłączony albo
            # ceny nie rynkowe), most nie wysyła `load_cost_forecast` i EMHASS
            # używa własnej konfiguracji taryfy. Brak pełnego pokrycia nie
            # jest wtedy degradacją — to zamierzone zachowanie.
            if (
                report.get("buy_tail_source") == "emhass_tariff"
                and not client.sell_enabled
            ):
                return reasons
            reasons.append(f"coverage_short:{missing_h:.2f}h")
            return reasons
        # Fallback: oblicz coverage na surowych danych (przed pierwszym przebiegiem)
        # Gdy sprzedaż jest wyłączona, EMHASS używa własnej taryfy — brak
        # pełnego pokrycia nie jest degradacją.
        if not client.sell_enabled:
            return reasons
        ok, missing_h = prices.coverage(
            entries, now=dt_util.utcnow(), horizon_h=client.horizon_h
        )
        if ok:
            return reasons
        reasons.append(f"coverage_short:{missing_h:.2f}h")
        return reasons

    @property
    def status_source(self) -> str:
        """Źródło statusu 'ok' — skąd wzięło się OK dla obu stron (buy i sell).

        Zwraca jedną z wartości:
        - 'coverage' — prognoza pokrywa pełny horyzont (24 h)
        - 'buy:<źródło>/sell:<źródło>' — pokrycie niepełne, ogon uzupełniony
          dla każdej strony osobno (np. 'buy:typical_day/sell:predicted')
        - 'none' — brak danych / błąd
        """
        client = self.hub.emhass_client
        if client is None:
            return "none"
        sensor_id = client.price_sensor
        if not sensor_id:
            return "none"
        state = self.hass.states.get(sensor_id)
        if state is None or state.attributes.get("forecast") is None:
            return "none"
        entries = prices.normalize_forecast(state.attributes.get("forecast"))
        if not entries:
            return "none"
        ok, missing_h = prices.coverage(
            entries, now=dt_util.utcnow(), horizon_h=client.horizon_h
        )
        if ok:
            return "coverage"
        report = getattr(client, "last_price_report", {}) or {}
        mode = client.buy_price_mode
        if mode != BUY_MODE_AUTO:
            # Główne ceny buy pochodzą z PEP (tariff/rce) — ogon jest tylko
            # uzupełnieniem i nie powinien mylić źródła ceny zakupu.
            buy_source = f"pep_{mode}"
        else:
            buy_source = report.get("buy_tail_source", "none")
        sell_source = report.get("sell_tail_source", "none")
        return f"buy:{buy_source}/sell:{sell_source}"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Szczegóły warstwy cen."""
        client = self.hub.emhass_client
        attributes: dict[str, Any] = {
            "reasons": self._reasons(),
            "status_source": self.status_source,
            "emhass_url": client.url if client is not None else None,
        }
        if client is None:
            return attributes
        sensor_id = client.price_sensor
        attributes["price_sensor"] = sensor_id
        attributes["optimize_action"] = client.optimize_action
        attributes["horizon_h"] = client.horizon_h
        attributes["sell_enabled"] = client.sell_enabled
        attributes["buy_price_mode"] = client.buy_price_mode
        attributes["price_fallback"] = client.price_fallback
        attributes["price_sell_sensor"] = client.price_sell_sensor
        sell_state = self.hass.states.get(client.price_sell_sensor)
        if sell_state is not None:
            attributes["sale_mode"] = sell_state.attributes.get("sale_mode")
        attributes["pv_forecast_enabled"] = client.pv_forecast_enabled
        attributes["pv_forecast_sensor"] = client.pv_forecast_sensor
        attributes["pv_forecast_sensors"] = client.pv_forecast_sensors
        # Bieżące ceny rynkowe — do skonfigurowania taryfy awaryjnej
        # w EMHASS (`load_peak_hours_cost`, `photovoltaic_production_sell_price`).
        state = self.hass.states.get(sensor_id)
        if state is not None:
            attributes["current_buy_price"] = _as_float(state.state)
        if sell_state is not None:
            attributes["current_sell_price"] = _as_float(sell_state.state)
        # Raport z ostatniego przebiegu: pokrycie horyzontu i sposób
        # wypełnienia ogona.
        report = getattr(client, "last_price_report", {}) or {}
        attributes["price_coverage"] = report.get("coverage")
        attributes["price_missing_h"] = report.get("missing_h")
        attributes["buy_tail_source"] = report.get("buy_tail_source")
        attributes["buy_tail_steps"] = report.get("buy_tail_steps")
        attributes["buy_tail_fallback_steps"] = report.get("buy_tail_fallback_steps")
        attributes["buy_tail_rdn_steps"] = report.get("buy_tail_rdn_steps")
        attributes["buy_source"] = (
            f"pep_{client.buy_price_mode}"
            if client.buy_price_mode != BUY_MODE_AUTO
            else report.get("buy_tail_source")
        )
        if client.buy_price_mode == BUY_MODE_AUTO:
            attributes["buy_source_note"] = "źródło głównych cen zależy od heurystyki RCE"
        attributes["sell_tail_source"] = report.get("sell_tail_source")
        attributes["sell_tail_steps"] = report.get("sell_tail_steps")
        attributes["sell_tail_fallback_steps"] = report.get("sell_tail_fallback_steps")
        attributes["sell_tail_rdn_steps"] = report.get("sell_tail_rdn_steps")
        if state is not None:
            entries = prices.normalize_forecast(state.attributes.get("forecast"))
            if entries:
                attributes["forecast_points"] = len(entries)
                buys = [e["buy"] for e in entries if e["buy"] is not None]
                sells = [e["sell"] for e in entries if e["sell"] is not None]
                if buys:
                    attributes["buy_min"] = round(min(buys), 4)
                    attributes["buy_max"] = round(max(buys), 4)
                if sells:
                    attributes["sell_min"] = round(min(sells), 4)
                    attributes["sell_max"] = round(max(sells), 4)
        return attributes


class BridgeEvPowerSensor(BridgeEntity, SensorEntity):
    """Aktualna moc ładowarki — z encji wskazanej przez użytkownika.

    Jednostkę przejmujemy z encji źródłowej (kW albo W), więc odczyt zawsze
    znaczy to, co pokazuje urządzenie.
    """

    _attr_translation_key = "ev_power"
    _attr_has_entity_name = True
    _attr_unique_id = "emhass_hm_bridge_ev_power"
    entity_id = ENTITY_EV_POWER
    _attr_icon = "mdi:ev-station"
    _attr_device_class = SensorDeviceClass.POWER
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = "W"

    @property
    def native_value(self) -> float | None:
        return self.hub.ev_power()

    @property
    def native_unit_of_measurement(self) -> str:
        return self.hub.ev_power_unit()

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        planned = self.hub.ev_planned_power()
        return {
            "encja_mocy": self.hub.ev_power_entity or None,
            "półciągłe": self.hub.ev_semi_continuous,
            "planowana_moc": planned,
            "sterowanie_automatyczne": self.hub.ev_auto,
        }


class BridgePowerLoadNoVarLoadsSensor(BridgeEntity, SensorEntity):
    """'EMHASS HM Bridge Power Load No Var Loads' — obciążenie bez wybranych odbiorów.

    Wejście EMHASS `sensor_power_load_no_var_loads`: całkowite obciążenie domu
    minus moc encji wskazanych w opcjach (np. ładowarka EV). Jednostki źródłowe
    są normalizowane do watów.
    """

    _attr_translation_key = "power_load_no_var_loads"
    _attr_has_entity_name = True
    _attr_unique_id = "emhass_hm_bridge_power_load_no_var_loads"
    entity_id = ENTITY_POWER_LOAD_NO_VAR_LOADS
    _attr_icon = "mdi:home-lightning-bolt-outline"
    _attr_device_class = SensorDeviceClass.POWER
    _attr_native_unit_of_measurement = "W"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _unrecorded_attributes = frozenset({"szczegoly", "wylaczone_encje"})

    @property
    def native_value(self) -> float | None:
        net, _ = self.hub.load_power_without_var_loads()
        return net

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        net, details = self.hub.load_power_without_var_loads()
        excluded = sum(item["watts"] or 0 for item in details)
        return {
            "obciazenie_calkowite_w": self.hub.actual_load_power(),
            "suma_wylaczona_w": round(excluded, 1),
            "wylaczone_encje": [item["entity"] for item in details if item["used"]],
            "szczegoly": details,
        }


class BridgeDynamicFloorSensor(BridgeEntity, SensorEntity):
    """'EMHASS HM Bridge Soc Floor Dynamic' — wyliczona podłoga SOC.

    Atrybuty diagnostyczne są zamrażane metodą ``stable_attrs`` dopóki
    zmieni się treść decyzji — tick 60 s nie zapisuje wiersza w recorderze.
    """

    _attr_translation_key = "soc_floor_dynamic"
    _attr_has_entity_name = True
    _attr_unique_id = "emhass_hm_bridge_soc_floor_dynamic"
    entity_id = ENTITY_DYNAMIC_FLOOR
    _attr_icon = "mdi:battery-arrow-down-outline"
    _attr_native_unit_of_measurement = "%"

    @property
    def native_value(self) -> float | None:
        result = self.hub.dynamic_soc_floor_result()
        return result.get("floor") if result else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        result = self.hub.dynamic_soc_floor_result()
        if not result:
            return {}
        attributes = {
            "baza": result.get("base"),
            "wzor": result.get("formula"),
            "powod": result.get("reason"),
            "temperatura": result.get("temp"),
            "zrodlo_temperatury": result.get("temp_source"),
            "pv_dzis": result.get("pv_today_kwh"),
            "pv_jutro": result.get("pv_tomorrow_kwh"),
            "sezon": "zima" if result.get("winter") else "lato",
            "alert": result.get("alert"),
            "wysylka_do_emhass": bool(result.get("send")),
        }
        return self.stable_attrs(
            attributes,
            {"temperatura", "zrodlo_temperatury", "pv_dzis", "pv_jutro"},
        )


class BridgeBalancingShadowSensor(BridgeEntity, SensorEntity):
    """Diagnostyka cienia balansowania (Faza 2) — domyślnie wyłączona.

    Stan = ostatnia faza policzona przez Python. Atrybuty = liczniki różnic
    względem YAML-a. Encja jest wyłączona w rejestrze, więc nie zaśmieca
    dashboardu ani recordera, dopóki użytkownik jej nie włączy.
    """

    _attr_translation_key = "balancing_shadow"
    _attr_has_entity_name = True
    _attr_unique_id = "emhass_hm_bridge_balancing_shadow"
    entity_id = "sensor.emhass_hm_bridge_balancing_shadow"
    _attr_icon = "mdi:shadow"
    _attr_entity_registry_enabled_default = False
    _unrecorded_attributes = frozenset(
        {"divergences", "critical_count", "last_divergence"}
    )

    @property
    def native_value(self) -> str:
        runtime = getattr(self.hub, "balancing_shadow", None)
        return runtime.summary()["state"] if runtime is not None else "off"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        runtime = getattr(self.hub, "balancing_shadow", None)
        if runtime is None:
            return {}
        # Liczniki zmieniają się przy każdej ewaluacji, ale same nie powinny
        # powodować zapisu stanu (churn z hub.signal).
        return self.stable_attrs(
            runtime.summary(), {"evaluations", "last_at", "trace_size"}
        )


class BridgeEnergyLedgerRevenueSensor(BridgeEntity, SensorEntity, RestoreEntity):
    """Dzienny przychód ze sprzedaży; koszt i netto w atrybutach."""

    _attr_translation_key = "energy_ledger_revenue_today"
    _attr_has_entity_name = True
    _attr_unique_id = "emhass_hm_bridge_energy_ledger_revenue_today"
    entity_id = "sensor.emhass_hm_bridge_energy_ledger_revenue_today"
    _attr_icon = "mdi:cash-plus"
    _attr_native_unit_of_measurement = "PLN"
    _attr_device_class = SensorDeviceClass.MONETARY
    _attr_state_class = SensorStateClass.TOTAL

    def __init__(self, hub: BridgeHub) -> None:
        super().__init__(hub)
        self._revenue = 0.0
        self._cost = 0.0
        self._day: str | None = None
        self._import_base: float | None = None
        self._export_base: float | None = None
        self._charge_base: float | None = None
        self._discharge_base: float | None = None

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None:
            self._revenue = logic.to_float(last.state, 0.0) or 0.0
            self._cost = logic.to_float(last.attributes.get("koszt"), 0.0) or 0.0
            self._day = last.attributes.get("dzien")
            self._import_base = logic.to_float(
                last.attributes.get("import_baza_kwh"), None
            )
            self._export_base = logic.to_float(
                last.attributes.get("eksport_baza_kwh"), None
            )
            self._charge_base = logic.to_float(
                last.attributes.get("ladowanie_baza_kwh"), None
            )
            self._discharge_base = logic.to_float(
                last.attributes.get("rozladowanie_baza_kwh"), None
            )
        self._advance()

    @property
    def native_value(self) -> float:
        return round(self._revenue, 2)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        summary = self.hub.ledger_summary()
        month = summary["miesiac"]
        return {
            "dzien": self._day,
            "koszt": round(self._cost, 2),
            "netto": round(self._revenue - self._cost, 2),
            "import_baza_kwh": self._import_base,
            "eksport_baza_kwh": self._export_base,
            "ladowanie_baza_kwh": self._charge_base,
            "rozladowanie_baza_kwh": self._discharge_base,
            "koszt_miesiac": month["koszt"],
            "przychod_miesiac": month["przychod"],
            "netto_miesiac": month["netto"],
            "jakosc_miesiac": month["jakosc"],
            "godziny_miesiac": month["godziny"],
            "pokrycie_miesiac": month.get("pokrycie", 0.0),
            "godziny_offline_miesiac": month.get("godziny_offline", 0),
            "srednia_zakup_miesiac": month.get("srednia_zakup", 0.0),
            "srednia_sprzedaz_miesiac": month.get("srednia_sprzedaz", 0.0),
            "bateria_ladowanie_miesiac": month.get("bateria_ladowanie_kwh", 0.0),
            "bateria_rozladowanie_miesiac": month.get(
                "bateria_rozladowanie_kwh", 0.0
            ),
            "szacowana_oszczednosc_miesiac": month.get(
                "szacowana_oszczednosc", 0.0
            ),
            "metoda_oszczednosci": month.get("metoda_oszczednosci"),
            "import_miesiac": month.get("import_kwh", 0.0),
            "eksport_miesiac": month.get("eksport_kwh", 0.0),
            "miesiace": summary["miesiace"],
            "dni": summary.get("dni", {}),
        }

    @callback
    def _handle_update(self) -> None:
        self._advance()
        self.async_write_ha_state()

    def _price(self, entity_id: str) -> float:
        return logic.to_float(self.hub.get_state(entity_id), 0.0)

    def _advance(self) -> None:
        today = dt_util.now().date().isoformat()
        imported = logic.to_float(
            self.hub.get_state("sensor.hoymiles_inverter_grid_energy_buy_today"), None
        )
        exported = logic.to_float(
            self.hub.get_state("sensor.hoymiles_inverter_grid_energy_sell_today"), None
        )
        if imported is None or exported is None:
            return
        charged = logic.to_float(
            self.hub.get_state("sensor.hoymiles_inverter_battery_charge_energy_today"),
            None,
        )
        discharged = logic.to_float(
            self.hub.get_state(
                "sensor.hoymiles_inverter_battery_discharge_energy_today"
            ),
            None,
        )
        if energy_ledger.day_changed(self._day, today):
            self._day = today
            self._cost = 0.0
            self._revenue = 0.0
            self._import_base = imported
            self._export_base = exported
            self._charge_base = charged
            self._discharge_base = discharged
            self.hub.note_day_base(today, (imported, exported))
            return
        if self._import_base is None or self._export_base is None:
            self._import_base = imported
            self._export_base = exported
            self._charge_base = charged
            self._discharge_base = discharged
            self.hub.note_day_base(today, (imported, exported))
            return
        charge_delta = (
            energy_ledger.counter_delta(self._charge_base, charged)
            if charged is not None and self._charge_base is not None
            else 0.0
        )
        discharge_delta = (
            energy_ledger.counter_delta(self._discharge_base, discharged)
            if discharged is not None and self._discharge_base is not None
            else 0.0
        )
        if charged is not None:
            self._charge_base = charged
        if discharged is not None:
            self._discharge_base = discharged
        metadata = (
            self.hass.states.get("sensor.emhass_hm_bridge_price_forecast").attributes.get(
                "metadata"
            )
            if self.hass.states.get("sensor.emhass_hm_bridge_price_forecast")
            else None
        ) or {}
        buy_min = logic.to_float(metadata.get("buy_min"), None)
        buy_max = logic.to_float(metadata.get("buy_max"), None)
        cheap_threshold = (
            (buy_min + buy_max) / 2
            if buy_min is not None and buy_max is not None and buy_max > buy_min
            else None
        )
        buy_price = self._price("sensor.emhass_hm_bridge_price_forecast")
        sell_price = self._price("sensor.emhass_hm_bridge_sell_price")
        delta = energy_ledger.settle(
            energy_ledger.counter_delta(self._import_base, imported),
            energy_ledger.counter_delta(self._export_base, exported),
            buy_price,
            sell_price,
        )
        self._cost += delta.cost
        self._revenue += delta.revenue
        self._import_base = imported
        self._export_base = exported
        self.hub.record_ledger_delta(
            delta,
            buy_price,
            sell_price,
            battery_charge_kwh=charge_delta,
            battery_discharge_kwh=discharge_delta,
            cheap_threshold=cheap_threshold,
        )


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Rejestracja sensorów mostu."""
    hub: BridgeHub = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        [
            BridgePlanSensor(hub),
            BridgePlanTimelineSensor(hub),
            BridgeStatusSensor(hub),
            BridgeBalancingShadowSensor(hub),
            BridgeDynamicFloorSensor(hub),
            BridgeLastWriteSensor(hub),
            BridgeLastWriteConfirmedSensor(hub),
            BridgeWritesTodaySensor(hub),
            BridgeWritesTotalSensor(hub),
            BridgeEspWritesTotalSensor(hub),
            BridgeEepromStatsSensor(hub),
            BridgeHardwareModeSensor(hub),
            BridgePlannedWritesSensor(hub),
            BridgePlannedBatteryEnergySensor(hub),
            BridgePlannedBatteryCyclesSensor(hub),
            BridgeBatteryCyclesSensor(hub),
            BridgeForecastLoadTodaySensor(hub),
            BridgeForecastLoadTomorrowSensor(hub),
            BridgeContractValidationSensor(hub),
            BridgeDecisionsSensor(hub),
            BridgeActualLoadPowerSensor(hub),
            BridgeControlOwnerSensor(hub),
            BridgePhysicalResponseSensor(hub),
            BridgePriceStatusSensor(hub),
            BridgePepPriceForecastSensor(hub),
            BridgePepSellPriceSensor(hub),
            BridgeEvPowerSensor(hub),
            BridgePowerLoadNoVarLoadsSensor(hub),
            BridgeEnergyLedgerRevenueSensor(hub),
            BridgePlannedProfitCurrentSlotSensor(hub),
            BridgePlannedProfitHorizonSensor(hub),
            BridgePlannedProfit24hSensor(hub),
        ]
    )
