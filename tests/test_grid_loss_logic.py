#!/usr/bin/env python3
"""Wektory offline: detekcja realnego zaniku sieci (bramka a:grid_loss)."""
from __future__ import annotations

import importlib.util
import pathlib
import sys

sys.dont_write_bytecode = True

_HERE = pathlib.Path(__file__).resolve().parent
_PLAN_PATH = (
    _HERE.parent / "custom_components" / "emhass_hoymiles_bridge" / "plan.py"
)

_spec = importlib.util.spec_from_file_location("bridge_plan_logic", _PLAN_PATH)
assert _spec is not None and _spec.loader is not None, _PLAN_PATH
plan = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = plan
_spec.loader.exec_module(plan)

PASS = 0


def ok(condition: bool, label: str) -> None:
    global PASS
    assert condition, label
    PASS += 1


def main() -> None:
    # napięcia wszystkich faz niskie -> voltage
    ok(
        plan.grid_loss_state([12.0, 0.0, 8.0], "Praca z siecią", "Brak błędów")
        == "voltage",
        "voltage: wszystkie fazy < progu",
    )
    # jedna faza normalna -> brak sygnału napięciowego
    ok(
        plan.grid_loss_state([230.0, 0.0, 0.0], "Praca z siecią", "Brak błędów")
        is None,
        "voltage: jedna faza normalna -> None",
    )
    # work status wyspa -> island (nawet przy normalnych napięciach)
    ok(
        plan.grid_loss_state([230.0, 230.0, 230.0], "Praca wyspowa", "Brak błędów")
        == "island",
        "island: work status wyspa",
    )
    # DSP fault marker -> fault
    ok(
        plan.grid_loss_state([230.0, 230.0, 230.0], "Praca z siecią", "Zanik sieci; Inne")
        == "fault",
        "fault: DSP bit 7",
    )
    # precedencja: island > fault
    ok(
        plan.grid_loss_state([10.0, 10.0, 10.0], "Praca wyspowa", "Zanik sieci")
        == "island",
        "precedencja: island nad fault i voltage",
    )
    # precedencja: fault > voltage
    ok(
        plan.grid_loss_state([10.0, 10.0, 10.0], "Praca z siecią", "Zanik sieci")
        == "fault",
        "precedencja: fault nad voltage",
    )
    # niedostępne napięcia -> brak sygnału voltage, ale fault/island działają
    ok(
        plan.grid_loss_state(["unknown", "unknown", "unknown"], "Praca z siecią", "Brak błędów")
        is None,
        "voltage: brak danych -> None",
    )
    ok(
        plan.grid_loss_state(["unknown", "unknown", "unknown"], "Praca z siecią", "Zanik sieci")
        == "fault",
        "fault działa mimo braku napięć",
    )
    # puste wejścia
    ok(plan.grid_loss_state([], None, None) is None, "puste -> None")
    # custom threshold
    ok(
        plan.grid_loss_state([60.0, 60.0, 60.0], "Praca z siecią", "Brak błędów", voltage_threshold=100.0)
        == "voltage",
        "custom threshold",
    )
    # None DSP
    ok(
        plan.grid_loss_state([230.0, 230.0, 230.0], "Praca z siecią", None) is None,
        "None DSP -> brak fault",
    )
    print(f"OK  ({PASS} asercji)")


if __name__ == "__main__":
    main()
