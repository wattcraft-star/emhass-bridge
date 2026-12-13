#!/usr/bin/env python3
"""Wektory offline: obciążenie domu bez zmiennych odbiorów (bez HA).

Uruchomienie:  python3 tests/test_load_power_logic.py
"""
from __future__ import annotations

import importlib.util
import pathlib
import sys

sys.dont_write_bytecode = True

_HERE = pathlib.Path(__file__).resolve().parent
_PATH = (
    _HERE.parent / "custom_components" / "emhass_hoymiles_bridge" / "load_power.py"
)

_spec = importlib.util.spec_from_file_location("bridge_load_power", _PATH)
assert _spec is not None and _spec.loader is not None, _PATH
lp = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = lp
_spec.loader.exec_module(lp)

PASSED = 0


def check(label: str, condition: bool) -> None:
    global PASSED
    if not condition:
        raise AssertionError(f"FAIL: {label}")
    PASSED += 1
    print(f"OK  {label}")


check("kW → W", lp.to_watts(1.5, "kW") == 1500.0)
check("W bez zmian", lp.to_watts(500, "W") == 500.0)
check("MW → W", lp.to_watts("2", "MW") == 2_000_000.0)
check("brak jednostki = W", lp.to_watts(42, None) == 42.0)
check("nie-liczba → None", lp.to_watts("abc", "W") is None)
check("jednostka nie-mocy → None", lp.to_watts(5, "A") is None)
check("NaN → None", lp.to_watts(float("nan"), "W") is None)

net, details = lp.net_load_power(
    2000, [("sensor.ev", "0.5", "kW"), ("sensor.other", "300", "W")]
)
check("netto = 2000 − 500 − 300", net == 1200.0)
check("szczegóły: dwie encje", len(details) == 2)
check("szczegóły: EV użyta", details[0]["used"] is True and details[0]["watts"] == 500.0)

net, _ = lp.net_load_power(1000, [("sensor.ev", "1.5", "kW")])
check("netto nie schodzi poniżej zera", net == 0.0)

net, details = lp.net_load_power(1000, [("sensor.ev", "unknown", "kW")])
check("niedostępna encja nie psuje wyniku", net == 1000.0)
check("niedostępna encja oznaczona", details[0]["used"] is False)

net, details = lp.net_load_power(None, [("sensor.ev", "1", "kW")])
check("brak obciążenia → None", net is None and details == [])

print(f"\nPASSED {PASSED} assertions")
