"""Czysta logika wyrównywania magazynu (bez Home Assistant).

Faza 1 migracji z ``packages/emhass_hm_bridge_balancing.yaml``: parsery trwałych
rekordów (b2/t1/a1), priorytety przerwań, bramki uprawnień, harmonogram cyklu
oraz matematyka limitu wolnego ładowania.

Moduł nie importuje Home Assistant i nie ma efektów ubocznych, więc jest
testowalny offline (``tests/test_balancing_logic.py``). Semantyka jest
odwzorowaniem szablonów i skryptów YAML-a mostu, nie nowym algorytmem.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

# ------------------------------------------------------------------ limity
MAX_CYCLE = 2_147_483_647
MAX_GENERATION = 16_000_000
MAX_EPOCH_MS = 4_102_444_800_000

RECORD_CHARS = frozenset(
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789_.-|"
)

TX_STATES = (
    "IDLE",
    "REQUESTED",
    "OWNER_ACQUIRED",
    "SNAPSHOT_VALID",
    "APPLYING",
    "OPERATIONAL",
    "SLOW",
    "HOLD_ARMING",
    "HOLDING",
    "ABORT_REQUESTED",
    "RESTORING",
    "RESTORED",
    "NOTIFICATION_PENDING",
    "TERMINAL",
    "RESTORE_FAILED",
    "RECOVERY_REQUIRED",
)

REASONS = (
    "none",
    "completed",
    "user_disabled",
    "off_grid",
    "bms_limit_invalid",
    "bms_data_invalid",
    "load_data_invalid",
    "bms_fault",
    "inverter_fault",
    "invalid_topology",
    "control_conflict",
    "ownership_lost",
    "data_stale_timeout",
    "clock_anomaly",
    "communication_failure",
    "max_charge_power_ack_failed",
    "force_soc_ack_failed",
    "mode_ack_failed",
    "watchdog_timeout",
    "snapshot_changed_before_transaction",
    "lifecycle_invalid",
    "legacy_untrusted",
    "restore_ack_failed",
    "outbox_write_failed",
    "physical_transaction_failure",
    "unknown_internal_error",
)

EVENTS = (
    "NONE",
    "STARTED",
    "COMPLETED",
    "ABORTED",
    "FAILED",
    "RESTORE_FAILED",
    "RECOVERY_REQUIRED",
)

SNAPSHOT_MODES = ("self_use", "grid_charge", "grid_discharge")

SNAPSHOT_REQUIRED_STATES = frozenset(
    {
        "SNAPSHOT_VALID",
        "APPLYING",
        "OPERATIONAL",
        "SLOW",
        "HOLD_ARMING",
        "HOLDING",
        "RESTORING",
        "RESTORED",
        "RESTORE_FAILED",
    }
)

OWNER_REQUIRED_STATES = frozenset(
    {
        "OWNER_ACQUIRED",
        "SNAPSHOT_VALID",
        "APPLYING",
        "OPERATIONAL",
        "SLOW",
        "HOLD_ARMING",
        "HOLDING",
        "ABORT_REQUESTED",
        "RESTORING",
        "RESTORED",
        "RESTORE_FAILED",
        "RECOVERY_REQUIRED",
    }
)

STEADY_STATES = frozenset({"OPERATIONAL", "SLOW", "HOLD_ARMING", "HOLDING"})

APPLY_STATES = frozenset(
    {
        "SNAPSHOT_VALID",
        "APPLYING",
        "OPERATIONAL",
        "SLOW",
        "HOLD_ARMING",
        "HOLDING",
    }
)

RESTORE_STATES = frozenset(
    {
        "ABORT_REQUESTED",
        "RESTORING",
        "RESTORE_FAILED",
        "SNAPSHOT_VALID",
        "APPLYING",
        "OPERATIONAL",
        "SLOW",
        "HOLD_ARMING",
        "HOLDING",
    }
)

# Token warunkowego commitu steady-state w polu cooldown (p[16]).
CONDITIONAL_COMMITS = {
    "101": "OPERATIONAL",
    "102": "OPERATIONAL",
    "201": "SLOW",
    "202": "SLOW",
    "301": "HOLD_ARMING",
    "302": "HOLD_ARMING",
    "401": "HOLDING",
    "402": "HOLDING",
}
CONDITIONAL_MODES = {
    "101": "self_use",
    "102": "grid_charge",
    "201": "self_use",
    "202": "grid_charge",
    "301": "self_use",
    "302": "grid_charge",
    "401": "self_use",
    "402": "grid_charge",
}

TIMING_STATES = ("NONE", "GAP", "HOLD_ARMING", "HOLDING")
ABORT_STATES = ("NONE", "PENDING", "CONSUMED")

# Priorytet przerwania: wyższy wygrywa. Tabela 1:1 z YAML-a.
ABORT_PRIORITIES = {
    "off_grid": 100,
    "ownership_lost": 95,
    "control_conflict": 95,
    "bms_fault": 90,
    "inverter_fault": 90,
    "bms_data_invalid": 90,
    "bms_limit_invalid": 90,
    "invalid_topology": 90,
    "max_charge_power_ack_failed": 85,
    "force_soc_ack_failed": 85,
    "mode_ack_failed": 85,
    "restore_ack_failed": 85,
    "physical_transaction_failure": 85,
    "user_disabled": 80,
    "watchdog_timeout": 80,
    "communication_failure": 75,
    "load_data_invalid": 75,
    "data_stale_timeout": 70,
    "clock_anomaly": 70,
    "snapshot_changed_before_transaction": 65,
    "lifecycle_invalid": 65,
    "legacy_untrusted": 65,
    "unknown_internal_error": 60,
    "completed": 10,
}

# ------------------------------------------------------------------ parsery


def ascii_valid(raw: str) -> bool:
    """Czy rekord zawiera wyłącznie znaki dozwolone przez schemat."""
    return all(character in RECORD_CHARS for character in raw)


def _canonical_int(text: Any, maximum: int) -> int | None:
    """Liczba całkowita w zapisie kanonicznym (bez zer wiodących, w zakresie)."""
    value = str(text)
    if not value.isdigit():
        return None
    number = int(value)
    if number > maximum or str(number) != value:
        return None
    return number


def _canonical_price(text: Any) -> float | None:
    """Cena 0..100 zaokrąglona do 1 miejsca, w zapisie kanonicznym."""
    try:
        number = float(text)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number) or number < 0 or number > 100:
        return None
    if str(round(number, 1)) != str(text):
        return None
    return number


def cycle_sequence(cycle_id: str) -> int | None:
    """Numer cyklu z ``c<N>``; None dla ``idle``/``legacy`` i zapisów błędnych."""
    value = str(cycle_id)
    if len(value) > 1 and value[0] == "c":
        sequence = _canonical_int(value[1:], MAX_CYCLE)
        if sequence is not None and sequence >= 1:
            return sequence
    return None


def cycle_id_valid(cycle_id: str) -> bool:
    """Czy identyfikator cyklu jest jednym z dozwolonych kształtów."""
    return str(cycle_id) in ("idle", "legacy") or cycle_sequence(cycle_id) is not None


@dataclass(frozen=True)
class LifecycleContext:
    """Stan otoczenia potrzebny do rozstrzygnięcia warunkowego commitu."""

    active: bool = False
    enabled: bool = False
    owner_code: str = "none"
    control_conflict: bool = False
    control_data_ready: bool = False
    hardware_mode: str = "unknown"
    sun_above_horizon: bool = True
    timing_state: str = "NONE"
    timing_cycle_id: str = "invalid"
    abort_state: str = "NONE"
    abort_cycle_id: str = "invalid"


@dataclass(frozen=True)
class Lifecycle:
    """Zinterpretowany rekord b2."""

    cycle_id: str
    state: str
    record_state: str
    token_state: str
    owner: str
    owner_generation: int
    snapshot_valid: bool
    snapshot_cycle_id: str
    snapshot_mode: str
    snapshot_4303: float
    snapshot_4304: float
    snapshot_ems_generation: int
    snapshot_topology_generation: int
    snapshot_epoch_ms: int
    write_started: bool
    reason_code: str
    operational_started: bool
    cooldown_epoch_ms: int
    event_marker: str


def parse_lifecycle(
    raw: str, context: LifecycleContext | None = None
) -> Lifecycle | None:
    """Rekord b2 → Lifecycle albo None (sensor pokazuje ``INVALID``)."""
    ctx = context or LifecycleContext()
    text = "" if raw is None else str(raw)
    p = text.split("|")
    if len(p) != 18 or len(text) > 255 or not ascii_valid(text):
        return None

    seq = cycle_sequence(p[1])
    cycle_ok = p[1] in ("idle", "legacy") or seq is not None

    owner_generation = _canonical_int(p[4], MAX_CYCLE)
    ems_generation = _canonical_int(p[10], MAX_GENERATION)
    topology_generation = _canonical_int(p[11], MAX_GENERATION)
    snapshot_epoch_ms = _canonical_int(p[12], MAX_EPOCH_MS)
    cooldown_epoch_ms = _canonical_int(p[16], MAX_EPOCH_MS)
    integers_ok = (
        owner_generation is not None
        and ems_generation is not None
        and topology_generation is not None
        and snapshot_epoch_ms is not None
        and cooldown_epoch_ms is not None
    )

    snapshot_4303 = _canonical_price(p[8])
    snapshot_4304 = _canonical_price(p[9])
    values_ok = snapshot_4303 is not None and snapshot_4304 is not None

    absent_snapshot = (
        p[5] == "0"
        and p[6] == "none"
        and p[7] == "unknown"
        and p[8] == "0.0"
        and p[9] == "0.0"
        and p[10] == "0"
        and p[11] == "0"
        and p[12] == "0"
    )
    trusted_snapshot = (
        p[5] == "1"
        and p[6] == p[1]
        and p[7] in SNAPSHOT_MODES
        and (snapshot_epoch_ms or 0) > 0
    )
    snapshot_required = p[2] in SNAPSHOT_REQUIRED_STATES
    owner_required = p[2] in OWNER_REQUIRED_STATES

    identity_ok = (
        (p[2] == "IDLE" and p[1] == "idle" and p[4] == "0")
        or (p[2] == "RECOVERY_REQUIRED" and p[1] == "legacy" and p[4] == "0")
        or (
            p[2] not in ("IDLE", "RECOVERY_REQUIRED")
            and seq is not None
            and owner_generation == seq
        )
    )
    owner_ok = (owner_required and p[3] == "balancing") or (
        not owner_required and p[3] == "none"
    )
    snapshot_ok = (snapshot_required and trusted_snapshot) or (
        not snapshot_required and (trusted_snapshot or absent_snapshot)
    )
    flags_ok = p[5] in ("0", "1") and p[13] in ("0", "1") and p[15] in ("0", "1")
    state_relation_ok = (
        (
            p[2] == "IDLE"
            and absent_snapshot
            and p[13] == "0"
            and p[15] == "0"
            and p[14] == "none"
            and p[17] == "NONE"
        )
        or (p[2] == "REQUESTED" and absent_snapshot and p[13] == "0")
        or (p[2] == "OWNER_ACQUIRED" and absent_snapshot and p[13] == "0")
        or (p[2] == "SNAPSHOT_VALID" and trusted_snapshot and p[13] == "0")
        or (
            p[2]
            in {
                "APPLYING",
                "OPERATIONAL",
                "SLOW",
                "HOLD_ARMING",
                "HOLDING",
                "RESTORING",
                "RESTORED",
                "RESTORE_FAILED",
            }
            and trusted_snapshot
            and p[13] == "1"
        )
        or p[2] in {"ABORT_REQUESTED", "NOTIFICATION_PENDING", "TERMINAL"}
        or (
            p[2] == "RECOVERY_REQUIRED"
            and absent_snapshot
            and p[13] == "1"
        )
    )

    conditional_phase = CONDITIONAL_COMMITS.get(p[16]) if p[2] == "APPLYING" else None
    conditional_mode = (
        CONDITIONAL_MODES.get(p[16]) if conditional_phase is not None else None
    )
    conditional_timing_ok = conditional_phase not in {
        "HOLD_ARMING",
        "HOLDING",
    } or (ctx.timing_state == conditional_phase and ctx.timing_cycle_id == p[1])
    token = int(p[16]) if cooldown_epoch_ms is not None else 0
    conditional_commit_current = (
        conditional_phase is not None
        and p[3] == "balancing"
        and ctx.active
        and ctx.enabled
        and ctx.owner_code == "balancing"
        and not ctx.control_conflict
        and ctx.control_data_ready
        and ctx.hardware_mode == conditional_mode
        and (
            (token % 100 == 1 and ctx.sun_above_horizon)
            or (token % 100 == 2 and not ctx.sun_above_horizon)
        )
        and conditional_timing_ok
        and not (ctx.abort_state == "PENDING" and ctx.abort_cycle_id == p[1])
    )
    effective_state = conditional_phase if conditional_commit_current else p[2]

    valid = (
        p[0] == "b2"
        and cycle_ok
        and p[2] in TX_STATES
        and p[3] in ("none", "balancing")
        and integers_ok
        and values_ok
        and identity_ok
        and owner_ok
        and snapshot_ok
        and flags_ok
        and state_relation_ok
        and p[14] in REASONS
        and p[17] in EVENTS
    )
    if not valid:
        return None
    return Lifecycle(
        cycle_id=p[1],
        state=effective_state,
        record_state=p[2],
        token_state=CONDITIONAL_COMMITS.get(p[16], p[2]),
        owner=p[3],
        owner_generation=int(owner_generation),
        snapshot_valid=p[5] == "1",
        snapshot_cycle_id=p[6],
        snapshot_mode=p[7],
        snapshot_4303=float(snapshot_4303),
        snapshot_4304=float(snapshot_4304),
        snapshot_ems_generation=int(ems_generation),
        snapshot_topology_generation=int(topology_generation),
        snapshot_epoch_ms=int(snapshot_epoch_ms),
        write_started=p[13] == "1",
        reason_code=p[14],
        operational_started=p[15] == "1",
        cooldown_epoch_ms=int(cooldown_epoch_ms),
        event_marker=p[17],
    )


@dataclass(frozen=True)
class Timing:
    """Zinterpretowany rekord t1 (miękka luka / hold)."""

    cycle_id: str
    gap_generation: int
    gap_start_epoch_ms: int
    gap_deadline_epoch_ms: int
    hold_generation: int
    hold_deadline_epoch_ms: int
    timing_state: str


def parse_timing(raw: str) -> Timing | None:
    """Rekord t1 → Timing albo None."""
    text = "" if raw is None else str(raw)
    p = text.split("|")
    if len(p) != 8 or len(text) > 160 or not ascii_valid(text):
        return None
    seq = cycle_sequence(p[1])
    cycle_ok = p[1] in ("idle", "legacy") or seq is not None
    values = [
        _canonical_int(p[2], MAX_CYCLE),
        _canonical_int(p[3], MAX_EPOCH_MS),
        _canonical_int(p[4], MAX_EPOCH_MS),
        _canonical_int(p[5], MAX_CYCLE),
        _canonical_int(p[6], MAX_EPOCH_MS),
    ]
    if not cycle_ok or any(value is None for value in values):
        return None
    gap_generation, gap_start, gap_deadline, hold_generation, hold_deadline = values
    relation_ok = (
        (p[7] == "NONE" and gap_deadline == 0 and hold_deadline == 0)
        or (
            p[7] == "GAP"
            and gap_generation > 0
            and gap_start > 0
            and gap_deadline == gap_start + 60_000
            and hold_deadline == 0
        )
        or (
            p[7] in ("HOLD_ARMING", "HOLDING")
            and gap_deadline == 0
            and hold_generation > 0
            and hold_deadline > 0
        )
    )
    if p[0] != "t1" or not relation_ok:
        return None
    return Timing(
        cycle_id=p[1],
        gap_generation=int(gap_generation),
        gap_start_epoch_ms=int(gap_start),
        gap_deadline_epoch_ms=int(gap_deadline),
        hold_generation=int(hold_generation),
        hold_deadline_epoch_ms=int(hold_deadline),
        timing_state=p[7],
    )


@dataclass(frozen=True)
class AbortRequest:
    """Zinterpretowany rekord a1 (trwałe przerwanie)."""

    cycle_id: str
    request_generation: int
    priority: int
    reason_code: str
    request_state: str
    requested_epoch_ms: int


def parse_abort(raw: str) -> AbortRequest | None:
    """Rekord a1 → AbortRequest albo None."""
    text = "" if raw is None else str(raw)
    p = text.split("|")
    if len(p) != 7 or len(text) > 160 or not ascii_valid(text):
        return None
    seq = cycle_sequence(p[1])
    cycle_ok = p[1] in ("idle", "legacy") or seq is not None
    generation = _canonical_int(p[2], MAX_CYCLE)
    priority = _canonical_int(p[3], 100)
    requested_ms = _canonical_int(p[6], MAX_EPOCH_MS)
    if not cycle_ok or generation is None or priority is None or requested_ms is None:
        return None
    relation_ok = (
        p[5] == "NONE" and p[3] == "0" and p[4] == "none" and p[6] == "0"
    ) or (
        p[5] in ("PENDING", "CONSUMED")
        and generation > 0
        and priority > 0
        and p[4] in REASONS
        and p[4] != "none"
        and requested_ms > 0
    )
    if p[0] != "a1" or not relation_ok:
        return None
    return AbortRequest(
        cycle_id=p[1],
        request_generation=int(generation),
        priority=int(priority),
        reason_code=p[4],
        request_state=p[5],
        requested_epoch_ms=int(requested_ms),
    )


# ------------------------------------------------------------- priorytety


def abort_priority(reason: str) -> int:
    """Priorytet przerwania dla powodu; -1 = powód nieznany (odrzucany)."""
    return ABORT_PRIORITIES.get(str(reason), -1)


def abort_should_replace(
    requested_reason: str,
    requested_cycle: str,
    current_state: str,
    current_cycle: str,
    current_priority: int,
) -> bool:
    """Czy nowe przerwanie ma zastąpić zapisany latch (równy priorytet nie)."""
    same_cycle = (
        current_state in ("PENDING", "CONSUMED") and current_cycle == requested_cycle
    )
    effective_current = int(current_priority) if same_cycle else 0
    return (not same_cycle) or abort_priority(requested_reason) > effective_current


def abort_allowed(
    requested_reason: str,
    requested_cycle: str,
    transaction_state: str,
    transaction_cycle: str,
) -> bool:
    """Czy żądanie przerwania może wejść (cykl bieżący, stan niekońcowy)."""
    return (
        abort_priority(requested_reason) >= 0
        and requested_cycle == transaction_cycle
        and transaction_state
        not in ("IDLE", "TERMINAL", "INVALID", "RECOVERY_REQUIRED", "NOTIFICATION_PENDING")
    )


# ------------------------------------------------------- bramki uprawnień


def start_allowed(
    *,
    entry_state: str,
    sequence: int,
    cooldown_epoch_ms: int,
    now_epoch_ms: int,
    active: bool,
    enabled: bool,
    due: bool,
    control_data_ready: bool,
    sun_above_horizon: bool,
    control_conflict: bool,
    write_active: bool,
) -> bool:
    """Warunki rozpoczęcia nowego cyklu (przed utworzeniem tożsamości cyklu)."""
    return (
        entry_state in ("IDLE", "TERMINAL")
        and 0 <= int(sequence) < MAX_CYCLE
        and int(cooldown_epoch_ms) <= int(now_epoch_ms)
        and not active
        and enabled
        and due
        and control_data_ready
        and sun_above_horizon
        and not control_conflict
        and not write_active
    )


def apply_authorized(
    *,
    transaction_state: str,
    cycle_id: str,
    snapshot_valid: bool,
    snapshot_cycle_id: str,
    owner: str,
    owner_code: str,
    active: bool,
    enabled: bool,
    control_conflict: bool,
    control_data_ready: bool,
    abort_state: str,
    abort_cycle_id: str,
) -> bool:
    """Czy wolno stosować cel ładowania (bramka APPLY)."""
    return (
        transaction_state in APPLY_STATES
        and snapshot_valid
        and snapshot_cycle_id == cycle_id
        and owner == "balancing"
        and active
        and enabled
        and owner_code == "balancing"
        and not control_conflict
        and control_data_ready
        and not (abort_state == "PENDING" and abort_cycle_id == cycle_id)
    )


def restore_authorized(
    *,
    transaction_state: str,
    cycle_id: str,
    snapshot_valid: bool,
    snapshot_cycle_id: str,
    owner: str,
    owner_code: str,
    active: bool,
    write_active: bool,
    hardware_mode: str,
) -> bool:
    """Czy wolno odtwarzać nastawy sprzed cyklu (bramka RESTORE)."""
    return (
        transaction_state in RESTORE_STATES
        and snapshot_valid
        and snapshot_cycle_id == cycle_id
        and owner == "balancing"
        and active
        and owner_code == "balancing"
        and not write_active
        and hardware_mode != "off_grid"
    )


def steady_commit_required_mode(sun_above_horizon: bool) -> str:
    """Tryb wymagany przy commicie steady-state: PV w dzień, sieć po zachodzie."""
    return "self_use" if sun_above_horizon else "grid_charge"


def steady_commit_allowed(
    *,
    transaction_state: str,
    cycle_id: str,
    owner: str,
    owner_generation: int,
    expected_owner_generation: int,
    active: bool,
    enabled: bool,
    owner_code: str,
    hardware_mode: str,
    sun_above_horizon: bool,
    abort_state: str,
    abort_cycle_id: str,
) -> bool:
    """Bramka zapisu fazy steady-state (OPERATIONAL/SLOW/HOLD_*)."""
    return (
        transaction_state in STEADY_STATES
        and owner == "balancing"
        and int(owner_generation) == int(expected_owner_generation)
        and active
        and enabled
        and owner_code == "balancing"
        and hardware_mode == steady_commit_required_mode(sun_above_horizon)
        and not (abort_state == "PENDING" and abort_cycle_id == cycle_id)
    )


# --------------------------------------------------- harmonogram i cykl


def due_at(last_completed: datetime, interval_days: int) -> datetime:
    """Termin następnego cyklu: północ dnia ostatniego cyklu + N dni."""
    midnight = last_completed.replace(hour=0, minute=0, second=0, microsecond=0)
    return midnight + timedelta(days=int(interval_days))


def balancing_due(
    last_completed: datetime | None,
    interval_days: int,
    *,
    enabled: bool,
    active: bool,
    now: datetime,
) -> bool:
    """Czy cykl jest należny (bez warunku słońca i gotowości danych)."""
    if last_completed is None:
        return False
    return enabled and not active and now >= due_at(last_completed, interval_days)


_FIRST_CYCLE_SENTINEL = datetime(2020, 1, 2)


def next_run_code(
    last_completed: datetime | None,
    interval_days: int,
    *,
    enabled: bool,
    active: bool,
    sun_below_horizon: bool,
    next_rising: datetime | None,
    now: datetime,
) -> str:
    """Kod tekstu „następny cykl": unknown/disabled_first/disabled/running/
    after_sunrise/ready/scheduled."""
    if last_completed is None:
        return "unknown"
    if not enabled:
        naive_last = last_completed.replace(tzinfo=None)
        return (
            "disabled_first"
            if naive_last <= _FIRST_CYCLE_SENTINEL
            else "disabled"
        )
    if active:
        return "running"
    if now >= due_at(last_completed, interval_days):
        if sun_below_horizon and next_rising is not None:
            return "after_sunrise"
        return "ready"
    return "scheduled"


def next_cycle_sequence(current: int | None) -> int | None:
    """Następny numer cyklu (monotoniczny); None gdy licznik nie pozwala."""
    if current is None or int(current) < 0 or int(current) >= MAX_CYCLE:
        return None
    return int(current) + 1


# ------------------------------------------------- limity ładowania (4304)

RATED_POWER_KW = {
    "5 kW": 5.0,
    "8 kW": 8.0,
    "10 kW": 10.0,
    "12 kW": 12.0,
    "15 kW": 15.0,
    "20 kW": 20.0,
}
SLOW_TARGET_KW = 0.4
HOLD_SOC_MIN = 99.9


def _to_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        try:
            return int(float(value))
        except (TypeError, ValueError):
            return default


def _to_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def system_power_kw(rated_label: Any, machines: Any) -> float:
    """Moc znamionowa całego systemu: etykieta falownika × liczba maszyn."""
    rated = RATED_POWER_KW.get(str(rated_label))
    if rated is None:
        return 0.0
    return rated * _to_int(machines, 0)


def bms_power_kw(current_a: Any, voltage_v: Any) -> float:
    """Moc ładowania dopuszczona przez BMS: prąd × napięcie / 1000."""
    return _to_float(current_a, 0.0) * _to_float(voltage_v, 0.0) / 1000.0


def _quantize_floor(value: float) -> float:
    """Zaokrąglenie w dół do 0,1%; poniżej 0,1 → 0."""
    return math.floor(value * 10) / 10 if value >= 0.1 else 0.0


def bms_safe_charge_percent(
    rated_label: Any,
    machines: Any,
    load_kw: Any,
    current_a: Any,
    voltage_v: Any,
    hardware_mode: str,
) -> float:
    """Bezpieczny limit 4304 z BMS [%] (self-use: bateria, grid: bateria+LOAD)."""
    system = system_power_kw(rated_label, machines)
    bms = bms_power_kw(current_a, voltage_v)
    load = _to_float(load_kw, 0.0)
    direct_raw = (
        min(bms / system * 100, 100.0) if system > 0 and bms > 0 else 0.0
    )
    grid_raw = (
        min((bms + load) / system * 100, 100.0)
        if system > 0 and bms > 0 and load >= 0
        else 0.0
    )
    direct = _quantize_floor(direct_raw)
    grid = _quantize_floor(grid_raw)
    return round(grid if hardware_mode == "grid_charge" else direct, 1)


def bms_safe_charge_available(
    rated_label: Any,
    machines: Any,
    current_a: Any,
    voltage_v: Any,
    load_kw: Any,
    machine_type: Any,
    machine_count: Any,
) -> bool:
    """Czy dane wejściowe limitu BMS są kompletne i spójne topologicznie."""
    rated = RATED_POWER_KW.get(str(rated_label))
    if rated is None or rated <= 0:
        return False
    mtype = _to_int(machine_type, -1)
    mcount = _to_int(machine_count, -1)
    topology_valid = (
        _to_float(machine_count, 0.0) == mcount
        and (
            (mtype == 0 and mcount == 1)
            or (mtype == 1 and 2 <= mcount <= 10)
        )
    )
    return (
        topology_valid
        and _to_float(load_kw, -1.0) >= 0
        and abs(_to_float(load_kw, 0.0)) < 1_000_000_000
        and _to_float(current_a, 0.0) > 0
        and abs(_to_float(current_a, 0.0)) < 1_000_000_000
        and _to_float(voltage_v, 0.0) > 0
        and abs(_to_float(voltage_v, 0.0)) < 1_000_000_000
    )


def slow_charge_percent(
    rated_label: Any,
    machines: Any,
    load_kw: Any,
    target_kw: Any,
    direct_safe: Any,
    grid_safe: Any,
    hardware_mode: str,
) -> float:
    """Limit 4304 dla wolnego ładowania ~0,4 kW netto [%]."""
    system = system_power_kw(rated_label, machines)
    load = _to_float(load_kw, 0.0)
    target = _to_float(target_kw, 0.0)
    direct_safe = _to_float(direct_safe, 0.0)
    grid_safe = _to_float(grid_safe, 0.0)
    direct_raw = (
        min(target / system * 100, direct_safe, 100.0)
        if system > 0 and target > 0 and direct_safe > 0
        else 0.0
    )
    grid_raw = (
        min((load + target) / system * 100, grid_safe, 100.0)
        if system > 0 and target > 0 and load >= 0 and grid_safe > 0
        else 0.0
    )
    direct = _quantize_floor(direct_raw)
    grid = _quantize_floor(grid_raw)
    return round(grid if hardware_mode == "grid_charge" else direct, 1)


# ------------------------------------------------ hold / miękka luka (t1)


def gap_deadline_ms(gap_start_ms: int) -> int:
    """Absolutny termin miękkiej luki: start + 60 s."""
    return int(gap_start_ms) + 60_000


def remaining_seconds(deadline_ms: int, now_ms: int) -> float:
    """Ile zostało do terminu (nigdy poniżej zera)."""
    return max((int(deadline_ms) - int(now_ms)) / 1000.0, 0.0)


def hold_cycle_valid(cycle_id: str) -> bool:
    """Czy identyfikator cyklu w strażniku hold jest kanoniczny (cN, N>=1)."""
    return cycle_sequence(cycle_id) is not None


def hold_soc_ok(soc: Any) -> bool:
    """Czy SOC pozwala uznać utrzymanie 100% (próg 99,9%)."""
    return _to_float(soc, 101.0) >= HOLD_SOC_MIN
