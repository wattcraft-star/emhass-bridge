#!/usr/bin/env python3
"""Wektory offline: czysta logika ImportGuard (bez HA).

Uruchomienie:  python3 tests/test_import_guard_logic.py
"""
from __future__ import annotations

import importlib.util
import pathlib
import sys

sys.dont_write_bytecode = True

_HERE = pathlib.Path(__file__).resolve().parent
_PATH = (
    _HERE.parent / "custom_components" / "emhass_hoymiles_bridge" / "import_guard.py"
)
_spec = importlib.util.spec_from_file_location("bridge_import_guard", _PATH)
assert _spec is not None and _spec.loader is not None, _PATH
ig = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = ig
_spec.loader.exec_module(ig)

PASSED = 0


def check(label: str, condition: bool) -> None:
    global PASSED
    if not condition:
        raise AssertionError(f"FAIL: {label}")
    PASSED += 1
    print(f"OK  {label}")


CFG = ig.ImportGuardConfig(threshold_w=10000)
EMPTY = ig.ImportGuardState()


def sample(import_w=9000, **kwargs):
    return ig.ImportGuardSample(import_w=import_w, **kwargs)


check(
    "wyłączony → brak akcji",
    ig.evaluate(EMPTY, sample(enabled=False), 0.0, CFG).action == ig.ACTION_NONE,
)
check(
    "off-grid → brak akcji",
    ig.evaluate(EMPTY, sample(offgrid=True), 0.0, CFG).action == ig.ACTION_NONE,
)
check(
    "poniżej progu → brak akcji",
    ig.evaluate(EMPTY, sample(5000), 0.0, CFG).action == ig.ACTION_NONE,
)

state = ig.evaluate(EMPTY, sample(11000), 0.0, CFG).state
decision = ig.evaluate(state, sample(11000), 10.0, CFG)
check("przekroczenie < duration → hold", decision.action == ig.ACTION_HOLD)
decision = ig.evaluate(decision.state, sample(11000), 15.0, CFG)
check("przekroczenie ≥ duration → trigger", decision.action == ig.ACTION_TRIGGER)
check("epizod aktywny", decision.state.active is True)

decision = ig.evaluate(decision.state, sample(11000), 30.0, CFG)
check("w trakcie epizodu brak drugiego triggera", decision.action == ig.ACTION_HOLD)
check("cooldown blokuje wyjście", decision.reason == "cooldown")

state = ig.ImportGuardState(
    active=True, since=15.0, last_trigger=15.0, last_seen=15.0
)
state = ig.evaluate(state, sample(11000, pv_w=3000, load_w=1000), 400.0, CFG).state
decision = ig.evaluate(state, sample(11000, pv_w=3000, load_w=1000), 580.0, CFG)
check("stabilna nadwyżka PV → restore", decision.action == ig.ACTION_RESTORE)
check("powód: pv_surplus", decision.reason == "pv_surplus")

state = ig.ImportGuardState(
    active=True, since=15.0, last_trigger=15.0, last_seen=15.0
)
state = ig.evaluate(state, sample(6000), 400.0, CFG).state
decision = ig.evaluate(state, sample(6000), 460.0, CFG)
check("niski import → restore", decision.action == ig.ACTION_RESTORE)
check("powód: import_recovered", decision.reason == "import_recovered")

state = ig.ImportGuardState(
    active=True, since=15.0, last_trigger=15.0, last_seen=15.0
)
decision = ig.evaluate(state, sample(11000), 1815.0, CFG)
check("maksymalny czas → restore", decision.reason == "max_duration")

state = ig.ImportGuardState(
    active=True, since=15.0, last_trigger=15.0, last_seen=400.0
)
decision = ig.evaluate(state, ig.ImportGuardSample(import_w=None), 700.0, CFG)
check("brak danych → hold", decision.action == ig.ACTION_HOLD)
decision = ig.evaluate(decision.state, ig.ImportGuardSample(import_w=None), 1815.0, CFG)
check("brak danych do max → restore", decision.reason == "max_duration")

print(f"\nPASSED {PASSED} assertions")
