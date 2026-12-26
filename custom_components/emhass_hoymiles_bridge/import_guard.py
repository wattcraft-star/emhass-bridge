"""Czysta logika ImportGuard (bez Home Assistant).

Kopiowane/zainspirowane projektem jannowakk/ha-smart-storage-ems (licencja AGPL-3.0).
Pilnuje poboru z sieci: po utrzymanym przekroczeniu progu aktywuje jeden
epizod „przyciszenia planu", a potem wraca do normy po stabilnej nadwyżce PV,
niskim imporcie albo maksymalnym czasie trwania.
"""
from __future__ import annotations

from dataclasses import dataclass

ACTION_NONE = "none"
ACTION_TRIGGER = "trigger"
ACTION_RESTORE = "restore"
ACTION_HOLD = "hold"


@dataclass(frozen=True)
class ImportGuardConfig:
    """Parametry guardu (W, sekundy)."""

    threshold_w: float
    duration_s: float = 15.0
    recovery_ratio: float = 0.7
    recovery_s: float = 60.0
    pv_min_surplus_w: float = 500.0
    pv_stable_s: float = 180.0
    max_override_s: float = 1800.0
    cooldown_s: float = 300.0
    sensor_timeout_s: float = 300.0


@dataclass(frozen=True)
class ImportGuardSample:
    """Jeden odczyt do oceny."""

    import_w: float | None = None
    pv_w: float = 0.0
    load_w: float = 0.0
    enabled: bool = True
    offgrid: bool = False


@dataclass(frozen=True)
class ImportGuardState:
    """Stan między ocenami."""

    breach_since: float | None = None
    active: bool = False
    since: float | None = None
    last_trigger: float | None = None
    pv_surplus_since: float | None = None
    low_import_since: float | None = None
    last_seen: float | None = None
    last_action: str = ACTION_NONE
    last_reason: str = "idle"
    last_restore: str | None = None
    trigger_count: int = 0


@dataclass(frozen=True)
class ImportGuardDecision:
    """Wynik oceny: akcja, powód i nowy stan."""

    action: str
    reason: str
    state: ImportGuardState

    @property
    def active(self) -> bool:
        return self.state.active


def _num(value: object, default: float | None = None) -> float | None:
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return default


def _restore(state: ImportGuardState, reason: str) -> ImportGuardDecision:
    return ImportGuardDecision(
        ACTION_RESTORE,
        reason,
        ImportGuardState(
            active=False,
            last_trigger=state.last_trigger,
            last_seen=state.last_seen,
            last_action=ACTION_RESTORE,
            last_reason=reason,
            last_restore=reason,
            trigger_count=state.trigger_count,
        ),
    )


def evaluate(
    state: ImportGuardState,
    sample: ImportGuardSample,
    now: float,
    config: ImportGuardConfig,
) -> ImportGuardDecision:
    """Jedna ocena stanu guardu."""
    if not sample.enabled or sample.offgrid:
        reason = "disabled" if not sample.enabled else "offgrid"
        return ImportGuardDecision(
            ACTION_NONE,
            reason,
            ImportGuardState(
                last_trigger=state.last_trigger,
                last_seen=state.last_seen,
                last_action=ACTION_NONE,
                last_reason=reason,
                last_restore=state.last_restore,
                trigger_count=state.trigger_count,
            ),
        )

    import_w = _num(sample.import_w)
    if import_w is None:
        timed_out = (
            state.last_seen is not None
            and (now - state.last_seen) >= config.sensor_timeout_s
        )
        if state.active and timed_out and state.since is not None:
            if (now - state.since) >= config.max_override_s:
                return _restore(state, "max_duration")
        return ImportGuardDecision(
            ACTION_HOLD,
            "no_data",
            ImportGuardState(**{**state.__dict__, "last_action": ACTION_HOLD, "last_reason": "no_data"}),
        )

    seen = ImportGuardState(**{**state.__dict__, "last_seen": now})

    if not seen.active:
        if import_w < config.threshold_w:
            return ImportGuardDecision(
                ACTION_NONE,
                "below_threshold",
                ImportGuardState(
                    **{
                        **seen.__dict__,
                        "breach_since": None,
                        "last_action": ACTION_NONE,
                        "last_reason": "below_threshold",
                    }
                ),
            )
        breach_since = seen.breach_since if seen.breach_since is not None else now
        if (now - breach_since) < config.duration_s:
            return ImportGuardDecision(
                ACTION_HOLD,
                "breach_pending",
                ImportGuardState(
                    **{
                        **seen.__dict__,
                        "breach_since": breach_since,
                        "last_action": ACTION_HOLD,
                        "last_reason": "breach_pending",
                    }
                ),
            )
        return ImportGuardDecision(
            ACTION_TRIGGER,
            "threshold_exceeded",
            ImportGuardState(
                active=True,
                since=now,
                last_trigger=now,
                last_seen=now,
                last_action=ACTION_TRIGGER,
                last_reason="threshold_exceeded",
                trigger_count=seen.trigger_count + 1,
            ),
        )

    # Aktywny epizod: najpierw cooldown, potem ścieżki wyjścia.
    reference = seen.last_trigger if seen.last_trigger is not None else seen.since
    if reference is not None and (now - reference) < config.cooldown_s:
        return ImportGuardDecision(
            ACTION_HOLD,
            "cooldown",
            ImportGuardState(
                **{
                    **seen.__dict__,
                    "pv_surplus_since": None,
                    "low_import_since": None,
                    "last_action": ACTION_HOLD,
                    "last_reason": "cooldown",
                }
            ),
        )

    surplus = _num(sample.pv_w, 0.0) - _num(sample.load_w, 0.0)
    pv_since = seen.pv_surplus_since
    if surplus >= config.pv_min_surplus_w:
        pv_since = pv_since if pv_since is not None else now
        if (now - pv_since) >= config.pv_stable_s:
            return _restore(seen, "pv_surplus")
    else:
        pv_since = None

    recovery_w = config.threshold_w * config.recovery_ratio
    low_since = seen.low_import_since
    if import_w <= recovery_w:
        low_since = low_since if low_since is not None else now
        if (now - low_since) >= config.recovery_s:
            return _restore(seen, "import_recovered")
    else:
        low_since = None

    if seen.since is not None and (now - seen.since) >= config.max_override_s:
        return _restore(seen, "max_duration")

    return ImportGuardDecision(
        ACTION_HOLD,
        "active",
        ImportGuardState(
            **{
                **seen.__dict__,
                "pv_surplus_since": pv_since,
                "low_import_since": low_since,
                "last_action": ACTION_HOLD,
                "last_reason": "active",
            }
        ),
    )
