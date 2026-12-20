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

_GUARD_PATH = (
    _HERE.parent / "custom_components" / "emhass_hoymiles_bridge" / "grid_guard.py"
)
_spec_guard = importlib.util.spec_from_file_location("grid_guard", _GUARD_PATH)
assert _spec_guard is not None and _spec_guard.loader is not None, _GUARD_PATH
grid_guard = importlib.util.module_from_spec(_spec_guard)
sys.modules["grid_guard"] = grid_guard
_spec_guard.loader.exec_module(grid_guard)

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
    # --- maszyna stanu off-grid z histerezą ---
    now = 1000.0
    state = grid_guard.evaluate_offgrid(
        grid_guard.OffGridInputs(sensor_state="on"), now=now
    )
    ok(state.is_offgrid and state.source == "sensor", "sensor on -> offgrid")
    state = grid_guard.evaluate_offgrid(
        grid_guard.OffGridInputs(sensor_state="off", sensor_invert=True), now=now
    )
    ok(
        state.is_offgrid and state.source == "sensor",
        "sensor inverted off -> offgrid",
    )
    state = grid_guard.evaluate_offgrid(
        grid_guard.OffGridInputs(
            sensor_state="unknown",
            grid_voltages=[230.0, 230.0, 230.0],
            work_status="Praca z siecią",
        ),
        now=now,
    )
    ok(not state.is_offgrid, "unknown sensor ignored")
    state = grid_guard.evaluate_offgrid(
        grid_guard.OffGridInputs(
            work_status="Praca wyspowa", grid_voltages=[0.0, 0.0, 0.0]
        ),
        now=now,
    )
    ok(state.source == "island", "island precedence")
    state = grid_guard.evaluate_offgrid(
        grid_guard.OffGridInputs(hardware_mode="off_grid"), now=now
    )
    ok(state.is_offgrid and state.source == "mode", "mode off_grid")

    previous = grid_guard.OffGridState(
        is_offgrid=True,
        source="sensor",
        since=900.0,
        last_marker_at=970.0,
        severity=4,
    )
    state = grid_guard.evaluate_offgrid(
        grid_guard.OffGridInputs(),
        now=1000.0,
        previous=previous,
        clear_after_s=60.0,
    )
    ok(state.is_offgrid, "hysteresis keeps on 30 s after markers")
    state = grid_guard.evaluate_offgrid(
        grid_guard.OffGridInputs(),
        now=1040.0,
        previous=previous,
        clear_after_s=60.0,
    )
    ok(not state.is_offgrid, "hysteresis clears after 60 s")

    # --- decyzja EPS (3a: tylko decyzja, bez zapisów) ---
    ok(
        grid_guard.decide_eps_action(grid_guard.EpsInputs()).action == "none",
        "EPS: brak awarii -> none",
    )
    ok(
        grid_guard.decide_eps_action(
            grid_guard.EpsInputs(
                offgrid=True, policy="none", hardware_mode="off_grid"
            )
        ).reason
        == "policy_off",
        "EPS: polityka none",
    )
    ok(
        grid_guard.decide_eps_action(
            grid_guard.EpsInputs(
                offgrid=True,
                policy="limit",
                hardware_mode="self_use",
                discharge_rb=10,
            )
        ).reason
        == "mode_not_offgrid",
        "EPS: wymaga potwierdzonego off_grid",
    )
    ok(
        grid_guard.decide_eps_action(
            grid_guard.EpsInputs(
                offgrid=True,
                policy="limit",
                hardware_mode="off_grid",
                discharge_rb=10,
            )
        ).action
        == "restore_limit",
        "EPS: limit przy niskim 4306",
    )
    ok(
        grid_guard.decide_eps_action(
            grid_guard.EpsInputs(
                offgrid=True,
                policy="limit",
                hardware_mode="off_grid",
                discharge_rb=100,
            )
        ).action
        == "none",
        "EPS: limit już bezpieczny",
    )
    ok(
        grid_guard.decide_eps_action(
            grid_guard.EpsInputs(
                offgrid=True,
                policy="full",
                hardware_mode="off_grid",
                discharge_rb=10,
                mode_rb="grid_charge",
            )
        ).action
        == "restore_limit_and_self_use",
        "EPS: pełna akcja",
    )
    ok(
        grid_guard.decide_eps_action(
            grid_guard.EpsInputs(
                offgrid=True,
                policy="full",
                hardware_mode="off_grid",
                discharge_rb=100,
                mode_rb="self_use",
            )
        ).reason
        == "already_safe",
        "EPS: już bezpiecznie",
    )
    ok(
        grid_guard.decide_eps_action(
            grid_guard.EpsInputs(
                offgrid=True,
                policy="full",
                hardware_mode="off_grid",
                discharge_rb=100,
                mode_rb="grid_charge",
            )
        ).action
        == "restore_limit",
        "EPS: tylko tryb do zmiany",
    )
    ok(
        grid_guard.decide_eps_action(
            grid_guard.EpsInputs(
                offgrid=True,
                policy="full",
                hardware_mode="off_grid",
                discharge_rb=10,
                snapshot_ok=False,
            )
        ).reason
        == "snapshot_invalid",
        "EPS: nieprawidłowa migawka",
    )
    ok(
        grid_guard.decide_eps_action(
            grid_guard.EpsInputs(
                offgrid=True,
                policy="full",
                hardware_mode="off_grid",
                discharge_rb=10,
                already_done=True,
            )
        ).reason
        == "already_done",
        "EPS: raz na epizod",
    )

    # --- znak mocy sieci (firmware: + eksport, − import) ---
    ok(grid_guard.import_power_w(-2000) == 2000, "import: znak dodatni")
    ok(grid_guard.import_power_w(1500) == -1500, "eksport: ujemny import")
    ok(grid_guard.import_power_w(None) is None, "brak danych -> None")
    ok(grid_guard.import_power_w("unknown") is None, "unknown -> None")

    print(f"OK  ({PASS} asercji)")


if __name__ == "__main__":
    main()
