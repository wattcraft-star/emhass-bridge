#!/usr/bin/env python3
"""Wektory offline — semantyczna walidacja encji kontraktu."""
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


c = _load("contracts")


def by_key(key: str):
    return next(item for item in c.CONTRACTS if item.key == key)


def test_valid_power_entity() -> None:
    result = c.validate_contract(
        by_key("p_batt_forecast"),
        "sensor.p_batt_forecast",
        "2271.5",
        {"unit_of_measurement": "W", "device_class": "power"},
    )
    assert result["status"] == c.OK, result


def test_kw_is_warning_not_blocking() -> None:
    result = c.validate_contract(
        by_key("p_batt_forecast"),
        "sensor.p_batt_forecast",
        "2.27",
        {"unit_of_measurement": "kW", "device_class": "power"},
    )
    assert result["status"] == c.WARNING, result
    assert "kW" in result["issue"], result


def test_price_in_power_field_is_critical() -> None:
    by_unit = c.validate_contract(
        by_key("p_batt_forecast"),
        "sensor.p_batt_forecast",
        "0.62",
        {"unit_of_measurement": "zł/kWh"},
    )
    by_name = c.validate_contract(
        by_key("p_batt_forecast"),
        "sensor.p_grid_price_forecast",
        "0.62",
        {"unit_of_measurement": "W"},
    )
    assert by_unit["status"] == c.CRITICAL, by_unit
    assert by_name["status"] == c.CRITICAL, by_name


def test_vector_plausibility() -> None:
    contract = by_key("p_load_forecast")
    short = c.validate_contract(
        contract, "sensor.p_load_forecast", "300",
        {"forecasts": [300.0] * 12, "unit_of_measurement": "W"},
    )
    prices = c.validate_contract(
        contract, "sensor.p_load_forecast", "0.62",
        {"forecasts": [0.62] * 48},
    )
    good = c.validate_contract(
        contract, "sensor.p_load_forecast", "1133",
        {"forecasts": [1133.0] * 48, "unit_of_measurement": "W"},
    )
    assert short["status"] == c.WARNING, short
    assert prices["status"] == c.CRITICAL, prices
    assert good["status"] == c.OK, good

    price_contract = by_key("price_sensor")
    watts = c.validate_contract(
        price_contract, "sensor.price_forecast", "1200",
        {"forecast": [1200.0] * 48},
    )
    assert watts["status"] == c.CRITICAL, watts


def test_emhass_dict_vector_and_price_units() -> None:
    rows = [
        {"date": f"2026-11-24T{index // 2:02d}:00:00", "p_load_forecast": str(1000 + index)}
        for index in range(48)
    ]
    load = c.validate_contract(
        by_key("p_load_forecast"),
        "sensor.p_load_forecast",
        "1551.00",
        {"forecasts": rows, "unit_of_measurement": "W"},
    )
    assert load["status"] == c.OK, load

    for unit in ("PLN/kWh", "zł/kWh"):
        price = c.validate_contract(
            by_key("price_sensor"),
            "sensor.cena_energii",
            "1.11",
            {"forecast": [1.11] * 48, "unit_of_measurement": unit},
        )
        assert price["status"] == c.OK, (unit, price)

    watts = c.validate_contract(
        by_key("price_sensor"),
        "sensor.cena_energii",
        "1200",
        {"forecast": [1200.0] * 48, "unit_of_measurement": "W"},
    )
    assert watts["status"] == c.CRITICAL, watts


def test_critical_errors_and_worst_status() -> None:
    config = {item.key: f"sensor.{item.key}" for item in c.CONTRACTS}
    states = {
        "sensor.p_batt_forecast": ("2271.5", {"unit_of_measurement": "W"}),
        "sensor.soc_batt_forecast": ("69.19", {"unit_of_measurement": "%"}),
        "sensor.p_grid_forecast": ("0.00", {"unit_of_measurement": "W"}),
        "sensor.optim_status": ("Optimal", {}),
    }
    results = c.validate_all(config, states)
    errors = c.critical_errors(results)
    keys = {item["key"] for item in errors}
    assert "soc_now" in keys and "p_load_forecast" not in keys, keys
    assert c.worst_status(results) == "critical", c.worst_status(results)

    all_ok = c.validate_all(
        config,
        {
            **states,
            "sensor.soc_now": ("71", {"unit_of_measurement": "%"}),
            "sensor.p_load_forecast": (
                "1133", {"forecasts": [1133.0] * 48, "unit_of_measurement": "W"}
            ),
            "sensor.price_sensor": ("0.62", {"forecast": [0.62] * 48}),
        },
    )
    assert c.critical_errors(all_ok) == [], c.critical_errors(all_ok)
    assert c.worst_status(all_ok) == c.OK.lower(), c.worst_status(all_ok)


def main() -> None:
    checks = [
        test_valid_power_entity,
        test_kw_is_warning_not_blocking,
        test_price_in_power_field_is_critical,
        test_vector_plausibility,
        test_emhass_dict_vector_and_price_units,
        test_critical_errors_and_worst_status,
    ]
    for check in checks:
        check()
        print(f"OK  {check.__name__}")
    print(f"\n{len(checks)} testów kontraktów — wszystkie przeszły.")


if __name__ == "__main__":
    main()
