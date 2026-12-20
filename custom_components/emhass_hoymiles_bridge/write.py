"""Czysta logika zapisu i weryfikacji seterów (E3) — bez importów Home Assistant.

Parytet 1:1 ze źródłem `reference/emhass_hm_bridge_setters.yaml` (plik 1):

* preflight kompletnego snapshotu 430x (supported > 0,5; wiek generacji
  −5…180 s; wszystkie odczyty liczbowe),
* guard `off_grid` w ostatnim momencie przed zapisem (`off_grid` omija),
* ACK ≤ 60 s: nowsza generacja (rollover 16 000 000) + pełna zgodność
  krotki (tryb dokładnie, SOC ±0,5, moce ±0,05),
* osobna grupa generacji RCEm/GCF (prosty `!=` po zapisie + odczyt ±0,05),
* weryfikator odpowiedzi agregatowej: walidacja zlecenia, okna stabilne,
  kierunek/tolerancja/spread, drabinka wyniku i powodu.

Moduł jest testowalny offline przez `tests/test_setters_logic.py`
(stdlib + asyncio; bez Home Assistant).
"""
from __future__ import annotations

import asyncio
import time
import asyncio
from contextlib import asynccontextmanager, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any, Callable, Iterator, Mapping, Sequence

from .const import (
    ACK_POLL_S,
    ACK_TIMEOUT_S,
    EMS_MODE_CODES,
    EMS_TUPLE_READBACK_ROLES,
    GENERATION_ROLLOVER_BASE,
    POWER_MATCH_TOLERANCE,
    PREFLIGHT_MAX_AGE_S,
    PREFLIGHT_MIN_AGE_S,
    RAW_BATTERY_CHARGE_POWER_READBACK_GENERATION,
    RAW_BATTERY_MAX_CHARGE_POWER_READBACK,
    RAW_DIRECT_REGISTER_VERIFIED_READBACK_SUPPORTED,
    RAW_EMS_BACKUP_SOC_READBACK,
    RAW_EMS_CONTROL_READBACK_GENERATION,
    RAW_EMS_FORCE_CHARGE_SOC_READBACK,
    RAW_EMS_FORCE_DISCHARGE_SOC_READBACK,
    RAW_EMS_MAXIMUM_CHARGE_POWER_READBACK,
    RAW_EMS_MAXIMUM_DISCHARGE_POWER_READBACK,
    RAW_EMS_MODE_READBACK_CODE,
    RAW_EMS_SELF_USE_SOC_READBACK,
    RAW_EMS_VERIFIED_HARDWARE_READBACK_SUPPORTED,
    RAW_GCF_CONTROL_READBACK_GENERATION,
    RAW_GCF_MAXIMUM_EXPORT_POWER_READBACK,
    RAW_PARALLEL_TOPOLOGY_READBACK_GENERATION,
    SOC_MATCH_TOLERANCE,
    VERIFIER_MIN_BATTERY_KW,
    VERIFIER_MIN_EXPECTED_KW,
    VERIFIER_MIN_GRID_KW,
    VERIFIER_MIN_TID_LENGTH,
    VERIFIER_MIN_UPTIME_S,
    VERIFIER_OWNERS,
    VERIFIER_SPREAD_FLOOR_KW,
    VERIFIER_SPREAD_FRACTION,
    VERIFIER_TOLERANCE_FLOOR_KW,
    VERIFIER_TOLERANCE_FRACTION,
)
from .plan import INVALID_STATES, is_number, to_float

# Wyniki usług (kontrakt E0 §3c).
RESULT_VERIFIED = "verified"
RESULT_TIMEOUT = "timeout"
RESULT_GUARDED = "guarded"
RESULT_UNSUPPORTED = "unsupported"

REASON_PREEMPTED = "preempted_by_newer_command"
REASON_ACK_TIMEOUT = "ack_timeout"
REASON_PREFLIGHT = "preflight_not_ready"
REASON_UNSUPPORTED = "readback_not_supported"
REASON_OFF_GRID_GUARD = "off_grid_guard"
REASON_TUPLE = "tuple_mismatch"
REASON_READBACK = "readback_mismatch"

