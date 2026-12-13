"""Czysta logika instalatora zasobów YAML mostu (bez Home Assistant).

Decyduje, czy plik pakietu można nadpisać:
- brak pliku → zapisz,
- identyczny z źródłem → nic nie rób,
- plik zarządzany przez integrację (hash w manifeście) i nie zmieniony
  → zaktualizuj,
- plik zarządzany, ale zmieniony przez użytkownika → konflikt (nie nadpisuj),
- plik istniejący spoza manifestu → własność użytkownika (nie nadpisuj).
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

WRITE = "write"
KEEP = "keep"
KEEP_USER = "keep_user"
CONFLICT = "conflict"


@dataclass(frozen=True)
class AssetAction:
    """Decyzja dla jednego pliku pakietu."""

    action: str
    reason: str


def sha256_bytes(data: bytes) -> str:
    """Hash SHA-256 bajtów pliku."""
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    """Hash SHA-256 tekstu UTF-8."""
    return sha256_bytes(text.encode("utf-8"))


def decide_asset_action(
    *,
    exists: bool,
    existing_hash: str | None,
    managed_hash: str | None,
    source_hash: str,
    overwrite: bool = False,
) -> AssetAction:
    """Czy zapisać plik pakietu do katalogu konfiguracji."""
    if not exists:
        return AssetAction(WRITE, "missing")
    if existing_hash == source_hash:
        return AssetAction(KEEP, "up_to_date")
    if managed_hash and managed_hash == existing_hash:
        return AssetAction(WRITE, "managed_update")
    if managed_hash and managed_hash != existing_hash:
        return AssetAction(CONFLICT, "user_modified")
    if overwrite:
        return AssetAction(WRITE, "overwrite")
    return AssetAction(KEEP_USER, "user_owned")


def packages_enabled(configuration_text: str) -> bool:
    """Czy `configuration.yaml` włącza `packages:` (nie w komentarzu)."""
    for line in str(configuration_text or "").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if re.match(r"^packages:\s*", stripped):
            return True
    return False
