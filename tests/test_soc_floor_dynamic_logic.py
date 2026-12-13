#!/usr/bin/env python3
"""Wektory offline — dynamiczna podłoga SOC (wariant z mrozem 35…50%)."""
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


g = _load("soc_floor_logic")


def test_temperature_fallback_chain() -> None:
    entries = [
        {"entity_id": "sensor.a", "value": "unavailable", "age_s": 1.0},
        {"entity_id": "sensor.b", "value": "80", "age_s": 1.0},
        {"entity_id": "weather.c", "value": -2.8, "age_s": 100.0, "weather": True},
    ]
    value, source, _reason = g.pick_temperature(entries)
    assert value == -2.8
    assert source == "weather.c"


def test_temperature_stale_is_rejected() -> None:
    entries = [
        {"entity_id": "sensor.a", "value": -5.0, "age_s": 7200.0},
        {"entity_id": "sensor.b", "value": -3.0, "age_s": 60.0},
    ]
    value, source, _ = g.pick_temperature(entries)
    assert value == -3.0 and source == "sensor.b"


def test_alert_classification() -> None:
    assert g.alert_level("binary_sensor.x_ostrzezenie_burza", companion_exists=True) == "early"
    assert g.alert_level("binary_sensor.x_ostrzezenie_aktywne_burza") == "active"
    assert g.alert_level("binary_sensor.moja_burza", companion_exists=False) == "active"
    assert g.alert_level("binary_sensor.x", "Ostrzeżenie Aktywne - Burza") == "active"


def test_winter_frost_curve() -> None:
    for temp, expected in [(0.0, 35.0), (-10.0, 42.5), (-20.0, 50.0)]:
        r = g.compute_dynamic_floor(
            base=17.0,
            temp=temp,
            pv_today=34.0,
            pv_tomorrow=30.0,
            pv_now=0.0,
            month=11,
        )
        assert r["winter"] is True
        assert r["floor"] == expected, (temp, r)


def test_frost_alert_reaches_cap() -> None:
    r = g.compute_dynamic_floor(
        base=17.0,
        temp=-20.0,
        pv_today=34.0,
        pv_tomorrow=30.0,
        pv_now=0.0,
        month=11,
        frost_alert=True,
    )
    assert r["floor"] == 55.0
    assert "cap" in r["reason"]


def test_dark_tomorrow_absolute_floor() -> None:
    r = g.compute_dynamic_floor(
        base=17.0,
        temp=-1.5,
        pv_today=0.0035,
        pv_tomorrow=0.1195,
        pv_now=0.0,
        month=11,
    )
    assert r["dark"] is True
    assert r["floor"] == 36.0, r


def test_summer_uses_base() -> None:
    r = g.compute_dynamic_floor(
        base=17.0,
        temp=25.0,
        pv_today=34.0,
        pv_tomorrow=30.0,
        pv_now=5000.0,
        month=7,
    )
    assert r["winter"] is False and r["sunny"] is True
    assert r["floor"] == 17.0


def test_alerts_in_summer() -> None:
    common = dict(
        base=17.0,
        temp=25.0,
        pv_today=34.0,
        pv_tomorrow=30.0,
        pv_now=5000.0,
        month=7,
    )
    assert g.compute_dynamic_floor(**common, alert_early=True)["floor"] == 30.0
    assert g.compute_dynamic_floor(**common, alert_active=True)["floor"] == 35.0


def test_missing_temperature_still_reserves() -> None:
    r = g.compute_dynamic_floor(
        base=17.0,
        temp=None,
        pv_today=0.0035,
        pv_tomorrow=0.1195,
        pv_now=0.0,
        month=11,
    )
    assert r["floor"] == 35.0


def test_reason_and_formula_are_distinct() -> None:
    r = g.compute_dynamic_floor(
        base=17.0,
        temp=-2.7,
        pv_today=34.09,
        pv_tomorrow=8.09,
        pv_now=0.0,
        month=11,
    )
    assert "mróz:-2.7C" in r["reason"]
    assert r["formula"] != r["reason"]
    assert "zima 35+2.7/20*15" in r["formula"]


if __name__ == "__main__":
    cases = [
        value
        for name, value in sorted(globals().items())
        if name.startswith("test_") and callable(value)
    ]
    for case in cases:
        case()
    print(f"OK: {len(cases)} przypadków")
