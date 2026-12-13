#!/usr/bin/env python3
"""Wektory offline — throttling pobrań planu z API EMHASS (wariant B).

Uruchomienie: `python3 tests/test_plan_fetch_throttle_logic.py` (bez pytest).

`hub.py` importuje `homeassistant.*`, więc moduły HA są zastępowane atrapami
— test działa bez Home Assistant. Sprawdza jedno: `notify()` (tick 60 s oraz
zmiany surowców) nie może mnożyć requestów GET `/api/v1/plan`. Limit
`PLAN_PROFIT_MIN_INTERVAL_S` (55 s) musi przepuszczać tick, a odświeżenia
wymuszone (`force=True`, po optymalizacji i z usługi) — zawsze.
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


const = _load("const")
_load("plan")
hub = _load("hub")

# --------------------------------------------------------- sterowany zegar
# `hub.py` używa `import time` + `time.monotonic()`, więc podmieniamy cały
# moduł `time` widziany przez hub — bez ruszania globalnego stdlib.
_ORIG_TIME = hub.time


class _Clock:
    """Monotoniczny zegar testowy — czas płynie tylko na żądanie."""

    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def monotonic(self) -> float:
        return self.now


def _install_clock(clock: _Clock) -> None:
    hub.time = types.SimpleNamespace(monotonic=clock.monotonic)


class _FakeClient:
    """Klient EMHASS liczący wywołania `async_get_plan_detail`."""

    def __init__(self, gate: asyncio.Event | None = None) -> None:
        self.calls = 0
        self._gate = gate

    async def async_get_plan_detail(self):
        self.calls += 1
        if self._gate is not None:
            await self._gate.wait()
        return {"plan": [{"date": "2026-11-18 16:00:00+01:00"}]}, None


def _fake_hub(client: _FakeClient) -> types.SimpleNamespace:
    """Minimalny obiekt z atrybutami, których dotyka odświeżanie planu."""
    written: list[object] = []

    def _set_plan_profit(plan) -> None:
        written.append(plan)

    return types.SimpleNamespace(
        emhass_client=client,
        _plan_profit_fetch_last=None,
        _plan_profit_fetch_running=False,
        _set_plan_profit=_set_plan_profit,
        _log_plan_fetch_failure=lambda reason: None,
        _log_plan_fetch_recovery=lambda: None,
        written=written,
    )


# ============================================================ wektor 1
# Pierwsze pobranie zawsze przechodzi (brak znacznika czasu).
async def _vector_first_fetch_passes() -> None:
    clock = _Clock()
    _install_clock(clock)
    client = _FakeClient()
    fake = _fake_hub(client)

    await hub.BridgeHub.async_refresh_plan_profit(fake)

    check("1: pierwsze pobranie woła API", client.calls == 1)
    check("1: plan zapisany w cache", len(fake.written) == 1)
    check("1: znacznik czasu ustawiony", fake._plan_profit_fetch_last == 1000.0)
    check("1: flaga w locie wyzerowana", fake._plan_profit_fetch_running is False)


# ============================================================ wektor 2
# Drugie pobranie w oknie 55 s jest pomijane — bez requestu i bez kasowania
# cache (notify() leci przy każdej zmianie surowców).
async def _vector_second_fetch_within_window_skipped() -> None:
    clock = _Clock()
    _install_clock(clock)
    client = _FakeClient()
    fake = _fake_hub(client)

    await hub.BridgeHub.async_refresh_plan_profit(fake)
    clock.now += const.PLAN_PROFIT_MIN_INTERVAL_S - 1.0
    await hub.BridgeHub.async_refresh_plan_profit(fake)

    check("2: drugie pobranie w oknie pominięte", client.calls == 1)
    check("2: cache nietknięty", len(fake.written) == 1)


# ============================================================ wektor 3
# `force=True` pomija limit — po optymalizacji i z usługi ręcznej.
async def _vector_force_bypasses_throttle() -> None:
    clock = _Clock()
    _install_clock(clock)
    client = _FakeClient()
    fake = _fake_hub(client)

    await hub.BridgeHub.async_refresh_plan_profit(fake)
    clock.now += 1.0
    await hub.BridgeHub.async_refresh_plan_profit(fake, force=True)

    check("3: force woła API mimo okna", client.calls == 2)
    check("3: cache odświeżony", len(fake.written) == 2)


# ============================================================ wektor 4
# Po 100 s (tick 60 s zawsze mija) pobranie znów przechodzi bez force.
async def _vector_after_window_passes() -> None:
    clock = _Clock()
    _install_clock(clock)
    client = _FakeClient()
    fake = _fake_hub(client)

    await hub.BridgeHub.async_refresh_plan_profit(fake)
    clock.now += 100.0
    await hub.BridgeHub.async_refresh_plan_profit(fake)

    check("4: po 100 s API wołane ponownie", client.calls == 2)


# ============================================================ wektor 5
# Request w locie blokuje kolejny — nawet wymuszony. Inaczej dwa równoległe
# notify() (tick + zmiana surowca) wysyłają dwa GET-y.
async def _vector_inflight_blocks_even_force() -> None:
    clock = _Clock()
    _install_clock(clock)
    gate = asyncio.Event()
    client = _FakeClient(gate)
    fake = _fake_hub(client)

    task = asyncio.create_task(hub.BridgeHub.async_refresh_plan_profit(fake))
    await asyncio.sleep(0)
    check("5: request w locie wystartował", client.calls == 1)
    check("5: flaga w locie ustawiona", fake._plan_profit_fetch_running is True)

    clock.now += 500.0
    await hub.BridgeHub.async_refresh_plan_profit(fake, force=True)
    check("5: drugi request zablokowany mimo force", client.calls == 1)

    gate.set()
    await task
    check("5: po zakończeniu flaga wyzerowana", fake._plan_profit_fetch_running is False)


# ============================================================ wektor 6
# `finally` zeruje flagę także wtedy, gdy zapis planu rzuci wyjątek —
# inaczej jeden błąd zablokowałby odświeżanie do restartu.
async def _vector_finally_resets_on_error() -> None:
    clock = _Clock()
    _install_clock(clock)
    client = _FakeClient()
    fake = _fake_hub(client)

    def _boom(plan) -> None:
        raise RuntimeError("awaria zapisu cache")

    fake._set_plan_profit = _boom
    try:
        await hub.BridgeHub.async_refresh_plan_profit(fake)
    except RuntimeError:
        pass
    check("6: wyjątek nie zostawia flagi w locie", fake._plan_profit_fetch_running is False)

    fake._set_plan_profit = lambda plan: fake.written.append(plan)
    clock.now += 100.0
    await hub.BridgeHub.async_refresh_plan_profit(fake)
    check("6: kolejne pobranie po błędzie przechodzi", client.calls == 2)


async def _main() -> None:
    try:
        await _vector_first_fetch_passes()
        await _vector_second_fetch_within_window_skipped()
        await _vector_force_bypasses_throttle()
        await _vector_after_window_passes()
        await _vector_inflight_blocks_even_force()
        await _vector_finally_resets_on_error()
    finally:
        hub.time = _ORIG_TIME


asyncio.run(_main())
print(f"\nPASSED {PASSED} assertions")
