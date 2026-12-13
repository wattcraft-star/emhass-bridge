#!/usr/bin/env python3
"""Wektory offline — bufor decyzji EMS."""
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


d = _load("decisions")


def test_deduplicates_same_reason() -> None:
    buffer = []
    first = {"czas": "10:00", "wyzwalacz": "transaction", "akcja": "blocked", "powod": "c:no_change"}
    assert d.append_decision(buffer, first) is True
    again = dict(first, czas="10:01")
    assert d.append_decision(buffer, again) is False
    assert len(buffer) == 1
    assert buffer[0]["czas"] == "10:01"


def test_new_reason_is_recorded() -> None:
    buffer = []
    d.append_decision(buffer, {"czas": "10:00", "wyzwalacz": "transaction", "akcja": "blocked", "powod": "c:no_change"})
    assert d.append_decision(buffer, {"czas": "10:01", "wyzwalacz": "transaction", "akcja": "blocked", "powod": "h:contract_invalid"}) is True
    assert [item["powod"] for item in buffer] == ["h:contract_invalid", "c:no_change"]


def test_buffer_is_bounded() -> None:
    buffer = []
    for index in range(15):
        d.append_decision(
            buffer,
            {"czas": str(index), "wyzwalacz": "transaction", "akcja": "blocked", "powod": f"e:{index}"},
        )
    assert len(buffer) == d.MAX_DECISIONS == 10
    assert buffer[0]["czas"] == "14"
    assert buffer[-1]["czas"] == "5"


def main() -> None:
    for check in (test_deduplicates_same_reason, test_new_reason_is_recorded, test_buffer_is_bounded):
        check()
        print(f"OK  {check.__name__}")
    print("\n3 testy bufora decyzji — wszystkie przeszły.")


if __name__ == "__main__":
    main()
