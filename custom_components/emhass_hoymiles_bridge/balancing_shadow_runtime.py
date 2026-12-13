"""Runtime cienia balansowania (Faza 2c).

Podłącza czysty evaluator z ``balancing_shadow.py`` do żywych encji YAML-a:
- migawka wejść zamrażana przy każdej ewaluacji,
- debounce 2 s (5 s po zmianie rekordów transakcji),
- kontrola okresowa co 60 s,
- pierścieniowy trace w ``Store`` (do odtworzenia różnic offline),
- zero zapisów do falownika i zero wywołań usług balansowania.
"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta
from typing import Any

from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import (
    async_call_later,
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from . import balancing_shadow as shadow
from .const import DOMAIN
from .hub import BridgeHub

_LOGGER = logging.getLogger(__name__)

_STORE_VERSION = 1
_TRACE_MAX = 500
_DEBOUNCE_S = 2
_SETTLE_S = 5
_PERIODIC_S = 60
# Szumowe encje (SOC, obciążenie, BMS, tryb) nie mogą wywołać ewaluacji
# częściej niż raz na 30 s; zmiany rekordów transakcji są priorytetowe.
_MIN_INTERVAL_S = 30
# Po starcie integracji input_texty i sensory template dopiero się inicjalizują:
# różnice z tego okna są zapisywane do trace, ale nie liczą się jako rozbieżności.
_WARMUP_S = 120
_STORE_DELAY_S = 60

_TX = "sensor.hoymiles_battery_balancing_transaction"
_TIMING_TX = "sensor.hoymiles_battery_balancing_timing_transaction"
_ABORT_TX = "sensor.hoymiles_battery_balancing_abort_request"
_LIFECYCLE = "input_text.hoymiles_battery_balancing_lifecycle"
_TIMING = "input_text.hoymiles_battery_balancing_timing"
_ABORT = "input_text.hoymiles_battery_balancing_abort_request"
_OWNER = "sensor.hoymiles_ems_control_owner"
_MODE = "sensor.hoymiles_ems_hardware_mode"
_SOC = "sensor.hoymiles_inverter_overview_battery_soc"
_LAST_COMPLETED = "input_datetime.hoymiles_battery_balancing_last_completed"
_RATED = "input_select.hoymiles_rce_inverter_rated_power"
_MACHINES = "sensor.hoymiles_inverter_number_of_machines_master_and_slave"
_MACHINE_TYPE = "sensor.hoymiles_inverter_machines_type"
_CURRENT = "sensor.hoymiles_inverter_maximum_charge_current"
_VOLTAGE = "sensor.hoymiles_inverter_battery_voltage_bms"
_LOAD = "sensor.hoymiles_actual_load_power"
_SLOW_POWER = "sensor.hoymiles_battery_balancing_slow_charge_power"
_SLOW_TARGET = "sensor.hoymiles_battery_balancing_slow_target"
_BMS_SAFE = "sensor.hoymiles_battery_balancing_bms_safe_charge_power"

_WATCHED: tuple[str, ...] = (
    _LIFECYCLE,
    _TIMING,
    _ABORT,
    "input_text.hoymiles_battery_balancing_phase",
    "input_text.hoymiles_battery_balancing_notification_outbox",
    "input_number.hoymiles_battery_balancing_interval_days",
    "input_number.hoymiles_battery_balancing_hold_hours",
    "input_number.hoymiles_battery_balancing_cycle_sequence",
    "input_boolean.hoymiles_battery_balancing_enabled",
    _LAST_COMPLETED,
    _RATED,
    "binary_sensor.hoymiles_battery_balancing_active",
    "binary_sensor.hoymiles_battery_balancing_due",
    "binary_sensor.hoymiles_battery_balancing_control_data_ready",
    "binary_sensor.hoymiles_battery_balancing_apply_authorized",
    "binary_sensor.hoymiles_battery_balancing_restore_authorized",
    _TX,
    _TIMING_TX,
    _ABORT_TX,
    _SLOW_POWER,
    _BMS_SAFE,
    _SLOW_TARGET,
    _MODE,
    _OWNER,
    "binary_sensor.hoymiles_ems_control_conflict",
    "binary_sensor.emhass_hm_bridge_write_active",
    _SOC,
    _CURRENT,
    _VOLTAGE,
    _LOAD,
    _MACHINE_TYPE,
    _MACHINES,
    "sensor.hoymiles_inverter_ems_maximum_charge_power_readback",
    "sensor.hoymiles_inverter_ems_force_charge_soc_readback",
    "sensor.hoymiles_inverter_ems_control_readback_generation",
    "sensor.hoymiles_inverter_parallel_topology_readback_generation",
    "sun.sun",
)

# Zmiany tych encji mają asynchroniczne zapisy w YAML-u — dajemy 5 s.
_SETTLE_ENTITIES = frozenset({_TX, _LIFECYCLE, _TIMING, _ABORT})


def _state(hass: HomeAssistant, entity_id: str) -> str:
    state = hass.states.get(entity_id)
    return "" if state is None else str(state.state)


def _attr(hass: HomeAssistant, entity_id: str, name: str, default: Any = None) -> Any:
    state = hass.states.get(entity_id)
    if state is None:
        return default
    return state.attributes.get(name, default)


def _is_on(hass: HomeAssistant, entity_id: str) -> bool:
    return _state(hass, entity_id) == "on"


def _record_state(hass: HomeAssistant, entity_id: str) -> str:
    """Stan rekordu/parsera; brak danych mapujemy na ``INVALID``."""
    value = _state(hass, entity_id)
    return value if value and value not in ("unknown", "unavailable", "none") else "INVALID"


def _num(hass: HomeAssistant, entity_id: str) -> float | None:
    try:
        return float(_state(hass, entity_id))
    except (TypeError, ValueError):
        return None


def _num_attr(hass: HomeAssistant, entity_id: str, name: str) -> float | None:
    try:
        return float(_attr(hass, entity_id, name))
    except (TypeError, ValueError):
        return None


def _to_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        try:
            return int(float(value))
        except (TypeError, ValueError):
            return default


def _parse_local(value: str) -> datetime | None:
    if not value:
        return None
    parsed = dt_util.parse_datetime(value)
    if parsed is None:
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt_util.DEFAULT_TIME_ZONE)
    return dt_util.as_local(parsed)


def _snapshot_payload(snapshot: shadow.ShadowSnapshot) -> dict[str, Any]:
    return {
        key: value.isoformat() if isinstance(value, datetime) else value
        for key, value in snapshot.__dict__.items()
    }


class BalancingShadowRuntime:
    """Prowadzi cień decyzji balansowania i zapisuje trace różnic."""

    def __init__(self, hub: BridgeHub) -> None:
        self.hub = hub
        self._store: Store = Store(
            hub.hass, _STORE_VERSION, f"{DOMAIN}.balancing_shadow"
        )
        self._trace: list[dict[str, Any]] = []
        self._counts: dict[str, int] = {}
        self._evaluations = 0
        self._last_divergence: dict[str, Any] | None = None
        self._state = "off"
        self._last_at: str | None = None
        self._last_signal_key: tuple[Any, ...] | None = None
        self._debounce_unsub: CALLBACK_TYPE | None = None
        self._unsubs: list[CALLBACK_TYPE] = []
        self._running = False
        self._last_eval_mono = 0.0
        self._started_mono = time.monotonic()

    # ------------------------------------------------------------ lifecycle
    async def async_setup(self) -> None:
        """Wczytaj trace i podłącz listenery (bez żadnych zapisów do EMS)."""
        stored = await self._store.async_load()
        if isinstance(stored, dict):
            self._trace = list(stored.get("trace") or [])[-_TRACE_MAX:]
            self._counts = {
                str(key): _to_int(value)
                for key, value in (stored.get("counts") or {}).items()
            }
            self._evaluations = _to_int(stored.get("evaluations"))
            last = stored.get("last_divergence")
            self._last_divergence = dict(last) if isinstance(last, dict) else None
        self._unsubs.append(
            async_track_state_change_event(
                self.hub.hass, list(_WATCHED), self._handle_change
            )
        )
        self._unsubs.append(
            async_track_time_interval(
                self.hub.hass, self._async_periodic, timedelta(seconds=_PERIODIC_S)
            )
        )
        self._schedule(_DEBOUNCE_S)

    @callback
    def async_stop(self) -> None:
        """Odłącz listenery i dociśnij zapis trace."""
        if self._debounce_unsub is not None:
            self._debounce_unsub()
            self._debounce_unsub = None
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        self._store.async_delay_save(self._store_payload, 0)

    # --------------------------------------------------------------- wejścia
    @callback
    def _handle_change(self, event: Event) -> None:
        entity_id = str(event.data.get("entity_id", ""))
        priority = entity_id in _SETTLE_ENTITIES
        self._schedule(_SETTLE_S if priority else _DEBOUNCE_S, priority=priority)

    def _schedule(self, delay_s: float, *, priority: bool = False) -> None:
        wait = float(delay_s)
        if not priority:
            wait = max(
                wait, self._last_eval_mono + _MIN_INTERVAL_S - time.monotonic()
            )
        if self._debounce_unsub is not None:
            self._debounce_unsub()
        self._debounce_unsub = async_call_later(
            self.hub.hass, max(wait, 0.0), self._async_debounced
        )

    @callback
    def _async_debounced(self, _now: datetime) -> None:
        self._debounce_unsub = None
        self.hub.hass.async_create_task(self.async_evaluate())

    async def _async_periodic(self, _now: datetime) -> None:
        await self.async_evaluate()

    def _snapshot(self) -> shadow.ShadowSnapshot | None:
        hass = self.hub.hass
        # Odczyt nie jest atomowy: jeśli rekord zmienił się w trakcie budowania
        # migawki, porównanie byłoby zlepkiem dwóch chwil → pomijamy.
        records_before = (_state(hass, _LIFECYCLE), _state(hass, _TIMING), _state(hass, _ABORT))
        now = dt_util.now()
        owner_generation = _to_int(_attr(hass, _TX, "owner_generation"), -1)
        interval = _to_int(_num(hass, "input_number.hoymiles_battery_balancing_interval_days"), 30)
        slow_target = _num(hass, _SLOW_TARGET)
        records_after = (_state(hass, _LIFECYCLE), _state(hass, _TIMING), _state(hass, _ABORT))
        if records_before != records_after:
            return None
        return shadow.ShadowSnapshot(
            now=now,
            raw_lifecycle=_state(hass, _LIFECYCLE),
            raw_timing=_state(hass, _TIMING),
            raw_abort=_state(hass, _ABORT),
            yaml_state=_record_state(hass, _TX),
            yaml_token_state=str(
                _attr(hass, _TX, "transaction_state", "INVALID") or "INVALID"
            ),
            yaml_timing_state=_record_state(hass, _TIMING_TX),
            yaml_abort_state=_record_state(hass, _ABORT_TX),
            yaml_abort_priority=_to_int(_attr(hass, _ABORT_TX, "priority"), -1),
            yaml_due=_is_on(hass, "binary_sensor.hoymiles_battery_balancing_due"),
            yaml_slow_charge=_num(hass, _SLOW_POWER),
            yaml_apply_authorized=_is_on(
                hass, "binary_sensor.hoymiles_battery_balancing_apply_authorized"
            ),
            yaml_restore_authorized=_is_on(
                hass, "binary_sensor.hoymiles_battery_balancing_restore_authorized"
            ),
            yaml_steady_allowed=None,
            active=_is_on(hass, "binary_sensor.hoymiles_battery_balancing_active"),
            enabled=_is_on(hass, "input_boolean.hoymiles_battery_balancing_enabled"),
            owner_code=str(_attr(hass, _OWNER, "owner_code", "none")),
            control_conflict=_is_on(hass, "binary_sensor.hoymiles_ems_control_conflict"),
            control_data_ready=_is_on(
                hass, "binary_sensor.hoymiles_battery_balancing_control_data_ready"
            ),
            hardware_mode=_state(hass, _MODE) or "unknown",
            sun_above_horizon=_state(hass, "sun.sun") == "above_horizon",
            write_active=_is_on(hass, "binary_sensor.emhass_hm_bridge_write_active"),
            owner_generation=owner_generation,
            # Ograniczenie 2c: oczekiwana generacja = bieżąca (bramka steady
            # sprawdza pozostałe warunki; kolejność zapisu zweryfikuje Faza 3).
            expected_owner_generation=owner_generation,
            interval_days=interval,
            last_completed=_parse_local(_state(hass, _LAST_COMPLETED)),
            next_rising=_parse_local(str(_attr(hass, "sun.sun", "next_rising", ""))),
            soc=_num(hass, _SOC),
            rated_label=_state(hass, _RATED),
            machines=_to_int(_num(hass, _MACHINES), 0),
            load_kw=(_num(hass, _LOAD) or 0.0) / 1000.0,
            charge_current_a=_num(hass, _CURRENT) or 0.0,
            battery_voltage_v=_num(hass, _VOLTAGE) or 0.0,
            bms_safe_self_use=_num_attr(hass, _BMS_SAFE, "self_use_percent") or 0.0,
            bms_safe_grid_charge=_num_attr(hass, _BMS_SAFE, "grid_charge_percent") or 0.0,
            slow_target_kw=slow_target if slow_target is not None else 0.4,
        )

    # ------------------------------------------------------------- ewaluacja
    async def async_evaluate(self) -> None:
        """Policz migawkę, wykryj różnice i zapisz trace (bez I/O do EMS)."""
        if self._running:
            return
        self._running = True
        self._last_eval_mono = time.monotonic()
        try:
            snapshot = self._snapshot()
            if snapshot is None:
                return
            decision, divergences = shadow.compare(snapshot)
            warmup = time.monotonic() - self._started_mono < _WARMUP_S
            self._state = decision.state
            self._evaluations += 1
            self._last_at = snapshot.now.isoformat()
            if not warmup:
                for item in divergences:
                    self._counts[item.code] = self._counts.get(item.code, 0) + 1
                if divergences:
                    first = divergences[0]
                    self._last_divergence = {
                        "at": snapshot.now.isoformat(),
                        "code": first.code,
                        "field": first.field,
                        "expected": first.expected,
                        "actual": first.actual,
                        "severity": first.severity,
                    }
            entry = shadow.trace_entry(snapshot, decision, divergences)
            entry["warmup"] = warmup
            entry["snapshot"] = _snapshot_payload(snapshot)
            self._trace.append(entry)
            del self._trace[:-_TRACE_MAX]
            self._store.async_delay_save(self._store_payload, _STORE_DELAY_S)
            key = (
                warmup,
                decision.state,
                tuple((item.code, item.field) for item in divergences),
            )
            if key != self._last_signal_key:
                self._last_signal_key = key
                async_dispatcher_send(self.hub.hass, self.hub.signal)
        except Exception as err:  # noqa: BLE001 — cień nie może zepsuć mostu
            _LOGGER.warning("Cień balansowania: ewaluacja nieudana: %s", err)
        finally:
            self._running = False

    def _store_payload(self) -> dict[str, Any]:
        return {
            "trace": self._trace,
            "counts": self._counts,
            "evaluations": self._evaluations,
            "last_divergence": self._last_divergence,
        }

    # ------------------------------------------------------------- diagnostyka
    def summary(self) -> dict[str, Any]:
        """Atrybuty encji diagnostycznej (bez dużego trace)."""
        critical = sum(
            count
            for code, count in self._counts.items()
            if shadow.SEVERITY.get(code) == "critical"
        )
        return {
            "state": self._state,
            "warmup": time.monotonic() - self._started_mono < _WARMUP_S,
            "evaluations": self._evaluations,
            "divergences": dict(self._counts),
            "critical_count": critical,
            "last_divergence": self._last_divergence,
            "last_at": self._last_at,
            "trace_size": len(self._trace),
        }
