#!/usr/bin/env python3
"""Wektory offline — zabezpieczenie SOC przed rozładowaniem."""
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


g = _load("soc_guard")


def test_confirmation_and_hysteresis() -> None:
    guard = g.SocGuard()
    guard.update(20.0, 15.0, 0.0)  # priming: SOC prawidłowy
    assert guard.update(3.0, 15.0, 100.0) is False
    assert guard.update(3.0, 15.0, 120.0) is False   # 20 s — za krótko
    assert guard.update(3.0, 15.0, 130.1) is True    # 30 s — aktywacja
    assert guard.update(16.0, 15.0, 140.0) is True   # histereza: wciąż aktywna
    assert guard.update(17.0, 15.0, 141.0) is False  # floor + 2 pp — zwolnienie


def test_glitch_does_not_activate() -> None:
    guard = g.SocGuard()
    guard.update(17.0, 15.0, 0.0)
    guard.update(0.0, 15.0, 1.0)
    guard.update(17.0, 15.0, 2.0)
    assert guard.active is False


def test_write_rules() -> None:
    for desired, hw, expected in [
        ("grid_charge", "self_use", True),
        ("grid_charge", "grid_discharge", True),
        ("self_use", "grid_discharge", True),
        ("self_use", "self_use", False),
        ("self_use", "grid_charge", False),
        ("grid_discharge", "self_use", False),
        ("none", "grid_charge", False),
    ]:
        assert (
            g.write_allowed(desired_mode=desired, hw_mode=hw, guard_active=True)
            is expected
        ), (desired, hw, expected)
    assert g.write_allowed(
        desired_mode="self_use", hw_mode="grid_charge", guard_active=False
    ) is True


def test_first_low_reading_activates_immediately() -> None:
    guard = g.SocGuard()
    assert guard.update(3.0, 15.0, 100.0) is True   # stan po restarcie
    assert guard.update(16.0, 15.0, 101.0) is True   # histereza
    assert guard.update(17.0, 15.0, 102.0) is False  # zwolnienie
    assert guard.update(3.0, 15.0, 200.0) is False   # znów 30 s
    assert guard.update(3.0, 15.0, 230.1) is True


def main() -> None:
    for check in (
        test_first_low_reading_activates_immediately,
        test_confirmation_and_hysteresis,
        test_glitch_does_not_activate,
        test_write_rules,
    ):
        check()
        print(f"OK  {check.__name__}")
    print("\n3 testy zabezpieczenia SOC — wszystkie przeszły.")


if __name__ == "__main__":
    main()