# Bramki, które blokują samą transakcję mostu (wariant C).
#
# `a:write_active` — most ustawia znacznik transakcji tuż przed
# wywołaniem setera, więc seter widziałby własną transakcję jako
# konkurencyjny zapis.
# `e:cadence` — most odświeża znacznik czasu ostatniego zapisu tuż przed
# wywołaniem setera, więc seter widziałby własny zapis jako zbyt świeży.
#
# Obie bramki są sprawdzane przez most PRZED transakcją (w `engine.gate_reasons`),
# czyli we właściwym momencie — przed ustawieniem znaczników.
SELF_BLOCKING_REASONS = frozenset({"a:write_active", "e:cadence"})

# Kontekst zapisu wewnętrznego (wariant C) — `contextvars`, nie flaga
# instancji: każde zadanie asyncio ma własny kontekst, więc ręczne
# wywołanie setera z dashboardu (inne zadanie) **nigdy** nie odziedziczy
# obejścia bramek — w odróżnieniu od flagi na obiekcie.
_INTERNAL_WRITE: ContextVar[bool] = ContextVar(
    "emhass_hm_bridge_internal_write", default=False
)


@contextmanager
def internal_write() -> Iterator[None]:
    """Zakaz transakcji wewnętrznej — setery omijają bramki blokujące ją.

    Kontekst obejmuje wywołania usług `emhass_hoymiles_bridge.set_*`
    wykonywane przez `applier.py` wewnątrz transakcji. Wywołanie ręczne
    (dashboard, automatyzacja) poza transakcją zachowuje pełny zestaw
    bramek.
    """
    token = _INTERNAL_WRITE.set(True)
    try:
        yield
    finally:
        _INTERNAL_WRITE.reset(token)


def is_internal_write() -> bool:
    """Czy bieżący kontekst należy do transakcji wewnętrznej mostu."""
    return _INTERNAL_WRITE.get()


WRITE_LOCK_TIMEOUT_S = 30.0


@asynccontextmanager
async def write_slot(lock: asyncio.Lock, *, timeout: float = WRITE_LOCK_TIMEOUT_S):
    """Sekcja zapisu: jeden pisarz naraz, reentrantnie w transakcji mostu.

    Zwraca ``True`` (weszliśmy), ``False`` (timeout) albo przechodzi od razu,
    gdy jesteśmy w kontekście ``internal_write`` (applier już trzyma lock).
    """
    if is_internal_write():
        yield True
        return
    try:
        await asyncio.wait_for(lock.acquire(), timeout)
    except TimeoutError:
        yield False
        return
    try:
        yield True
    finally:
        lock.release()


def filter_gate_reasons(reasons: Sequence[str]) -> list[str]:
    """Bramki obowiązujące w bieżącym kontekście.

    Wewnątrz transakcji mostu odrzucamy powody blokujące samą transakcję
    (`a:write_active`, `e:cadence`) — most sprawdził je PRZED transakcją,
    we właściwym momencie. Wszystkie pozostałe bramki (uzbrojenie,
    balansowanie, konflikt, tryb sprzętowy, świeżość kontraktu, budżet
    dobowy) pozostają aktywne także wewnątrz transakcji.

    Poza transakcją nic nie jest pomijane.
    """
    if not is_internal_write():
        return list(reasons)
    return [reason for reason in reasons if reason not in SELF_BLOCKING_REASONS]

# Tolerancje krotki 430x per rola (plik 1).
_TUPLE_ROLE_TOLERANCES: tuple[tuple[str, float], ...] = (
    (RAW_EMS_SELF_USE_SOC_READBACK, SOC_MATCH_TOLERANCE),
    (RAW_EMS_BACKUP_SOC_READBACK, SOC_MATCH_TOLERANCE),
    (RAW_EMS_FORCE_CHARGE_SOC_READBACK, SOC_MATCH_TOLERANCE),
    (RAW_EMS_MAXIMUM_CHARGE_POWER_READBACK, POWER_MATCH_TOLERANCE),
    (RAW_EMS_FORCE_DISCHARGE_SOC_READBACK, SOC_MATCH_TOLERANCE),
    (RAW_EMS_MAXIMUM_DISCHARGE_POWER_READBACK, POWER_MATCH_TOLERANCE),
)


