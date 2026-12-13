#!/usr/bin/env python3
"""Wektory offline Fazy 1: czysta logika balansowania magazynu.

Uruchomienie:  python3 tests/test_balancing_logic.py

Zakres: parsery rekordów b2/t1/a1, priorytety przerwań, bramki uprawnień,
harmonogram cyklu, limity ładowania 4304 i progi hold/soft-gap.
"""
from __future__ import annotations

import importlib.util
import pathlib
import sys
from datetime import datetime

sys.dont_write_bytecode = True  # testy nie zostawiają __pycache__ w drzewie

_HERE = pathlib.Path(__file__).resolve().parent
_LOGIC_PATH = (
    _HERE.parent
    / "custom_components"
    / "emhass_hoymiles_bridge"
    / "balancing_logic.py"
)

_spec = importlib.util.spec_from_file_location("bridge_balancing_logic", _LOGIC_PATH)
assert _spec is not None and _spec.loader is not None, _LOGIC_PATH
bal = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = bal
_spec.loader.exec_module(bal)

PASSED = 0


def check(label: str, condition: bool) -> None:
    """Jedna asercja wektora z etykietą."""
    global PASSED
    if not condition:
        raise AssertionError(f"FAIL: {label}")
    PASSED += 1
    print(f"OK  {label}")


# ------------------------------------------------------------------ rekordy
IDLE = "b2|idle|IDLE|none|0|0|none|unknown|0.0|0.0|0|0|0|0|none|0|0|NONE"
HOLDING = (
    "b2|c5|HOLDING|balancing|5|1|c5|self_use|50.0|80.0|11|12|1733500000000|1|none|1|0|NONE"
)
APPLYING = (
    "b2|c5|APPLYING|balancing|5|1|c5|self_use|50.0|80.0|11|12|1733500000000|1|none|1|401|NONE"
)
CURRENT_CTX = bal.LifecycleContext(
    active=True,
    enabled=True,
    owner_code="balancing",
    control_conflict=False,
    control_data_ready=True,
    hardware_mode="self_use",
    sun_above_horizon=True,
    timing_state="HOLDING",
    timing_cycle_id="c5",
    abort_state="NONE",
    abort_cycle_id="invalid",
)

tx = bal.parse_lifecycle(IDLE)
check("b2 IDLE: rekord poprawny", tx is not None and tx.state == "IDLE")
check("b2 IDLE: brak migawki", tx.snapshot_valid is False and tx.owner == "none")

tx = bal.parse_lifecycle(HOLDING)
check("b2 HOLDING: rekord poprawny", tx is not None and tx.state == "HOLDING")
check(
    "b2 HOLDING: migawka i właściciel",
    tx.snapshot_valid and tx.owner == "balancing" and tx.snapshot_4304 == 80.0,
)

tx = bal.parse_lifecycle(APPLYING, CURRENT_CTX)
check("b2 token 401: bieżący commit → HOLDING", tx is not None and tx.state == "HOLDING")
check("b2 token 401: surowy stan APPLYING", tx.record_state == "APPLYING")

ctx_sun_down = bal.LifecycleContext(**{**CURRENT_CTX.__dict__, "sun_above_horizon": False})
tx = bal.parse_lifecycle(APPLYING, ctx_sun_down)
check("b2 token 401: słońce po zachodzie → APPLYING", tx is not None and tx.state == "APPLYING")

ctx_abort = bal.LifecycleContext(**{**CURRENT_CTX.__dict__, "abort_state": "PENDING", "abort_cycle_id": "c5"})
tx = bal.parse_lifecycle(APPLYING, ctx_abort)
check("b2 token 401: oczekujące przerwanie → APPLYING", tx is not None and tx.state == "APPLYING")

ctx_gap = bal.LifecycleContext(**{**CURRENT_CTX.__dict__, "timing_state": "GAP"})
tx = bal.parse_lifecycle(APPLYING, ctx_gap)
check("b2 token 401: niezgodny timing → APPLYING", tx is not None and tx.state == "APPLYING")

