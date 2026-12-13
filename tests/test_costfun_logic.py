#!/usr/bin/env python3
"""Wektory offline — wybór funkcji celu EMHASS (`costfun`).

Uruchomienie:  python3 tests/test_costfun_logic.py
"""
from __future__ import annotations

import importlib.util
import pathlib
import sys
from datetime import date

sys.dont_write_bytecode = True

_HERE = pathlib.Path(__file__).resolve().parent
_ROOT = _HERE.parent / "custom_components" / "emhass_hoymiles_bridge"


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, _ROOT / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


cf = _load("costfun")


def test_keep_does_not_send_costfun() -> None:
    value, reason = cf.resolve_cost_function(
        {"a": 0.6}, {"a": 1.4}, cf.KEEP, now=date(2026, 11, 24)
    )
    assert value is None, value
    assert "bez zmian" in reason, reason


def test_manual_choice_is_passthrough() -> None:
    for option in (cf.COST, cf.PROFIT, cf.SELF_CONSUMPTION):
        value, reason = cf.resolve_cost_function({}, {}, option, now=date(2026, 11, 24))
        assert value == option, (option, value)
        assert "ręczny" in reason, reason


def test_auto_detects_price_spike() -> None:
    buy = {f"slot-{i}": 0.62 for i in range(4)}
    sell = {f"slot-{i}": 0.40 for i in range(4)}
    sell["slot-2"] = 1.60  # skok: 1.60 > 1.6 × 0.70 i > 1.2 × 0.62
    value, reason = cf.resolve_cost_function(buy, sell, cf.AUTO, now=date(2026, 11, 24))
    assert value == cf.PROFIT, (value, reason)
    assert "skok RCE" in reason, reason


def test_auto_season_fallback() -> None:
    buy = {f"slot-{i}": 0.62 for i in range(4)}
    sell = {f"slot-{i}": 0.40 for i in range(4)}
    summer, _ = cf.resolve_cost_function(buy, sell, cf.AUTO, now=date(2026, 7, 15))
    winter, _ = cf.resolve_cost_function(buy, sell, cf.AUTO, now=date(2026, 11, 24))
    assert summer == cf.SELF_CONSUMPTION, summer
    assert winter == cf.COST, winter


def test_first_values_accepts_lists_and_dicts() -> None:
    assert cf._first_values([0.1, 0.2, 0.3, 0.4, 0.5]) == [0.1, 0.2, 0.3, 0.4]
    assert cf._first_values({"b": 2, "a": 1}) == [1, 2]


def main() -> None:
    checks = [
        test_keep_does_not_send_costfun,
        test_manual_choice_is_passthrough,
        test_auto_detects_price_spike,
        test_auto_season_fallback,
        test_first_values_accepts_lists_and_dicts,
    ]
    for check in checks:
        check()
        print(f"OK  {check.__name__}")
    print(f"\n{len(checks)} testów costfun — wszystkie przeszły.")


if __name__ == "__main__":
    main()
