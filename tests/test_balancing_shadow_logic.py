#!/usr/bin/env python3
"""Wektory offline Fazy 2a/2b: cień decyzji balansowania.

Uruchomienie:  python3 tests/test_balancing_shadow_logic.py

Zakres: zgodność decyzji Pythona z migawką YAML-a, wykrywanie różnic
D1–D6/D8, tolerancje liczbowe i zapis trace.
"""
from __future__ import annotations

import importlib.util
import pathlib
import sys
from datetime import datetime

sys.dont_write_bytecode = True

_HERE = pathlib.Path(__file__).resolve().parent
_ROOT = _HERE.parent / "custom_components" / "emhass_hoymiles_bridge"


def _load(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, _ROOT / filename)
    assert spec is not None and spec.loader is not None, filename
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


bal = _load("balancing_logic", "balancing_logic.py")
sh = _load("balancing_shadow", "balancing_shadow.py")

PASSED = 0


def check(label: str, condition: bool) -> None:
    global PASSED
    if not condition:
        raise AssertionError(f"FAIL: {label}")
    PASSED += 1
    print(f"OK  {label}")


def codes(divergences) -> list[str]:
    return [item.code for item in divergences]


IDLE = "b2|idle|IDLE|none|0|0|none|unknown|0.0|0.0|0|0|0|0|none|0|0|NONE"
HOLDING = (
    "b2|c5|HOLDING|balancing|5|1|c5|self_use|50.0|80.0|11|12|1733500000000|1|none|1|0|NONE"
)
APPLYING = (
    "b2|c5|APPLYING|balancing|5|1|c5|self_use|50.0|80.0|11|12|1733500000000|1|none|1|401|NONE"
)
ABORT_PENDING = "a1|c5|3|90|bms_fault|PENDING|1733500000000"

NOW = datetime(2026, 12, 8, 12, 0)


def snap(**kwargs) -> object:
    data = dict(now=NOW)
    data.update(kwargs)
    return sh.ShadowSnapshot(**data)


# ------------------------------------------------------------ pełna zgodność
_, diffs = sh.compare(snap(raw_lifecycle=IDLE, yaml_state="IDLE", yaml_token_state="IDLE"))
check("IDLE: brak różnic", diffs == ())

# ------------------------------------------------------------ D8: ważność
_, diffs = sh.compare(snap(raw_lifecycle="", yaml_state="IDLE"))
check("D8: ważny w YAML, nieprawidłowy w Pythonie", codes(diffs) == ["D8"])
_, diffs = sh.compare(snap(raw_lifecycle="", yaml_state="INVALID"))
check("D8: oba nieprawidłowe → brak różnicy", diffs == ())
_, diffs = sh.compare(snap(raw_lifecycle=IDLE, yaml_state="INVALID"))
check("D8: ważny w Pythonie, nieprawidłowy w YAML", codes(diffs) == ["D8"])

# ------------------------------------------------------------ D1/D2: stan
_, diffs = sh.compare(snap(raw_lifecycle=IDLE, yaml_state="HOLDING", yaml_token_state="IDLE"))
check("D1: inna faza", codes(diffs) == ["D1"])
_, diffs = sh.compare(
    snap(raw_lifecycle=APPLYING, yaml_state="APPLYING", yaml_token_state="SLOW")
)
check("D2: inny token warunkowy", codes(diffs) == ["D2"])
_, diffs = sh.compare(
    snap(raw_lifecycle=APPLYING, yaml_state="APPLYING", yaml_token_state="HOLDING")
)
check("D2: token zgodny → brak różnicy", diffs == ())

