"""Rdzeń mostu: konfiguracja, stan runtime i listenery (E2 — tylko odczyt).

Odpowiednik automatyzacji z pliku 3 (strona odczytu + cykl uzbrojenia):

* plan liczony zawsze (cache unieważniany przy każdej istotnej zmianie stanu
  oraz co `TICK_SECONDS`),
* start HA → uzbrojenie OFF, znacznik transakcji wyzerowany (fail-safe),
* +30 s po starcie → auto-uzbrojenie, tylko przy `auto_arm` ON, braku
  konfliktu i trybie != off_grid — bez ponawiania,
* ścieżka zapisu: setery (E3, `setters.py`) i rdzeń transakcji
  (E4, `applier.py`).
"""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import date, datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_HOMEASSISTANT_START, STATE_ON
from homeassistant.core import (
    CALLBACK_TYPE,
    Event,
    HomeAssistant,
    HomeAssistantError,
    callback,
)
from homeassistant.helpers.entity_registry import EVENT_ENTITY_REGISTRY_UPDATED
from homeassistant.helpers.event import (
    async_call_later,
    async_track_state_change_event,
    async_track_time_change,
    async_track_time_interval,
)
from homeassistant.util import dt as dt_util

from . import contracts as contract_logic
from . import costfun as costfun_logic
from . import decisions as decision_logic
from . import engine
from . import ev
from . import energy_ledger
from . import eeprom_stats
from . import grid_guard
from . import import_guard
from . import load_forecast as load_forecast_logic
from . import load_power as load_power_logic
from . import pep_price_source
from . import plan as logic
from . import prices as price_logic
from . import slot_value as slot_value_logic
from . import soc_floor_logic
from . import soc_guard as soc_guard_logic
from .const import (
    AUTO_ARM_DELAY_SECONDS,
    BALANCING_ACTIVE_ENTITY,
    BALANCING_TX_ENTITY,
    BLOCKED_HW_MODES,
    ENTITY_GRID_TOTAL_POWER,
    BMS_DATA_MAX_AGE_S,
    CONF_FIRMWARE_DEVICE,
    CONF_EMHASS_URL,
    CONF_IMPORT_GUARD_COOLDOWN_S,
    CONF_IMPORT_GUARD_DURATION_S,
    CONF_IMPORT_GUARD_ENABLED,
    CONF_IMPORT_GUARD_MAX_OVERRIDE_S,
    CONF_IMPORT_GUARD_PV_STABLE_S,
    CONF_IMPORT_GUARD_PV_SURPLUS_W,
    CONF_IMPORT_GUARD_RECOVERY_RATIO,
    CONF_IMPORT_GUARD_RECOVERY_S,
    CONF_IMPORT_GUARD_SENSOR_TIMEOUT_S,
    CONF_IMPORT_GUARD_THRESHOLD_W,
    CONF_LOAD_EXCLUDE_ENTITIES,
    CONF_EPS_SAFETY_MODE,
    CONF_OFFGRID_INVERT,
    CONF_OFFGRID_SENSOR,
    CONF_OPTIMIZE_ACTION,
    CONF_OPTIMIZATION_STEP_MIN,
    DEFAULT_IMPORT_GUARD_COOLDOWN_S,
    DEFAULT_IMPORT_GUARD_DURATION_S,
    DEFAULT_IMPORT_GUARD_ENABLED,
    DEFAULT_IMPORT_GUARD_MAX_OVERRIDE_S,
    DEFAULT_IMPORT_GUARD_PV_STABLE_S,
    DEFAULT_IMPORT_GUARD_PV_SURPLUS_W,
    DEFAULT_IMPORT_GUARD_RECOVERY_RATIO,
    DEFAULT_IMPORT_GUARD_RECOVERY_S,
    DEFAULT_IMPORT_GUARD_SENSOR_TIMEOUT_S,
    DEFAULT_IMPORT_GUARD_THRESHOLD_W,
    DEFAULT_LOAD_EXCLUDE_ENTITIES,
    DEFAULT_EPS_SAFETY_MODE,
    DEFAULT_OFFGRID_INVERT,
    DEFAULT_OFFGRID_SENSOR,
    CONF_OPTIMIZE_HORIZON_H,
    CONF_PRICE_FALLBACK,
    CONF_PRICE_FORECAST_ENABLED,
    CONF_PRICE_GUARD_ENABLED,
    CONF_PRICE_GUARD_MAX_BUY,
    CONF_PRICE_GUARD_MIN_SELL,
    ENTITY_PEP_PRICE_FORECAST,
    ENTITY_PEP_SELL_PRICE,
    CONF_PRICE_FORECAST_PV_AZIMUTH,
    CONF_PRICE_FORECAST_PV_TILT,
    CONF_PRICE_FORECAST_PV_KWP,
    CONF_PRICE_FORECAST_PV_EFFICIENCY,
    CONF_PRICE_FORECAST_USE_OWN_PV,
    CONF_PRICE_FORECAST_LONGITUDE,
    CONF_PRICE_FORECAST_LATITUDE,
    CONF_PV_FORECAST_ENABLED,
    CONF_PV_FORECAST_SENSOR,
    DEFAULT_PRICE_FORECAST_ENABLED,
    DEFAULT_PRICE_GUARD_ENABLED,
    DEFAULT_PRICE_GUARD_MAX_BUY,
    DEFAULT_PRICE_GUARD_MIN_SELL,
    PRICE_GUARD_HYST_PLN,
    PRICE_GUARD_MAX_AGE_S,
    RDN_CACHE_TTL_S,
    RDN_REFRESH_MINUTE,
    TAIL_PROFILE_TTL_S,
    CONF_EV_AUTO,
    CONF_EV_CHARGER_ENTITY,
    CONF_EV_CURRENT_ENTITY,
    CONF_EV_MAX_CURRENT_A,
    CONF_EV_MIN_CURRENT_A,
    CONF_EV_PHASES,
    CONF_EV_PLAN_ENTITY,
    CONF_EV_POWER_ENTITY,
    CONF_EV_POWER_SENSOR,
    CONF_EV_SEMI_CONTINUOUS,
    CONF_EV_VOLTAGE,
    DEFAULT_EV_MAX_CURRENT_A,
    DEFAULT_EV_MIN_CURRENT_A,
    DEFAULT_EV_PHASES,
    DEFAULT_EV_VOLTAGE,
    CONF_FIRMWARE_PREFIX,
    CONF_INVERTER_RATED_POWER_KW,
    CONF_OPTIM_STATUS,
    CONF_POWER_DEADBAND_PP,
    CONF_FUSE_CADENCE_S,
    CONF_DAILY_BUDGET,
    CONF_SAFE_MODE_ON_DISARM,
    CONF_P_BATT_FORECAST,
    CONF_P_GRID_FORECAST,
    CONF_P_LOAD_FORECAST,
    CONF_SOC_BATT_FORECAST,
    CONF_SOC_NOW,
    CONF_BATTERY_ENERGY_SENSOR,
    CONF_BATTERY_CAPACITY_SENSOR,
    DEFAULT_EV_PLAN_ENTITY,
    DEFAULT_EV_SEMI_CONTINUOUS,
    DEFAULT_PV_FORECAST_ENABLED,
    DEFAULT_FIRMWARE_PREFIX,
    DEFAULT_INVERTER_RATED_POWER_KW,
    DEFAULT_OPTIM_STATUS,
    DEFAULT_OPTIMIZE_HORIZON_H,
    DEFAULT_OPTIMIZATION_STEP_MIN,
    MPC_RESTORE_DELAY_S,
    MPC_START_SECOND,

    mpc_minutes as mpc_minutes_for_step,
    mpc_rerun_decision,
    mpc_watchdog_min as watchdog_min_for_step,
    DEFAULT_POWER_DEADBAND_PP,
    DEFAULT_FUSE_CADENCE_S,
    DEFAULT_DAILY_BUDGET,
    DEFAULT_P_BATT_FORECAST,
    DEFAULT_P_GRID_FORECAST,
    DEFAULT_P_LOAD_FORECAST,
    DEFAULT_SOC_BATT_FORECAST,
    DEFAULT_SOC_NOW,
    DEFAULT_BATTERY_ENERGY_SENSOR,
    DEFAULT_BATTERY_CAPACITY_SENSOR,
    BATTERY_CYCLE_DOD,
    BATTERY_CYCLE_OFFSET,
    CONF_PRICE_FORECAST_PV_SOURCE,
    CONF_PRICE_FORECAST_PV_USE_OPENMETEO_FALLBACK,
    CONF_DYNAMIC_FLOOR_ALERT_SENSORS,
    CONF_DYNAMIC_FLOOR_ENABLED,
    CONF_DYNAMIC_FLOOR_FROST_SENSORS,
    CONF_DYNAMIC_FLOOR_LIGHTNING_SENSOR,
    CONF_DYNAMIC_FLOOR_PV_TODAY,
    CONF_DYNAMIC_FLOOR_PV_TOMORROW,
    CONF_DYNAMIC_FLOOR_TEMP_SENSORS,
    DYNAMIC_FLOOR_CACHE_S,
    DEFAULT_DYNAMIC_FLOOR_ALERT_SENSORS,
    DEFAULT_DYNAMIC_FLOOR_ENABLED,
    DEFAULT_DYNAMIC_FLOOR_FROST_SENSORS,
    DEFAULT_DYNAMIC_FLOOR_LIGHTNING_SENSOR,
    DEFAULT_DYNAMIC_FLOOR_PV_TODAY,
    DEFAULT_DYNAMIC_FLOOR_PV_TOMORROW,
    DEFAULT_DYNAMIC_FLOOR_TEMP_SENSORS,
    DEFAULT_PRICE_FORECAST_PV_SOURCE,
    DEFAULT_PRICE_FORECAST_PV_USE_OPENMETEO_FALLBACK,
    DOMAIN,
    EEPROM_KEEP_DAYS,
    EEPROM_MIN_SAMPLES,
    EEPROM_NOTIFICATION_ID,
    EEPROM_RATE_WINDOW_DAYS,
    EEPROM_STORE_KEY,
    EEPROM_WARN_RATIO,
    ENTITY_PLANNED_WRITES,
    LIVE_OPTION_KEYS,
    PLAN_LIMIT_NOTIFICATION_ID,
    PLAN_PROFIT_LOG_INTERVAL_S,
    PLAN_PROFIT_MIN_INTERVAL_S,
    RAW_EMS_CONTROL_READBACK_GENERATION,
    RAW_EMS_DISPATCHED_WRITES,
    GRID_LOSS_VOLTAGE_THRESHOLD_V,
    RAW_DSP_SAFETY_FAULTS,
    RAW_EMS_MAXIMUM_DISCHARGE_POWER_READBACK,
    RAW_EMS_MODE_READBACK_CODE,
    RAW_GRID_VOLTAGE_L1,
    RAW_GRID_VOLTAGE_L2,
    RAW_GRID_VOLTAGE_L3,
    RAW_INVERTER_WORK_STATUS,
    SELECT_TRYB_EMS,
    EMS_MODE_RAW_OPTIONS,
    RAW_EMS_VERIFIED_HARDWARE_READBACK_SUPPORTED,
    RAW_LOAD_POWER_L1N,
    RAW_OVERVIEW_LOAD_ACTIVE_POWER,
    RAW_LOAD_POWER_L2N,
    RAW_LOAD_POWER_L3N,
    RAW_MACHINES_TYPE,
    RAW_NUMBER_OF_MACHINES_MASTER_AND_SLAVE,
    NOTIFY_MIN_INTERVAL_S,
    DISPATCH_BATCH_GAP_S,
    DISPATCH_BATCH_SIZE,
    DISPATCH_COALESCE_S,
    RAW_MAXIMUM_CHARGE_CURRENT,
    RAW_MAXIMUM_DISCHARGE_CURRENT,
    RAW_BATTERY_VOLTAGE_BMS,
    TICK_SECONDS,
)

_LOGGER = logging.getLogger(__name__)


