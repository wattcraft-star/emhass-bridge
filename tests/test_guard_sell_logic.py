#!/usr/bin/env python3
"""Wektory offline ceny sprzedaży dla price guardu (opcja B)."""
from __future__ import annotations

import importlib.util
import pathlib
import sys
import types

sys.dont_write_bytecode = True

_HERE = pathlib.Path(__file__).resolve().parent
_PKG_DIR = _HERE.parent / "custom_components" / "emhass_hoymiles_bridge"
_PKG_NAME = "emhass_hoymiles_bridge"

if _PKG_NAME not in sys.modules:
    _pkg = types.ModuleType(_PKG_NAME)
    _pkg.__path__ = [str(_PKG_DIR)]
    sys.modules[_PKG_NAME] = _pkg


def _load(name: str):
    full = f"{_PKG_NAME}.{name}"
    if full in sys.modules:
        return sys.modules[full]
    spec = importlib.util.spec_from_file_location(full, _PKG_DIR / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[full] = module
    spec.loader.exec_module(module)
    return module


pep = _load("pep_price_source")

PASS = 0


def ok(condition: bool, label: str) -> None:
    global PASS
    assert condition, label
    PASS += 1


class FakeState:
    def __init__(self, attributes=None):
        self.entity_id = "sensor.enea_operator_sp_z_o_o_g12_cena_energii_wprowadzonej_do_sieci"
        self.state = "1.0"
        self.attributes = attributes or {}


START_A = "2026-12-05T09:00:00+01:00"
START_B = "2026-12-05T09:15:00+01:00"


def sell_state() -> FakeState:
    return FakeState(
        {
            "Ceny kolejnych okresów": [
                {"start": START_A, "cena_netto": 1.5, "rce_netto": 1.2195},
                {"start": START_B, "rce_netto": 1.2},
            ],
            "Współczynnik korygujący": 1.23,
        }
    )


def buy_state() -> FakeState:
    buy = FakeState({})
    buy.entity_id = "sensor.enea_operator_sp_z_o_o_g12_cena_energii_brutto"
    buy.attributes = {
        "forecast": [
            {
                "start": START_A,
                "end": "2026-12-05T10:00:00+01:00",
                "price_gross": 1.1123,
            }
        ]
    }
    return buy


def test_guard_map_uses_cena_netto_and_rce_fallback() -> None:
    guard = pep.build_guard_sell_map(sell_state(), correction=1.23)
    ok(guard[START_A] == 1.5, "cena_netto bezpośrednio")
    ok(abs(guard[START_B] - 1.476) < 1e-6, "brak cena_netto → rce_netto × 1,23")


def test_guard_map_independent_of_sell_mode_none() -> None:
    slots, meta = pep.build_combined_forecast(
        buy_state(),
        sell_state(),
        sell_mode=pep.SELL_MODE_NONE,
        buy_mode=pep.BUY_MODE_TARIFF,
    )
    ok(meta["sell_mode"] == pep.SELL_MODE_NONE, "sell_mode bez zmian")
    ok(meta["guard_sell_mode"] == pep.SELL_MODE_RCE_X1_23, "tryb guardu")
    ok(bool(meta["guard_sell_by_start"]), "guardowa mapa jest wypełniona")
    ok(all(slot["sell"] is None for slot in slots), "forecast nadal bez sell")
    ok(meta["buy_min"] == 1.1123, "buy z taryfy G12")


def test_guard_map_empty_without_sell_source() -> None:
    ok(pep.build_guard_sell_map(None) == {}, "brak stanu PEP → pusta mapa")
    ok(pep.build_guard_sell_map(FakeState({})) == {}, "brak atrybutu → pusta mapa")


def test_guard_map_honours_correction() -> None:
    state = FakeState(
        {
            "Ceny kolejnych okresów": [{"start": START_A, "rce_netto": 1.0}],
            "Współczynnik korygujący": 1.23,
        }
    )
    slots, meta = pep.build_combined_forecast(
        buy_state(), state, sell_mode=pep.SELL_MODE_NONE, buy_mode=pep.BUY_MODE_TARIFF
    )
    ok(meta["guard_sell_by_start"][START_A] == 1.23, "korekta 1,23 z atrybutu PEP")
    ok(bool(slots), "sloty nadal zbudowane")


def main() -> None:
    checks = [
        test_guard_map_uses_cena_netto_and_rce_fallback,
        test_guard_map_independent_of_sell_mode_none,
        test_guard_map_empty_without_sell_source,
        test_guard_map_honours_correction,
    ]
    for check in checks:
        check()
    print(f"OK  {PASS} asercji — guard sell z PEP")


if __name__ == "__main__":
    main()
