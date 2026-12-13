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

HomeAssistantError = sys.modules["homeassistant.core"].HomeAssistantError


def _fake_hub(unsub_list: list, start_unsub) -> types.SimpleNamespace:
    """Minimalny obiekt z atrybutami, których dotyka `_handle_ha_start`."""
    return types.SimpleNamespace(
        _unsubs=unsub_list,
        _start_unsub=start_unsub,
        _notify_unsub=None,
        write_active=True,
        armed_switch=None,
        notify=lambda: None,
        hass=None,
        _async_auto_arm=lambda now: None,
        _async_restore_plan=lambda now: None,
    )


# ============================================================ wektor 1
# Start HA: remover jednorazowego listenera wypada z listy — inaczej unload
# woła martwy remover i HA loguje błąd.
async def _vector_start_removes_stale_unsub() -> None:
    calls: list[str] = []
    start_unsub = lambda: calls.append("start")
    subs = [start_unsub, lambda: calls.append("other")]
    fake = _fake_hub(subs, start_unsub)

    await hub.BridgeHub._handle_ha_start(fake, None)

    check("start: write_active wyzerowany", fake.write_active is False)
    check("start: remover jednorazowy wypadł z _unsubs", start_unsub not in fake._unsubs)
    check("start: _start_unsub wyczyszczony", fake._start_unsub is None)
    check(
        "start: pozostałe listenery zachowane",
        len(fake._unsubs) >= 2 and any(
            getattr(f, "__name__", "") == "<lambda>" for f in fake._unsubs
        ),
    )


# ============================================================ wektor 2
# Unload: remover, który rzuca HomeAssistantError (HA zdjął listener), nie
# może przerwać wycofywania pozostałych listenerów.
def _vector_unload_survives_removed_listener() -> None:
    calls: list[str] = []

    def boom() -> None:
        raise HomeAssistantError("Unable to remove unknown job listener")

    subs = [boom, lambda: calls.append("ok")]
    fake = types.SimpleNamespace(
        _unsubs=subs, _start_unsub=boom, _notify_unsub=None
    )

    hub.BridgeHub.async_unload(fake)

    check("unload: remover pozostałych listenerów wykonany", calls == ["ok"])
    check("unload: lista wyczyszczona", fake._unsubs == [])
    check("unload: _start_unsub wyczyszczony", fake._start_unsub is None)


# ============================================================ wektor 3
# Unload: każdy remover wołany dokładnie raz (brak podwójnego wycofywania).
def _vector_unload_calls_each_once() -> None:
    calls: list[str] = []
    subs = [
        lambda: calls.append("a"),
        lambda: calls.append("b"),
        lambda: calls.append("c"),
    ]
    fake = types.SimpleNamespace(
        _unsubs=subs, _start_unsub=None, _notify_unsub=None
    )

    hub.BridgeHub.async_unload(fake)

    check("unload: każdy remover raz", sorted(calls) == ["a", "b", "c"])
    check("unload: brak duplikatów", len(calls) == len(set(calls)) == 3)


# ============================================================ wektor 4
# Opcje EV: zmiana samych ustawień EV nie wymaga przeladowania mostu
# (przeladowanie gasiłoby dashboard przy każdej zmianie w polu tekstowym).
def _vector_ev_options_no_reload() -> None:
    notified: list[int] = []
    fake = types.SimpleNamespace(
        _options_snapshot={"ev_charger_entity": "", "ev_auto": False},
        _cfg={"ev_charger_entity": "", "ev_auto": False},
        entry=types.SimpleNamespace(data={"a": 1}),
        notify=lambda: notified.append(1),
    )

    same = hub.BridgeHub.apply_ev_options(
        fake, {"ev_charger_entity": "", "ev_auto": False}
    )
    check("EV: brak zmian -> bez przeladowania", same is True)
    check("EV: brak zmian -> bez powiadomienia", not notified)

    only_ev = hub.BridgeHub.apply_ev_options(
        fake, {"ev_charger_entity": "switch.ladowarka", "ev_auto": False}
    )
    check("EV: sama opcja EV -> bez przeladowania", only_ev is True)
    check(
        "EV: stan huba odświeżony",
        fake._cfg["ev_charger_entity"] == "switch.ladowarka",
    )
    check(
        "EV: migawka opcji odświeżona",
        fake._options_snapshot["ev_charger_entity"] == "switch.ladowarka",
    )
    check("EV: hub powiadomiony", len(notified) == 1)

    other = hub.BridgeHub.apply_ev_options(
        fake, {"ev_charger_entity": "switch.ladowarka", "ev_auto": False, "soc_floor": 30}
    )
    check("EV: inna opcja -> wymaga przeladowania", other is False)


async def _main() -> None:
    await _vector_start_removes_stale_unsub()
    _vector_unload_survives_removed_listener()
    _vector_unload_calls_each_once()
    _vector_ev_options_no_reload()


asyncio.run(_main())
print(f"\nPASSED {PASSED} assertions")