# ---------------------------------------------------------------------------
# Bramka epok (preemption) i oczekiwanie na ACK.
# ---------------------------------------------------------------------------
class EpochGate:
    """Bramka epok per usługa (parytet `mode: restart` pliku 1).

    Nowsze wywołanie tej samej usługi unieważnia starsze oczekiwanie;
    starsze wywołanie kończy się wynikiem `guarded` /
    `preempted_by_newer_command`.
    """

    def __init__(self) -> None:
        self._epoch = 0

    def begin(self) -> int:
        """Rozpocznij nową epokę (nowsze polecenie); zwraca jej numer."""
        self._epoch += 1
        return self._epoch

    def is_current(self, epoch: int) -> bool:
        """Czy epoka `epoch` jest wciąż najnowsza?"""
        return epoch == self._epoch


class AckWait:
    """Oczekiwanie na nowszą generację odczytu (≤ 60 s; rollover 16 M)."""

    def __init__(self, gate: EpochGate, epoch: int) -> None:
        self._gate = gate
        self._epoch = epoch

    async def wait(
        self,
        predicate: Callable[[], bool],
        timeout_s: float = ACK_TIMEOUT_S,
        poll_s: float = ACK_POLL_S,
    ) -> str:
        """Czekaj aż `predicate()` zwróci True.

        Zwraca: 'acked' | 'timeout' | 'preempted'.
        """
        deadline = time.monotonic() + timeout_s
        while True:
            if not self._gate.is_current(self._epoch):
                return "preempted"
            if predicate():
                return "acked"
            if time.monotonic() >= deadline:
                return "timeout"
            await asyncio.sleep(poll_s)


# ---------------------------------------------------------------------------
# Formuły generacji (rollover 16 000 000).
# ---------------------------------------------------------------------------
def generation_after_not_older(before: float, after: float) -> bool:
    """`generation_after_not_older` z pliku 1 (rollover 16 M)."""
    return after == before or after > before or (
        before >= GENERATION_ROLLOVER_BASE and after >= 1 and after < before
    )


def generation_newer_than(after: float, current: float) -> bool:
    """`newer_than_after` z pliku 1 (rollover 16 M)."""
    return current > after or (
        after >= GENERATION_ROLLOVER_BASE and current >= 1 and current < after
    )


def mode_code_for(option: str) -> int | None:
    """Kod trybu dla opcji kanonicznej (plik 1: -1 = nieznana)."""
    return EMS_MODE_CODES.get(option)


# ---------------------------------------------------------------------------
# Preflight i guard — grupa EMS (7 odczytów + 2 generacje).
# ---------------------------------------------------------------------------
def ems_preflight_reasons(snapshot: Mapping[str, Any]) -> list[str]:
    """Powody odrzucenia preflight EMS (pusta lista = snapshot gotowy).

    `snapshot`: supported, ems_generation, topology_generation, ems_age,
    topology_age + wszystkie role z EMS_TUPLE_READBACK_ROLES.
    """
    reasons: list[str] = []
    if to_float(snapshot.get("supported"), 0.0) <= 0.5:
        reasons.append("readback_not_supported")
    if not is_number(snapshot.get("ems_generation")):
        reasons.append("ems_generation_not_numeric")
    if not is_number(snapshot.get("topology_generation")):
        reasons.append("topology_generation_not_numeric")
    ems_age = to_float(snapshot.get("ems_age"), 999999.0)
    topology_age = to_float(snapshot.get("topology_age"), 999999.0)
    if not (PREFLIGHT_MIN_AGE_S <= ems_age <= PREFLIGHT_MAX_AGE_S):
        reasons.append("ems_generation_stale")
    if not (PREFLIGHT_MIN_AGE_S <= topology_age <= PREFLIGHT_MAX_AGE_S):
        reasons.append("topology_generation_stale")
    for role in EMS_TUPLE_READBACK_ROLES:
        if not is_number(snapshot.get(role)):
            reasons.append(f"readback_not_numeric:{role}")
    return reasons


