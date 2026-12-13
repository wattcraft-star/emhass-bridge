#!/usr/bin/env python3
"""Wektory offline adaptera Polish Energy Prices (Faza 1)."""
from __future__ import annotations

import importlib.util
import pathlib
import sys
import types
from datetime import datetime, timezone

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
prices = _load("prices")

PASS = 0


def ok(condition: bool, label: str) -> None:
    global PASS
    assert condition, label
    PASS += 1


class FakeState:
    def __init__(self, entity_id: str, state=None, attributes=None):
        self.entity_id = entity_id
        self.state = state
        self.attributes = attributes or {}


def test_expand_buy_hourly_to_15min():
    raw = [
        {
            "start": "2026-12-04T16:00:00+01:00",
            "end": "2026-12-04T17:00:00+01:00",
            "price_gross": 1.1123,
            "zone": "dzienna",
        }
    ]
    slots = pep.expand_buy_forecast(raw)
    ok(len(slots) == 4, "godzina → 4 × 15 min")
    ok(slots[0]["start"] == "2026-12-04T16:00:00+01:00", "pierwszy start")
    ok(slots[-1]["start"] == "2026-12-04T16:45:00+01:00", "ostatni start")
    ok(all(s["buy"] == 1.1123 for s in slots), "buy skopiowany")
    ok(all(s["end"] for s in slots), "end uzupełniony")


def test_sell_modes():
    raw = [
        {
            "start": "2026-12-04T16:15:00+01:00",
            "cena_netto": 3.93413,
            "rce_netto": 3.19848,
        }
    ]
    rce = pep.sell_series_by_start(raw, mode=pep.SELL_MODE_RCE)
    ok(rce["2026-12-04T16:15:00+01:00"] == 3.19848, "rce → rce_netto")
    x123 = pep.sell_series_by_start(raw, mode=pep.SELL_MODE_RCE_X1_23)
    ok(x123["2026-12-04T16:15:00+01:00"] == 3.93413, "rce_x1_23 → cena_netto")
    fixed = pep.sell_series_by_start(
        raw, mode=pep.SELL_MODE_FIXED, fixed_price=1.5
    )
    ok(fixed["2026-12-04T16:15:00+01:00"] == 1.5, "fixed → stała")
    none = pep.sell_series_by_start(raw, mode=pep.SELL_MODE_NONE)
    ok(none == {}, "none → brak serii")


def test_combined_and_price_at():
    buy_state = FakeState(
        "sensor.buy",
        attributes={
            "forecast": [
                {
                    "start": "2026-12-04T16:00:00+01:00",
                    "end": "2026-12-04T17:00:00+01:00",
                    "price_gross": 1.1123,
                }
            ]
        },
    )
    sell_state = FakeState(
        "sensor.sell",
        attributes={
            "Ceny kolejnych okresów": [
                {
                    "start": "2026-12-04T16:15:00+01:00",
                    "cena_netto": 3.93413,
                    "rce_netto": 3.19848,
                }
            ],
            "Współczynnik korygujący": 1.23,
        },
    )
    slots, meta = pep.build_combined_forecast(
        buy_state, sell_state, sell_mode=pep.SELL_MODE_RCE
    )
    ok(len(slots) == 4, "4 sloty")
    ok(slots[1]["sell"] == 3.19848, "sell tylko w dopasowanym kwadransie")
    ok(slots[0].get("sell") is None, "brak sell w pierwszym kwadransie")
    ok(meta["slot_count"] == 4, "meta slot_count")
    ok(meta["resolution_min"] == 15, "meta resolution")

    now = datetime.fromisoformat("2026-12-04T16:20:00+01:00")
    buy, sell = pep.current_prices(slots, now)
    ok(buy == 1.1123, "price_at buy")
    ok(sell == 3.19848, "price_at sell")


def test_none_mode_no_sell_and_fixed_invalid():
    buy_state = FakeState(
        "sensor.buy",
        attributes={
            "forecast": [
                {
                    "start": "2026-12-04T16:00:00+01:00",
                    "end": "2026-12-04T17:00:00+01:00",
                    "price_gross": 0.5863,
                }
            ]
        },
    )
    slots, meta = pep.build_combined_forecast(
        buy_state, None, sell_mode=pep.SELL_MODE_NONE
    )
    ok(all(s.get("sell") is None for s in slots), "none → brak sell")
    ok(meta["sell_available"] is True, "none to poprawny tryb")

    bad = pep.sell_series_by_start(
        [], mode=pep.SELL_MODE_FIXED, fixed_price=None
    )
    ok(bad == {}, "fixed bez ceny → pusty")