class BridgeHub:
    """Stan runtime mostu + warstwa odczytu (E2)."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self._cfg: dict[str, Any] = {**entry.data, **entry.options}
        # Migawka opcji — po niej poznajemy, co dokładnie się zmieniło
        # (zmiana samych opcji EV nie wymaga przeladowania integracji).
        self._options_snapshot: dict[str, Any] = dict(entry.options)

        # Stan runtime (znacznik transakcji — E4; wartości przywracane przez encje).
        self.write_active = False
        self.last_write: datetime | None = None
        # Wariant A: koniec backoffu po nieudanej próbie zapisu. Gdy jest
        # ustawiony, bramka E liczy się z tego znacznika zamiast z `last_write`
        # — próba bez zapisu nie zużywa EEPROM. `None` = brak backoffu.
        self.next_attempt_after: datetime | None = None
        # Zatrzask epizodu (wariant B dla trybu): trzymany tryb
        # ładowania/rozładowania, dopóki plan prosi o ten sam rodzaj epizodu.
        # Używany przez transakcję (engine.evaluate) i raportowany przez
        # encję planu jako tryb faktycznie realizowany.
        self.mode_latch: engine.ModeLatch | None = None
        # Ostatni potwierdzony zapis (po odczycie zwrotnym). `last_write` to
        # kotwica kadencji — start transakcji, przesuwa się także wtedy, gdy
        # seter nie potwierdził zapisu.
        self.last_write_confirmed: datetime | None = None
        self.writes_today = 0
        # Dzień, którego dotyczy writes_today (ISO, strefa lokalna) — do
        # poprawnego odtworzenia licznika po restarcie.
        self.writes_day: str | None = None
        self.writes_total = 0
        # Kumulatywny licznik zapisów ESP (wszystkie dispatchy: EMS + balansowanie
        # + ręczne). Przeżywa restart HA (RestoreEntity na sensorze). Reset ESP
        # wykrywany po spadku wartości — poprzednia sesja dodawana do akumulatora.
        self.esp_writes_accumulated = 0
        self._last_esp_writes: int | None = None
        # Ostatnia ocena zapisu do EMS: wynik transakcji + powody blokady.
        # Aktualizowana co tick (60 s) i po każdej transakcji; czyta ją
        # encja `binary_sensor.emhass_hm_bridge_write_blocked`.
        self._write_status: dict[str, Any] = {}
        # Bufor decyzji i podsumowanie ostatniego przeliczenia EMHASS.
        self._decisions: list[dict[str, Any]] = []
        self._last_emhass_result: dict[str, Any] = {}
        # Harmonogram MPC w mostie (zamiast automatyzacji w YAML).
        self._mpc_running = False
        # Jeden rerun po zakończeniu bieżącego przebiegu (nie gubimy ticku).
        self._mpc_pending = False
        self._last_optim_attempt_at: datetime | None = None
        self._last_optim_success_at: datetime | None = None
        # Cache planu z cost_profit z API EMHASS — uzupełniane asynchronicznie
        # po każdej zmianie planu (notify). Sensory czytają z plan_profit_slots.
        self._plan_profit_cache: list[dict[str, Any]] | None = None
        # Throttling pobrań planu: czas ostatniego startu (monotonic) i flaga
        # requestu w locie. notify() leci przy każdej zmianie surowców, a plan
        # EMHASS zmienia się co 15 min — bez tego było ~8 requestów/min.
        self._plan_profit_fetch_last: float | None = None
        self._plan_profit_fetch_running = False
        # Throttling logu nieudanego pobrania planu: czas ostatniego
        # ostrzeżenia i liczba cichych powtórzeń od tego czasu.
        self._plan_fetch_warned_at: datetime | None = None
        self._plan_fetch_repeats = 0
        # Znacznik „już ostrzeżono o przekroczeniu planu" — powiadomienie tylko
        # raz na jedno przekroczenie (kasowany, gdy plan wróci w budżet).
        self._plan_limit_notified = False
        # Czy most był uzbrojony tuż przed przekroczeniem budżetu — używane
        # do automatycznego ponownego uzbrojenia, gdy plan wróci w normę.
        self._armed_before_breach = False

        # Referencje encji sterujących (ustawiane przez platformy).
        self.armed_switch: Any = None
        self.auto_arm_switch: Any = None
        self.dynamic_floor_send_switch: Any = None
        self.soc_floor_number: Any = None
        # Silnik seterów (E3) i rdzeń transakcji (E4; ustawiane w setup).
        self.setter_runner: Any = None
        self.applier: Any = None
        # Klient EMHASS (E10 — warstwa cen i wyzwalanie optymalizacji).
        self.emhass_client: Any = None
        # Cień balansowania (Faza 2) — tylko diagnostyka, zero zapisów do EMS.
        self.balancing_shadow: Any = None
        # Sterowanie ładowarką (EV) — znacznik aktywnego przebiegu.
        self._ev_follow_busy = False

        # Cache mapowania rola -> entity_id dla wybranego urzadzenia ESPHome.
        self._role_map_cache: dict[str, str] | None = None

        self._plan: logic.PlanResult | None = None
        self._reasons: list[str] | None = None
        self._timeline: list[dict[str, Any]] | None = None
        self._battery_plan_cache: dict[str, Any] | None = None
        # Prognoza zużycia domu — wyłącznie dane z EMHASS, bez licznika.
        # Migawka z początku doby jest odtwarzana z rejestratora raz na dobę.
        self._forecast_cache: dict[str, Any] | None = None
        self._forecast_snapshot_day: date | None = None
        self._forecast_snapshot_at: datetime | None = None
        self._forecast_snapshot_slots: list[dict[str, Any]] = []
        self._forecast_snapshot_error: str | None = None
        self._forecast_snapshot_retry_at = 0.0
        # Funkcja celu EMHASS wybierana w locie (select mostu).
        self._cost_function = costfun_logic.KEEP
        # Zabezpieczenie SOC (potwierdzenie 30 s + histereza 2 pp).
        self._soc_guard = soc_guard_logic.SocGuard()
        # Dynamiczna podłoga SOC — wynik i moment wyliczenia (cache 15 min).
        self._dynamic_floor_cache: dict[str, Any] | None = None
        self._dynamic_floor_at: float | None = None
        self._unsubs: list[CALLBACK_TYPE] = []
        # Jeden pisarz do falownika naraz (applier + ręczne usługi seterów).
        self._write_lock = asyncio.Lock()
        # Ogon ceny sprzedaży do horyzontu (tylko do wyświetlania w dashboardzie):
        # cache RDN odświeżany raz na godzinę + gotowa mapa start → zł/kWh.
        self._rdn_entries: list[dict[str, Any]] = []
        self._rdn_fetched_at: datetime | None = None
        self._rdn_lock = asyncio.Lock()
        self._sell_tail_by_start: dict[str, float] = {}
        self._sell_tail_built_at: datetime | None = None
        # Off-grid: stan z detekcji zdarzeniowej (grid_guard + opcjonalny sensor).
        self._offgrid_state: grid_guard.OffGridState | None = None
        # ImportGuard: stan maszyny i wynik ostatniej akcji.
        self._import_guard_state = import_guard.ImportGuardState()
        self._import_guard_action: str | None = None
        # Bilans godzinowy (Energy Ledger) trwały w Store.
        self._ledger_records: dict[str, dict] = {}
        self._ledger_index = energy_ledger.LedgerIndex()
        # Bazy dni (Energy Ledger): day_iso -> (import_base, export_base).
        self._day_bases: dict[str, tuple[float, float]] = {}
        self._ledger_summary_cache: dict[str, Any] | None = None
        self._decision_slot_cache: tuple[float, Any] | None = None
        self._entity_writes: list[Any] = []
        self._dispatch_unsub: CALLBACK_TYPE | None = None
        self._dispatch_index = 0
        self._timeline_key: tuple[Any, ...] | None = None
        self._ledger_hour: str | None = None
        from homeassistant.helpers.storage import Store  # lokalnie: testy stubują HA

        self._ledger_store = Store(hass, 1, f"{DOMAIN}.energy_ledger")
        # Trwałe dobowe statystyki zapisów EEPROM (archiwum + tempo dobowy).
        self._eeprom_store = Store(hass, 1, EEPROM_STORE_KEY)
        self._eeprom_days: dict[str, int] = {}
        self._eeprom_warning_active = False
        self._sell_tail_running = False
        self._sell_tail_task: asyncio.Task | None = None
        self._sell_tail_retry_unsub: CALLBACK_TYPE | None = None
        self._sell_tail_retries = 0
        self._tail_profiles_at: datetime | None = None
        self._tail_profiles: tuple[dict[int, float], dict[int, float]] = ({}, {})
        # Remover jednorazowego listenera startu HA — trzymany osobno, bo po
        # wystąpieniu zdarzenia HA usuwa listener i remover przestaje działać
        # (wywołanie go rzuca "Unable to remove unknown job listener").
        self._start_unsub: CALLBACK_TYPE | None = None
        # Throttling odświeżeń wywołanych zmianą surowców (moc obciążenia
        # zmienia się kilka razy na sekundę). Tick i zdarzenia rzadkie
        # wołają notify() bezpośrednio.
        self._last_notify_mono = 0.0
        self._notify_unsub: CALLBACK_TYPE | None = None
        # Ostatnia **treść** trajektorii planu i moment jej realnej zmiany —
        # atrybut built_at nie może być liczony przy każdym odczycie.
        self._timeline_last: list[dict[str, Any]] = []
        self._timeline_built_at: datetime | None = None
        self.signal = f"{DOMAIN}_{entry.entry_id}_update"

    # ---------------------------------------------------------------- odczyt
    def conf(self, key: str, default: Any) -> Any:
        """Wartość z data/options; puste = domyślna."""
        value = self._cfg.get(key)
        return default if value in (None, "") else value

    @property
    def p_batt_entity(self) -> str:
        return self.conf(CONF_P_BATT_FORECAST, DEFAULT_P_BATT_FORECAST)

    @property
    def soc_batt_entity(self) -> str:
        return self.conf(CONF_SOC_BATT_FORECAST, DEFAULT_SOC_BATT_FORECAST)

    @property
    def p_grid_entity(self) -> str:
        return self.conf(CONF_P_GRID_FORECAST, DEFAULT_P_GRID_FORECAST)

    @property
    def p_load_forecast_entity(self) -> str:
        """Encja prognozy zużycia domu (`p_load_forecast`)."""
        return self.conf(CONF_P_LOAD_FORECAST, DEFAULT_P_LOAD_FORECAST)

    @property
    def cost_function(self) -> str:
        """Wybrany tryb funkcji celu (`keep` = bez zmian)."""
        return self._cost_function

    def set_cost_function(self, option: str) -> bool:
        """Ustaw tryb funkcji celu. Zwraca False dla nieznanej opcji."""
        if option not in costfun_logic.COST_FUNCTIONS:
            return False
        if self._cost_function == option:
            return True
        self._cost_function = option
        return True

    def contract_entities_map(self) -> dict[str, str | None]:
        """Mapa pól kontraktu do encji (wejście do walidacji semantycznej)."""
        return {
            "p_batt_forecast": self.p_batt_entity,
            "soc_batt_forecast": self.soc_batt_entity,
            "p_grid_forecast": self.p_grid_entity,
            "optim_status": self.optim_entity,
            "soc_now": self.soc_now_entity,
            "p_load_forecast": self.p_load_forecast_entity,
            "price_sensor": ENTITY_PEP_PRICE_FORECAST,
        }

    def contract_validation(self) -> dict[str, Any]:
        """Świeże wyniki walidacji semantycznej encji kontraktu."""
        config = self.contract_entities_map()
        states: dict[str, tuple[Any, Any]] = {}
        for entity_id in config.values():
            if not entity_id:
                continue
            state = self.hass.states.get(entity_id)
            if state is not None:
                states[entity_id] = (state.state, state.attributes)
        results = contract_logic.validate_all(config, states)
        return {
            "results": results,
            "critical": contract_logic.critical_errors(results),
            "status": contract_logic.worst_status(results),
            "checked_at": dt_util.utcnow().isoformat(),
        }

    @property
    def optim_entity(self) -> str:
        return self.conf(CONF_OPTIM_STATUS, DEFAULT_OPTIM_STATUS)

    @property
    def soc_now_entity(self) -> str:
        return self.conf(CONF_SOC_NOW, DEFAULT_SOC_NOW)

    @property
    def battery_energy_sensor(self) -> str:
        """Encja skumulowanej energii rozładowanej z baterii (Hoymiles)."""
        return self.conf(
            CONF_BATTERY_ENERGY_SENSOR, DEFAULT_BATTERY_ENERGY_SENSOR
        )

    @property
    def battery_capacity_sensor(self) -> str:
        """Encja pojemności baterii (Hoymiles)."""
        return self.conf(
            CONF_BATTERY_CAPACITY_SENSOR, DEFAULT_BATTERY_CAPACITY_SENSOR
        )

    def battery_cycles(self) -> dict[str, Any]:
        """Cykle baterii: od instalacji (DoD) + offset sprzed instalacji.

        Licznik BMS jest całkowity (od fabryki), a falownik liczy energię
        od zera — dlatego `cycles_since_install` (energia ÷ pojemność
        użyteczna) jest mniejsze od wskazania BMS o stały offset
        (naładowanie do 50% przy zakupie + testy fabryczne).

        Zwraca słownik z rozbiciem; `cycles` = 0.0 gdy brak danych.
        """
        empty = {
            "cycles": 0.0,
            "cycles_since_install": 0.0,
            "offset": BATTERY_CYCLE_OFFSET,
            "dod": BATTERY_CYCLE_DOD,
            "energy_kwh": None,
            "capacity_kwh": None,
            "usable_kwh": None,
        }
        energy_state = self.hass.states.get(self.battery_energy_sensor)
        capacity_state = self.hass.states.get(self.battery_capacity_sensor)
        if energy_state is None or capacity_state is None:
            return empty
        try:
            energy = float(energy_state.state)
            capacity = float(capacity_state.state)
        except (TypeError, ValueError):
            return empty
        usable = capacity * BATTERY_CYCLE_DOD
        if usable <= 0:
            return empty
        since_install = energy / usable
        return {
            "cycles": round(since_install + BATTERY_CYCLE_OFFSET, 3),
            "cycles_since_install": round(since_install, 3),
            "offset": BATTERY_CYCLE_OFFSET,
            "dod": BATTERY_CYCLE_DOD,
            "energy_kwh": round(energy, 3),
            "capacity_kwh": round(capacity, 3),
            "usable_kwh": round(usable, 3),
        }

    def battery_cycles_actual(self) -> float:
        """Liczba cykli baterii (lifetime, zgodna z licznikiem BMS)."""
        return self.battery_cycles()["cycles"]

    @property
    def firmware_prefix(self) -> str:
        return self.conf(CONF_FIRMWARE_PREFIX, DEFAULT_FIRMWARE_PREFIX)

    @property
    def firmware_device_id(self) -> str:
        """Id urządzenia ESPHome z firmware'em (puste = tylko prefiks)."""
        return str(self.conf(CONF_FIRMWARE_DEVICE, "") or "")

    @property
    def inverter_rated_power_kw(self) -> float:
        """Moc znamionowa jednego falownika [kW] — z opcji mostu (domyślnie 10)."""
        value = self.conf(CONF_INVERTER_RATED_POWER_KW, DEFAULT_INVERTER_RATED_POWER_KW)
        try:
            return float(value)
        except (TypeError, ValueError):
            return DEFAULT_INVERTER_RATED_POWER_KW

    @property
    def power_deadband_pp(self) -> float:
        """Histereza mocy w procentach znamionowej — minimalna zmiana mocy [%], która wyzwala zapis."""
        value = self.conf(CONF_POWER_DEADBAND_PP, DEFAULT_POWER_DEADBAND_PP)
        try:
            return float(value)
        except (TypeError, ValueError):
            return DEFAULT_POWER_DEADBAND_PP

    @property
    def fuse_cadence_s(self) -> float:
        """Minimalny odstęp między zapisami do falownika [s] — bramka E."""
        value = self.conf(CONF_FUSE_CADENCE_S, DEFAULT_FUSE_CADENCE_S)
        try:
            return float(value)
        except (TypeError, ValueError):
            return DEFAULT_FUSE_CADENCE_S

    @property
    def daily_budget(self) -> int:
        """Dobowy budżet zapisów do falownika — bezpiecznik G.

        Czytany z opcji wpisu, więc zmiana encji number działa natychmiast.
        """
        value = self.conf(CONF_DAILY_BUDGET, DEFAULT_DAILY_BUDGET)
        try:
            return max(1, int(float(value)))
        except (TypeError, ValueError):
            return DEFAULT_DAILY_BUDGET

    @property
    def price_sensor(self) -> str:
        """Syntetyczny forecast PEP — jedyne źródło ceny dla planu i guardu."""
        return ENTITY_PEP_PRICE_FORECAST

    @property
    def price_guard_enabled(self) -> bool:
        return bool(self.conf(CONF_PRICE_GUARD_ENABLED, DEFAULT_PRICE_GUARD_ENABLED))

    @property
    def price_guard_min_sell(self) -> float:
        value = self.conf(CONF_PRICE_GUARD_MIN_SELL, DEFAULT_PRICE_GUARD_MIN_SELL)
        try:
            return float(value)
        except (TypeError, ValueError):
            return DEFAULT_PRICE_GUARD_MIN_SELL

    @property
    def price_guard_max_buy(self) -> float:
        value = self.conf(CONF_PRICE_GUARD_MAX_BUY, DEFAULT_PRICE_GUARD_MAX_BUY)
        try:
            return float(value)
        except (TypeError, ValueError):
            return DEFAULT_PRICE_GUARD_MAX_BUY

    def price_guard_state(self) -> dict[str, Any]:
        """(blokada, powód, buy, sell, slot) z forecastu czujnika zakupu.

        Sprzedaż fail-closed (brak/stara cena → blokada eksportu).
        Zakup fail-open (brak/stara cena → brak blokady; pilnuje tego
        bramka świeżości planu).
        """
        result: dict[str, Any] = {
            "block": None,
            "reason": None,
            "buy": None,
            "sell": None,
            "slot": None,
        }
        if not self.price_guard_enabled:
            return result
        state = self.hass.states.get(self.price_sensor)
        if state is None:
            result["reason"] = "price_sensor_missing"
            result["block"] = "grid_discharge"
            return result
        reported = state.last_reported or state.last_updated
        age = (dt_util.utcnow() - reported).total_seconds() if reported else 1e9
        if state.attributes.get("forecast") is None or age > PRICE_GUARD_MAX_AGE_S:
            result["reason"] = "price_forecast_stale"
            result["block"] = "grid_discharge"
            return result
        entries = price_logic.normalize_forecast(state.attributes.get("forecast"))
        buy, sell, slot = price_logic.price_at(entries, dt_util.now())
        if sell is None and slot is not None:
            # Przy sell_price_mode=none forecast PEP ma sell=None. Cena
            # sprzedaży dla guardu (cena_netto = RCE × 1,23) jest osobnym
            # atrybutem sensora — nie trafia do payloadu EMHASS-a.
            guard_sell = state.attributes.get("guard_sell_by_start") or {}
            sell = price_logic.to_float(guard_sell.get(slot.isoformat()))
        result.update(
            buy=buy,
            sell=sell,
            slot=slot.isoformat() if slot is not None else None,
        )
        min_sell = self.price_guard_min_sell
        max_buy = self.price_guard_max_buy
        if sell is None:
            result["block"] = "grid_discharge"
            result["reason"] = "sell_missing"
        elif sell < min_sell - PRICE_GUARD_HYST_PLN:
            result["block"] = "grid_discharge"
            result["reason"] = "sell_below_min"
        elif buy is not None and buy > max_buy + PRICE_GUARD_HYST_PLN:
            result["block"] = "grid_charge"
            result["reason"] = "buy_above_max"
        return result

    async def async_set_price_guard_option(self, key: str, value: Any) -> bool:
        """Zapis opcji price guardu bez przeładowania mostu."""
        entry = self.entry
        options = {**entry.options, key: value}
        self.hass.config_entries.async_update_entry(entry, options=options)
        self._cfg = {**entry.data, **options}
        self.notify()
        return True

    @property
    def horizon_h(self) -> float:
        """Horyzont optymalizacji [h] z opcji wpisu.

        Opcja wpisu nie jest encją, więc publikujemy ją jako atrybut sensora
        planu — dashboard potrzebuje wartości czytelnej w szablonach.
        """
        value = self.conf(CONF_OPTIMIZE_HORIZON_H, DEFAULT_OPTIMIZE_HORIZON_H)
        try:
            return float(value)
        except (TypeError, ValueError):
            return DEFAULT_OPTIMIZE_HORIZON_H

    @property
    def sell_tail_by_start(self) -> dict[str, float]:
        """Ogon ceny sprzedaży do horyzontu (start → zł/kWh) dla dashboardu."""
        return dict(self._sell_tail_by_start)

    @callback
    def async_start_price_tail(self) -> None:
        """Zaplanuj odświeżanie ogona cen (po utworzeniu klienta EMHASS)."""
        self._unsubs.append(
            async_track_time_change(
                self.hass,
                self._async_refresh_sell_tail_tick,
                minute=RDN_REFRESH_MINUTE,
                second=0,
            )
        )
        self._sell_tail_task = self.hass.async_create_task(
            self._async_refresh_sell_tail(force_rdn=True)
        )

    def _rdn_is_fresh(self, now: datetime) -> bool:
        return (
            self._rdn_fetched_at is not None
            and (now - self._rdn_fetched_at).total_seconds() < RDN_CACHE_TTL_S
        )

    async def async_rdn_entries(self, *, force: bool = False) -> list[dict[str, Any]]:
        """Ceny RDN z rdn.jest.pro, cache 1 h (publikacja jest dobowa)."""
        if not force and self._rdn_is_fresh(dt_util.utcnow()):
            return self._rdn_entries
        async with self._rdn_lock:
            now = dt_util.utcnow()
            if not force and self._rdn_is_fresh(now):
                return self._rdn_entries
            client = self.emhass_client
            entries: list[dict[str, Any]] = []
            if client is not None:
                entries = await client.async_fetch_rdn_forecast(now, self.horizon_h)
            self._rdn_fetched_at = now
            if entries:
                self._rdn_entries = entries
            return self._rdn_entries

    async def _async_refresh_sell_tail_tick(self, now: datetime) -> None:
        await self._async_refresh_sell_tail(force_rdn=True)

    async def _async_refresh_sell_tail(self, *, force_rdn: bool = False) -> None:
        """Zbuduj ogon ceny sprzedaży do horyzontu (tylko do wyświetlania).

        Guard (`guard_sell_by_start`) pozostaje nietknięty: to prognoza dla
        wykresu, nie podstawa decyzji o eksporcie.
        """
        if self._sell_tail_running:
            return
        self._sell_tail_running = True
        try:
            client = self.emhass_client
            if client is None:
                return
            rdn_entries = await self.async_rdn_entries(force=force_rdn)
            state = self.hass.states.get(ENTITY_PEP_PRICE_FORECAST)
            guard = (
                dict(state.attributes.get("guard_sell_by_start") or {})
                if state is not None
                else {}
            )
            now = dt_util.utcnow()
            if not guard:
                # Ceny mogły jeszcze nie być policzone tuż po starcie.
                self._sell_tail_by_start = {}
                self._sell_tail_built_at = now
                self._schedule_sell_tail_retry()
                return
            sell_state = self.hass.states.get(ENTITY_PEP_SELL_PRICE)
            correction = price_logic.to_float(
                sell_state.attributes.get(pep_price_source.ATTR_PEP_CORRECTION)
                if sell_state is not None
                else None
            )
            if correction is None or correction <= 0:
                correction = 1.23
            predicted = await client.async_predicted_prices()
            if (
                self._tail_profiles_at is None
                or (now - self._tail_profiles_at).total_seconds()
                >= TAIL_PROFILE_TTL_S
            ):
                same_weekday = await client.async_same_weekday_profile(
                    ENTITY_PEP_SELL_PRICE, now
                )
                typical = await client.async_typical_day_profile(
                    ENTITY_PEP_SELL_PRICE
                )
                self._tail_profiles = (same_weekday, typical)
                self._tail_profiles_at = now
            same_weekday, typical = self._tail_profiles
            # RDN/LEAR to ceny rynkowe RCE — przeliczamy je korektą, żeby linia
            # była w tej samej jednostce co guard (cena netto).
            scaled_rdn = [
                {**entry, "buy": float(entry["buy"]) * correction}
                for entry in rdn_entries
                if entry.get("buy") is not None
            ]
            scaled_predicted = {
                key: value * correction for key, value in predicted.items()
            }
            filled, *_ = price_logic.fill_price_tail(
                guard,
                "rdn_jest_pro",
                now + timedelta(hours=self.horizon_h),
                tz=dt_util.get_default_time_zone(),
                step_min=15,
                predicted=scaled_predicted,
                rdn_entries=scaled_rdn,
                same_weekday_profile=same_weekday,
                typical_profile=typical,
            )
            self._sell_tail_by_start = filled
            self._sell_tail_built_at = now
            self._sell_tail_retries = 0
            self._schedule_dispatch()
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Ogon ceny sprzedaży nieudany: %s", err)
        finally:
            self._sell_tail_running = False

    def _schedule_sell_tail_retry(self) -> None:
        """Jednorazowa ponowna próba, gdy ceny nie były gotowe po starcie."""
        if self._sell_tail_retry_unsub is not None or self._sell_tail_retries >= 6:
            return
        self._sell_tail_retries += 1

        @callback
        def _retry(_now: datetime) -> None:
            # @callback: HA uruchomi to w pętli zdarzeń (zwykła funkcja
            # synchroniczna trafiłaby do executora i nie wolno tam tworzyć tasków).
            self._sell_tail_retry_unsub = None
            self._sell_tail_task = self.hass.async_create_task(
                self._async_refresh_sell_tail()
            )

        self._sell_tail_retry_unsub = async_call_later(self.hass, 300, _retry)

    @property
    def optimization_step_min(self) -> int:
        """Krok optymalizacji i zarazem częstotliwość wywołań MPC [min]."""
        try:
            step = int(
                self.conf(CONF_OPTIMIZATION_STEP_MIN, DEFAULT_OPTIMIZATION_STEP_MIN)
            )
        except (TypeError, ValueError):
            return DEFAULT_OPTIMIZATION_STEP_MIN
        return step if step in (15, 30) else DEFAULT_OPTIMIZATION_STEP_MIN

    def _mpc_minutes(self) -> list[int]:
        return list(mpc_minutes_for_step(self.optimization_step_min))

    def _watchdog_min(self) -> int:
        return watchdog_min_for_step(self.optimization_step_min)

    @property
    def machines_count(self) -> int:
        """Liczba falowników w układzie równoległym (z encji ESPHome, domyślnie 1)."""
        entity_id = self.raw_entity(RAW_NUMBER_OF_MACHINES_MASTER_AND_SLAVE)
        state = self.hass.states.get(entity_id)
        if state is None:
            return 1
        try:
            return max(1, int(float(state.state)))
        except (TypeError, ValueError):
            return 1

    @property
    def max_charge_current_a(self) -> float | None:
        """Maksymalny prąd ładowania z BMS [A] — rejestr 1916."""
        entity_id = self.raw_entity(RAW_MAXIMUM_CHARGE_CURRENT)
        state = self.hass.states.get(entity_id)
        if state is None:
            return None
        try:
            return float(state.state)
        except (TypeError, ValueError):
            return None

    @property
    def max_discharge_current_a(self) -> float | None:
        """Maksymalny prąd rozładowania z BMS [A] — rejestr 1917."""
        entity_id = self.raw_entity(RAW_MAXIMUM_DISCHARGE_CURRENT)
        state = self.hass.states.get(entity_id)
        if state is None:
            return None
        try:
            return float(state.state)
        except (TypeError, ValueError):
            return None

    @property
    def battery_voltage_v(self) -> float | None:
        """Napięcie baterii z BMS [V] — rejestr 1911."""
        entity_id = self.raw_entity(RAW_BATTERY_VOLTAGE_BMS)
        state = self.hass.states.get(entity_id)
        if state is None:
            return None
        try:
            return float(state.state)
        except (TypeError, ValueError):
            return None

    def bms_data_age_s(self, now_ts: float) -> float:
        """Wiek najstarszego odczytu BMS (prąd max / napięcie) w sekundach.

        Jeśli jakakolwiek z encji BMS nie ma stanu → AGE_MISSING_S.
        """
        ages = [
            self.state_age_s(self.raw_entity(RAW_MAXIMUM_CHARGE_CURRENT), now_ts),
            self.state_age_s(self.raw_entity(RAW_MAXIMUM_DISCHARGE_CURRENT), now_ts),
            self.state_age_s(self.raw_entity(RAW_BATTERY_VOLTAGE_BMS), now_ts),
        ]
        return max(ages)

    @property
    def bms_data_fresh(self) -> bool:
        """Czy dane BMS są świeże (wiek <= BMS_DATA_MAX_AGE_S)."""
        now_ts = dt_util.utcnow().timestamp()
        return self.bms_data_age_s(now_ts) <= BMS_DATA_MAX_AGE_S

    def _device_role_map(self) -> dict[str, str]:
        """Mapowanie rola firmware -> entity_id, z wybranego urządzenia.

        Nazwy encji ESPHome powstają z nazwy urządzenia i nazwy sensora
        („Hoymiles Inverter" + „Load Power L1n" ->
        ``sensor.hoymiles_inverter_load_power_l1n``), więc rolę odnajdujemy
        po końcówce entity_id w obrębie urządzenia. Dzięki temu użytkownik
        nie musi wpisywać prefiksu ręcznie, a nazwy encji mogą być dowolne.
        """
        device_id = self.firmware_device_id
        if not device_id:
            return {}
        if self._role_map_cache is not None:
            return self._role_map_cache
        self._role_map_cache = self._build_role_map(device_id)
        return self._role_map_cache

    def _build_role_map(self, device_id: str) -> dict[str, str]:
        """Przeindeksuj encje urządzenia: końcówka entity_id -> entity_id."""
        from homeassistant.helpers import entity_registry as er
        from homeassistant.util import slugify

        try:
            registry = er.async_get(self.hass)
            device = registry.async_get(device_id)
            if device is None:
                return {}
            prefix = f"sensor.{slugify(device.name)}_"
            out: dict[str, str] = {}
            for entry in registry.entities.get_entries_for_device_id(device_id):
                entity_id = entry.entity_id
                if entity_id.startswith(prefix):
                    out[entity_id[len(prefix) :]] = entity_id
            return out
        except Exception as err:  # noqa: BLE001 — rejestr nie może zepsuć planu
            _LOGGER.debug("Nie udało się przeindeksować encji urządzenia: %s", err)
            return {}

    def invalidate_role_map(self) -> None:
        """Wyczyść cache mapowania (po zmianie encji w rejestrze)."""
        self._role_map_cache = None

    def prefixed(self, domain: str, role: str) -> str:
        """Encja firmware w domenie: `{domena}.{prefix}_{rola}` (E3)."""
        return f"{domain}.{self.firmware_prefix}_{role}"

    def raw_entity(self, role: str) -> str:
        """Encja raw firmware.

        Gdy wybrano urządzenie ESPHome, nazwa pochodzi z rejestru encji
        (poprawna nawet przy innej nazwie urządzenia). W przeciwnym razie
        składana z prefiksu.
        """
        resolved = self._device_role_map().get(role)
        if resolved:
            return resolved
        return self.prefixed("sensor", role)

    @property
    def contract_entities(self) -> tuple[str, str, str, str]:
        return (
            self.p_batt_entity,
            self.soc_batt_entity,
            self.p_grid_entity,
            self.optim_entity,
        )

    @property
    def raw_watch_entities(self) -> tuple[str, ...]:
        return (
            self.raw_entity(RAW_EMS_MODE_READBACK_CODE),
            self.raw_entity(RAW_EMS_CONTROL_READBACK_GENERATION),
            self.raw_entity(RAW_EMS_VERIFIED_HARDWARE_READBACK_SUPPORTED),
            self.raw_entity(RAW_LOAD_POWER_L1N),
            self.raw_entity(RAW_LOAD_POWER_L2N),
            self.raw_entity(RAW_LOAD_POWER_L3N),
        )

    def get_state(self, entity_id: str) -> str:
        """Stan jak `states()` — brak encji = 'unknown'."""
        state = self.hass.states.get(entity_id)
        return "unknown" if state is None else state.state

    def state_age_s(self, entity_id: str, now_ts: float) -> float:
        """Wiek stanu — **czas publikacji** (nie czas zmiany wartości).

        Semantyka znaczników w HA 2026.10 (`homeassistant/core.py`, klasa
        `State`):

        * `last_reported` — moment **zgłoszenia** (publikacji) stanu. Przy
          ponownym zapisie identycznej wartości HA mutuje ten znacznik na
          bieżący czas, więc przesuwa się z każdą publikacją;
        * `last_updated` — moment zmiany stanu **lub atrybutów**; dla encji o
          niezmiennej wartości (np. `sensor.optim_status` = „Optimal") zamarza
          na pierwszej publikacji;
        * `last_changed` — moment zmiany samej wartości.

        Dla oceny świeżości danych z EMHASS liczyć należy z `last_reported`
        (publikacja), **nie** z `last_updated`: encje o stałej wartości mają
        `last_updated` zamrożone, więc wiek rósłby w nieskończoność mimo
        regularnych publikacji — bramka B blokowałaby zapisy do EMS bez
        powodu. To jest właśnie ten przypadek, który podniosła diagnostyka
        („wiek stanu zawyżony, mimo że EMHASS publikuje co 15 min").
        """
        state = self.hass.states.get(entity_id)
        if state is None:
            return logic.AGE_MISSING_S
        stamp = state.last_reported or state.last_updated
        if stamp is None:
            return logic.AGE_MISSING_S
        return now_ts - stamp.timestamp()

    # ------------------------------------------------------------- pochodne
    def hardware_mode_available(self) -> bool:
        return logic.hardware_mode_available(
            self.get_state(self.raw_entity(RAW_EMS_MODE_READBACK_CODE)),
            self.get_state(self.raw_entity(RAW_EMS_CONTROL_READBACK_GENERATION)),
            self.get_state(
                self.raw_entity(RAW_EMS_VERIFIED_HARDWARE_READBACK_SUPPORTED)
            ),
        )

    def hardware_mode_state(self) -> str:
        """Stan 'sensor.hoymiles_ems_hardware_mode' (liczony z readbacków)."""
        if not self.hardware_mode_available():
            return "unavailable"
        return logic.hardware_mode_state(
            self.get_state(self.raw_entity(RAW_EMS_MODE_READBACK_CODE))
        )

    @property
    def offgrid_sensor(self) -> str:
        """Opcjonalny zewnętrzny sensor zaniku sieci."""
        return str(self.conf(CONF_OFFGRID_SENSOR, DEFAULT_OFFGRID_SENSOR) or "")

    @property
    def offgrid_invert(self) -> bool:
        """Czy sensor ma odwrócony sens (off = brak sieci)."""
        return bool(self.conf(CONF_OFFGRID_INVERT, DEFAULT_OFFGRID_INVERT))

    @property
    def offgrid_state(self) -> grid_guard.OffGridState | None:
        """Ostatni stan detekcji off-grid (z histerezą)."""
        return self._offgrid_state

    @property
    def offgrid_emergency(self) -> bool:
        """Czy trwa potwierdzona awaria sieci / praca wyspowa."""
        return bool(self._offgrid_state and self._offgrid_state.is_offgrid)

    @property
    def eps_safety_mode(self) -> str:
        """Polityka akcji EPS (none/limit/full); 3a nic nie zapisuje."""
        value = str(
            self.conf(CONF_EPS_SAFETY_MODE, DEFAULT_EPS_SAFETY_MODE) or ""
        )
        return value if value in grid_guard.EPS_POLICIES else grid_guard.EPS_NONE

    @property
    def eps_decision(self) -> grid_guard.EpsDecision:
        """Diagnostyczna decyzja, co zrobilibyśmy w awarii."""
        return grid_guard.decide_eps_action(
            grid_guard.EpsInputs(
                offgrid=self.offgrid_emergency,
                policy=self.eps_safety_mode,
                hardware_mode=self.hardware_mode_state(),
                discharge_rb=self.get_state(
                    self.raw_entity(RAW_EMS_MAXIMUM_DISCHARGE_POWER_READBACK)
                ),
                mode_rb=self.get_state(
                    self.raw_entity(RAW_EMS_MODE_READBACK_CODE)
                ),
                snapshot_ok=self.hardware_mode_available(),
            )
        )

    @property
    def import_guard_threshold_w(self) -> float:
        """Próg importu z sieci [W] z opcji (0 = guard wyłączony)."""
        value = logic.to_float(
            self.conf(CONF_IMPORT_GUARD_THRESHOLD_W, DEFAULT_IMPORT_GUARD_THRESHOLD_W),
            0.0,
        )
        return max(value or 0.0, 0.0)

    @property
    def import_guard_enabled(self) -> bool:
        """Czy guard jest włączony przełącznikiem (o ile próg > 0)."""
        return bool(
            self.conf(CONF_IMPORT_GUARD_ENABLED, DEFAULT_IMPORT_GUARD_ENABLED)
        )

    async def async_set_import_guard_enabled(self, value: bool) -> None:
        """Zapisz włączenie guardu w opcjach (bez przeładowania)."""
        entry = self.entry
        options = {**entry.options, CONF_IMPORT_GUARD_ENABLED: bool(value)}
        self.hass.config_entries.async_update_entry(entry, options=options)
        self._cfg = {**entry.data, **options}
        self._update_import_guard()
        self.notify()

    @property
    def import_guard_config(self) -> import_guard.ImportGuardConfig:
        """Parametry guardu z opcji wpisu (z bezpiecznymi domyślnymi)."""
        threshold = self.import_guard_threshold_w
        return import_guard.ImportGuardConfig(
            threshold_w=threshold if threshold > 0 else 1.0,
            duration_s=logic.to_float(
                self.conf(CONF_IMPORT_GUARD_DURATION_S, DEFAULT_IMPORT_GUARD_DURATION_S),
                DEFAULT_IMPORT_GUARD_DURATION_S,
            ),
            cooldown_s=logic.to_float(
                self.conf(CONF_IMPORT_GUARD_COOLDOWN_S, DEFAULT_IMPORT_GUARD_COOLDOWN_S),
                DEFAULT_IMPORT_GUARD_COOLDOWN_S,
            ),
            max_override_s=logic.to_float(
                self.conf(
                    CONF_IMPORT_GUARD_MAX_OVERRIDE_S,
                    DEFAULT_IMPORT_GUARD_MAX_OVERRIDE_S,
                ),
                DEFAULT_IMPORT_GUARD_MAX_OVERRIDE_S,
            ),
            recovery_ratio=logic.to_float(
                self.conf(
                    CONF_IMPORT_GUARD_RECOVERY_RATIO,
                    DEFAULT_IMPORT_GUARD_RECOVERY_RATIO,
                ),
                DEFAULT_IMPORT_GUARD_RECOVERY_RATIO,
            ),
            recovery_s=logic.to_float(
                self.conf(
                    CONF_IMPORT_GUARD_RECOVERY_S, DEFAULT_IMPORT_GUARD_RECOVERY_S
                ),
                DEFAULT_IMPORT_GUARD_RECOVERY_S,
            ),
            pv_min_surplus_w=logic.to_float(
                self.conf(
                    CONF_IMPORT_GUARD_PV_SURPLUS_W,
                    DEFAULT_IMPORT_GUARD_PV_SURPLUS_W,
                ),
                DEFAULT_IMPORT_GUARD_PV_SURPLUS_W,
            ),
            pv_stable_s=logic.to_float(
                self.conf(
                    CONF_IMPORT_GUARD_PV_STABLE_S,
                    DEFAULT_IMPORT_GUARD_PV_STABLE_S,
                ),
                DEFAULT_IMPORT_GUARD_PV_STABLE_S,
            ),
            sensor_timeout_s=logic.to_float(
                self.conf(
                    CONF_IMPORT_GUARD_SENSOR_TIMEOUT_S,
                    DEFAULT_IMPORT_GUARD_SENSOR_TIMEOUT_S,
                ),
                DEFAULT_IMPORT_GUARD_SENSOR_TIMEOUT_S,
            ),
        )

    @property
    def import_guard_state(self):
        """Stan maszyny ImportGuard."""
        return self._import_guard_state

    @property
    def import_guard_active(self) -> bool:
        """Czy trwa epizod przejęty przez guard."""
        return bool(self._import_guard_state.active)

    def import_now_w(self) -> float | None:
        """Bieżący pobór z sieci [W], dodatni przy imporcie (None = brak)."""
        return grid_guard.import_power_w(self.get_state(ENTITY_GRID_TOTAL_POWER))

    @callback
    def _update_import_guard(self) -> None:
        """Ocena guardu. W tej fazie bez zapisów do falownika."""
        threshold = self.import_guard_threshold_w
        decision = import_guard.evaluate(
            self._import_guard_state,
            import_guard.ImportGuardSample(
                import_w=self.import_now_w(),
                pv_w=logic.to_float(
                    self.get_state(
                        "sensor.hoymiles_inverter_overview_pv_total_power"
                    ),
                    0.0,
                )
                or 0.0,
                load_w=float(self.actual_load_power() or 0.0),
                enabled=self.import_guard_enabled and threshold > 0,
                offgrid=self.offgrid_emergency,
            ),
            time.time(),
            self.import_guard_config,
        )
        self._import_guard_state = decision.state
        if decision.action == import_guard.ACTION_TRIGGER:
            self.hass.async_create_task(self._async_import_guard_action())

    @property
    def import_guard_action(self) -> str | None:
        """Wynik ostatniej akcji guardu (self_use / skipped:… / failed:…)."""
        return self._import_guard_action

    async def _async_import_guard_action(self) -> None:
        """Jedna akcja na epizod: przełącz falownik na self-use."""
        if self.offgrid_emergency:
            self._import_guard_action = "skipped:offgrid"
            return
        if self.balancing_active:
            self._import_guard_action = "skipped:balancing"
            return
        if not self.armed_on:
            self._import_guard_action = "skipped:disarmed"
            return
        try:
            await self.hass.services.async_call(
                DOMAIN,
                "set_ems_mode",
                {"option": "self_use"},
                blocking=True,
            )
            self._import_guard_action = "self_use"
        except Exception as err:  # noqa: BLE001 - guard nie może zepsuć mostu
            self._import_guard_action = f"failed:{type(err).__name__}"

    def offgrid_watch_entities(self) -> frozenset[str]:
        """Encje, których zmiana wymaga natychmiastowej oceny off-grid."""
        entities = {
            self.raw_entity(RAW_GRID_VOLTAGE_L1),
            self.raw_entity(RAW_GRID_VOLTAGE_L2),
            self.raw_entity(RAW_GRID_VOLTAGE_L3),
            self.raw_entity(RAW_INVERTER_WORK_STATUS),
            self.raw_entity(RAW_DSP_SAFETY_FAULTS),
            self.raw_entity(RAW_EMS_MODE_READBACK_CODE),
        }
        if self.offgrid_sensor:
            entities.add(self.offgrid_sensor)
        return frozenset(entities)

    @callback
    def _update_offgrid_state(self) -> None:
        """Przelicz stan off-grid; powiadom encje tylko przy zmianie."""
        state = grid_guard.evaluate_offgrid(
            grid_guard.OffGridInputs(
                sensor_state=(
                    self.get_state(self.offgrid_sensor)
                    if self.offgrid_sensor
                    else None
                ),
                sensor_invert=self.offgrid_invert,
                grid_voltages=[
                    self.get_state(self.raw_entity(RAW_GRID_VOLTAGE_L1)),
                    self.get_state(self.raw_entity(RAW_GRID_VOLTAGE_L2)),
                    self.get_state(self.raw_entity(RAW_GRID_VOLTAGE_L3)),
                ],
                work_status=self.get_state(
                    self.raw_entity(RAW_INVERTER_WORK_STATUS)
                ),
                dsp_faults=self.get_state(self.raw_entity(RAW_DSP_SAFETY_FAULTS)),
                hardware_mode=self.hardware_mode_state(),
                voltage_threshold=GRID_LOSS_VOLTAGE_THRESHOLD_V,
            ),
            now=time.time(),
            previous=self._offgrid_state,
            clear_after_s=grid_guard.OFFGRID_CLEAR_AFTER_S,
        )
        if state != self._offgrid_state:
            self._offgrid_state = state
            self.notify()

    def grid_loss_state(self) -> str | None:
        """Wykryj realny zanik sieci niezależnie od rejestru 4300.

        Uwzględnia też detekcję zdarzeniową (zewnętrzny sensor off-grid).
        """
        marker = grid_guard.grid_loss_state(
            [
                self.get_state(self.raw_entity(RAW_GRID_VOLTAGE_L1)),
                self.get_state(self.raw_entity(RAW_GRID_VOLTAGE_L2)),
                self.get_state(self.raw_entity(RAW_GRID_VOLTAGE_L3)),
            ],
            self.get_state(self.raw_entity(RAW_INVERTER_WORK_STATUS)),
            self.get_state(self.raw_entity(RAW_DSP_SAFETY_FAULTS)),
            voltage_threshold=GRID_LOSS_VOLTAGE_THRESHOLD_V,
        )
        if marker:
            return marker
        state = self._offgrid_state
        if (
            state is not None
            and state.is_offgrid
            and state.source not in (None, grid_guard.SOURCE_MODE)
        ):
            return state.source
        return None

    def actual_load_power(self) -> int | None:
        """Moc AC oddawana do domu.

        Primarnie z sumy dodatnich faz 2170–2172 (bez zużycia własnego
        falownika), zgodnie z oryginalnym projektem Hoymiles-HIT-G3-EMS.
        Gdy żadne z faz nie ma danych, fallback na encję overview
        (rejestr 30015) — ta zawiera już zużycie własne falownika i
        straty przetwarzania liczona przez sam urządzenie.
        """
        phases = logic.actual_load_power(
            self.get_state(self.raw_entity(RAW_LOAD_POWER_L1N)),
            self.get_state(self.raw_entity(RAW_LOAD_POWER_L2N)),
            self.get_state(self.raw_entity(RAW_LOAD_POWER_L3N)),
        )
        if phases is not None:
            return phases
        overview = self.get_state(
            self.raw_entity(RAW_OVERVIEW_LOAD_ACTIVE_POWER)
        )
        value = logic.to_float(overview, None)
        if value is not None:
            return int(round(value))
        return None

    @property
    def load_exclude_entities(self) -> tuple[str, ...]:
        """Encje odejmowane od obciążenia domu (wejście EMHASS)."""
        value = self.conf(CONF_LOAD_EXCLUDE_ENTITIES, DEFAULT_LOAD_EXCLUDE_ENTITIES)
        if isinstance(value, str):
            value = value.replace("\n", ",").split(",")
        if not value:
            return ()
        return tuple(
            str(item).strip() for item in value if str(item).strip()
        )

    def load_power_without_var_loads(
        self,
    ) -> tuple[float | None, list[dict[str, Any]]]:
        """Obciążenie domu minus moc wybranych encji (W) + szczegóły.

        Jednostki źródłowe są normalizowane do watów (W/kW/MW), a wynik nie
        schodzi poniżej zera.
        """
        entries: list[tuple[str, Any, Any]] = []
        for entity_id in self.load_exclude_entities:
            state = self.hass.states.get(entity_id)
            if state is None:
                entries.append((entity_id, None, None))
                continue
            entries.append(
                (
                    entity_id,
                    state.state,
                    state.attributes.get("unit_of_measurement"),
                )
            )
        return load_power_logic.net_load_power(self.actual_load_power(), entries)

    def record_ledger_delta(
        self,
        delta,
        buy_price: float = 0.0,
        sell_price: float = 0.0,
        now: datetime | None = None,
        battery_charge_kwh: float = 0.0,
        battery_discharge_kwh: float = 0.0,
        cheap_threshold: float | None = None,
    ) -> None:
        """Dopisz przyrost energii i próbkę ceny do rekordu bieżącej godziny."""
        moment = now or dt_util.now()
        key = energy_ledger.hour_key(moment)
        index = getattr(self, "_ledger_index", None)
        if index is None:
            index = self._ledger_index = energy_ledger.index_from_records(
                self._ledger_records
            )
        if self._ledger_hour != key:
            # Domknij poprzednią godzinę średnią ceną z jej próbek.
            if self._ledger_hour is not None:
                previous = self._ledger_records.get(self._ledger_hour)
                if previous is not None:
                    settled = energy_ledger.settle_hour(previous)
                    self._ledger_records[self._ledger_hour] = settled
                    energy_ledger.index_replace(
                        index, self._ledger_hour, previous, settled
                    )
            self._ledger_hour = key
        record = self._ledger_records.get(key)
        updated = energy_ledger.add_flow(
            record or energy_ledger.empty_record(key),
            delta,
            buy_price,
            sell_price,
            grid_connected=not self.offgrid_emergency,
            battery_charge_kwh=battery_charge_kwh,
            battery_discharge_kwh=battery_discharge_kwh,
            cheap_threshold=cheap_threshold,
            now_epoch=moment.timestamp(),
        )
        self._ledger_records[key] = updated
        if record is None:
            energy_ledger.index_add(index, key, updated)
        else:
            energy_ledger.index_replace(index, key, record, updated)
        pruned = energy_ledger.prune(self._ledger_records, moment)
        if len(pruned) != len(self._ledger_records):
            self._ledger_records = pruned
            self._ledger_index = energy_ledger.index_from_records(pruned)
        self._ledger_summary_cache = None
        self._ledger_store.async_delay_save(self._ledger_payload, 300)

    async def async_backfill_day_bases(self, days: int = 35) -> dict[str, Any]:
        """Uzupełnij brakujące bazy dni z liczników Hoymiles (recorder)."""
        span = max(1, min(int(days or 35), 90))
        now = dt_util.now()
        end = now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
        start = end - timedelta(days=span)
        query = {
            "start_time": start.isoformat(),
            "end_time": end.isoformat(),
            "period": "day",
            "statistic_ids": [
                "sensor.hoymiles_inverter_grid_energy_buy_total",
                "sensor.hoymiles_inverter_grid_energy_sell_total",
            ],
            "types": ["change"],
        }
        try:
            response = await self.hass.services.async_call(
                "recorder",
                "get_statistics",
                query,
                blocking=True,
                return_response=True,
            )
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Backfill baz dni bilansu nieudany: %s", err)
            return {"result": "error", "reason": str(err)}

        def day_changes(entity_id: str) -> dict[str, float]:
            out: dict[str, float] = {}
            for item in ((response or {}).get("statistics") or {}).get(entity_id) or []:
                stamp = dt_util.parse_datetime(str(item.get("start") or ""))
                value = item.get("change")
                if stamp is None or value is None:
                    continue
                out[energy_ledger.day_prefix(dt_util.as_local(stamp))] = float(value)
            return out

        buy = day_changes("sensor.hoymiles_inverter_grid_energy_buy_total")
        sell = day_changes("sensor.hoymiles_inverter_grid_energy_sell_total")

        record_days = {str(key)[:10] for key in (self._ledger_records or {})}
        if not record_days:
            return {"result": "ok", "days": 0, "reason": "no_ledger_records"}
        min_day = min(record_days)
        updated = 0
        for day in sorted(set(buy) | set(sell)):
            if day < min_day:
                continue
            delta = energy_ledger.sum_records(self._ledger_records, day)
            actual_import = max(buy.get(day, 0.0), 0.0)
            actual_export = max(sell.get(day, 0.0), 0.0)
            base_import = max(actual_import - delta.import_kwh, 0.0)
            base_export = max(actual_export - delta.export_kwh, 0.0)
            new_base = (round(base_import, 4), round(base_export, 4))
            if self._day_bases.get(day) != new_base:
                self._day_bases[day] = new_base
                updated += 1
        if updated:
            await self._ledger_store.async_save(self._ledger_payload())
            self.notify()
        return {"result": "ok", "days": updated}

    async def async_backfill_ledger(self, days: int = 14) -> dict[str, Any]:
        """Uzupełnij rekordy godzinowe ze statystyk recordera."""
        span = max(1, min(int(days or 14), 60))
        end = dt_util.now().replace(minute=0, second=0, microsecond=0)
        start = end - timedelta(days=span)
        energy_ids = [
            "sensor.hoymiles_inverter_grid_energy_buy_today",
            "sensor.hoymiles_inverter_grid_energy_sell_today",
            "sensor.hoymiles_inverter_battery_charge_energy_today",
            "sensor.hoymiles_inverter_battery_discharge_energy_today",
        ]
        price_ids = [
            "sensor.emhass_hm_bridge_price_forecast",
            "sensor.emhass_hm_bridge_sell_price",
        ]
        query = {
            "start_time": (start - timedelta(hours=1)).isoformat(),
            "end_time": end.isoformat(),
            "period": "hour",
        }
        try:
            energy = await self.hass.services.async_call(
                "recorder",
                "get_statistics",
                {**query, "statistic_ids": energy_ids, "types": ["sum"]},
                blocking=True,
                return_response=True,
            )
            prices = await self.hass.services.async_call(
                "recorder",
                "get_statistics",
                {**query, "statistic_ids": price_ids, "types": ["mean"]},
                blocking=True,
                return_response=True,
            )
        except Exception as err:  # noqa: BLE001 - backfill nie może zepsuć mostu
            _LOGGER.warning("Backfill bilansu nieudany: %s", err)
            return {"result": "error", "reason": str(err)}

        def series(response: Any, entity_id: str, field: str) -> dict[str, float]:
            out: dict[str, float] = {}
            for item in ((response or {}).get("statistics") or {}).get(
                entity_id
            ) or []:
                stamp = dt_util.parse_datetime(str(item.get("start") or ""))
                value = item.get(field)
                if stamp is None or value is None:
                    continue
                out[energy_ledger.hour_key(dt_util.as_local(stamp))] = float(
                    value
                )
            return out

        buy = series(energy, energy_ids[0], "sum")
        sell = series(energy, energy_ids[1], "sum")
        charge = series(energy, energy_ids[2], "sum")
        discharge = series(energy, energy_ids[3], "sum")
        buy_price = series(prices, price_ids[0], "mean")
        sell_price = series(prices, price_ids[1], "mean")

        def _fallback_buy_price(hour_key: str) -> float:
            """Fallback G12 (gdy brak historii ceny): noc 0.5863, szczyt 1.1123."""
            try:
                dt = datetime.strptime(hour_key, "%Y-%m-%dT%H")
                h = dt.hour
                weekday = dt.weekday()  # 0=Mon .. 6=Sun
            except Exception:
                return 0.5863
            if weekday >= 5:
                return 0.5863
            if (6 <= h < 13) or (15 <= h < 22):
                return 1.1123
            return 0.5863

        def deltas(cumulative: dict[str, float]) -> dict[str, float]:
            out: dict[str, float] = {}
            previous: float | None = None
            for key in sorted(cumulative):
                value = cumulative[key]
                out[key] = (
                    0.0 if previous is None else max(value - previous, 0.0)
                )
                previous = value
            return out

        buy_d = deltas(buy)
        sell_d = deltas(sell)
        charge_d = deltas(charge)
        discharge_d = deltas(discharge)
        current_hour = energy_ledger.hour_key(end)
        incoming: dict[str, dict] = {}
        for key in sorted(set(buy_d) | set(sell_d)):
            if key >= current_hour:
                continue
            b_price = buy_price.get(key)
            if b_price is None or b_price <= 0:
                b_price = _fallback_buy_price(key)
            s_price = sell_price.get(key, 0.0) or 0.0
            incoming[key] = energy_ledger.statistics_record(
                key,
                buy_d.get(key, 0.0),
                sell_d.get(key, 0.0),
                b_price,
                s_price,
                charge_d.get(key, 0.0),
                discharge_d.get(key, 0.0),
            )
        if incoming:
            self._ledger_records = energy_ledger.merge_statistics(
                self._ledger_records, incoming
            )
            self._ledger_records = energy_ledger.prune(
                self._ledger_records, dt_util.now()
            )
            self._ledger_index = energy_ledger.index_from_records(
                self._ledger_records
            )
            self._ledger_summary_cache = None
            await self._ledger_store.async_save(self._ledger_payload())
            self.notify()
        bases = await self.async_backfill_day_bases(days=span)
        return {"result": "ok", "hours": len(incoming), "days": span, "bases": bases}

    def _ledger_payload(self) -> dict[str, Any]:
        return {"hours": self._ledger_records, "day_bases": self._day_bases}

    # -------------------------------------------------- EEPROM stats (Store)
    def eeprom_summary(self) -> dict[str, Any]:
        """Bieżące statystyki zapisów EEPROM (archiwum + niezarchiwizowany dzień)."""
        now = dt_util.now()
        return eeprom_stats.summarize(
            self._eeprom_days,
            now.date(),
            self.daily_budget,
            today_count=self.writes_today,
            today_iso=self.writes_day or now.date().isoformat(),
            rate_window=EEPROM_RATE_WINDOW_DAYS,
            warn_ratio=EEPROM_WARN_RATIO,
            min_samples=EEPROM_MIN_SAMPLES,
        )

    async def async_archive_writes_day(
        self, day_iso: str | None = None, count: int | None = None
    ) -> None:
        """Zarchiwizuj zamknięty dzień licznika G w trwałym Store.

        Argumenty pozwalają uchwycić stan licznika synchronicznie przed
        wyzerowaniem w cronie 00:05 (bez wyścigu z zaplanowanym taskiem).
        """
        day = day_iso or self.writes_day
        amount = self.writes_today if count is None else count
        if not day or amount <= 0:
            return
        self._eeprom_days = eeprom_stats.archive_day(
            self._eeprom_days, day, amount
        )
        self._eeprom_days = eeprom_stats.prune(
            self._eeprom_days, dt_util.now().date(), EEPROM_KEEP_DAYS
        )
        await self._eeprom_store.async_save({"days": self._eeprom_days})
        await self.async_check_eeprom_warning()

    async def async_check_eeprom_warning(self) -> None:
        """Powiadomienie o przekroczeniu realnego tempa dobowego (nie bramka G)."""
        summary = self.eeprom_summary()
        warning = bool(summary["ostrzezenie"])
        if warning == self._eeprom_warning_active:
            return
        self._eeprom_warning_active = warning
        if warning:
            message = (
                f"Realne tempo zapisów EEPROM: {summary['tempo_dobowe']} bloków/dobę "
                f"(próg ostrzeżenia: {summary['prog_ostrzezenia']} = "
                f"{round(EEPROM_WARN_RATIO * 100)}% budżetu {self.daily_budget}, "
                f"okno {summary['okno_dni']} dni). "
                f"Dziś: {summary['dzis']}, miesiąc: {summary['miesiac']} "
                f"(poprzedni: {summary['miesiac_poprzedni']}), "
                f"rok: {summary['rok']} (poprzedni: {summary['rok_poprzedni']}). "
                "Twardy bezpiecznik G pozostaje bez zmian."
            )
            await self.hass.services.async_call(
                "persistent_notification",
                "create",
                {
                    "title": "EMHASS HM Bridge — tempo zapisów EEPROM",
                    "notification_id": EEPROM_NOTIFICATION_ID,
                    "message": message,
                },
                blocking=False,
            )
        else:
            await self.hass.services.async_call(
                "persistent_notification",
                "dismiss",
                {"notification_id": EEPROM_NOTIFICATION_ID},
                blocking=False,
            )

    def _ledger_index_safe(self) -> energy_ledger.LedgerIndex:
        index = getattr(self, "_ledger_index", None)
        if index is None:
            index = self._ledger_index = energy_ledger.index_from_records(
                self._ledger_records
            )
        return index

    def _ledger_quality(self, prefix: str) -> dict[str, Any]:
        """Jakość godzin w okresie z liczników indeksu (bez skanowania historii)."""
        return energy_ledger.index_quality(self._ledger_index_safe(), prefix)

    def note_day_base(self, day_iso: str, base: tuple[float, float]) -> None:
        """Zapisz bazę dnia (wartości liczników przy pierwszym odczycie)."""
        if day_iso and day_iso not in self._day_bases:
            self._day_bases[str(day_iso)] = (float(base[0]), float(base[1]))

    def _sum_day_bases(self, prefix: str) -> tuple[float, float]:
        """Suma baz dni znajdujących się w prefiksie (dzień/ miesiąc)."""
        import_sum = 0.0
        export_sum = 0.0
        for day, (imported, exported) in (self._day_bases or {}).items():
            if str(day).startswith(str(prefix)):
                import_sum += imported or 0.0
                export_sum += exported or 0.0
        return (import_sum, export_sum)

    def _ledger_period_total(
        self, prefix: str, delta: energy_ledger.LedgerDelta | None = None
    ) -> energy_ledger.LedgerDelta:
        """Total dla prefiksu z uwzględnieniem baz dni.

        total = delta_total + Σ baz dni; koszt i przychód
        przeliczane z średnich cen delta (zachowuje
        cost = import_kwh × średnia zakupu itd.).
        """
        if delta is None:
            delta = energy_ledger.sum_records(self._ledger_records, prefix)
        base_import, base_export = self._sum_day_bases(prefix)
        import_kwh = delta.import_kwh + base_import
        export_kwh = delta.export_kwh + base_export
        avg_buy = (delta.cost / delta.import_kwh) if delta.import_kwh > 0 else 0.0
        avg_sell = (delta.revenue / delta.export_kwh) if delta.export_kwh > 0 else 0.0
        return energy_ledger.LedgerDelta(
            import_kwh=round(import_kwh, 4),
            export_kwh=round(export_kwh, 4),
            cost=round(import_kwh * avg_buy, 4),
            revenue=round(export_kwh * avg_sell, 4),
            battery_charge_kwh=delta.battery_charge_kwh,
            battery_discharge_kwh=delta.battery_discharge_kwh,
        )

    def ledger_summary(self, now: datetime | None = None) -> dict[str, Any]:
        """Podsumowanie bilansu: dzień, miesiąc i lista miesięcy."""
        if now is None and self._ledger_summary_cache is not None:
            return self._ledger_summary_cache
        moment = now or dt_util.now()
        index = self._ledger_index_safe()
        day_key = energy_ledger.day_prefix(moment)
        month_key = energy_ledger.month_prefix(moment)
        day = self._ledger_period_total(
            day_key, energy_ledger.index_delta(index.days.get(day_key))
        )
        month = self._ledger_period_total(
            month_key, energy_ledger.index_delta(index.months.get(month_key))
        )
        days: dict[str, dict[str, float]] = {}
        for prefix in sorted(index.days)[-30:]:
            total = self._ledger_period_total(
                prefix, energy_ledger.index_delta(index.days[prefix])
            )
            days[prefix] = {
                "koszt": round(total.cost, 2),
                "przychod": round(total.revenue, 2),
                "netto": round(total.net, 2),
            }
        months: dict[str, dict[str, float]] = {}
        for prefix in sorted(index.months):
            total = self._ledger_period_total(
                prefix, energy_ledger.index_delta(index.months[prefix])
            )
            months[prefix] = {
                "koszt": round(total.cost, 2),
                "przychod": round(total.revenue, 2),
                "netto": round(total.net, 2),
                **self._ledger_quality(prefix),
            }
        result: dict[str, Any] = {
            "dzien": {
                "koszt": round(day.cost, 2),
                "przychod": round(day.revenue, 2),
                "netto": round(day.net, 2),
            },
            "miesiac": {
                "koszt": round(month.cost, 2),
                "przychod": round(month.revenue, 2),
                "netto": round(month.net, 2),
                "srednia_zakup": (
                    round(month.cost / month.import_kwh, 3)
                    if month.import_kwh > 0
                    else 0.0
                ),
                "srednia_sprzedaz": (
                    round(month.revenue / month.export_kwh, 3)
                    if month.export_kwh > 0
                    else 0.0
                ),
                "import_kwh": round(month.import_kwh, 2),
                "eksport_kwh": round(month.export_kwh, 2),
                "bateria_ladowanie_kwh": round(month.battery_charge_kwh, 2),
                "bateria_rozladowanie_kwh": round(month.battery_discharge_kwh, 2),
                "szacowana_oszczednosc": energy_ledger.battery_savings(
                    month.battery_charge_kwh,
                    month.battery_discharge_kwh,
                    (month.cost / month.import_kwh)
                    if month.import_kwh > 0
                    else 0.0,
                    (month.revenue / month.export_kwh)
                    if month.export_kwh > 0
                    else 0.0,
                ),
                "metoda_oszczednosci": "battery_throughput_valued_at_month_averages",
                **self._ledger_quality(energy_ledger.month_prefix(moment)),
            },
            "miesiace": months,
            "dni": days,
        }
        if now is None:
            self._ledger_summary_cache = result
        return result

    def floor_soc_base(self) -> float:
        """Statyczna podłoga SOC z number (domyślnie 20,0 — plik 2)."""
        value = (
            self.soc_floor_number.native_value
            if self.soc_floor_number is not None
            else None
        )
        parsed = logic.to_float(value, None)
        return logic.DEFAULT_SOC_FLOOR if parsed is None else parsed

    def floor_soc(self) -> float:
        """Podłoga używana przez bramkę SOC (statyczna albo dynamiczna)."""
        base = self.floor_soc_base()
        if not self.dynamic_soc_floor_enabled:
            return base
        result = self.dynamic_soc_floor_result()
        return max(base, result["floor"]) if result else base

    @property
    def dynamic_soc_floor_enabled(self) -> bool:
        """Czy wysyłać dynamiczną podłogę do EMHASS i używać jej lokalnie.

        Stan przełącznika jest źródłem prawdy (RestoreEntity). Opcja wpisu
        służy tylko jako fallback przed dodaniem encji i dla starszych
        instalacji — kliknięcie przełącznika nie zapisuje już opcji, więc
        nie wywołuje przeładowania wpisu.
        """
        switch = self.dynamic_floor_send_switch
        if switch is not None:
            return bool(switch.is_on)
        return bool(
            self.conf(CONF_DYNAMIC_FLOOR_ENABLED, DEFAULT_DYNAMIC_FLOOR_ENABLED)
        )

    async def async_set_dynamic_soc_floor_option(self, value: bool) -> bool:
        """Zapis przełącznika do opcji wpisu (bez przeładowania mostu)."""
        options = {**self.entry.options, CONF_DYNAMIC_FLOOR_ENABLED: bool(value)}
        self.hass.config_entries.async_update_entry(self.entry, options=options)
        self._cfg = {**self.entry.data, **options}
        self._dynamic_floor_cache = None
        self._dynamic_floor_at = None
        self.notify()
        return True

    def _dynamic_floor_list(self, key: str, default: list[str]) -> list[str]:
        value = self.conf(key, default)
        if isinstance(value, str):
            return [part.strip() for part in value.split(",") if part.strip()]
        if isinstance(value, (list, tuple)):
            return [str(item) for item in value if item]
        return list(default)

    def _dynamic_floor_temperature(self) -> tuple[float | None, str | None]:
        now_ts = dt_util.utcnow().timestamp()
        entries: list[dict[str, Any]] = []
        for entity_id in self._dynamic_floor_list(
            CONF_DYNAMIC_FLOOR_TEMP_SENSORS, DEFAULT_DYNAMIC_FLOOR_TEMP_SENSORS
        ):
            state = self.hass.states.get(entity_id)
            if state is None:
                continue
            weather = entity_id.startswith("weather.")
            value = state.attributes.get("temperature") if weather else state.state
            entries.append(
                {
                    "entity_id": entity_id,
                    "value": value,
                    "age_s": self.state_age_s(entity_id, now_ts),
                    "weather": weather,
                }
            )
        temp, source, _reason = soc_floor_logic.pick_temperature(entries)
        return temp, source

    def _dynamic_floor_alerts(self) -> tuple[bool, bool, bool]:
        early = active = frost = False
        for entity_id in self._dynamic_floor_list(
            CONF_DYNAMIC_FLOOR_ALERT_SENSORS, DEFAULT_DYNAMIC_FLOOR_ALERT_SENSORS
        ):
            state = self.hass.states.get(entity_id)
            if state is None or str(state.state).lower() not in ("on", "true", "1"):
                continue
            companion = entity_id.replace("ostrzezenie_", "ostrzezenie_aktywne_", 1)
            level = soc_floor_logic.alert_level(
                entity_id,
                str(state.attributes.get("friendly_name") or ""),
                companion != entity_id
                and self.hass.states.get(companion) is not None,
            )
            if level == "early":
                early = True
            else:
                active = True
        lightning = self.conf(
            CONF_DYNAMIC_FLOOR_LIGHTNING_SENSOR,
            DEFAULT_DYNAMIC_FLOOR_LIGHTNING_SENSOR,
        )
        if lightning and str(self.get_state(lightning)).lower() in ("on", "true", "1"):
            active = True
        for entity_id in self._dynamic_floor_list(
            CONF_DYNAMIC_FLOOR_FROST_SENSORS, DEFAULT_DYNAMIC_FLOOR_FROST_SENSORS
        ):
            if str(self.get_state(entity_id)).lower() in ("on", "true", "1"):
                frost = True
        return early, active, frost

    def _dynamic_floor_pv(self) -> tuple[float | None, float | None]:
        """Suma energii PV z prognozy EMHASS dla dziś i jutra (kWh).

        Dla każdej daty można wskazać osobną encję — domyślnie oba pola
        wskazują na ten sam `sensor.p_pv_forecast` z atrybutem `forecasts`.
        """
        now_local = dt_util.now()
        targets = (
            (
                CONF_DYNAMIC_FLOOR_PV_TODAY,
                DEFAULT_DYNAMIC_FLOOR_PV_TODAY,
                now_local.date(),
            ),
            (
                CONF_DYNAMIC_FLOOR_PV_TOMORROW,
                DEFAULT_DYNAMIC_FLOOR_PV_TOMORROW,
                (now_local + timedelta(days=1)).date(),
            ),
        )
        totals: list[float | None] = []
        for key, default, target_date in targets:
            entity_id = self.conf(key, default)
            state = self.hass.states.get(entity_id) if entity_id else None
            forecast = state.attributes.get("forecasts") if state is not None else None
            total = 0.0
            found = False
            for item in forecast or []:
                if not isinstance(item, dict):
                    continue
                moment = dt_util.parse_datetime(str(item.get("date") or ""))
                if moment is None:
                    continue
                moment = dt_util.as_local(moment)
                if moment.date() != target_date:
                    continue
                total += (logic.to_float(item.get("p_pv_forecast"), 0.0) or 0.0) * 0.5 / 1000.0
                found = True
            totals.append(total if found else None)
        today = totals[0]
        tomorrow = totals[1]
        if today is None:
            today = logic.to_float(
                self.get_state("sensor.solcast_pv_forecast_prognoza_na_dzisiaj"), 0.0
            ) or 0.0
        if tomorrow is None:
            tomorrow = logic.to_float(
                self.get_state("sensor.solcast_pv_forecast_prognoza_na_jutro"), 0.0
            ) or 0.0
        return today, tomorrow

    def dynamic_soc_floor_result(self) -> dict[str, Any]:
        """Wyliczona podłoga + diagnostyka (cache 15 min).

        Wynik jest liczony zawsze — także przy wyłączonym przełączniku,
        żeby sensor diagnostyczny pokazywał wartość. Przełącznik decyduje
        dopiero o tym, czy wartość zasila bramkę SOC i payload EMHASS.
        """
        now_ts = dt_util.utcnow().timestamp()
        if (
            self._dynamic_floor_cache is not None
            and self._dynamic_floor_at is not None
            and now_ts - self._dynamic_floor_at < DYNAMIC_FLOOR_CACHE_S
        ):
            return self._dynamic_floor_cache
        temp, source = self._dynamic_floor_temperature()
        today, tomorrow = self._dynamic_floor_pv()
        early, active, frost = self._dynamic_floor_alerts()
        result = soc_floor_logic.compute_dynamic_floor(
            base=self.floor_soc_base(),
            temp=temp,
            pv_today=today,
            pv_tomorrow=tomorrow,
            pv_now=logic.to_float(
                self.get_state("sensor.hoymiles_inverter_overview_pv_total_power"),
                0.0,
            ),
            month=dt_util.now().month,
            alert_early=early,
            alert_active=active,
            frost_alert=frost,
        )
        result["temp_source"] = source or ""
        result["temp"] = temp
        result["alert"] = "active" if active else ("early" if early else "none")
        result["send"] = self.dynamic_soc_floor_enabled
        self._dynamic_floor_cache = result
        self._dynamic_floor_at = now_ts
        return result

    # ----------------------------------------------------------------- plan
    def plan_age_s(self, now_ts: float, age_max_s: float) -> tuple[float, bool]:
        """Wiek treści planu względem ostatniej optymalizacji (s, znany?).

        Dwa niezależne sygnały świeżości:

        * `age_max_s` — **kiedy** opublikowano kontrakt (znacznik czasu
          publikacji). Mówi, czy dane w HA są świeżo *napisane*.
        * `plan_age_s` — **z jakiego przebiegu** pochodzi treść. Publikacja
          może być świeża, a plan i tak nieaktualny: EMHASS zapisuje wynik
          optymalizacji do plików i wrzuca go do HA własną pętlą, więc
          publikacja bywa o cykl późniejsza niż sam przebieg.

        Sygnał liczymy względem **najstarszej** encji kontraktu: publikacja
        idzie dla wszystkich naraz, więc najstarsza z nich mówi, kiedy
        ostatnio zaktualizowano cały kontrakt.

        Zwracamy (wiek, czy znamy moment optymalizacji). Gdy most nie
        uruchomił jeszcze żadnej optymalizacji — sygnału brak (`False`),
        żeby nie raportować fałszywej świeżości.
        """
        client = self.emhass_client
        optim_at = getattr(client, "last_optim_at", None)
        if optim_at is None:
            return 0.0, False
        if age_max_s >= logic.AGE_MISSING_S:
            # Kontraktu nie ma — proweniencji treści nie oceniamy.
            return 0.0, False
        # Kontrakt opowany PRZED ostatnią optymalizacją → treść starsza.
        oldest_published_ts = now_ts - age_max_s
        return max(0.0, optim_at.timestamp() - oldest_published_ts), True

    async def async_check_plan_gates(self) -> list[str]:
        """Run the same gate checks as run_optimization (bramki A-E).

        Returns list of reason strings if blocked, empty list if OK.
        Used by setters.py to ensure all EMS writes go through same gates
        as run_optimization.
        """
        reasons: list[str] = []

        # bramka A: uzbrojenie
        if not self.armed_on:
            reasons.append("a:not_armed")

        # bramka A: write_active
        if self.write_active:
            reasons.append("a:write_active")

        # bramka A: balansowanie magazynu (zbiórka: blokuje zapisy EMS podczas
        # aktywnego cyklu balansowania komórek baterii)
        if self.balancing_active:
            reasons.append("a:balancing_active")

        # bramka A: konflikt (balansowanie + zapis jednocześnie)
        if self.conflict_on:
            reasons.append("a:control_conflict")

        # bramka A: tryb sprzętowy
        hw_mode = self.hardware_mode_state()
        if hw_mode in BLOCKED_HW_MODES or hw_mode == "off_grid":
            reasons.append(f"a:hw_mode:{hw_mode or 'empty'}")

        grid_loss = self.grid_loss_state()
        if grid_loss:
            reasons.append(f"a:grid_loss:{grid_loss}")

        # bramka B: plan starszy niż ostatnia optymalizacja
        plan = self.plan()
        if not plan.emhass_fresh:
            reasons.append("b:contract_stale")

        # bramka E: backoff po nieudanej próbie (wariant A) albo kadencja
        now_ts = dt_util.utcnow().timestamp()
        if self.next_attempt_after is not None:
            if now_ts < self.next_attempt_after.timestamp():
                reasons.append("e:retry_backoff")
        elif self.last_write:
            if (now_ts - self.last_write.timestamp()) < self.fuse_cadence_s:
                reasons.append("e:cadence")

        # bezpiecznik G: budżet dobowy
        if self.writes_today >= self.daily_budget:
            reasons.append(f"g:daily_budget:{self.writes_today}/{self.daily_budget}")

        return reasons

    def _decision_slot_key(
        self, slots: list[dict[str, Any]], now: datetime
    ) -> tuple[Any, ...]:
        """Klucz okna slotu API (krok z samych slotów, nie z opcji mostu)."""
        step_s = max(1.0, float(self.optimization_step_min) * 60.0)
        parsed = [
            price_logic.parse_timestamp(str(slot.get("timestamp") or ""))
            for slot in slots[:3]
        ]
        deltas = [
            (later - earlier).total_seconds()
            for earlier, later in zip(parsed, parsed[1:])
            if earlier is not None and later is not None and later > earlier
        ]
        if deltas:
            step_s = min(deltas)
        anchor = parsed[0] if parsed else None
        if anchor is None:
            return (id(slots), int(now.timestamp() // step_s))
        try:
            index = int((now - anchor).total_seconds() // step_s)
        except TypeError:  # jedna ze stref bez informacji o offsetcie
            return (id(slots), int(now.timestamp() // step_s))
        return (id(slots), index)

    def decision_slot(self) -> logic.DecisionSlot | None:
        """Bieżący slot z `/api/v1/plan` (None → decyzja z publikacji)."""
        slots = self.plan_profit_slots
        if not slots:
            self._decision_slot_cache = None
            return None
        now = dt_util.now()
        key = self._decision_slot_key(slots, now)
        cached = self._decision_slot_cache
        if cached is not None and cached[0] == key:
            return cached[1]
        result = logic.decision_slot_from_api(slots, now)
        self._decision_slot_cache = (key, result)
        return result

    def slot_remaining_s(self) -> float | None:
        """Pozostały czas bieżącego slotu API [s] (None gdy slot nieznany)."""
        slot = self.decision_slot()
        if slot is None:
            return None
        start = dt_util.parse_datetime(str(slot.timestamp))
        if start is None:
            return None
        end = start + timedelta(minutes=self.optimization_step_min)
        return (end - dt_util.now()).total_seconds()

    def plan_input(self) -> logic.PlanInput:
        now_ts = dt_util.utcnow().timestamp()
        p_state = self.hass.states.get(self.p_batt_entity)
        s_state = self.hass.states.get(self.soc_batt_entity)
        g_state = self.hass.states.get(self.p_grid_entity)
        age_max_s = max(
            self.state_age_s(eid, now_ts) for eid in self.contract_entities
        )
        plan_age, optim_known = self.plan_age_s(now_ts, age_max_s)
        system_power_kw = self.inverter_rated_power_kw * self.machines_count

        # Moc baterii bierzemy ze slotu wybranego po znaczniku czasu, nie ze
        # stanu sensora — stan bywa publikowany przed/po całej tablicy.
        p_batt_rows = (
            p_state.attributes.get("battery_scheduled_power") if p_state else None
        ) or []
        p_batt_raw = slot_value_logic.value_at(
            p_batt_rows, dt_util.now(), "p_batt_forecast"
        )
        if p_batt_raw is None:
            p_batt_raw = self.get_state(self.p_batt_entity)

        return logic.PlanInput(
            p_batt_raw=p_batt_raw,
            soc_batt_raw=self.get_state(self.soc_batt_entity),
            p_grid_raw=self.get_state(self.p_grid_entity),
            optim_raw=self.get_state(self.optim_entity),
            age_max_s=age_max_s,
            floor_soc=self.floor_soc(),
            soc_now_raw=self.get_state(self.soc_now_entity),
            hw_mode=self.hardware_mode_state(),
            grid_loss=self.grid_loss_state(),
            p_batt_seq=p_batt_rows,
            soc_batt_seq=(s_state.attributes.get("battery_scheduled_soc")
                          if s_state else None) or [],
            p_grid_seq=(g_state.attributes.get("forecasts")
                        if g_state else None) or [],
            plan_age_s=plan_age,
            optim_known=optim_known,
            system_power_kw=system_power_kw,
            max_charge_current_a=self.max_charge_current_a,
            max_discharge_current_a=self.max_discharge_current_a,
            battery_voltage_v=self.battery_voltage_v,
            bms_data_fresh=self.bms_data_fresh,
            decision_slot=self.decision_slot(),
        )

    def plan(self) -> logic.PlanResult:
        """Plan z cache — liczony raz na cykl zmian (unieważniany w notify())."""
        if self._plan is None:
            self._plan = logic.compute_plan(self.plan_input())
        return self._plan

    # ------------------------------------------------------- prognoza LOAD
    def forecast_load(self) -> dict[str, Any]:
        """Prognoza zużycia „dziś” i „jutro” — w 100% z prognozy EMHASS.

        Część miniona pochodzi z migawki prognozy z 00:00 (rejestrator),
        reszta z bieżącego atrybutu `forecasts`. Licznik zużycia nie jest
        używany — także jako fallback.
        """
        if self._forecast_cache is None:
            now = dt_util.now()
            forecast_state = self.hass.states.get(self.p_load_forecast_entity)
            raw = (
                forecast_state.attributes.get("forecasts")
                if forecast_state is not None
                else None
            ) or []
            self._forecast_cache = {
                "today": load_forecast_logic.build_today(
                    self._forecast_snapshot_slots, raw, now
                ),
                "tomorrow": load_forecast_logic.build_tomorrow(raw, now),
                "source_entity": self.p_load_forecast_entity,
                "forecast_as_of": (
                    forecast_state.last_updated.isoformat()
                    if forecast_state is not None
                    else None
                ),
                "snapshot_at": (
                    self._forecast_snapshot_at.isoformat()
                    if self._forecast_snapshot_at
                    else None
                ),
                "snapshot_error": self._forecast_snapshot_error,
            }
        return self._forecast_cache

    async def async_refresh_forecast_snapshot(self) -> None:
        """Odtwórz z rejestratora prognozę z początku bieżącej doby.

        Rejestrator przechowuje pełny atrybut `forecasts`, więc stan z 00:00
        zawiera prognozę na całą dobę — także na godziny, które już minęły.
        Jedno zapytanie na dobę; przy braku danych ponawiamy po 5 min.
        """
        today = dt_util.now().date()
        if self._forecast_snapshot_day == today and self._forecast_snapshot_slots:
            return
        if time.monotonic() < self._forecast_snapshot_retry_at:
            return

        self._forecast_snapshot_day = today
        self._forecast_snapshot_slots = []
        self._forecast_snapshot_at = None
        self._forecast_snapshot_error = None

        start = dt_util.start_of_local_day(dt_util.now())
        end = start + timedelta(seconds=90)
        entity_id = self.p_load_forecast_entity
        try:
            from homeassistant.components.recorder import get_instance
            from homeassistant.components.recorder.history import (
                get_significant_states,
            )

            def _query() -> dict[str, Any]:
                try:
                    return get_significant_states(
                        self.hass, start, end, [entity_id],
                        include_start_time_state=True,
                        significant_changes_only=False,
                        minimal_response=False,
                        no_attributes=False,
                    )
                except TypeError:
                    # Starsze API historii — tylko obowiązkowe argumenty.
                    return get_significant_states(self.hass, start, end, [entity_id])

            result = await get_instance(self.hass).async_add_executor_job(_query)
            best: list[dict[str, Any]] = []
            for state in (result or {}).get(entity_id) or []:
                slots = (state.attributes or {}).get("forecasts") or []
                if len(slots) > len(best):
                    best = slots
            if not best:
                self._forecast_snapshot_error = "brak migawki w historii"
            else:
                self._forecast_snapshot_slots = best
                self._forecast_snapshot_at = start
        except Exception as err:  # noqa: BLE001 — brak historii nie psuje mostu
            self._forecast_snapshot_error = f"{type(err).__name__}: {err}"
            _LOGGER.debug("Migawka prognozy LOAD niedostępna: %s", err)

        if not self._forecast_snapshot_slots:
            self._forecast_snapshot_retry_at = time.monotonic() + 300.0
        self.notify()

    def _plan_timeline_key(self, inp: logic.PlanInput) -> tuple[Any, ...]:
        """Klucz wejść osi planu: zmiana dowolnego surowca wymusza przeliczenie."""
        return (
            id(self._plan_profit_cache),
            inp.p_batt_raw,
            inp.soc_batt_raw,
            inp.p_grid_raw,
            inp.optim_raw,
            round(inp.age_max_s, 1),
            inp.floor_soc,
            inp.soc_now_raw,
            inp.hw_mode,
            inp.grid_loss,
            id(inp.p_batt_seq),
            len(inp.p_batt_seq),
            id(inp.soc_batt_seq),
            len(inp.soc_batt_seq),
            id(inp.p_grid_seq),
            len(inp.p_grid_seq),
            round(inp.plan_age_s, 1),
            inp.optim_known,
            inp.system_power_kw,
            inp.max_charge_current_a,
            inp.max_discharge_current_a,
            inp.battery_voltage_v,
            inp.bms_data_fresh,
            id(inp.decision_slot),
            int(dt_util.utcnow().timestamp() // 60),
        )

    def plan_timeline(self) -> list[dict[str, Any]]:
        """Trajektoria planu (nastepne bloki) — cache po kluczu wejść."""
        inp = self.plan_input()
        key = self._plan_timeline_key(inp)
        if self._timeline is None or self._timeline_key != key:
            fresh = logic.plan_timeline(inp)
            # built_at zmienia się tylko wtedy, gdy zmieniła się treść planu —
            # inaczej każdy odczyt atrybutów tworzyłby nowy stan encji.
            if fresh != self._timeline_last:
                self._timeline_last = fresh
                self._timeline_built_at = dt_util.utcnow()
            self._timeline = fresh
            self._timeline_key = key
        return self._timeline

    @property
    def timeline_built_at_iso(self) -> str | None:
        """Moment ostatniej realnej zmiany treści planu (nie odczytu)."""
        return (
            self._timeline_built_at.isoformat()
            if self._timeline_built_at is not None
            else None
        )

    def battery_plan_24h(self) -> dict[str, Any]:
        """Energia i cykle baterii w oknie 24h od pierwszego slotu planu.

        Zwraca dict z charge_kwh, discharge_kwh, total_kwh, cycles,
        battery_capacity_kwh, sloty. Wartości zawsze dodatnie (energia).
        Cache'owany razem z planem — spójny dla obu sensorów.
        """
        if self._battery_plan_cache is not None:
            return self._battery_plan_cache

        slots = self.plan_timeline()
        if not slots:
            return {"charge_kwh": 0.0, "discharge_kwh": 0.0, "total_kwh": 0.0,
                    "cycles": 0.0, "battery_capacity_kwh": 0.0, "sloty": 0}

        from datetime import timedelta
        first_start = dt_util.parse_datetime(slots[0]["starts_at"])
        if first_start is None:
            return {"charge_kwh": 0.0, "discharge_kwh": 0.0, "total_kwh": 0.0,
                    "cycles": 0.0, "battery_capacity_kwh": 0.0, "sloty": 0}

        cutoff = first_start + timedelta(hours=24)
        day_slots = [
            s for s in slots
            if dt_util.parse_datetime(s["starts_at"]) is not None
            and dt_util.parse_datetime(s["starts_at"]) < cutoff
        ]

        charge_kwh = 0.0
        discharge_kwh = 0.0
        for s in day_slots:
            mode = s.get("mode")
            power = float(s.get("power_w") or 0)
            if power == 0:
                continue
            # Długość slotu z planu, nie zaszyta — działa dla 15/30/60 min.
            start = dt_util.parse_datetime(s.get("starts_at") or "")
            end = dt_util.parse_datetime(s.get("ends_at") or "")
            slot_h = 0.5
            if start is not None and end is not None:
                delta_h = (end - start).total_seconds() / 3600.0
                if delta_h > 0:
                    slot_h = delta_h
            energy_kwh = abs(power) * slot_h / 1000.0  # energia zawsze dodatnia
            if mode == "grid_charge":
                charge_kwh += energy_kwh
            elif mode == "grid_discharge":
                discharge_kwh += energy_kwh

        total_kwh = charge_kwh + discharge_kwh

        # Pojemność nominalna z konfiguracji EMHASS (do obliczeń EFC używamy pełnej pojemności nominalnej, nie użytecznej z DoD).
        cap_kwh = 0.0
        try:
            emhass_cfg = self.emhass_client._emhass_config if self.emhass_client else None
            if emhass_cfg and isinstance(emhass_cfg, dict):
                cap = emhass_cfg.get("battery_nominal_energy_capacity")
                if cap is not None:
                    cap_kwh = float(cap) / 1000.0
        except (AttributeError, TypeError, ValueError):
            pass
        if cap_kwh <= 0:
            cap_kwh = 15.6  # fallback HIT G3 2 moduły

        # EFC (Equivalent Full Cycles) = energia rozładowana / pojemność użyteczna.
        # Mianownik jak w sensorze cykli skumulowanych: pojemność nominalna ×
        # BATTERY_CYCLE_DOD (15,6 × 0,8 = 12,48 kWh), żeby oba sensory liczyły
        # cykl tą samą definicją.
        usable_kwh = cap_kwh * BATTERY_CYCLE_DOD
        cycles = round(discharge_kwh / usable_kwh, 3) if usable_kwh > 0 else 0.0

        result = {
            "charge_kwh": round(charge_kwh, 2),
            "discharge_kwh": round(discharge_kwh, 2),
            "total_kwh": round(total_kwh, 2),
            "cycles": cycles,
            "battery_capacity_kwh": cap_kwh,
            "usable_kwh": round(usable_kwh, 3),
            "dod": BATTERY_CYCLE_DOD,
            "sloty": len(day_slots),
        }
        self._battery_plan_cache = result
        return result

    @property
    def plan_profit_slots(self) -> list[dict[str, Any]] | None:
        """Sloty planu z cost_profit z API EMHASS (cache, uzupełniane asynchronicznie)."""
        return self._plan_profit_cache

    async def async_refresh_plan_profit(self, *, force: bool = False) -> None:
        """Pobiera plan z API EMHASS i zapisuje cost_profit w cache.

        `force=True` pomija throttling — wołane po optymalizacji i przez
        usługę ręcznego odświeżenia. `notify()` woła bez `force`, więc
        zmiany surowców nie mnożą requestów.
        """
        if self._plan_profit_fetch_running:
            return
        now_mono = time.monotonic()
        if (
            not force
            and self._plan_profit_fetch_last is not None
            and now_mono - self._plan_profit_fetch_last
            < PLAN_PROFIT_MIN_INTERVAL_S
        ):
            return
        self._plan_profit_fetch_last = now_mono
        self._plan_profit_fetch_running = True
        try:
            _LOGGER.debug("async_refresh_plan_profit: pobieram plan z API EMHASS")
            if self.emhass_client is None:
                _LOGGER.debug("async_refresh_plan_profit: emhass_client is None")
                self._set_plan_profit(None)
                return
            try:
                plan, reason = await self.emhass_client.async_get_plan_detail()
            except Exception as e:  # noqa: BLE001 — plan profit nie blokuje mostu
                plan, reason = None, f"wyjątek: {type(e).__name__}: {e}"
            if reason is None and isinstance(plan, dict):
                # Klucz może istnieć z wartością null.
                plan_list = plan.get("plan") or []
            elif reason is None and isinstance(plan, list):
                plan_list = plan
            else:
                if reason is None:
                    reason = f"nieoczekiwany typ odpowiedzi: {type(plan).__name__}"
                self._log_plan_fetch_failure(reason)
                self._set_plan_profit(None)
                return
            if not isinstance(plan_list, list):
                self._log_plan_fetch_failure(
                    f"nieoczekiwany typ planu: {type(plan_list).__name__}"
                )
                self._set_plan_profit(None)
                return
            self._log_plan_fetch_recovery()
            _LOGGER.debug(
                "async_refresh_plan_profit: pobrano %d slotów z cost_profit",
                len(plan_list),
            )
            self._set_plan_profit(plan_list)
        except Exception as err:  # noqa: BLE001 — zadanie w tle nie może cicho paść
            _LOGGER.warning("Odświeżenie planu profit nieudane: %s", err)
            self._set_plan_profit(None)
        finally:
            self._plan_profit_fetch_running = False

    def _log_plan_fetch_failure(self, reason: str) -> None:
        """Loguje nieudane pobranie planu — najwyżej raz na 5 minut.

        `notify()` odpala odświeżenie planu przy każdym ticku (60 s) i każdej
        zmianie stanu, więc krótka awaria EMHASS zalewała log identycznymi
        ostrzeżeniami (3 w 4 s). Powtórzenia w oknie ciszy idą do DEBUG.
        """
        now = dt_util.utcnow()
        if (
            self._plan_fetch_warned_at is not None
            and (now - self._plan_fetch_warned_at).total_seconds()
            < PLAN_PROFIT_LOG_INTERVAL_S
        ):
            self._plan_fetch_repeats += 1
            _LOGGER.debug(
                "async_refresh_plan_profit: nadal brak planu (%s);"
                " cichych powtórzeń: %d",
                reason,
                self._plan_fetch_repeats,
            )
            return
        _LOGGER.warning(
            "async_refresh_plan_profit: nie udało się pobrać planu z EMHASS:"
            " %s (nieudanych prób z rzędu: %d)",
            reason,
            self._plan_fetch_repeats + 1,
        )
        self._plan_fetch_warned_at = now
        self._plan_fetch_repeats = 0

    def _log_plan_fetch_recovery(self) -> None:
        """Jedno INFO, gdy plan wróci po serii nieudanych pobrań."""
        if self._plan_fetch_warned_at is None:
            return
        _LOGGER.info(
            "async_refresh_plan_profit: plan z EMHASS znów dostępny"
            " (ostatnie ostrzeżenie %.0f s temu, cichych powtórzeń: %d)",
            (dt_util.utcnow() - self._plan_fetch_warned_at).total_seconds(),
            self._plan_fetch_repeats,
        )
        self._plan_fetch_warned_at = None
        self._plan_fetch_repeats = 0

    def _set_plan_profit(self, slots: list[dict[str, Any]] | None) -> None:
        """Zapisz cache planu API; unieważnij decyzję zależną od slotu."""
        self._plan_profit_cache = slots
        self._decision_slot_cache = None
        self._timeline = None
        self._timeline_key = None
        self._plan = None
        self._reasons = None
        self.hass.loop.call_soon_threadsafe(self._schedule_dispatch)
    # ---------------------------------------------------------------- EV (EV)
    @property
    def ev_plan_entity(self) -> str:
        """Encja EMHASS z planowaną mocą ładowania (krok planu)."""
        return str(self.conf(CONF_EV_PLAN_ENTITY, DEFAULT_EV_PLAN_ENTITY))

    @property
    def ev_charger_entity(self) -> str:
        """Encja switcha włączająca ładowarkę (switch/input_boolean)."""
        return str(self.conf(CONF_EV_CHARGER_ENTITY, "") or "")

    @property
    def ev_power_entity(self) -> str:
        """Encja do zapisu mocy ładowania (number/select/input_number)."""
        return str(self.conf(CONF_EV_POWER_ENTITY, "") or "")

    @property
    def ev_power_sensor(self) -> str:
        """Encja POMIARU mocy ładowarki (sensor); puste = brak."""
        return str(self.conf(CONF_EV_POWER_SENSOR, "") or "")

    @property
    def ev_power_source_entity(self) -> str:
        """Skąd czytać moc ładowarki: pomiar, a bez niego stary setter."""
        return self.ev_power_sensor or self.ev_power_entity

    @property
    def ev_current_entity(self) -> str:
        """Encja nastawy prądu ładowania [A] (number/input_number)."""
        return str(self.conf(CONF_EV_CURRENT_ENTITY, "") or "")

    def _ev_number(self, key: str, default: float) -> float:
        """Liczba z opcji EV (z tolerancją na zapis tekstowy)."""
        parsed = logic.to_float(self.conf(key, default), None)
        return default if parsed is None else parsed

    @property
    def ev_phases(self) -> int:
        """Liczba faz ładowarki (1 albo 3; inne wartości → 1)."""
        value = self._ev_number(CONF_EV_PHASES, float(DEFAULT_EV_PHASES))
        return 3 if int(value) == 3 else 1

    @property
    def ev_voltage(self) -> float:
        """Napięcie fazowe ładowarki [V]."""
        return max(self._ev_number(CONF_EV_VOLTAGE, DEFAULT_EV_VOLTAGE), 1.0)

    @property
    def ev_min_current_a(self) -> float:
        """Minimalny prąd ładowania [A]."""
        return max(self._ev_number(CONF_EV_MIN_CURRENT_A, DEFAULT_EV_MIN_CURRENT_A), 0.0)

    @property
    def ev_max_current_a(self) -> float:
        """Maksymalny prąd ładowania [A] (nie mniej niż minimum)."""
        return max(
            self._ev_number(CONF_EV_MAX_CURRENT_A, DEFAULT_EV_MAX_CURRENT_A),
            self.ev_min_current_a,
        )

    @property
    def ev_semi_continuous(self) -> bool:
        """Czy ładowarka jest półciągła (tylko on/off).
        
        True = treat_deferrable_load_as_semi_cont w EMHASS (tylko on/off).
        False = zmienna moc (EV charger z regulacją mocy).
        """
        return bool(self.conf(CONF_EV_SEMI_CONTINUOUS, DEFAULT_EV_SEMI_CONTINUOUS))

    @property
    def ev_auto(self) -> bool:
        """Czy most ma sterować ładowarką według planu EMHASS."""
        return bool(self.conf(CONF_EV_AUTO, False))

    @property
    def pv_forecast_enabled(self) -> bool:
        """Czy wysyłać prognozę PV do EMHASS."""
        return bool(self.conf(CONF_PV_FORECAST_ENABLED, DEFAULT_PV_FORECAST_ENABLED))

    async def async_set_pv_forecast_option(self, value: bool) -> bool:
        """Zapis ustawienia PV forecast do opcji wpisu (bez przeładowania mostu)."""
        entry = self.entry
        options = {**entry.options, CONF_PV_FORECAST_ENABLED: bool(value)}
        self.hass.config_entries.async_update_entry(entry, options=options)
        self._cfg = {**entry.data, **options}
        self.notify()
        return True

    @property
    def price_forecast_enabled(self) -> bool:
        """Czy włączona jest prognoza cen LEAR."""
        return bool(self.conf(CONF_PRICE_FORECAST_ENABLED, DEFAULT_PRICE_FORECAST_ENABLED))

    async def async_set_price_forecast_option(self, value: bool) -> bool:
        """Zapis ustawienia prognozy cen LEAR do opcji wpisu (bez przeładowania mostu)."""
        entry = self.entry
        options = {**entry.options, CONF_PRICE_FORECAST_ENABLED: bool(value)}
        self.hass.config_entries.async_update_entry(entry, options=options)
        self._cfg = {**entry.data, **options}
        self.notify()
        return True

    def ev_power(self) -> float | None:
        """Aktualna moc ładowarki z encji wskazanej przez użytkownika."""
        entity_id = self.ev_power_source_entity
        if not entity_id:
            return None
        raw = self.get_state(entity_id)
        try:
            return float(raw)
        except (TypeError, ValueError):
            return None

    def ev_power_unit(self) -> str:
        """Jednostka mocy z encji źródłowej (domyślnie W)."""
        entity_id = self.ev_power_source_entity
        state = self.hass.states.get(entity_id) if entity_id else None
        if state is None:
            return "W"
        return str(state.attributes.get("unit_of_measurement") or "W")

    @property
    def planned_writes(self) -> int | None:
        """Liczba planowanych zapisów z sensora sensor.emhass_hm_bridge_planned_writes."""
        state = self.hass.states.get(ENTITY_PLANNED_WRITES)
        if state is None or state.state in ("unknown", "unavailable", ""):
            return None
        try:
            return int(float(state.state))
        except (TypeError, ValueError):
            return None

    @property
    def plan_limit_notified(self) -> bool:
        """Czy powiadomienie o przekroczeniu budżetu już poszło (raz na przekroczenie)."""
        return self._plan_limit_notified

    @property
    def armed_before_breach(self) -> bool:
        """Czy most był uzbrojony tuż przed przekroczeniem budżetu dobowego."""
        return self._armed_before_breach

    @property
    def safe_mode_on_disarm(self) -> bool:
        """Czy przy rozbrojeniu (przekroczenie budżetu) ustawiać falownik na self_use."""
        return bool(self.conf(CONF_SAFE_MODE_ON_DISARM, True))

    def esp_writes_total(self) -> int:
        """Kumulatywny licznik wszystkich zapisów ESP (EMS + balansowanie + ręczne).

        Czyta encję `sensor.hoymiles_ems_counter_dispatched_writes` (ems_guard.h).
        Obsługuje reset ESP (spadek wartości → poprzednia sesja dodawana do
        akumulatora). Gdy ESP jest offline, zwraca ostatnią znaną wartość.
        """
        current_str = self.get_state(self.raw_entity(RAW_EMS_DISPATCHED_WRITES))
        try:
            current_val = int(float(current_str))
        except (TypeError, ValueError):
            # ESP offline lub brak encji — zwróć ostatnią znaną wartość.
            return self.esp_writes_accumulated

        if self._last_esp_writes is None:
            # Pierwszy odczyt po starcie HA. `esp_writes_accumulated` zostało
            # przywrócone z ostatniego stanu sensora (accumulated + poprzedni
            # current), więc odejmujemy bieżący `current_val`, żeby nie dublować
            # sesji ESP. Gdy `current_val` jest większy od akumulatora (nowa
            # sesja / brak historii), traktujemy bieżący odczyt jako nową sesję.
            if current_val <= self.esp_writes_accumulated:
                self.esp_writes_accumulated -= current_val
            self._last_esp_writes = current_val
            return self.esp_writes_accumulated + current_val

        if current_val < self._last_esp_writes:
            # ESP zrestartował się — dodaj poprzednią sesję do akumulatora.
            self.esp_writes_accumulated += self._last_esp_writes

        self._last_esp_writes = current_val
        return self.esp_writes_accumulated + current_val

    async def async_refresh_planned_writes(self) -> None:
        """Wymuś przeliczenie i zapis sensora planowanych zapisów.

        Sam sygnał huba bywa niewystarczający, gdy wartość zmienia się wskutek
        edycji opcji — `update_entity` gwarantuje ponowne wyliczenie stanu.
        """
        self.notify()
        await self.hass.services.async_call(
            "homeassistant",
            "update_entity",
            {"entity_id": ENTITY_PLANNED_WRITES},
            blocking=False,
        )

    async def async_check_plan_writes(self) -> None:
        """Sprawdza czy planowane zapisy przekraczają budżet dobowy.

        Jeśli tak — wyłącza automatyczne sterowanie (switch.emhass_hm_bridge_armed)
        i automatyczne uzbrojenie (switch.emhass_hm_bridge_auto_arm) oraz wysyła
        powiadomienie. Powiadomienie idzie tylko raz na dane przekroczenie;
        znacznik kasuje się, gdy plan wróci w budżet.
        """
        planned = self.planned_writes
        if planned is None:
            return
        guard_active = self.update_soc_guard()

        if planned > self.daily_budget:
            first_notice = not self._plan_limit_notified
            # Zapamiętaj stan uzbrojenia przed rozbrojeniem — żeby móc
            # automatycznie przywrócić, gdy plan wróci w budżet.
            if first_notice:
                self._armed_before_breach = self.armed_on
            self._plan_limit_notified = True
            # Opcjonalny tryb bezpieczny: przed rozbrojeniem ustaw falownik
            # na self_use (jeśli włączono w opcjach i nie jest już self_use).
            # Bramka SOC ma tu ostatnie słowo: przy niskim SOC zapis
            # self_use wyłączyłby ładowanie — pomijamy go, ale rozbrojenie
            # i tak następuje.
            hw_mode = self.hardware_mode_state()
            if self.safe_mode_on_disarm and hw_mode != "self_use":
                allowed = not guard_active or soc_guard_logic.write_allowed(
                    desired_mode="self_use",
                    hw_mode=hw_mode,
                    guard_active=True,
                )
                if not allowed:
                    _LOGGER.warning(
                        "Tryb bezpieczny pominięty — bramka SOC aktywna "
                        "(SOC poniżej podłogi, most nie wyłącza ładowania)"
                    )
                    self.record_decision(
                        "budget_guard",
                        "blocked",
                        "i:soc_below_floor:safe_mode_skipped",
                        {"hardware_mode": hw_mode, "plan_writes": planned},
                    )
                else:
                    try:
                        await self.hass.services.async_call(
                            "select",
                            "select_option",
                            {
                                "entity_id": self.prefixed("select", SELECT_TRYB_EMS),
                                "option": EMS_MODE_RAW_OPTIONS["self_use"],
                            },
                            blocking=True,
                        )
                        _LOGGER.info(
                            "Tryb bezpieczny: ustawiono self_use przy rozbrojeniu "
                            "(plan %s > %s)", planned, self.daily_budget
                        )
                    except Exception as err:  # noqa: BLE001
                        _LOGGER.warning(
                            "Nie udało się ustawić trybu self_use przy rozbrojeniu: %s", err
                        )
            for entity_id in (
                "switch.emhass_hm_bridge_armed",
                "switch.emhass_hm_bridge_auto_arm",
            ):
                state = self.hass.states.get(entity_id)
                if state is not None and state.state == "on":
                    await self.hass.services.async_call(
                        "switch",
                        "turn_off",
                        {"entity_id": entity_id},
                        blocking=False,
                    )
            if first_notice:
                await self.hass.services.async_call(
                    "persistent_notification", "create",
                    {
                        "title": "EMHASS ↔ Hoymiles — zabezpieczenie EEPROM",
                        "message": (
                            f"Planowane zapisy do falownika ({planned}/dobę) przekraczają "
                            f"budżet dobowy ({self.daily_budget}). Wyłączono automatyczne "
                            f"sterowanie i automatyczne uzbrojenie mostu. Zmień ustawienia "
                            f"EMHASS lub zwiększ Bridge Fuse Cadence i/lub Bridge Power Deadband."
                        ),
                        "notification_id": PLAN_LIMIT_NOTIFICATION_ID,
                    },
                    blocking=False,
                )
        else:
            if self._plan_limit_notified:
                # Plan wrócił w budżet — zdejmij ostrzeżenie, żeby nie wisiało
                # do ręcznego zamknięcia.
                await self.hass.services.async_call(
                    "persistent_notification",
                    "dismiss",
                    {"notification_id": PLAN_LIMIT_NOTIFICATION_ID},
                    blocking=False,
                )
                # Automatyczne ponowne uzbrojenie — tylko jeśli most był
                # uzbrojony przed przekroczeniem budżetu.
                if self._armed_before_breach and self.armed_switch is not None:
                    await self.armed_switch.async_turn_on()
            self._plan_limit_notified = False
            self._armed_before_breach = False

    def ev_planned_power(self) -> float | None:
        """Planowana moc ładowania z encji planu EMHASS."""
        raw = self.get_state(self.ev_plan_entity)
        try:
            return float(raw)
        except (TypeError, ValueError):
            return None

    def apply_ev_options(self, options: dict[str, Any]) -> bool:
        """Przyjmij zmianę opcji bez przeladowania integracji.

        Zwraca True, gdy zmienione były wyłącznie ustawienia EV (albo nic).
        Ustawienia EV nie dotyką kontraktu ani warstwy cen, więc przeladowanie
        mostu byłoby zbędne — dashboard przestanie odświeżać się w trakcie
        pisania w polu tekstowym.
        """
        old = self._options_snapshot
        diff = {
            key
            for key in set(old) | set(options)
            if old.get(key) != options.get(key)
        }
        if not diff:
            return True
        if not diff.issubset(set(LIVE_OPTION_KEYS)):
            return False
        self._options_snapshot = dict(options)
        self._cfg = {**self.entry.data, **options}
        if diff & {CONF_POWER_DEADBAND_PP, CONF_FUSE_CADENCE_S, CONF_DAILY_BUDGET}:
            # Zmiana parametrów zapisu musi natychmiast przeliczyć sensor planu.
            self.hass.async_create_task(self.async_refresh_planned_writes())
        else:
            self.notify()
        return True

    async def async_set_ev_option(self, name: str, value: Any) -> bool:
        """Zapis ustawienia EV do opcji wpisu (bez przeladowania mostu).

        Zmiana ustawień EV nie dotyka kontraktu ani warstwy cen, więc nie
        potrzebuje przeladowania integracji — wystarczy odświeżyć stan.
        """
        entry = self.entry
        options = {**entry.options, name: value}
        self.hass.config_entries.async_update_entry(entry, options=options)
        self._cfg = {**entry.data, **options}
        self.notify()
        return True

    async def async_set_tuning_option(self, name: str, value: Any) -> bool:
        """Zapis parametru zapisu EEPROM (histereza mocy / kadencja).

        Wartości są czytane z opcji przy każdej decyzji o zapisie, więc
        zmiana działa natychmiast i nie wymaga przeladowania integracji.
        """
        entry = self.entry
        options = {**entry.options, name: value}
        self.hass.config_entries.async_update_entry(entry, options=options)
        self._cfg = {**entry.data, **options}
        self._options_snapshot = dict(options)
        await self.async_refresh_planned_writes()
        return True

    async def _async_ev_set_charger(
        self, entity_id: str, current_state: str, on: bool
    ) -> None:
        """Włącz/wyłącz ładowarkę: switch, input_boolean albo select on/off."""
        desired = "on" if on else "off"
        if current_state == desired or current_state in ("unknown", "unavailable", ""):
            return
        if entity_id.startswith("select."):
            if current_state not in ("on", "off"):
                # Tryb własny ładowarki (np. on_demand) — nie nadpisujemy co minutę.
                return
            await self.hass.services.async_call(
                "select",
                "select_option",
                {"entity_id": entity_id, "option": desired},
                blocking=False,
            )
            return
        await self.hass.services.async_call(
            "homeassistant",
            "turn_on" if on else "turn_off",
            {"entity_id": entity_id},
            blocking=False,
        )

    async def async_follow_ev_plan(self) -> None:
        """Sterowanie ładowarką według planu EMHASS (obciążenie oddeferrable).

        - `ev_current_entity` ustawione: plan W → prąd A (`clamp` do min/max,
          zaokrąglenie w dół); poniżej mocy minimalnej → wyłącz ładowanie.
        - bez encji prądu: tylko on/off ładowarki (semi) albo zapis mocy w W.
        """
        if self._ev_follow_busy:
            return
        self._ev_follow_busy = True
        try:
            if not self.ev_auto:
                return

            planned_power_w = self.ev_planned_power()
            if planned_power_w is None:
                return

            switch = self.ev_charger_entity
            if not switch:
                return
            state = self.hass.states.get(switch)
            if state is None:
                return

            current_ent = self.ev_current_entity
            if current_ent:
                # Regulacja prądem: plan W → A, clamp do [min, max].
                amps = ev.planned_current_a(
                    planned_power_w,
                    phases=self.ev_phases,
                    voltage=self.ev_voltage,
                    min_current_a=self.ev_min_current_a,
                    max_current_a=self.ev_max_current_a,
                )
                if amps <= 0:
                    # Poniżej mocy minimalnej ładowarki: nie ładować wcale.
                    await self._async_ev_set_charger(switch, state.state, False)
                    return
                current_state = self.hass.states.get(current_ent)
                if (
                    current_state is None
                    or current_state.state in ("unknown", "unavailable", "")
                ):
                    # Nie znamy obowiązującego limitu → nie włączamy ładowania.
                    return
                # Najpierw limit, potem włączenie; zapis tylko przy zmianie.
                if ev.should_write_current(current_state.state, amps):
                    await self.hass.services.async_call(
                        "number",
                        "set_value",
                        {"entity_id": current_ent, "value": amps},
                        blocking=False,
                    )
                await self._async_ev_set_charger(switch, state.state, True)
                return

            # Ładowarka on/off (bez regulacji prądu) — zachowanie jak dotąd.
            is_charging = planned_power_w > 0
            semi = self.ev_semi_continuous
            power_ent = self.ev_power_entity
            if is_charging:
                await self._async_ev_set_charger(switch, state.state, True)
                if not semi and power_ent:
                    await self.hass.services.async_call(
                        "number" if "number." in power_ent else "homeassistant",
                        "set_value",
                        {"entity_id": power_ent, "value": planned_power_w},
                        blocking=False,
                    )
            else:
                await self._async_ev_set_charger(switch, state.state, False)
                if not semi and power_ent:
                    await self.hass.services.async_call(
                        "number" if "number." in power_ent else "homeassistant",
                        "set_value",
                        {"entity_id": power_ent, "value": 0},
                        blocking=False,
                    )
        finally:
            self._ev_follow_busy = False

    def status_reasons(self) -> list[str]:
        if self._reasons is None:
            self._reasons = logic.status_reasons(
                self.plan_input(), conflict_on=self.conflict_on
            )
        return self._reasons

    # ------------------------------------------------------------ uzbrojenie
    @property
    def write_lock(self) -> asyncio.Lock:
        """Blokada sekcji zapisu do falownika."""
        return self._write_lock

    @property
    def armed_on(self) -> bool:
        """Uzbrojenie mostu (switch; przed startem platform = False)."""
        return bool(self.armed_switch is not None and self.armed_switch.is_on)

    # ------------------------------------------------- właściciel / konflikt
    @property
    def balancing_active(self) -> bool:
        """Czy trwa cykl balansowania (zatrzask własności, także w holdzie)."""
        return logic.balancing_cycle_active(
            self.get_state(BALANCING_ACTIVE_ENTITY) == "on",
            self.get_state(BALANCING_TX_ENTITY),
        )

    @property
    def conflict_on(self) -> bool:
        return logic.control_conflict(self.balancing_active, self.write_active)

    def set_write_active(self, value: bool) -> None:
        """Znacznik transakcji (E4); w E2 zawsze OFF po starcie HA."""
        if self.write_active != value:
            self.write_active = value
            self.notify()

    # ---------------------------------------------------------------- sygnał
    @property
    def write_status(self) -> dict[str, Any]:
        """Ostatnia ocena zapisu do EMS (wynik + powody blokady)."""
        return self._write_status

    def set_write_status(self, status: dict[str, Any]) -> None:
        """Zapisz wynik oceny zapisu.

        Bez `notify()` — encje odświeża regularny tick huba (60 s), a
        transakcja i tak woła `notify()` po zapisie. Dzięki temu nie
        mnożymy odpytań EMHASS o plan.
        """
        self._write_status = status

    @callback
    def record_decision(
        self,
        trigger: str,
        action: str,
        reason: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> bool:
        """Zapisz decyzję EMS (z deduplikacją powtórzeń)."""
        return decision_logic.append_decision(
            self._decisions,
            {
                "czas": dt_util.utcnow().isoformat(),
                "wyzwalacz": trigger,
                "akcja": action,
                "powod": reason or "",
                "szczegoly": details or {},
            },
        )

    def decisions(self) -> list[dict[str, Any]]:
        """Kopia bufora decyzji (najnowsza pierwsza)."""
        return list(self._decisions)

    @property
    def soc_guard_active(self) -> bool:
        """Czy bramka niskiego SOC jest aktywna (po potwierdzeniu)."""
        return self._soc_guard.active

    def update_soc_guard(self) -> bool:
        """Przelicz bramkę SOC z aktualnego odczytu i podłogi."""
        soc = self.get_state(self.soc_now_entity)
        value = None
        try:
            value = float(soc)
        except (TypeError, ValueError):
            pass
        return self._soc_guard.update(value, self.floor_soc(), time.monotonic())

    def set_last_emhass_result(self, summary: dict[str, Any]) -> None:
        """Zapisz skrócone podsumowanie ostatniej optymalizacji EMHASS."""
        self._last_emhass_result = dict(summary)

    def last_emhass_result(self) -> dict[str, Any]:
        """Kopia podsumowania ostatniej optymalizacji EMHASS."""
        return dict(self._last_emhass_result)

    @callback
    def notify(self) -> None:
        """Unieważnij cache decyzji; cache planu API zostaje do odświeżenia."""
        self._plan = None
        self._reasons = None
        self._battery_plan_cache = None
        self._forecast_cache = None
        self._ledger_summary_cache = None
        # Cache planu API zostaje do czasu odświeżenia — decyzja musi mieć
        # bieżący slot także w oknie między publikacją a odpowiedzią
        # /api/v1/plan. Nieudane odświeżenie czyści cache.
        # notify() bywa wołany spoza pętli zdarzeń (np. z callbacków MQTT).
        # Poza pętlą trzeba użyć call_soon_threadsafe (w HA 2026.11
        # async_create_task poza pętlą rzuca RuntimeError); wewnątrz pętli
        # planujemy bezpośrednio, bez zbędnego przejścia przez wątek.
        try:
            on_loop = asyncio.get_running_loop() is self.hass.loop
        except RuntimeError:
            on_loop = False
        if on_loop:
            self.hass.async_create_task(self.async_refresh_plan_profit())
            self._schedule_dispatch()
        else:
            self.hass.loop.call_soon_threadsafe(
                lambda: self.hass.async_create_task(self.async_refresh_plan_profit())
            )
            self.hass.loop.call_soon_threadsafe(self._schedule_dispatch)

    # ------------------------------------------------- batched entity writes
    @callback
    def register_entity_write(self, entity: Any) -> CALLBACK_TYPE:
        """Zarejestruj encję do zbiorczego, paczkowanego odświeżania stanu."""
        self._entity_writes.append(entity)

        def _remove() -> None:
            if entity in self._entity_writes:
                self._entity_writes.remove(entity)

        return _remove

    @callback
    def _schedule_dispatch(self) -> None:
        """Złącz sygnały w jedno odświeżenie (bez duplikatów w jednej turze)."""
        if self._dispatch_unsub is not None:
            return
        self._dispatch_unsub = async_call_later(
            self.hass, DISPATCH_COALESCE_S, self._async_dispatch_start
        )

    @callback
    def _async_dispatch_start(self, _now: Any) -> None:
        self._dispatch_unsub = None
        self._dispatch_index = 0
        self._async_dispatch_step()

    @callback
    def _async_dispatch_step(self, _now: Any = None) -> None:
        """Zapisz jedną paczkę encji i oddaj event loop następnej turze."""
        entities = list(self._entity_writes)
        batch = entities[
            self._dispatch_index : self._dispatch_index + DISPATCH_BATCH_SIZE
        ]
        self._dispatch_index += DISPATCH_BATCH_SIZE
        for entity in batch:
            if getattr(entity, "hass", None) is not None:
                entity.async_write_ha_state()
        if self._dispatch_index < len(entities):
            self._dispatch_unsub = async_call_later(
                self.hass, DISPATCH_BATCH_GAP_S, self._async_dispatch_step
            )
        else:
            self._dispatch_unsub = None
            self._dispatch_index = 0

    # ---------------------------------------------------------------- setup
    async def async_setup(self) -> None:
        """Listenery: kontrakt + surowce sprzętu + balansowanie, tick, start HA."""
        stored = await self._ledger_store.async_load() or {}
        self._ledger_records = {
            key: energy_ledger.upgrade_record(value)
            for key, value in dict(stored.get("hours") or {}).items()
        }
        self._ledger_index = energy_ledger.index_from_records(self._ledger_records)
        self._day_bases = {
            str(day): (float(base[0]), float(base[1]))
            for day, base in dict(stored.get("day_bases") or {}).items()
        }
        eeprom_stored = await self._eeprom_store.async_load() or {}
        self._eeprom_days = eeprom_stats.normalize_days(
            eeprom_stored.get("days"),
            dt_util.now().date(),
            EEPROM_KEEP_DAYS,
        )
        self.hass.async_create_task(self.async_check_eeprom_warning())

        async def _delayed_backfill_day_bases(_now: Any) -> None:
            record_days = {str(key)[:10] for key in (self._ledger_records or {})}
            missing = record_days - set(self._day_bases)
            has_unpriced = any(
                (r.get("import_kwh") or 0) > 0
                and (r.get("cost") or 0) == 0
                and (r.get("buy_sum") or 0) == 0
                for r in (self._ledger_records or {}).values()
            )
            if missing or has_unpriced:
                await self.async_backfill_ledger(days=35)

        self._unsubs.append(async_call_later(self.hass, 30, _delayed_backfill_day_bases))
        # Ustaw bramkę SOC jeszcze przed pierwszą transakcją — restart nie
        # może zostawić 30-sekundowego okna z niskim SOC i uzbrojonym mostem.
        self.update_soc_guard()
        self._update_offgrid_state()
        watch = [
            *self.contract_entities,
            self.soc_now_entity,
            self.p_load_forecast_entity,
            *self.raw_watch_entities,
            *sorted(self.offgrid_watch_entities()),
            ENTITY_GRID_TOTAL_POWER,
            BALANCING_ACTIVE_ENTITY,
        ]
        self._unsubs.append(
            async_track_state_change_event(self.hass, watch, self._handle_change)
        )
        self._unsubs.append(
            async_track_time_interval(
                self.hass, self._handle_tick, timedelta(seconds=TICK_SECONDS)
            )
        )
        # MPC z zegara: tuż po granicy wybranego okna (15 lub 30 min), o :00:05
        # i :30:05, żeby plan dotyczył pełnego slotu.
        self._unsubs.append(
            async_track_time_change(
                self.hass,
                self._async_mpc_tick,
                minute=self._mpc_minutes(),
                second=MPC_START_SECOND,
            )
        )
        self._start_unsub = self.hass.bus.async_listen_once(
            EVENT_HOMEASSISTANT_START, self._handle_ha_start
        )
        self._unsubs.append(self._start_unsub)
        # Zmiana encji w rejestrze unieważnia mapę ról (urządzenie mogło
        # zostać dodane albo przemianowane).
        self._unsubs.append(
            self.hass.bus.async_listen(
                EVENT_ENTITY_REGISTRY_UPDATED, self._handle_registry_update
            )
        )
        # Listener planowanych zapisów EMHASS — wyłącza automatykę gdy budżet
        # dobowy zostanie przekroczony.
        self._unsubs.append(
            async_track_state_change_event(
                self.hass,
                ["sensor.emhass_hm_bridge_planned_writes"],
                self._handle_plan_writes_change,
            )
        )
        # Sprawdź natychmiast przy starcie (start HA).
        self.hass.async_create_task(self.async_check_plan_writes())
        # Migawka prognozy LOAD z początku doby (rejestrator).
        self.hass.async_create_task(self.async_refresh_forecast_snapshot())

    @callback
    def _handle_registry_update(self, event: Event) -> None:
        """Rejestr encji się zmienił — przebuduj mapę ról przy najbliższym użyciu."""
        self.invalidate_role_map()

    @callback
    def _handle_change(self, event: Event) -> None:
        """Zmiana surowca — odśwież most, ale nie częściej niż co 5 s."""
        if event.data.get("entity_id") in self.offgrid_watch_entities():
            # Off-grid oceniamy natychmiast, bez throttlingu.
            self._update_offgrid_state()
        if event.data.get("entity_id") == ENTITY_GRID_TOTAL_POWER:
            self._update_import_guard()
        now = time.monotonic()
        elapsed = now - self._last_notify_mono
        if elapsed >= NOTIFY_MIN_INTERVAL_S:
            self._last_notify_mono = now
            self.notify()
            return
        if self._notify_unsub is None:
            self._notify_unsub = async_call_later(
                self.hass,
                NOTIFY_MIN_INTERVAL_S - elapsed,
                self._async_debounced_notify,
            )

    @callback
    def _async_debounced_notify(self, now: datetime) -> None:
        """Odroczone odświeżenie — jedno na okno throttlingu."""
        self._notify_unsub = None
        self._last_notify_mono = time.monotonic()
        self.notify()

    @callback
    def _handle_plan_writes_change(self, event: Event) -> None:
        """Reakcja na zmianę sensora planowanych zapisów — sprawdza budżet dobowy."""
        self.hass.async_create_task(self.async_check_plan_writes())

    @callback
    def _mpc_watchdog(self) -> None:
        """Wymuś przeliczenie, gdy brak udanego MPC dłużej niż próg (20/35 min)."""
        if self._last_optim_attempt_at is None:
            return
        since = self._last_optim_success_at or self._last_optim_attempt_at
        if (dt_util.utcnow() - since).total_seconds() < self._watchdog_min() * 60.0:
            return
        self.hass.loop.call_soon_threadsafe(
            lambda: self.hass.async_create_task(self._async_run_mpc("watchdog"))
        )

    async def _async_mpc_tick(self, now: datetime) -> None:
        await self._async_run_mpc("schedule")

    async def _async_run_mpc(self, reason: str) -> None:
        if self.emhass_client is None:
            return
        # Watchdog nie dokłada rerunu (mógłby łańcuchować przebiegi),
        # ale tick harmonogramu i restore tak.
        run_now, self._mpc_pending = mpc_rerun_decision(
            self._mpc_running, self._mpc_pending, queue=reason != "watchdog"
        )
        if not run_now:
            _LOGGER.debug("MPC (%s): przebieg trwa — zakolejkowano rerun", reason)
            return
        self._mpc_running = True
        self._last_optim_attempt_at = dt_util.utcnow()
        try:
            result = await self.emhass_client.async_run_optimization()
        except Exception as err:  # noqa: BLE001 — błąd EMHASS nie psuje mostu
            _LOGGER.warning("MPC (%s) zakończony błędem: %s", reason, err)
        else:
            if not isinstance(result, dict) or result.get("result") != "failed":
                self._last_optim_success_at = dt_util.utcnow()
        finally:
            self._mpc_running = False
            if self._mpc_pending:
                self._mpc_pending = False
                self.hass.async_create_task(self._async_run_mpc("pending"))

    @property
    def last_optim_success_at(self) -> datetime | None:
        """Czas ostatniego udanego przebiegu MPC (znacznik w pamięci)."""
        return self._last_optim_success_at

    async def _async_restore_plan(self, now: datetime) -> None:
        """Odtworzenie encji planu po starcie HA (dawniej automatyzacja YAML)."""
        if self._last_optim_success_at is not None:
            return
        await self._async_run_mpc("restore")

    def _handle_tick(self, now: datetime) -> None:
        self._update_offgrid_state()
        self._update_import_guard()
        self.notify()
        # Migawka prognozy LOAD: zmiana doby albo ponowienie po błędzie.
        self.hass.loop.call_soon_threadsafe(
            lambda: self.hass.async_create_task(self.async_refresh_forecast_snapshot())
        )
        # Sterowanie ładowarką według planu EMHASS (gdy użytkownik włączył).
        self.hass.loop.call_soon_threadsafe(
            lambda: self.hass.async_create_task(self.async_follow_ev_plan())
        )
        self._mpc_watchdog()

    async def _handle_ha_start(self, event: Event) -> None:
        """Fail-safe po starcie HA (parytet start_disarm + auto_arm +30 s)."""
        # Listener jednorazowy: gdy zdarzenie już wystąpiło, HA usunęło
        # listener i jego remover jest martwy. Wyrzucamy go z listy, żeby
        # unload nie wołał martwego removera (błąd w logu HA).
        if self._start_unsub is not None:
            if self._start_unsub in self._unsubs:
                self._unsubs.remove(self._start_unsub)
            self._start_unsub = None
        self.write_active = False
        if self.armed_switch is not None:
            await self.armed_switch.async_turn_off()
        self.notify()
        self._unsubs.append(
            async_call_later(self.hass, AUTO_ARM_DELAY_SECONDS, self._async_auto_arm)
        )
        # Encje planu EMHASS znikają przy restarcie Core — odtwórz je sam,
        # bez automatyzacji w YAML. 180 s daje EMHASS czas na WebSocket.
        self._unsubs.append(
            async_call_later(self.hass, MPC_RESTORE_DELAY_S, self._async_restore_plan)
        )

    async def _async_auto_arm(self, now: datetime) -> None:
        """Przywróć uzbrojenie tylko przy spełnionych warunkach — bez ponawiania."""
        if self.armed_switch is None or self.auto_arm_switch is None:
            return
        if not self.auto_arm_switch.is_on:
            return
        if not logic.auto_arm_allowed(
            auto_arm_on=True,
            conflict_on=self.conflict_on,
            hw_mode=self.hardware_mode_state(),
            grid_loss=self.grid_loss_state(),
        ):
            return
        await self.armed_switch.async_turn_on()

    @callback
    def async_unload(self) -> None:
        for unsub in self._unsubs:
            try:
                unsub()
            except HomeAssistantError as err:
                # Remover listenera, który HA już usunął (jednorazowy
                # listener startu) — nie jest błędem mostu.
                _LOGGER.debug("Nie udało się wycofać listenera: %s", err)
        self._unsubs.clear()
        self._start_unsub = None
        # getattr: testy podstawiają lekki fake huba bez tych pól.
        task = getattr(self, "_sell_tail_task", None)
        if task is not None and not task.done():
            task.cancel()
        self._sell_tail_task = None
        retry = getattr(self, "_sell_tail_retry_unsub", None)
        if retry is not None:
            retry()
            self._sell_tail_retry_unsub = None
        if self._notify_unsub is not None:
            try:
                self._notify_unsub()
            except HomeAssistantError as err:
                _LOGGER.debug(
                    "Nie udało się wycofać odroczonego odświeżenia: %s", err
                )
            self._notify_unsub = None
        dispatch = getattr(self, "_dispatch_unsub", None)
        if dispatch is not None:
            try:
                dispatch()
            except HomeAssistantError as err:
                _LOGGER.debug("Nie udało się wycofać paczkowanego odświeżenia: %s", err)
            self._dispatch_unsub = None
        writes = getattr(self, "_entity_writes", None)
        if writes is not None:
            writes.clear()

    @property
    def _pv_forecast_source(self) -> str:
        """Źródło prognozy PV: solcast lub forecast_solar."""
        return str(self._option(CONF_PRICE_FORECAST_PV_SOURCE, DEFAULT_PRICE_FORECAST_PV_SOURCE))

    @property
    def _pv_forecast_use_openmeteo_fallback(self) -> bool:
        """Czy uzupełniać brakujące godziny PV z Open-Meteo."""
        return bool(self._option(CONF_PRICE_FORECAST_PV_USE_OPENMETEO_FALLBACK, DEFAULT_PRICE_FORECAST_PV_USE_OPENMETEO_FALLBACK))