ctx_mode = bal.LifecycleContext(**{**CURRENT_CTX.__dict__, "hardware_mode": "grid_charge"})
tx = bal.parse_lifecycle(APPLYING, ctx_mode)
check("b2 token 401: inny tryb sprzętowy → APPLYING", tx is not None and tx.state == "APPLYING")

check("b2: 17 pól → INVALID", bal.parse_lifecycle("|".join(IDLE.split("|")[:-1])) is None)
check("b2: niedozwolony znak → INVALID", bal.parse_lifecycle(IDLE + "!") is None)
check(
    "b2: cena bez kanonicznego zapisu → INVALID",
    bal.parse_lifecycle(HOLDING.replace("|50.0|", "|50|")) is None,
)
check(
    "b2: migawka z obcego cyklu → INVALID",
    bal.parse_lifecycle(HOLDING.replace("|1|c5|", "|1|c4|")) is None,
)
check(
    "b2: właściciel w IDLE → INVALID",
    bal.parse_lifecycle(IDLE.replace("|IDLE|none|", "|IDLE|balancing|")) is None,
)

# ------------------------------------------------------------------ timing
check(
    "t1 NONE: poprawny",
    bal.parse_timing("t1|c5|0|0|0|0|0|NONE") is not None,
)
timing_gap = bal.parse_timing("t1|c5|1|1733500000000|1733500060000|0|0|GAP")
check("t1 GAP: poprawny", timing_gap is not None and timing_gap.gap_generation == 1)
timing_hold = bal.parse_timing("t1|c5|0|0|0|2|1733500000000|HOLDING")
check("t1 HOLDING: poprawny", timing_hold is not None and timing_hold.hold_generation == 2)
check(
    "t1 GAP: termin != start + 60 s → INVALID",
    bal.parse_timing("t1|c5|1|1733500000000|1733500030000|0|0|GAP") is None,
)
check("t1: zły prefiks → INVALID", bal.parse_timing("t2|c5|0|0|0|0|0|NONE") is None)

# ------------------------------------------------------------------ abort
abort_none = bal.parse_abort("a1|idle|0|0|none|NONE|0")
check("a1 NONE: poprawny", abort_none is not None and abort_none.request_state == "NONE")
abort_pending = bal.parse_abort("a1|c5|3|90|bms_fault|PENDING|1733500000000")
check(
    "a1 PENDING: poprawny",
    abort_pending is not None and abort_pending.priority == 90,
)
check(
    "a1 PENDING bez powodu → INVALID",
    bal.parse_abort("a1|c5|3|90|none|PENDING|1733500000000") is None,
)

# --------------------------------------------------------------- priorytety
check("priorytet off_grid = 100", bal.abort_priority("off_grid") == 100)
check("priorytet restore_ack_failed = 85", bal.abort_priority("restore_ack_failed") == 85)
check("priorytet completed = 10", bal.abort_priority("completed") == 10)
check("priorytet nieznany = -1", bal.abort_priority("nie_ma_takiego") == -1)
check(
    "przerwanie: równy priorytet nie zastępuje",
    bal.abort_should_replace("bms_fault", "c5", "PENDING", "c5", 90) is False,
)
check(
    "przerwanie: wyższy priorytet zastępuje",
    bal.abort_should_replace("off_grid", "c5", "PENDING", "c5", 90) is True,
)
check(
    "przerwanie: inny cykl zastępuje",
    bal.abort_should_replace("bms_fault", "c6", "PENDING", "c5", 90) is True,
)
check(
    "przerwanie dozwolone w cyklu bieżącym",
    bal.abort_allowed("bms_fault", "c5", "HOLDING", "c5") is True,
)
check(
    "przerwanie odrzucone w TERMINAL",
    bal.abort_allowed("bms_fault", "c5", "TERMINAL", "c5") is False,
)

# ------------------------------------------------------------------ bramki
START = dict(
    entry_state="IDLE",
    sequence=4,
    cooldown_epoch_ms=0,
    now_epoch_ms=1000,
    active=False,
    enabled=True,
    due=True,
    control_data_ready=True,
    sun_above_horizon=True,
    control_conflict=False,
    write_active=False,
)
check("start: komplet warunków", bal.start_allowed(**START) is True)
check("start: cooldown w przyszłości", bal.start_allowed(**{**START, "cooldown_epoch_ms": 2000}) is False)
check("start: konflikt własności", bal.start_allowed(**{**START, "control_conflict": True}) is False)
check("start: po zachodzie", bal.start_allowed(**{**START, "sun_above_horizon": False}) is False)
check("start: sekwencja zajęta", bal.start_allowed(**{**START, "sequence": bal.MAX_CYCLE}) is False)

