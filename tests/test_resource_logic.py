#!/usr/bin/env python3
"""Wektory offline: synchronizacja zasobu Lovelace (bez HA).

Uruchomienie:  python3 tests/test_resource_logic.py
"""
from __future__ import annotations

import importlib.util
import pathlib
import sys

sys.dont_write_bytecode = True

_HERE = pathlib.Path(__file__).resolve().parent
_PATH = (
    _HERE.parent
    / "custom_components"
    / "emhass_hoymiles_bridge"
    / "resource_logic.py"
)

_spec = importlib.util.spec_from_file_location("bridge_resource_logic", _PATH)
assert _spec is not None and _spec.loader is not None, _PATH
rl = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = rl
_spec.loader.exec_module(rl)

PASSED = 0
URL = "/emhass_hoymiles_bridge_frontend/emhass-bridge-dashboard.js"
LEGACY = (
    "/emhass_hoymiles_bridge_frontend/hoymiles-rce-chart-card.bridge.js",
    "/local/hoymiles-rce-chart-card.bridge.js",
)


def check(label: str, condition: bool) -> None:
    global PASSED
    if not condition:
        raise AssertionError(f"FAIL: {label}")
    PASSED += 1
    print(f"OK  {label}")


def item(resource_id, url, res_type="module"):
    return {"id": resource_id, "url": url, "type": res_type}


plan = rl.plan_resource_sync([], URL)
check("pusto → utwórz", plan.create is True and plan.update_id is None)

plan = rl.plan_resource_sync([item("1", URL)], URL)
check(
    "już jest → bez zmian",
    plan.create is False and plan.update_id is None and plan.delete_ids == (),
)

plan = rl.plan_resource_sync([item("1", URL + "?v=1", "js")], URL)
check("zły url/typ → aktualizuj", plan.update_id == "1")
check(
    "aktualizacja ustawia url i res_type",
    plan.update_payload == {"url": URL, "res_type": "module"},
)

plan = rl.plan_resource_sync(
    [item("1", URL), item("2", URL), item("3", URL + "?v=2")], URL
)
check("duplikaty → usuń nadmiarowe", set(plan.delete_ids) == {"2", "3"})
check("kanoniczny zostaje", plan.update_id is None)

plan = rl.plan_resource_sync(
    [item("9", "/local/inny.js"), item("1", URL)], URL
)
check("obcy zasób nietknięty", plan.delete_ids == () and plan.update_id is None)

plan = rl.plan_resource_sync(
    [{"url": URL, "type": "module"}, "nie-slownik", item("4", URL, "js")], URL
)
check("wpisy bez id są pomijane", plan.update_id == "4")

check(
    "legacy /local → do usunięcia",
    rl.is_legacy_resource(LEGACY[1], LEGACY, URL),
)
check(
    "legacy integracyjny → do usunięcia",
    rl.is_legacy_resource(LEGACY[0] + "?v=1", LEGACY, URL),
)
check(
    "kanoniczny nie jest legacy",
    not rl.is_legacy_resource(URL, LEGACY, URL),
)
check(
    "obcy zasób nie jest legacy",
    not rl.is_legacy_resource("/local/inny.js", LEGACY, URL),
)

print(f"\nPASSED {PASSED} assertions")
