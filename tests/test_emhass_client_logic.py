#!/usr/bin/env python3
"""Wektory offline E10 — warstwa transportowa do EMHASS.

Uruchomienie:  python3 tests/test_emhass_client_logic.py

Moduł `emhass_client.py` importuje Home Assistant, więc testujemy tylko
funkcje, które nie potrzebują instancji HA. Reszta logiki (budowa
payloadu cen i prognozy PV) jest w `prices.py` i ma własny plik testów.
"""
from __future__ import annotations

import ast
import pathlib
import sys

sys.dont_write_bytecode = True  # testy nie zostawiają __pycache__ w drzewie

_HERE = pathlib.Path(__file__).resolve().parent
_CLIENT_PATH = (
    _HERE.parent / "custom_components" / "emhass_hoymiles_bridge" / "emhass_client.py"
)

# Wyciągamy z modułu tylko funkcje bez zależności od Home Assistant —
# dzięki temu można je testować bez instalowania HA.
_tree = ast.parse(_CLIENT_PATH.read_text(encoding="utf-8"))
_namespace: dict[str, object] = {}
for _node in _tree.body:
    if isinstance(_node, ast.FunctionDef) and _node.name == "_is_retryable_status":
        _code = compile(
            ast.Module(body=[_node], type_ignores=[]), str(_CLIENT_PATH), "exec"
        )
        exec(_code, _namespace)  # noqa: S102 - izolowana funkcja bez zależności

_retryable = _namespace["_is_retryable_status"]

PASSED = 0


def check(label: str, condition: bool) -> None:
    """Jedna asercja wektora z etykietą."""
    global PASSED
    if not condition:
        raise AssertionError(f"FAIL: {label}")
    PASSED += 1
    print(f"OK  {label}")


# ---------------------------------------------------------------------------
# Rozpoznawanie odpowiedzi wartej ponowienia
# ---------------------------------------------------------------------------
# Przy restarcie Core klient WebSocket EMHASS gubi połączenie, a kolejna
# próba kończy się timeoutem 15 s ("Reconnection timed out"), co z perspektywy
# API add-onu wygląda jak HTTP 500 z generyczną stroną błędu Flaska.
# Przyczyny nie da się odczytać z odpowiedzi, więc rozpoznajemy ją po statusie.
check("retry: 500 jest warte ponowienia", _retryable(500))
check("retry: 502 jest warte ponowienia", _retryable(502))
check("retry: 503 jest warte ponowienia", _retryable(503))
check("retry: 599 jest warte ponowienia", _retryable(599))

check("retry: 400 nie jest warte ponowienia", not _retryable(400))
check("retry: 404 nie jest warte ponowienia", not _retryable(404))
check("retry: 422 nie jest warte ponowienia", not _retryable(422))
check("retry: 200 nie jest warte ponowienia", not _retryable(200))

print(f"\nPASSED {PASSED} assertions")