APPLY = dict(
    transaction_state="HOLDING",
    cycle_id="c5",
    snapshot_valid=True,
    snapshot_cycle_id="c5",
    owner="balancing",
    owner_code="balancing",
    active=True,
    enabled=True,
    control_conflict=False,
    control_data_ready=True,
    abort_state="NONE",
    abort_cycle_id="invalid",
)
check("apply: komplet warunków", bal.apply_authorized(**APPLY) is True)
check(
    "apply: oczekujące przerwanie blokuje",
    bal.apply_authorized(**{**APPLY, "abort_state": "PENDING", "abort_cycle_id": "c5"}) is False,
)
check(
    "apply: migawka z innego cyklu",
    bal.apply_authorized(**{**APPLY, "snapshot_cycle_id": "c4"}) is False,
)

RESTORE = dict(
    transaction_state="RESTORING",
    cycle_id="c5",
    snapshot_valid=True,
    snapshot_cycle_id="c5",
    owner="balancing",
    owner_code="balancing",
    active=True,
    write_active=False,
    hardware_mode="self_use",
)
check("restore: komplet warunków", bal.restore_authorized(**RESTORE) is True)
check("restore: trwa inny zapis", bal.restore_authorized(**{**RESTORE, "write_active": True}) is False)
check("restore: off-grid", bal.restore_authorized(**{**RESTORE, "hardware_mode": "off_grid"}) is False)

STEADY = dict(
    transaction_state="HOLDING",
    cycle_id="c5",
    owner="balancing",
    owner_generation=5,
    expected_owner_generation=5,
    active=True,
    enabled=True,
    owner_code="balancing",
    hardware_mode="self_use",
    sun_above_horizon=True,
    abort_state="NONE",
    abort_cycle_id="invalid",
)
check("steady: komplet warunków", bal.steady_commit_allowed(**STEADY) is True)
check(
    "steady: zły tryb dla dnia",
    bal.steady_commit_allowed(**{**STEADY, "hardware_mode": "grid_charge"}) is False,
)
check(
    "steady: przerwanie blokuje",
    bal.steady_commit_allowed(**{**STEADY, "abort_state": "PENDING", "abort_cycle_id": "c5"}) is False,
)
check(
    "steady: niezgodna generacja właściciela",
    bal.steady_commit_allowed(**{**STEADY, "owner_generation": 4}) is False,
)
check(
    "steady: tryb nocny to grid_charge",
    bal.steady_commit_required_mode(False) == "grid_charge",
)

# ------------------------------------------------------------- harmonogram
LAST = datetime(2026, 12, 1, 15, 0)
check("due: termin = północ dnia ostatniego cyklu + 30 dni", bal.due_at(LAST, 30) == datetime(2026, 12, 31, 0, 0))
check(
    "due: 1 min przed terminem → nie",
    bal.balancing_due(LAST, 30, enabled=True, active=False, now=datetime(2026, 12, 30, 23, 59)) is False,
)
check(
    "due: dokładnie o terminie → tak",
    bal.balancing_due(LAST, 30, enabled=True, active=False, now=datetime(2026, 12, 31, 0, 0)) is True,
)
check(
    "due: aktywny cykl → nie",
    bal.balancing_due(LAST, 30, enabled=True, active=True, now=datetime(2027, 1, 1)) is False,
)
check("due: brak daty → nie", bal.balancing_due(None, 30, enabled=True, active=False, now=datetime(2027, 1, 1)) is False)