def off_grid_guard_reasons(
    option: str, snapshot: Mapping[str, Any], hardware_mode: str,
    grid_loss: Any = None,
) -> list[str]:
    """Guard `off_grid` przed zapisem (plik 1; opcja `off_grid` omija).

    Realny zanik sieci (grid_loss) blokuje zapisy — analogicznie do trybu
    sprzętowego ``off_grid``, z wyjątkiem ręcznego wyboru ``off_grid``.
    """
    if option == "off_grid":
        return []
    reasons: list[str] = []
    if to_float(snapshot.get("supported"), 0.0) <= 0.5:
        reasons.append("readback_not_supported")
    mode_code = snapshot.get(RAW_EMS_MODE_READBACK_CODE)
    if not is_number(mode_code):
        reasons.append("mode_not_numeric")
    elif int(to_float(mode_code, -1.0)) == 3:
        reasons.append("mode_is_off_grid")
    if hardware_mode == "off_grid":
        reasons.append("hardware_mode_off_grid")
    if grid_loss:
        reasons.append(f"grid_loss:{grid_loss}")
    return reasons


def ems_tuple_match_reasons(
    expected: Mapping[str, Any], actual: Mapping[str, Any]
) -> list[str]:
    """Zgodność krotki po ACK (tryb dokładnie; SOC ±0,5; moce ±0,05)."""
    reasons: list[str] = []
    if int(to_float(actual.get(RAW_EMS_MODE_READBACK_CODE), -2.0)) != int(
        to_float(expected.get(RAW_EMS_MODE_READBACK_CODE), -1.0)
    ):
        reasons.append("mode")
    for role, tolerance in _TUPLE_ROLE_TOLERANCES:
        expected_value = to_float(expected.get(role), -998.0)
        actual_value = to_float(actual.get(role), -999.0)
        if abs(actual_value - expected_value) >= tolerance:
            reasons.append(role)
    return reasons


def ems_ack_reasons(
    snapshot: Mapping[str, Any],
    *,
    generation_before: float,
    generation_after: float,
    expected: Mapping[str, Any],
) -> list[str]:
    """Pełny warunek ACK grupy EMS (generacja + krotka; pusta = potwierdzone)."""
    reasons: list[str] = []
    if to_float(snapshot.get("supported"), 0.0) <= 0.5:
        reasons.append("readback_not_supported")
    current = snapshot.get("ems_generation")
    if not is_number(current):
        reasons.append("generation_not_numeric")
    else:
        if not generation_after_not_older(generation_before, generation_after):
            reasons.append("generation_after_older_than_before")
        if not generation_newer_than(generation_after, to_float(current, -1.0)):
            reasons.append("generation_not_newer")
    reasons.extend(ems_tuple_match_reasons(expected, snapshot))
    return reasons


# ---------------------------------------------------------------------------
# Preflight i ACK — grupy RCEm (bateria) i GCF (eksport).
# ---------------------------------------------------------------------------
def readback_group_preflight_reasons(
    snapshot: Mapping[str, Any], generation_role: str
) -> list[str]:
    """Preflight grupy RCEm/GCF (supported + generacje liczbowe)."""
    reasons: list[str] = []
    if to_float(snapshot.get("supported"), 0.0) <= 0.5:
        reasons.append("readback_not_supported")
    if not is_number(snapshot.get("value")):
        reasons.append("value_not_numeric")
    if not is_number(snapshot.get(RAW_PARALLEL_TOPOLOGY_READBACK_GENERATION)):
        reasons.append("topology_generation_not_numeric")
    if not is_number(snapshot.get(generation_role)):
        reasons.append(f"generation_not_numeric:{generation_role}")
    return reasons


def readback_group_ack_reasons(
    snapshot: Mapping[str, Any],
    generation_role: str,
    after_value: Any,
    readback_role: str,
    readback_value: Any,
    requested_value: Any,
) -> list[str]:
    """Warunek ACK grupy RCEm/GCF (generacja != po zapisie + odczyt ±0,05)."""
    reasons: list[str] = []
    if to_float(snapshot.get("supported"), 0.0) <= 0.5:
        reasons.append("readback_not_supported")
    current = snapshot.get(generation_role)
    if current in INVALID_STATES:
        reasons.append("generation_missing")
    elif current == after_value:
        reasons.append("generation_not_newer")
    delta = abs(
        to_float(readback_value, -999.0) - to_float(requested_value, 0.0)
    )
    if delta >= POWER_MATCH_TOLERANCE:
        reasons.append(f"readback_mismatch:{readback_role}")
    return reasons


