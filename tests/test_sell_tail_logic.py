#!/usr/bin/env python3
"""Wektory offline: ogon ceny sprzedaży do horyzontu (bez Home Assistant).

Uruchomienie:  python3 tests/test_sell_tail_logic.py

Zakres: `fill_price_tail` z RDN, fallback do ostatniej ceny bez RDN,
pokrycie całego horyzontu i licznik kroków RDN.
"""
from __future__ import annotations

import importlib.util
import pathlib
import sys
from datetime import datetime as _dt
from datetime import timedelta as _td
from datetime import timezone as _tz

sys.dont_write_bytecode = True  # testy nie zostawiają __pycache__ w drzewie

_HERE = pathlib.Path(__file__).resolve().parent
_PRICES_PATH = (
    _HERE.parent / "custom_components" / "emhass_hoymiles_bridge" / "prices.py"
)

_spec = importlib.util.spec_from_file_location("bridge_prices_tail", _PRICES_PATH)
assert _spec is not None and _spec.loader is not None, _PRICES_PATH
prices = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = prices
_spec.loader.exec_module(prices)
sys.modules["prices"] = prices

# prices.py korzysta z funkcji PV wydzielonych do pv_forecast.
_PVF_PATH = (
    _HERE.parent / "custom_components" / "emhass_hoymiles_bridge" / "pv_forecast.py"
)
_spec_pvf = importlib.util.spec_from_file_location("bridge_pv_forecast_tail", _PVF_PATH)
assert _spec_pvf is not None and _spec_pvf.loader is not None, _PVF_PATH
pvf = importlib.util.module_from_spec(_spec_pvf)
sys.modules[_spec_pvf.name] = pvf
_spec_pvf.loader.exec_module(pvf)

PASSED = 0


def check(label: str, condition: bool) -> None:
    """Jedna asercja wektora z etykietą."""
    global PASSED
    if not condition:
        raise AssertionError(f"FAIL: {label}")
    PASSED += 1
    print(f"OK  {label}")


_TZ = _tz(_td(hours=1))
_BASE = {"2026-12-06T10:00:00+01:00": 1.20}
_HORIZON_END = _dt(2026, 12, 6, 13, 0, tzinfo=_TZ)
_RDN = [
    {"start": _dt(2026, 12, 6, 11, 0, tzinfo=_TZ), "buy": 1.50},
    {"start": _dt(2026, 12, 6, 12, 0, tzinfo=_TZ), "buy": 1.70},
    {"start": _dt(2026, 12, 6, 13, 0, tzinfo=_TZ), "buy": 1.90},
]

_filled, _count, _fallback, _rdn_count, _source = prices.fill_price_tail(
    _BASE, "rdn_jest_pro", _HORIZON_END, tz=_TZ, step_min=15, rdn_entries=_RDN
)
check("ogon sięga końca horyzontu", max(_filled) == "2026-12-06T13:00:00+01:00")
check("RDN użyty dla 11:00", _filled["2026-12-06T11:00:00+01:00"] == 1.50)
check("RDN użyty dla 13:00", _filled["2026-12-06T13:00:00+01:00"] == 1.90)
check("źródło ogona to RDN", _source == "rdn_jest_pro")

_filled2, _count2, _fallback2, _rdn2, _source2 = prices.fill_price_tail(
    _BASE, "rdn_jest_pro", _HORIZON_END, tz=_TZ, step_min=15, rdn_entries=[]
)
check("bez RDN ogon też sięga końca", max(_filled2) == "2026-12-06T13:00:00+01:00")
check(
    "bez RDN fallback trzyma ostatnią cenę",
    _filled2["2026-12-06T13:00:00+01:00"] == 1.20,
)
check("bez RDN zero kroków RDN", _rdn2 == 0)

print(f"\nPASSED {PASSED} assertions")
