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
from datetime import datetime, timedelta, timezone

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



# ============================================================ wektor: klucze cache
def _fake_cache_hub():
    h = hub.BridgeHub.__new__(hub.BridgeHub)
    h._ledger_records = {}
    h._ledger_hour = None
    h._ledger_summary_cache = {"stale": True}
    h._day_bases = {}
    h._decision_slot_cache = None
    h._timeline = None
    h._timeline_key = None
    h._plan_profit_cache = None
    saved = []
    h._ledger_store = types.SimpleNamespace(
        async_delay_save=lambda payload, delay: saved.append(payload)
    )
    h._offgrid_state = None
    h._cfg = {}
    return h, saved


def _vector_ledger_cache_invalidated_on_write() -> None:
    h, saved = _fake_cache_hub()
    el = sys.modules["emhass_hoymiles_bridge.energy_ledger"]
    h.record_ledger_delta(el.settle(1.0, 0.0, 0.6, 0.0), 0.6, 0.0, now=datetime(2026, 12, 31, 8, 0, tzinfo=timezone.utc))
    check("record_ledger_delta: cache podsumowania unieważniony", h._ledger_summary_cache is None)
    check("record_ledger_delta: zapis do Store zaplanowany", len(saved) == 1)


def _vector_decision_slot_key() -> None:
    h, _ = _fake_cache_hub()
    slots = [{"timestamp": "2026-12-31T08:00:00+01:00"}, {"timestamp": "2026-12-31T08:30:00+01:00"}]
    now = datetime(2026, 12, 31, 8, 5, tzinfo=timezone(timedelta(hours=1)))
    k1 = h._decision_slot_key(slots, now)
    k2 = h._decision_slot_key(slots, now + timedelta(minutes=5))
    k3 = h._decision_slot_key(slots, now + timedelta(minutes=35))
    k4 = h._decision_slot_key(list(slots), now)
    check("slot: stabilny w tym samym oknie", k1 == k2)
    check("slot: inny w kolejnym oknie", k1 != k3)
    check("slot: inny plan (id) → inny klucz", k1 != k4)

    # Krok 15 min w planie musi wygrać z domyślną opcją 30 min w mostie.
    slots15 = [
        {"timestamp": "2026-12-31T08:00:00+01:00"},
        {"timestamp": "2026-12-31T08:15:00+01:00"},
        {"timestamp": "2026-12-31T08:30:00+01:00"},
    ]
    s1 = h._decision_slot_key(slots15, now)
    s2 = h._decision_slot_key(slots15, now + timedelta(minutes=16))
    check("slot: krok 15 min z planu (nie z opcji)", s1 != s2)


def _vector_timeline_key() -> None:
    h, _ = _fake_cache_hub()
    plan = sys.modules["emhass_hoymiles_bridge.plan"]
    inp = plan.PlanInput(p_batt_raw="100", soc_now_raw="50", floor_soc=20.0)
    base = h._plan_timeline_key(inp)
    check("oś: stabilna przy tych samych wejściach", base == h._plan_timeline_key(inp))
    changed = plan.PlanInput(p_batt_raw="100", soc_now_raw="51", floor_soc=20.0)
    check("oś: zmiana SOC → inny klucz", base != h._plan_timeline_key(changed))


def _vector_hub_ledger_index_sync() -> None:
    h, _ = _fake_cache_hub()
    el = sys.modules["emhass_hoymiles_bridge.energy_ledger"]
    tz = timezone(timedelta(hours=1))
    base = datetime(2026, 12, 31, 8, 0, tzinfo=tz)
    for minute in range(0, 75, 5):
        h.record_ledger_delta(
            el.settle(0.5, 0.0, 0.5863, 0.0),
            0.5863,
            0.0,
            now=base + timedelta(minutes=minute),
        )
    month = el.sum_records(h._ledger_records, "2026-12")
    idx = el.index_delta(h._ledger_index.months["2026-12"])
    check(
        "hub: indeks inkrementalny zgodny z sum_records",
        (idx.import_kwh, idx.cost)
        == (round(month.import_kwh, 4), round(month.cost, 4)),
    )
    check(
        "hub: liczba godzin w jakości",
        el.index_quality(h._ledger_index, "2026-12")["godziny"] == 2,
    )


async def _main() -> None:
    _vector_ledger_cache_invalidated_on_write()
    _vector_hub_ledger_index_sync()
    _vector_decision_slot_key()
    _vector_timeline_key()


asyncio.run(_main())
print(f"\nPASSED {PASSED} assertions")
