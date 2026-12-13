#!/usr/bin/env python3
"""Wektory offline — klasyfikacja publikacji encji EMHASS."""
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


ps = _load("publish_status")

START = datetime(2026, 11, 24, 17, 43, tzinfo=timezone.utc)


def test_fresh_publication() -> None:
    result = ps.classify_publication(
        exists=True,
        state="Optimal",
        last_updated=START + timedelta(seconds=2),
        last_reported=START + timedelta(seconds=2),
        fresh_after=START,
    )
    assert result["confirmed"] is True, result
    assert result["status"] == "fresh", result


def test_marker_stale_is_not_confirmed() -> None:
    result = ps.classify_publication(
        exists=True,
        state="Optimal",
        last_updated=START - timedelta(minutes=2),
        last_reported=START + timedelta(seconds=3),
        fresh_after=START,
    )
    assert result["confirmed"] is False, result
    assert result["status"] == "marker_stale", result
    assert "last_reported" in result["note"], result
    assert "bez zmiany" in result["note"], result


def test_missing_and_failed() -> None:
    missing = ps.classify_publication(
        exists=False,
        state=None,
        last_updated=None,
        last_reported=None,
        fresh_after=START,
    )
    failed = ps.classify_publication(
        exists=True,
        state="Optimal",
        last_updated=START,
        last_reported=START,
        fresh_after=START,
        call_ok=False,
    )
    assert missing["status"] == "missing" and missing["confirmed"] is False
    assert failed["status"] == "failed" and failed["confirmed"] is False


def test_no_freshness_requirement() -> None:
    result = ps.classify_publication(
        exists=True,
        state="Optimal",
        last_updated=START - timedelta(hours=1),
        last_reported=START - timedelta(minutes=1),
        fresh_after=None,
    )
    assert result["confirmed"] is True, result
    assert result["status"] == "fresh", result


def main() -> None:
    checks = [
        test_fresh_publication,
        test_marker_stale_is_not_confirmed,
        test_missing_and_failed,
        test_no_freshness_requirement,
    ]
    for check in checks:
        check()
        print(f"OK  {check.__name__}")
    print(f"\n{len(checks)} testów publikacji — wszystkie przeszły.")


if __name__ == "__main__":
    main()
