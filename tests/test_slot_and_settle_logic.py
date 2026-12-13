#!/usr/bin/env python3
"""Wektory offline — wybór slotu po czasie i uspokojenie oceny transakcji."""
from __future__ import annotations

import importlib.util
import pathlib
import sys
from datetime import datetime, timedelta, timezone

sys.dont_write_bytecode = True

_HERE = pathlib.Path(__file__).resolve().parent
_ROOT = _HERE.parent / "custom_components" / "emhass_hoymiles_bridge"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, _ROOT / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


slot = _load("slot_value")
settle = _load("settle")

TZ = timezone(timedelta(hours=1))
ROWS = [
    {"date": "2026-11-24T22:00:00+01:00", "p_batt_forecast": "-1100.0"},
    {"date": "2026-11-24T22:30:00+01:00", "p_batt_forecast": "-1650.0"},
]


def test_slot_value_by_time() -> None:
    assert slot.value_at(ROWS, datetime(2026, 11, 24, 22, 10, tzinfo=TZ), "p_batt_forecast") == "-1100.0"
    assert slot.value_at(ROWS, datetime(2026, 11, 24, 22, 40, tzinfo=TZ), "p_batt_forecast") == "-1650.0"
    assert slot.value_at(ROWS, datetime(2026, 11, 24, 21, 50, tzinfo=TZ), "p_batt_forecast") is None
    assert slot.value_at(None, datetime.now(TZ), "p_batt_forecast") is None
    assert slot.value_at([{"date": "bad"}], datetime.now(TZ), "p_batt_forecast") is None


def test_settle_defers_and_forces() -> None:
    run, delay, first = settle.settle_decision(None, 100.0, 8.0, 15.0)
    assert (run, delay, first) == (False, 8.0, 100.0)

    run, delay, first = settle.settle_decision(first, 103.0, 8.0, 15.0)
    assert (run, delay, first) == (False, 8.0, 100.0)

    run, _delay, first = settle.settle_decision(first, 116.0, 8.0, 15.0)
    assert run is True and first == 100.0


def main() -> None:
    for check in (test_slot_value_by_time, test_settle_defers_and_forces):
        check()
        print(f"OK  {check.__name__}")
    print("\n2 testy slotu/uspokojenia — wszystkie przeszły.")


if __name__ == "__main__":
    main()