# ---------------------------------------------------------------------------
# Weryfikator odpowiedzi agregatowej (plik 1) — czysta drabinka wyniku.
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class ResponseSample:
    """Pojedyncza próbka odpowiedzi fizycznej (generacja, moce, czasy)."""

    generation: Any
    esp_uptime: Any
    battery_kw: Any
    grid_kw: Any
    battery_reported: Any
    grid_reported: Any


def verifier_request_reasons(
    *,
    transaction_id: str,
    transaction_started_epoch: Any,
    latched_esp_uptime_seconds: Any,
    owner: str,
) -> list[str]:
    """Walidacja zlecenia weryfikatora (plik 1: warunek wejściowy)."""
    reasons: list[str] = []
    if len(transaction_id) < VERIFIER_MIN_TID_LENGTH:
        reasons.append("transaction_id_too_short")
    if not (to_float(transaction_started_epoch, 0.0) > 0):
        reasons.append("transaction_started_invalid")
    if to_float(latched_esp_uptime_seconds, -1.0) < VERIFIER_MIN_UPTIME_S:
        reasons.append("latched_uptime_too_low")
    if owner not in VERIFIER_OWNERS:
        reasons.append(f"owner_not_allowed:{owner}")
    return reasons


def _sample_valid(
    samples: Sequence[ResponseSample],
    index: int,
    *,
    collection_baseline: float,
    latched_uptime: float,
    started_epoch: float,
) -> bool:
    sample = samples[index]
    generation = to_float(sample.generation, -1.0)
    previous_generation = (
        collection_baseline
        if index == 0
        else to_float(samples[index - 1].generation, -1.0)
    )
    return (
        generation > previous_generation
        and generation > collection_baseline
        and to_float(sample.esp_uptime, -1.0) >= latched_uptime
        and to_float(sample.battery_reported, 0.0) >= started_epoch
        and to_float(sample.grid_reported, 0.0) >= started_epoch
    )