def test_buy_modes():
    buy_state = FakeState(
        "sensor.buy",
        attributes={
            "forecast": [
                {
                    "start": "2026-12-04T16:00:00+01:00",
                    "end": "2026-12-04T17:00:00+01:00",
                    "price_gross": 1.1123,
                }
            ]
        },
    )
    sell_state = FakeState(
        "sensor.sell",
        attributes={
            "Ceny kolejnych okresów": [
                {
                    "start": "2026-12-04T16:15:00+01:00",
                    "cena_netto": 3.93413,
                    "rce_netto": 3.19848,
                }
            ]
        },
    )
    slots_auto, meta_auto = pep.build_combined_forecast(
        buy_state, sell_state, buy_mode=pep.BUY_MODE_AUTO
    )
    ok(all(s["buy"] == 1.1123 for s in slots_auto), "auto → price_gross")
    ok(meta_auto["buy_mode"] == "auto", "meta buy_mode auto")

    slots_tariff, _ = pep.build_combined_forecast(
        buy_state, sell_state, buy_mode=pep.BUY_MODE_TARIFF
    )
    ok(all(s["buy"] == 1.1123 for s in slots_tariff), "tariff → price_gross")

    slots_rce, meta_rce = pep.build_combined_forecast(
        buy_state,
        sell_state,
        buy_mode=pep.BUY_MODE_RCE,
        buy_margin=0.08,
        buy_multiplier=1.23,
    )
    matched = [s for s in slots_rce if s["start"] == "2026-12-04T16:15:00+01:00"]
    ok(len(matched) == 1, "rce slot dopasowany")
    expected = round((3.19848 + 0.08) * 1.23, 6)
    ok(matched[0]["buy"] == expected, "rce → (RCE+marża)×mnożnik")
    ok(slots_rce[0]["buy"] == 1.1123, "brak RCE zostawia price_gross")
    ok(meta_rce["buy_mode"] == "rce", "meta buy_mode rce")


def test_payload_integration():
    slots, _ = pep.build_combined_forecast(
        FakeState(
            "sensor.buy",
            attributes={
                "forecast": [
                    {
                        "start": "2026-12-04T16:00:00+01:00",
                        "end": "2026-12-05T16:00:00+01:00",
                        "price_gross": 1.1123,
                    }
                ]
            },
        ),
        FakeState(
            "sensor.sell",
            attributes={
                "Ceny kolejnych okresów": [
                    {
                        "start": "2026-12-04T16:15:00+01:00",
                        "cena_netto": 3.9,
                        "rce_netto": 3.1,
                    }
                ]
            },
        ),
        sell_mode=pep.SELL_MODE_RCE,
    )
    # Pełne 24 h pokrycia przy horyzoncie 24 h. Most normalizuje atrybut
    # sensora dokładnie tak samo jak przy sensorze zewnętrznym.
    normalized = prices.normalize_forecast(slots)
    payload = prices.build_price_payload(
        normalized,
        now=datetime.fromisoformat("2026-12-04T16:00:00+01:00"),
        horizon_h=24,
        sell_enabled=True,
    )
    ok("load_cost_forecast" in payload, "payload buy")
    ok("prod_price_forecast" in payload, "payload sell")
    ok(all(v == 1.1123 for v in payload["load_cost_forecast"].values()), "buy values")


def test_sell_mode_buy_mirrors_buy_price() -> None:
    """Net metering: sell = buy w strefie, z opustem lub bez."""
    buy = FakeState("sensor.buy", attributes={
        "forecast": [
            {"start": "2026-12-05T10:00:00+01:00", "end": "2026-12-05T11:00:00+01:00", "price_gross": 1.1123},
            {"start": "2026-12-05T11:00:00+01:00", "end": "2026-12-05T12:00:00+01:00", "price_gross": 0.5863},
        ]
    })
    sell = FakeState("sensor.sell", attributes={"Ceny kolejnych okresów": []})
    slots, meta = pep.build_combined_forecast(
        buy, sell, sell_mode=pep.SELL_MODE_BUY, buy_mode=pep.BUY_MODE_TARIFF
    )
    ok(all(s["sell"] == s["buy"] for s in slots), "buy: sell = buy 1:1")
    ok(meta["sell_buy_factor"] == 1.0, "buy: metadane współczynnika")
    slots_08, _ = pep.build_combined_forecast(
        buy, sell, sell_mode=pep.SELL_MODE_BUY, buy_mode=pep.BUY_MODE_TARIFF,
        sell_buy_factor=0.8,
    )
    ok(
        abs(slots_08[0]["sell"] - round(1.1123 * 0.8, 6)) < 1e-9,
        "buy: opust 0,8 liczy się od ceny zakupu",
    )
    ok(
        abs(slots_08[4]["sell"] - round(0.5863 * 0.8, 6)) < 1e-9,
        "buy: strefa nocna też z opustem",
    )


if __name__ == "__main__":
    test_expand_buy_hourly_to_15min()
    test_sell_modes()
    test_combined_and_price_at()
    test_sell_mode_buy_mirrors_buy_price()
    test_none_mode_no_sell_and_fixed_invalid()
    test_buy_modes()
    test_payload_integration()
    print(f"OK — {PASS} asercji (PEP adapter)")
