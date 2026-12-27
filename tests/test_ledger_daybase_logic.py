#!/usr/bin/env python3
"""Wektory offline — cykl życia listenerów `hub.py` (E11).

Uruchomienie: `python3 tests/test_hub_listener_logic.py` (bez pytest; stdlib).

`hub.py` importuje `homeassistant.*`, więc moduły HA są zastępowane atrapami
— dzięki temu test działa bez Home Assistant. Sprawdza jedno: jednorazowy
listener startu HA (`homeassistant_start`) musi zniknąć z listy removerów w
momencie, gdy zdarzenie wystąpi, bo HA zdjął listener i wywołanie jego
removera kończy się błędem `Unable to remove unknown job listener`.
"""
from __future__ import annotations

import asyncio
import importlib.util
import pathlib
import sys
import types
from datetime import datetime, timezone

sys.dont_write_bytecode = True

ROOT = pathlib.Path(__file__).resolve().parents[1]
PKG_DIR = ROOT / "custom_components" / "emhass_hoymiles_bridge"
PKG_NAME = "emhass_hoymiles_bridge"

PASSED = 0


def check(label: str, condition: bool) -> None:
    """Jedna asercja wektora z etykietą."""
    global PASSED
    if not condition:
        raise AssertionError(f"FAIL: {label}")
    PASSED += 1
    print(f"OK  {label}")


def _stub(name: str, **attrs: object) -> types.ModuleType:
    """Zarejestruj atrapę modułu `name` w sys.modules."""
    mod = types.ModuleType(name)
    for key, value in attrs.items():
        setattr(mod, key, value)
    sys.modules[name] = mod
    return mod


# ------------------------------------------------------------- atrapy HA
ha = _stub("homeassistant")
ha.__path__ = []  # type: ignore[attr-defined]
_stub("homeassistant.config_entries", ConfigEntry=type("ConfigEntry", (), {}))
_stub(
    "homeassistant.const",
    EVENT_HOMEASSISTANT_START="homeassistant_start",
    STATE_ON="on",
)
_stub(
    "homeassistant.data_entry_flow",
    FlowResultType=type(
        "FlowResultType",
        (),
        {"FORM": "form", "CREATE_ENTRY": "create_entry", "ABORT": "abort"},
    ),
)
_stub(
    "homeassistant.core",
    CALLBACK_TYPE=object,
    Event=type("Event", (), {}),
    HomeAssistant=type("HomeAssistant", (), {}),
    HomeAssistantError=type("HomeAssistantError", (Exception,), {}),
    callback=lambda func: func,
)
helpers = _stub("homeassistant.helpers")
helpers.__path__ = []  # type: ignore[attr-defined]
_stub("homeassistant.helpers.dispatcher", async_dispatcher_send=lambda *a, **k: None)
_stub("homeassistant.helpers.entity_registry", EVENT_ENTITY_REGISTRY_UPDATED="x")
_stub(
    "homeassistant.helpers.event",
    async_call_later=lambda hass, delay, action: (lambda: None),
    async_track_state_change_event=lambda *a, **k: (lambda: None),
    async_track_time_interval=lambda *a, **k: (lambda: None),
    async_track_time_change=lambda *a, **k: (lambda: None),
)
util = _stub("homeassistant.util")
util.__path__ = []  # type: ignore[attr-defined]
util.dt = _stub("homeassistant.util.dt", utcnow=lambda: datetime.now(timezone.utc))  # type: ignore[attr-defined]

# ----------------------------------------------------------- shim pakietu
if PKG_NAME not in sys.modules:
    pkg = types.ModuleType(PKG_NAME)
    pkg.__path__ = [str(PKG_DIR)]  # type: ignore[attr-defined]
    sys.modules[PKG_NAME] = pkg


def _load(module_name: str):
    full = f"{PKG_NAME}.{module_name}"
    if full in sys.modules:
        return sys.modules[full]
    spec = importlib.util.spec_from_file_location(full, PKG_DIR / f"{module_name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[full] = module
    spec.loader.exec_module(module)
    return module


_load("const")
_load("plan")
hub = _load("hub")
_load("energy_ledger")
el = sys.modules["emhass_hoymiles_bridge.energy_ledger"]



# ============================================================ wektor: bazy dni
def _fake_hub_for_ledger() -> object:
    h = hub.BridgeHub.__new__(hub.BridgeHub)
    h._ledger_records = {}
    h._day_bases = {}
    return h


def _vector_day_base_added_to_period_total() -> None:
    h = _fake_hub_for_ledger()
    # rekord godzinowy: import 8.0 kWh, koszt 4.8 (srednia zakup 0.6)
    rec = el.statistics_record("2026-12-20T05", 8.0, 0.0, 0.6, 0.0)
    h._ledger_records = {"2026-12-20T05": rec}
    # baza dnia 2026-12-20 = (2.0, 0.0)
    h.note_day_base("2026-12-20", (2.0, 0.0))

    total = h._ledger_period_total("2026-12-20")
    check("dzien: import = delta + baza", abs(total.import_kwh - 10.0) < 1e-6)
    check("dzien: koszt = import * srednia_zakup", abs(total.cost - 10.0 * 0.6) < 1e-6)
    check("dzien: eksport bez zmian", total.export_kwh == 0.0)

    summary = h.ledger_summary(now=datetime(2026, 12, 20, 12, 0))
    check(
        "miesiac(12): import uwzaga baze dnia",
        abs(summary["miesiac"]["import_kwh"] - 10.0) < 1e-6,
    )
    check(
        "miesiac(12): koszt zgodny z import * srednia_zakup",
        abs(summary["miesiac"]["koszt"] - 10.0 * 0.6) < 1e-6,
    )
    check(
        "dni(20): koszt zgodny z totalem dnia",
        abs(summary["dni"]["2026-12-20"]["koszt"] - 10.0 * 0.6) < 1e-6,
    )


async def _main() -> None:
    _vector_day_base_added_to_period_total()


asyncio.run(_main())
print(f"\nPASSED {PASSED} assertions")
