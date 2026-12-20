#!/usr/bin/env python3
"""Wektory offline — harmonogram MPC w mostie (15 / 30 min)."""
from __future__ import annotations

import importlib.util
import pathlib
import sys

sys.dont_write_bytecode = True

_HERE = pathlib.Path(__file__).resolve().parent
_ROOT = _HERE.parent / "custom_components" / "emhass_hoymiles_bridge"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, _ROOT / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


c = _load("const")


def test_minutes_30() -> None:
    assert c.mpc_minutes(30) == (0, 30)


def test_minutes_15() -> None:
    assert c.mpc_minutes(15) == (0, 15, 30, 45)


def test_watchdog_thresholds() -> None:
    assert c.mpc_watchdog_min(15) == 20
    assert c.mpc_watchdog_min(30) == 35
    assert c.mpc_watchdog_min(99) == 35


def test_prediction_steps() -> None:
    assert c.prediction_steps(51, 30) == 102
    assert c.prediction_steps(51, 15) == 204
    assert c.prediction_steps(27, 30) == 54
    assert c.prediction_steps(75, 15) == 300


def test_lead_is_two_minutes() -> None:
    assert c.MPC_LEAD_MIN == 0
    assert c.MPC_START_SECOND == 5
    assert c.PLAN_QUIET_WINDOW_S == 60
    assert c.MPC_RESTORE_DELAY_S == 180


def test_rerun_decision() -> None:
    assert c.mpc_rerun_decision(False, False) == (True, False)
    assert c.mpc_rerun_decision(False, True) == (True, False)
    assert c.mpc_rerun_decision(True, False) == (False, True)
    assert c.mpc_rerun_decision(True, True) == (False, True)
    # Watchdog nie dokłada kolejnego rerunu.
    assert c.mpc_rerun_decision(True, False, queue=False) == (False, False)
    assert c.mpc_rerun_decision(True, True, queue=False) == (False, True)


if __name__ == "__main__":
    cases = [
        value
        for name, value in sorted(globals().items())
        if name.startswith("test_") and callable(value)
    ]
    for case in cases:
        case()
    print(f"OK: {len(cases)} przypadków")
