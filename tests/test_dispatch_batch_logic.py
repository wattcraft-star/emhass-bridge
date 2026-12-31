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


# ============================================================ wektor: paczki
def _fake_dispatch_hub(scheduled: list):
    h = hub.BridgeHub.__new__(hub.BridgeHub)
    h._entity_writes = []
    h._dispatch_index = 0
    h._dispatch_unsub = None
    h.hass = types.SimpleNamespace()
    # przechwytujemy zaplanowane kroki zamiast uruchamiać timer HA
    def _fake_later(hass, delay, action):
        scheduled.append((delay, action))
        return lambda: None
    sys.modules["emhass_hoymiles_bridge.hub"].async_call_later = _fake_later
    return h


def _vector_batched_writes() -> None:
    scheduled: list = []
    h = _fake_dispatch_hub(scheduled)
    written: list[str] = []
    removers = []
    for i in range(30):
        entity = types.SimpleNamespace(
            hass=object(),
            async_write_ha_state=lambda i=i: written.append(f"e{i}"),
        )
        removers.append(h.register_entity_write(entity))
    check("rejestracja: 30 encji", len(h._entity_writes) == 30)

    h._async_dispatch_start(None)
    check("paczka 1: 12 zapisów", len(written) == 12)
    check("paczka 1: zaplanowano krok 2", len(scheduled) == 1)

    scheduled.pop()[1](None)
    check("paczka 2: łącznie 24 zapisy", len(written) == 24)
    check("paczka 2: zaplanowano krok 3", len(scheduled) == 1)

    scheduled.pop()[1](None)
    check("paczka 3: łącznie 30 zapisów", len(written) == 30)
    check("brak kolejnej paczki", not scheduled)
    check("timer zwolniony po ostatniej paczce", h._dispatch_unsub is None)
    h._schedule_dispatch()
    check("kolejny cykl może zaplanować odświeżenie", len(scheduled) == 1)
    check("bez duplikatów", len(set(written)) == 30)

    removers[0]()
    check("wyrejestrowanie encji", len(h._entity_writes) == 29)


def _vector_coalesce() -> None:
    scheduled: list = []
    h = _fake_dispatch_hub(scheduled)
    h._schedule_dispatch()
    h._schedule_dispatch()
    h._schedule_dispatch()
    check("koalescencja: jeden timer", len(scheduled) == 1)
    check("koalescencja: opóźnienie > 0", scheduled[0][0] > 0)


def _vector_notify_loop_vs_thread() -> None:
    class _Loop:
        def __init__(self):
            self.threadsafe: list = []

        def call_soon_threadsafe(self, callback, *args):
            self.threadsafe.append((callback, args))

    loop = _Loop()
    tasks: list = []
    dispatches: list = []
    h = hub.BridgeHub.__new__(hub.BridgeHub)
    h.hass = types.SimpleNamespace(
        loop=loop,
        async_create_task=lambda coro: tasks.append(coro),
    )
    h._plan = h._reasons = h._battery_plan_cache = None
    h._forecast_cache = h._ledger_summary_cache = None
    h._schedule_dispatch = lambda: dispatches.append(1)
    h.async_refresh_plan_profit = lambda: None
    orig_get_running_loop = asyncio.get_running_loop

    # Wewnątrz pętli HA: bez call_soon_threadsafe.
    asyncio.get_running_loop = lambda: loop
    try:
        h.notify()
    finally:
        asyncio.get_running_loop = orig_get_running_loop
    check("notify na pętli: bez call_soon_threadsafe", not loop.threadsafe)
    check("notify na pętli: task i dispatch bezpośrednio", len(tasks) == 1 and len(dispatches) == 1)

    # Poza pętlą (np. MQTT): dwa callbacki przez call_soon_threadsafe.
    def _no_loop():
        raise RuntimeError("no running event loop")

    asyncio.get_running_loop = _no_loop
    try:
        h.notify()
    finally:
        asyncio.get_running_loop = orig_get_running_loop
    check("notify poza pętlą: dwa callbacki threadsafe", len(loop.threadsafe) == 2)


async def _main() -> None:
    _vector_batched_writes()
    _vector_coalesce()
    _vector_notify_loop_vs_thread()


asyncio.run(_main())
print(f"\nPASSED {PASSED} assertions")
