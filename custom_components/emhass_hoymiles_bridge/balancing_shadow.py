"""Cień decyzji balansowania magazynu (Faza 2a/2b).

Czysty evaluator: dostaje zamrożoną migawkę wejść (stan encji YAML-a + surowe
rekordy), liczy decyzję Pythona i porównuje ją z tym, co faktycznie zrobił YAML.
Nie wywołuje usług, nie zapisuje niczego i nie importuje Home Assistant.

Podpięcie do runtime (encja diagnostyczna, `Store` trace) to osobny krok 2c.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

try:  # pakiet w HA
    from . import balancing_logic as logic
except ImportError:  # testy offline (moduł ładowany samodzielnie)
    import balancing_logic as logic  # type: ignore[no-redef]

# Waga różnic: krytyczne blokują przejście do Fazy 3.
SEVERITY = {
    "D1": "critical",  # inna faza/stan efektywny
    "D2": "critical",  # inny wynik tokenu warunkowego
    "D3": "critical",  # inna bramka apply/restore/steady
    "D4": "warning",   # inne due / następny cykl
    "D5": "critical",  # inny priorytet przerwania
    "D6": "warning",   # inny limit 4304
    "D7": "warning",   # inny termin hold/gap (jeszcze nieporównywany)
    "D8": "critical",  # inna ważność rekordu
}


@dataclass(frozen=True)
class ShadowSnapshot:
    """Wszystkie wejścia jednej ewaluacji, zamrożone w jednej chwili."""

    now: datetime
    raw_lifecycle: str = ""
    raw_timing: str = ""
    raw_abort: str = ""
    # To, co pokazują encje YAML-a (punkt odniesienia).
    yaml_state: str = "INVALID"
    yaml_token_state: str = "INVALID"
    yaml_timing_state: str = "INVALID"
    yaml_abort_state: str = "INVALID"
    yaml_abort_priority: int = -1
    yaml_due: bool = False
    yaml_slow_charge: float | None = None
    yaml_apply_authorized: bool | None = None
    yaml_restore_authorized: bool | None = None
    yaml_steady_allowed: bool | None = None
    # Kontekst sprzętowy i użytkownika.
    active: bool = False
    enabled: bool = False
    owner_code: str = "none"
    control_conflict: bool = False
    control_data_ready: bool = False
    hardware_mode: str = "unknown"
    sun_above_horizon: bool = True
    write_active: bool = False
    owner_generation: int = -1
    expected_owner_generation: int = -1
    # Wejścia pomocnicze.
    interval_days: int = 30
    last_completed: datetime | None = None
    next_rising: datetime | None = None
    soc: float | None = None
    rated_label: str = ""
    machines: int = 0
    load_kw: float = 0.0
    charge_current_a: float = 0.0
    battery_voltage_v: float = 0.0
    bms_safe_self_use: float = 0.0
    bms_safe_grid_charge: float = 0.0
    slow_target_kw: float = logic.SLOW_TARGET_KW


@dataclass(frozen=True)
class ShadowDecision:
    """Decyzja policzona z migawki (nie z YAML-a)."""

    lifecycle: logic.Lifecycle | None
    timing: logic.Timing | None
    abort: logic.AbortRequest | None
    state: str
    token_state: str
    due: bool
    next_run: str
    apply_authorized: bool
    restore_authorized: bool
    steady_allowed: bool
    required_mode: str
    bms_safe_percent: float
    slow_charge_percent: float


@dataclass(frozen=True)
class Divergence:
    """Jedna różnica między decyzją Pythona a YAML-em."""

    code: str
    field: str
    expected: Any
    actual: Any

    @property
    def severity(self) -> str:
        return SEVERITY.get(self.code, "warning")


def _parse_aux(snapshot: ShadowSnapshot):
    timing = logic.parse_timing(snapshot.raw_timing)
    abort = logic.parse_abort(snapshot.raw_abort)
    return timing, abort


def evaluate(snapshot: ShadowSnapshot) -> ShadowDecision:
    """Policz decyzję Pythona dla migawki (bez porównywania)."""
    timing, abort = _parse_aux(snapshot)
    context = logic.LifecycleContext(
        active=snapshot.active,
        enabled=snapshot.enabled,
        owner_code=snapshot.owner_code,
        control_conflict=snapshot.control_conflict,
        control_data_ready=snapshot.control_data_ready,
        hardware_mode=snapshot.hardware_mode,
        sun_above_horizon=snapshot.sun_above_horizon,
        timing_state=timing.timing_state if timing else "INVALID",
        timing_cycle_id=timing.cycle_id if timing else "invalid",
        abort_state=abort.request_state if abort else "INVALID",
        abort_cycle_id=abort.cycle_id if abort else "invalid",
    )
    lifecycle = logic.parse_lifecycle(snapshot.raw_lifecycle, context)
    state = lifecycle.state if lifecycle else "INVALID"
    token_state = lifecycle.token_state if lifecycle else "INVALID"
    cycle_id = lifecycle.cycle_id if lifecycle else "invalid"
    owner = lifecycle.owner if lifecycle else "none"

    due = logic.balancing_due(
        snapshot.last_completed,
        snapshot.interval_days,
        enabled=snapshot.enabled,
        active=snapshot.active,
        now=snapshot.now,
    )
    next_run = logic.next_run_code(
        snapshot.last_completed,
        snapshot.interval_days,
        enabled=snapshot.enabled,
        active=snapshot.active,
        sun_below_horizon=not snapshot.sun_above_horizon,
        next_rising=snapshot.next_rising,
        now=snapshot.now,
    )

    snapshot_valid = lifecycle.snapshot_valid if lifecycle else False
    snapshot_cycle = lifecycle.snapshot_cycle_id if lifecycle else "invalid"
    abort_state = abort.request_state if abort else "INVALID"
    abort_cycle = abort.cycle_id if abort else "invalid"

    apply_authorized = logic.apply_authorized(
        transaction_state=state,
        cycle_id=cycle_id,
        snapshot_valid=snapshot_valid,
        snapshot_cycle_id=snapshot_cycle,
        owner=owner,
        owner_code=snapshot.owner_code,
        active=snapshot.active,
        enabled=snapshot.enabled,
        control_conflict=snapshot.control_conflict,
        control_data_ready=snapshot.control_data_ready,
        abort_state=abort_state,
        abort_cycle_id=abort_cycle,
    )
    restore_authorized = logic.restore_authorized(
        transaction_state=state,
        cycle_id=cycle_id,
        snapshot_valid=snapshot_valid,
        snapshot_cycle_id=snapshot_cycle,
        owner=owner,
        owner_code=snapshot.owner_code,
        active=snapshot.active,
        write_active=snapshot.write_active,
        hardware_mode=snapshot.hardware_mode,
    )
    steady_allowed = logic.steady_commit_allowed(
        transaction_state=state,
        cycle_id=cycle_id,
        owner=owner,
        owner_generation=lifecycle.owner_generation if lifecycle else -1,
        expected_owner_generation=snapshot.expected_owner_generation,
        active=snapshot.active,
        enabled=snapshot.enabled,
        owner_code=snapshot.owner_code,
        hardware_mode=snapshot.hardware_mode,
        sun_above_horizon=snapshot.sun_above_horizon,
        abort_state=abort_state,
        abort_cycle_id=abort_cycle,
    )
    required_mode = logic.steady_commit_required_mode(snapshot.sun_above_horizon)
    bms_safe = logic.bms_safe_charge_percent(
        snapshot.rated_label,
        snapshot.machines,
        snapshot.load_kw,
        snapshot.charge_current_a,
        snapshot.battery_voltage_v,
        snapshot.hardware_mode,
    )
    slow = logic.slow_charge_percent(
        snapshot.rated_label,
        snapshot.machines,
        snapshot.load_kw,
        snapshot.slow_target_kw,
        snapshot.bms_safe_self_use,
        snapshot.bms_safe_grid_charge,
        snapshot.hardware_mode,
    )
    return ShadowDecision(
        lifecycle=lifecycle,
        timing=timing,
        abort=abort,
        state=state,
        token_state=token_state,
        due=due,
        next_run=next_run,
        apply_authorized=apply_authorized,
        restore_authorized=restore_authorized,
        steady_allowed=steady_allowed,
        required_mode=required_mode,
        bms_safe_percent=bms_safe,
        slow_charge_percent=slow,
    )


def compare(
    snapshot: ShadowSnapshot, decision: ShadowDecision | None = None
) -> tuple[ShadowDecision, tuple[Divergence, ...]]:
    """Policz decyzję i zwróć listę różnic względem stanu YAML-a."""
    if decision is None:
        decision = evaluate(snapshot)
    out: list[Divergence] = []

    yaml_invalid = snapshot.yaml_state == "INVALID"
    python_invalid = decision.lifecycle is None
    if yaml_invalid != python_invalid:
        out.append(
            Divergence(
                "D8",
                "lifecycle_valid",
                not python_invalid,
                not yaml_invalid,
            )
        )
    if decision.lifecycle is not None and not yaml_invalid:
        if decision.state != snapshot.yaml_state:
            out.append(
                Divergence("D1", "state", decision.state, snapshot.yaml_state)
            )
        if (
            snapshot.yaml_token_state != "INVALID"
            and decision.token_state != snapshot.yaml_token_state
        ):
            out.append(
                Divergence(
                    "D2", "token_state", decision.token_state, snapshot.yaml_token_state
                )
            )

    if decision.due != snapshot.yaml_due:
        out.append(Divergence("D4", "due", decision.due, snapshot.yaml_due))

    if decision.abort is not None and snapshot.yaml_abort_state in logic.ABORT_STATES:
        if decision.abort.request_state != snapshot.yaml_abort_state:
            out.append(
                Divergence(
                    "D5",
                    "abort_state",
                    decision.abort.request_state,
                    snapshot.yaml_abort_state,
                )
            )
        elif (
            snapshot.yaml_abort_priority >= 0
            and decision.abort.priority != snapshot.yaml_abort_priority
        ):
            out.append(
                Divergence(
                    "D5",
                    "abort_priority",
                    decision.abort.priority,
                    snapshot.yaml_abort_priority,
                )
            )

    if (
        snapshot.yaml_slow_charge is not None
        and abs(decision.slow_charge_percent - snapshot.yaml_slow_charge) > 0.1 + 1e-9
    ):
        out.append(
            Divergence(
                "D6",
                "slow_charge_percent",
                decision.slow_charge_percent,
                snapshot.yaml_slow_charge,
            )
        )

    for code, field, expected, actual in (
        ("D3", "apply_authorized", decision.apply_authorized, snapshot.yaml_apply_authorized),
        ("D3", "restore_authorized", decision.restore_authorized, snapshot.yaml_restore_authorized),
        ("D3", "steady_allowed", decision.steady_allowed, snapshot.yaml_steady_allowed),
    ):
        if actual is not None and bool(expected) != bool(actual):
            out.append(Divergence(code, field, bool(expected), bool(actual)))

    return decision, tuple(out)


def trace_entry(
    snapshot: ShadowSnapshot,
    decision: ShadowDecision,
    divergences: tuple[Divergence, ...],
) -> dict[str, Any]:
    """Kompaktowy wpis do pierścieniowego trace w `Store` (krok 2c)."""
    return {
        "at": snapshot.now.isoformat(),
        "yaml_state": snapshot.yaml_state,
        "shadow_state": decision.state,
        "yaml_token_state": snapshot.yaml_token_state,
        "shadow_token_state": decision.token_state,
        "due": snapshot.yaml_due,
        "shadow_due": decision.due,
        "divergences": [
            {
                "code": item.code,
                "field": item.field,
                "severity": item.severity,
                "expected": item.expected,
                "actual": item.actual,
            }
            for item in divergences
        ],
    }