# ------------------------------------------------------------ D4: due
_, diffs = sh.compare(
    snap(
        raw_lifecycle=IDLE,
        yaml_state="IDLE",
        yaml_token_state="IDLE",
        last_completed=datetime(2026, 12, 1),
        interval_days=30,
        enabled=True,
        active=False,
        now=datetime(2026, 12, 31),
        yaml_due=False,
    )
)
check("D4: Python due, YAML nie", codes(diffs) == ["D4"])
_, diffs = sh.compare(
    snap(
        raw_lifecycle=IDLE,
        yaml_state="IDLE",
        yaml_token_state="IDLE",
        last_completed=datetime(2026, 12, 1),
        interval_days=30,
        enabled=True,
        active=False,
        now=datetime(2026, 12, 31),
        yaml_due=True,
    )
)
check("D4: due zgodne → brak różnicy", diffs == ())

# ------------------------------------------------------------ D5: abort
_, diffs = sh.compare(
    snap(
        raw_lifecycle=IDLE,
        yaml_state="IDLE",
        yaml_token_state="IDLE",
        raw_abort=ABORT_PENDING,
        yaml_abort_state="PENDING",
        yaml_abort_priority=90,
    )
)
check("D5: abort zgodny → brak różnicy", diffs == ())
_, diffs = sh.compare(
    snap(
        raw_lifecycle=IDLE,
        yaml_state="IDLE",
        yaml_token_state="IDLE",
        raw_abort=ABORT_PENDING,
        yaml_abort_state="PENDING",
        yaml_abort_priority=80,
    )
)
check("D5: inny priorytet abortu", codes(diffs) == ["D5"])

# ------------------------------------------------------------ D6: limit 4304
_, diffs = sh.compare(
    snap(
        raw_lifecycle=IDLE,
        yaml_state="IDLE",
        yaml_token_state="IDLE",
        rated_label="10 kW",
        machines=2,
        bms_safe_self_use=100,
        bms_safe_grid_charge=100,
        yaml_slow_charge=2.05,
    )
)
check("D6: różnica 0,05 pp w tolerancji", diffs == ())
_, diffs = sh.compare(
    snap(
        raw_lifecycle=IDLE,
        yaml_state="IDLE",
        yaml_token_state="IDLE",
        rated_label="10 kW",
        machines=2,
        bms_safe_self_use=100,
        bms_safe_grid_charge=100,
        yaml_slow_charge=2.2,
    )
)
check("D6: różnica 0,2 pp → wykryta", codes(diffs) == ["D6"])

# ------------------------------------------------------------ D3: bramki
STEADY = dict(
    raw_lifecycle=HOLDING,
    yaml_state="HOLDING",
    yaml_token_state="HOLDING",
    active=True,
    enabled=True,
    owner_code="balancing",
    control_data_ready=True,
    hardware_mode="self_use",
    sun_above_horizon=True,
    expected_owner_generation=5,
)
_decision, diffs = sh.compare(snap(**STEADY))
check("steady: zgodny → brak różnicy", diffs == ())
check("steady: bramka policzona jako dozwolona", _decision.steady_allowed is True)
_decision, diffs = sh.compare(snap(**{**STEADY, "yaml_steady_allowed": False}))
check("D3: YAML blokuje, Python pozwala", codes(diffs) == ["D3"])

# ------------------------------------------------------------ next_run/trace
_decision = sh.evaluate(snap(raw_lifecycle=IDLE))
check("next_run: brak daty → unknown", _decision.next_run == "unknown")
_decision = sh.evaluate(
    snap(
        raw_lifecycle=IDLE,
        last_completed=datetime(2026, 12, 1),
        now=datetime(2026, 12, 2),
        enabled=True,
    )
)
check("next_run: zaplanowany", _decision.next_run == "scheduled")

_decision, diffs = sh.compare(snap(raw_lifecycle=IDLE, yaml_state="IDLE", yaml_token_state="IDLE"))
_entry = sh.trace_entry(snap(raw_lifecycle=IDLE), _decision, diffs)
check(
    "trace: kompaktowy wpis",
    _entry["shadow_state"] == "IDLE" and _entry["divergences"] == [],
)

print(f"\nPASSED {PASSED} assertions")