def evaluate_response(
    samples: Sequence[ResponseSample],
    *,
    baseline_generation: float,
    collection_baseline_generation: float,
    started_epoch: float,
    latched_uptime: float,
    expected_kw: float,
    authoritative: bool,
    hardware_mode_now: str,
    esp_uptime_after_grace: Any,
    esp_uptime_now: Any,
    transition_entry_kw: float,
    transition_grace_kw: float,
    machines_type_now: Any,
    machine_count_now: Any,
    latched_machine_type: int,
    latched_machine_count: int,
) -> dict[str, Any]:
    """Pełna drabinka weryfikatora (plik 1) → słownik zdarzenia/odpowiedzi."""
    count = len(samples)
    valid = [
        _sample_valid(
            samples,
            index,
            collection_baseline=collection_baseline_generation,
            latched_uptime=latched_uptime,
            started_epoch=started_epoch,
        )
        for index in range(count)
    ]
    candidate_sample_count = sum(1 for flag in valid if flag)

    expected_valid = (
        bool(authoritative)
        and is_number(expected_kw)
        and to_float(expected_kw, 0.0) >= VERIFIER_MIN_EXPECTED_KW
    )
    tolerance_kw = max(
        VERIFIER_TOLERANCE_FLOOR_KW,
        to_float(expected_kw, 0.0) * VERIFIER_TOLERANCE_FRACTION,
    )

    windows: list[dict[str, Any]] = []
    for start in (0, 1, 2):
        indexes = (start, start + 1, start + 2)
        window_valid = all(valid[index] for index in indexes)
        battery = [
            to_float(samples[index].battery_kw, -999.0) for index in indexes
        ]
        grid = [to_float(samples[index].grid_kw, -999.0) for index in indexes]
        median = sorted(battery)[1]
        spread = max(battery) - min(battery)
        direction = min(battery) >= VERIFIER_MIN_BATTERY_KW and (
            not authoritative or min(grid) >= VERIFIER_MIN_GRID_KW
        )
        spread_limit = max(
            VERIFIER_SPREAD_FLOOR_KW,
            (to_float(expected_kw, 0.0) if expected_valid else median)
            * VERIFIER_SPREAD_FRACTION,
        )
        stable = window_valid and direction and spread <= spread_limit
        target_compatible = (
            not expected_valid or abs(median - to_float(expected_kw, 0.0)) <= tolerance_kw
        )
        windows.append(
            {
                "indexes": indexes,
                "valid": window_valid,
                "direction": direction,
                "median": median,
                "spread": spread,
                "stable": stable,
                "target_compatible": target_compatible,
                "battery": battery,
                "grid": grid,
            }
        )

    stable_window_start = 0
    selected: dict[str, Any] | None = None
    for number, window in enumerate(windows, start=1):
        if window["stable"] and window["target_compatible"]:
            stable_window_start = number
            selected = window
            break

    transition_peak_kw = max(
        [
            to_float(transition_entry_kw, -999.0),
            to_float(transition_grace_kw, -999.0),
            *[to_float(sample.battery_kw, -999.0) for sample in samples],
        ]
    )

    if selected is not None:
        median_kw = selected["median"]
        spread_kw = selected["spread"]
        samples_kw = [round(value, 3) for value in selected["battery"]]
        grid_samples_kw = [round(value, 3) for value in selected["grid"]]
        sample_count = 3
    else:
        median_kw = 0.0
        spread_kw = 0.0
        samples_kw = []
        grid_samples_kw = []
        sample_count = candidate_sample_count

    sampled_transition_observed = transition_peak_kw >= VERIFIER_MIN_BATTERY_KW and (
        stable_window_start == 0
        or transition_peak_kw
        > median_kw + max(VERIFIER_SPREAD_FLOOR_KW, median_kw * VERIFIER_TOLERANCE_FRACTION)
    )

    uptimes = [to_float(esp_uptime_after_grace, -1.0)]
    uptimes += [to_float(sample.esp_uptime, -1.0) for sample in samples]
    uptimes.append(to_float(esp_uptime_now, -1.0))
    esp_uptime_still_monotonic = min(uptimes) >= latched_uptime

    topology_still_matches = (
        is_number(machines_type_now)
        and is_number(machine_count_now)
        and int(to_float(machines_type_now, -2.0)) == int(latched_machine_type)
        and int(to_float(machine_count_now, -2.0)) == int(latched_machine_count)
    )

    any_window_stable = any(window["stable"] for window in windows)
    any_window_direction = any(window["direction"] for window in windows)
    mode_is_grid_discharge = hardware_mode_now == "grid_discharge"

    if not esp_uptime_still_monotonic:
        result = "not_confirmed"
        reason = "esp_restart_during_response_verification"
    elif not topology_still_matches:
        result = "not_confirmed"
        reason = "topology_changed_during_response"
    elif not mode_is_grid_discharge:
        result = "not_confirmed"
        reason = "mode_changed_before_evidence"
    elif authoritative and not expected_valid:
        result = "not_evaluable"
        reason = "authoritative_target_invalid"
    elif stable_window_start == 0 and expected_valid and any_window_stable:
        result = "not_confirmed"
        reason = "authoritative_target_mismatch_after_transition_grace"
    elif stable_window_start == 0 and candidate_sample_count < 3:
        result = "not_confirmed"
        reason = "fresh_sample_timeout"
    elif stable_window_start == 0 and not any_window_direction:
        result = "not_confirmed"
        reason = "missing_required_direction_after_transition_grace"
    elif stable_window_start == 0:
        result = "not_confirmed"
        reason = "stable_sample_window_timeout"
    elif expected_valid and abs(median_kw - to_float(expected_kw, 0.0)) > tolerance_kw:
        result = "not_confirmed"
        reason = "authoritative_target_mismatch"
    elif expected_valid:
        result = "confirmed"
        reason = "fresh_direction_and_target_confirmed"
    else:
        result = "confirmed"
        reason = "fresh_direction_confirmed"

    return {
        "result": result,
        "reason": reason,
        "final_generation": (
            round(to_float(samples[-1].generation, -1.0), 3) if samples else -1.0
        ),
        "stable_window_start": stable_window_start,
        "median_kw": round(median_kw, 3),
        "spread_kw": round(spread_kw, 3),
        "tolerance_kw": round(tolerance_kw, 3) if expected_valid else None,
        "sample_count": sample_count,
        "samples_kw": samples_kw,
        "grid_samples_kw": grid_samples_kw,
        "sampled_transition_peak_kw": round(transition_peak_kw, 3),
        "sampled_transition_observed": sampled_transition_observed,
        "candidate_sample_count": candidate_sample_count,
        "baseline_generation": baseline_generation,
        "collection_baseline_generation": collection_baseline_generation,
    }
