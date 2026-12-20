"""Czysta logika wykrywania pracy wyspowej / zaniku sieci (bez HA).

Łączy niezależne sygnały:
- opcjonalny zewnętrzny ``binary_sensor_offgrid`` (z opcją odwrócenia),
- work status falownika „Praca wyspowa",
- DSP safety fault „Zanik sieci",
- wszystkie trzy napięcia fazowe poniżej progu,
- tryb sprzętowy EMS ``off_grid``.

Ustawienie jest natychmiastowe, a wyczyszczenie dopiero po ``clear_after_s``
sekundach bez żadnego sygnału (histereza przeciw trzepotaniu).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Sequence

GRID_LOSS_VOLTAGE_THRESHOLD_V = 50.0


def import_power_w(grid_power_w: Any) -> float | None:
    """Moc pobierana z sieci [W], dodatnia przy imporcie.

    Firmware Hoymiles raportuje moc sieci dodatnią przy eksporcie, a ujemną
    przy imporcie (parytet ``power_balance.py``), więc odwracamy znak.
    Zwraca None przy braku danych.
    """
    value = _to_float(grid_power_w, None)
    return None if value is None else -value
GRID_LOSS_WORK_STATUS_ISLAND = "Praca wyspowa"
GRID_LOSS_DSP_FAULT_MARKER = "Zanik sieci"
OFFGRID_CLEAR_AFTER_S = 60.0

# Precedencja źródeł (pierwszy wygrywa w opisie).
SOURCE_SENSOR = "sensor"
SOURCE_ISLAND = "island"
SOURCE_FAULT = "fault"
SOURCE_VOLTAGE = "voltage"
SOURCE_MODE = "mode"
_SOURCE_ORDER = (
    SOURCE_SENSOR,
    SOURCE_ISLAND,
    SOURCE_FAULT,
    SOURCE_VOLTAGE,
    SOURCE_MODE,
)
_SEVERITY = {
    SOURCE_SENSOR: 4,
    SOURCE_ISLAND: 3,
    SOURCE_FAULT: 3,
    SOURCE_VOLTAGE: 2,
    SOURCE_MODE: 2,
}


def _norm(value: Any) -> str:
    return str(value if value is not None else "").strip()


def _is_number(value: Any) -> bool:
    try:
        float(value)
    except (TypeError, ValueError):
        return False
    return True


def _to_float(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


@dataclass(frozen=True)
class OffGridInputs:
    """Wejścia jednej oceny stanu off-grid."""

    sensor_state: Any = None
    sensor_invert: bool = False
    grid_voltages: Sequence[Any] = field(default_factory=tuple)
    work_status: Any = None
    dsp_faults: Any = None
    hardware_mode: Any = None
    voltage_threshold: float = GRID_LOSS_VOLTAGE_THRESHOLD_V


@dataclass(frozen=True)
class OffGridState:
    """Wynik oceny: czy awaria trwa, skąd i od kiedy."""

    is_offgrid: bool = False
    source: str | None = None
    since: float | None = None
    last_marker_at: float | None = None
    markers: tuple[str, ...] = ()
    severity: int = 0

    @property
    def active(self) -> bool:
        return self.is_offgrid


def sensor_offgrid(state: Any, invert: bool = False) -> bool | None:
    """Znormalizowany stan zewnętrznego sensora (None = nieznany)."""
    value = _norm(state).lower()
    if value in ("", "unknown", "unavailable", "none"):
        return None
    on = value in ("on", "true", "1")
    off = value in ("off", "false", "0")
    if not on and not off:
        return None
    return (off if invert else on)


def grid_loss_state(
    grid_voltages: Sequence[Any],
    work_status: Any,
    dsp_faults: Any,
    *,
    voltage_threshold: float = GRID_LOSS_VOLTAGE_THRESHOLD_V,
) -> str | None:
    """Marker zaniku sieci z rejestrów: island > fault > voltage."""
    status = _norm(work_status)
    if status == GRID_LOSS_WORK_STATUS_ISLAND:
        return SOURCE_ISLAND
    faults = "" if dsp_faults is None else str(dsp_faults)
    if GRID_LOSS_DSP_FAULT_MARKER in faults:
        return SOURCE_FAULT
    voltages = list(grid_voltages or [])
    if voltages and all(_is_number(v) for v in voltages):
        if all(_to_float(v, 9999.0) < voltage_threshold for v in voltages):
            return SOURCE_VOLTAGE
    return None


# Polityka akcji EPS w awarii (3a: tylko decyzja i diagnostyka, bez zapisów).
EPS_NONE = "none"
EPS_LIMIT = "limit"
EPS_FULL = "full"
EPS_POLICIES = (EPS_NONE, EPS_LIMIT, EPS_FULL)

EPS_ACTION_NONE = "none"
EPS_ACTION_LIMIT = "restore_limit"
EPS_ACTION_FULL = "restore_limit_and_self_use"

EPS_DISCHARGE_SAFE_PCT = 99.5


@dataclass(frozen=True)
class EpsInputs:
    """Wejścia decyzji o akcji EPS w trakcie awarii."""

    offgrid: bool = False
    policy: str = EPS_NONE
    hardware_mode: Any = None
    discharge_rb: Any = None
    mode_rb: Any = None
    snapshot_ok: bool = True
    already_done: bool = False


@dataclass(frozen=True)
class EpsDecision:
    """Co *wolno by zrobić* w awarii (3a nic nie zapisuje)."""

    action: str = EPS_ACTION_NONE
    reason: str = "idle"

    @property
    def wants_write(self) -> bool:
        return self.action != EPS_ACTION_NONE


def decide_eps_action(inputs: EpsInputs) -> EpsDecision:
    """Decyzja o zdjęciu limitów EMS na czas awarii.

    Konserwatywnie: tylko potwierdzony tryb ``off_grid``, poprawna migawka
    i jednorazowa akcja na epizod. Nic nie wymuszamy, tylko zdejmujemy limit.
    """
    if not inputs.offgrid:
        return EpsDecision(EPS_ACTION_NONE, "grid_present")
    if inputs.policy not in (EPS_LIMIT, EPS_FULL):
        return EpsDecision(EPS_ACTION_NONE, "policy_off")
    if inputs.already_done:
        return EpsDecision(EPS_ACTION_NONE, "already_done")
    if not inputs.snapshot_ok:
        return EpsDecision(EPS_ACTION_NONE, "snapshot_invalid")
    if _norm(inputs.hardware_mode) != "off_grid":
        return EpsDecision(EPS_ACTION_NONE, "mode_not_offgrid")

    discharge = _to_float(inputs.discharge_rb, -1.0)
    mode = _norm(inputs.mode_rb)
    limit_ok = discharge >= EPS_DISCHARGE_SAFE_PCT
    if inputs.policy == EPS_LIMIT:
        if limit_ok:
            return EpsDecision(EPS_ACTION_NONE, "limit_already_safe")
        return EpsDecision(EPS_ACTION_LIMIT, "outage_limit")
    if limit_ok and mode == "self_use":
        return EpsDecision(EPS_ACTION_NONE, "already_safe")
    if limit_ok:
        return EpsDecision(EPS_ACTION_LIMIT, "outage_mode_only")
    return EpsDecision(EPS_ACTION_FULL, "outage_limit_and_mode")


def evaluate_offgrid(
    inputs: OffGridInputs,
    *,
    now: float,
    previous: OffGridState | None = None,
    clear_after_s: float = OFFGRID_CLEAR_AFTER_S,
) -> OffGridState:
    """Policz stan off-grid z histerezą wyczyszczenia."""
    markers: list[str] = []
    if sensor_offgrid(inputs.sensor_state, inputs.sensor_invert) is True:
        markers.append(SOURCE_SENSOR)
    marker = grid_loss_state(
        inputs.grid_voltages,
        inputs.work_status,
        inputs.dsp_faults,
        voltage_threshold=inputs.voltage_threshold,
    )
    if marker:
        markers.append(marker)
    if _norm(inputs.hardware_mode) == "off_grid":
        markers.append(SOURCE_MODE)

    ordered = tuple(item for item in _SOURCE_ORDER if item in markers)
    if ordered:
        return OffGridState(
            is_offgrid=True,
            source=ordered[0],
            since=(
                previous.since
                if previous is not None and previous.is_offgrid and previous.since is not None
                else now
            ),
            last_marker_at=now,
            markers=ordered,
            severity=max(_SEVERITY.get(item, 0) for item in ordered),
        )

    if previous is not None and previous.is_offgrid:
        last = previous.last_marker_at
        if last is not None and (now - last) < clear_after_s:
            return OffGridState(
                is_offgrid=True,
                source=previous.source,
                since=previous.since,
                last_marker_at=last,
                markers=(),
                severity=previous.severity,
            )
    return OffGridState()