NOW = datetime(2026, 12, 31, 9, 0)
check(
    "next_run: wyłączone pierwszy raz",
    bal.next_run_code(datetime(2020, 1, 1), 30, enabled=False, active=False, sun_below_horizon=False, next_rising=None, now=NOW) == "disabled_first",
)
check(
    "next_run: wyłączone po cyklu",
    bal.next_run_code(LAST, 30, enabled=False, active=False, sun_below_horizon=False, next_rising=None, now=NOW) == "disabled",
)
check(
    "next_run: cykl w toku",
    bal.next_run_code(LAST, 30, enabled=True, active=True, sun_below_horizon=False, next_rising=None, now=NOW) == "running",
)
check(
    "next_run: przedwcześnie po zachodzie",
    bal.next_run_code(LAST, 30, enabled=True, active=False, sun_below_horizon=True, next_rising=datetime(2027, 1, 1, 7, 40), now=NOW) == "after_sunrise",
)
check(
    "next_run: gotowy",
    bal.next_run_code(LAST, 30, enabled=True, active=False, sun_below_horizon=False, next_rising=None, now=NOW) == "ready",
)
check(
    "next_run: zaplanowany",
    bal.next_run_code(LAST, 30, enabled=True, active=False, sun_below_horizon=False, next_rising=None, now=datetime(2026, 12, 2)) == "scheduled",
)
check("cykl: następny numer", bal.next_cycle_sequence(4) == 5)
check("cykl: górny limit", bal.next_cycle_sequence(bal.MAX_CYCLE) is None)
check("cykl: ujemny licznik", bal.next_cycle_sequence(-1) is None)
check("cykl: brak licznika", bal.next_cycle_sequence(None) is None)

# ---------------------------------------------------------- limity ładowania
check("moc systemu: 10 kW × 2", bal.system_power_kw("10 kW", 2) == 20.0)
check("moc systemu: nieznana etykieta", bal.system_power_kw("nonsense", 2) == 0.0)
check("moc BMS: 10 A × 500 V", bal.bms_power_kw(10, 500) == 5.0)
check(
    "bezpieczny limit: self-use",
    bal.bms_safe_charge_percent("10 kW", 2, 1, 10, 500, "self_use") == 25.0,
)
check(
    "bezpieczny limit: grid_charge z LOAD",
    bal.bms_safe_charge_percent("10 kW", 2, 1, 10, 500, "grid_charge") == 30.0,
)
check(
    "bezpieczny limit: dane topologii OK",
    bal.bms_safe_charge_available("10 kW", 2, 10, 500, 1, 1, 2) is True,
)
check(
    "bezpieczny limit: zła topologia",
    bal.bms_safe_charge_available("10 kW", 2, 10, 500, 1, 0, 2) is False,
)
check(
    "wolne ładowanie: self-use 0,4 kW",
    bal.slow_charge_percent("10 kW", 2, 1, 0.4, 5, 5, "self_use") == 2.0,
)
check(
    "wolne ładowanie: grid_charge dodaje LOAD i tnie do BMS",
    bal.slow_charge_percent("10 kW", 2, 1, 0.4, 5, 5, "grid_charge") == 5.0,
)
check(
    "wolne ładowanie: zaokrąglenie w dół do 0,1",
    bal.slow_charge_percent("10 kW", 2, 0, 0.41, 100, 100, "self_use") == 2.0,
)
check(
    "wolne ładowanie: zerowy cel → 0",
    bal.slow_charge_percent("10 kW", 2, 1, 0, 100, 100, "self_use") == 0.0,
)

# ------------------------------------------------------------- hold / gap
check("gap: termin = start + 60 s", bal.gap_deadline_ms(1000) == 61000)
check("gap: pozostało 60 s", bal.remaining_seconds(61000, 1000) == 60.0)
check("gap: po terminie → 0", bal.remaining_seconds(1000, 61000) == 0.0)
check("hold: kanoniczny cykl", bal.hold_cycle_valid("c5") is True)
check("hold: sam numer to nie cykl", bal.hold_cycle_valid("5") is False)
check("hold: c0 nieprawidłowy", bal.hold_cycle_valid("c0") is False)
check("hold: SOC 99,9% wystarcza", bal.hold_soc_ok(99.9) is True)
check("hold: SOC 99,8% nie wystarcza", bal.hold_soc_ok(99.8) is False)

print(f"\nPASSED {PASSED} assertions")
