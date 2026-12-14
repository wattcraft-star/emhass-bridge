"""Instalator pakietów YAML mostu do katalogu konfiguracji.

Paczki (`packages/*.yaml`) są częścią integracji, bo HACS instaluje tylko
`custom_components`. Instalator kopiuje je do `/config/packages` wyłącznie
wtedy, gdy wolno: brak pliku, plik zarządzany i niezmieniony albo jawne
`overwrite`. Zmiany użytkownika nie są nadpisywane, tylko zgłaszane jako
Repair.

Wszystkie operacje na plikach idą przez executor (`async_add_executor_job`) —
HA 2026.12 wykrywa blokujące I/O w pętli zdarzeń.
"""
from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import TYPE_CHECKING, Any

from homeassistant.helpers.issue_registry import (
    IssueSeverity,
    async_create_issue,
    async_delete_issue,
)
from homeassistant.helpers.storage import Store

from .asset_logic import (
    CONFLICT,
    WRITE,
    decide_asset_action,
    packages_enabled,
    sha256_bytes,
)
from .const import DOMAIN

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)

_STORE_VERSION = 1
_STORE_KEY = f"{DOMAIN}.assets"
_ISSUE_PACKAGES_MISSING = "packages_not_enabled"
_ISSUE_PACKAGES_MODIFIED = "packages_modified"


def _store(hass: "HomeAssistant") -> Store:
    return Store(hass, _STORE_VERSION, _STORE_KEY)


def _read_bytes(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except OSError:
        return None


def _configuration_text(config_path: Path) -> str:
    try:
        return (config_path / "configuration.yaml").read_text(
            encoding="utf-8", errors="replace"
        )
    except OSError:
        return ""


def _install_sync(
    config_path: Path,
    managed: dict[str, str],
    overwrite: bool,
) -> dict[str, Any]:
    """Synchroniczna część instalatora (uruchamiana w executorze).

    Modyfikuje `managed` w miejscu i zwraca podsumowanie.
    """
    component = Path(__file__).parent
    destination = config_path / "packages"
    enabled = packages_enabled(_configuration_text(config_path))

    files = sorted((component / "packages").glob("*.yaml"))
    sources = [(item, f"packages/{item.name}", destination / item.name) for item in files]
    # Dystrybucyjny YAML ESPHome (remote packages) trafia do /config/esphome.
    # Nagłówek C++ musi leżeć obok, bo remote package dostarcza tylko YAML-e,
    # a `ems_guard.yaml` robi `includes: hoymiles/ems_guard.h`.
    for name, relative in (
        ("hoymiles-inverter.yaml", "esphome/hoymiles-inverter.yaml"),
        ("ems_guard.h", "esphome/hoymiles/ems_guard.h"),
    ):
        esphome_src = component / "esphome" / name
        if esphome_src.is_file():
            sources.append((esphome_src, relative, config_path / relative))

    written: list[str] = []
    kept: list[str] = []
    conflicts: list[str] = []
    for src, relative, dest in sources:
        source_bytes = src.read_bytes()
        source_hash = sha256_bytes(source_bytes)
        existing = _read_bytes(dest)
        action = decide_asset_action(
            exists=existing is not None,
            existing_hash=sha256_bytes(existing) if existing is not None else None,
            managed_hash=managed.get(relative),
            source_hash=source_hash,
            overwrite=overwrite,
        )
        if action.action == WRITE:
            dest.parent.mkdir(parents=True, exist_ok=True)
            tmp = dest.with_name(dest.name + ".tmp")
            tmp.write_bytes(source_bytes)
            os.replace(tmp, dest)
            managed[relative] = source_hash
            written.append(relative)
        elif action.action == CONFLICT:
            conflicts.append(relative)
        else:
            kept.append(relative)

    return {
        "written": written,
        "kept": kept,
        "conflicts": conflicts,
        "packages_enabled": enabled,
        "files": len(sources),
    }


async def async_install_assets(
    hass: "HomeAssistant", *, overwrite: bool = False
) -> dict[str, Any]:
    """Skopiuj paczki YAML do `/config/packages` (tylko własne pliki).

    :return: podsumowanie: written / kept / conflicts / packages_enabled.
    """
    store = _store(hass)
    stored = await store.async_load() or {}
    managed = dict(stored.get("files") or {})

    result = await hass.async_add_executor_job(
        _install_sync, Path(hass.config.path()), managed, overwrite
    )
    if result["written"]:
        await store.async_save({"files": managed})

    if result["packages_enabled"]:
        async_delete_issue(hass, DOMAIN, _ISSUE_PACKAGES_MISSING)
    else:
        async_create_issue(
            hass,
            DOMAIN,
            _ISSUE_PACKAGES_MISSING,
            is_fixable=False,
            severity=IssueSeverity.WARNING,
            translation_key=_ISSUE_PACKAGES_MISSING,
        )
    if result["conflicts"]:
        async_create_issue(
            hass,
            DOMAIN,
            _ISSUE_PACKAGES_MODIFIED,
            is_fixable=False,
            severity=IssueSeverity.WARNING,
            translation_key=_ISSUE_PACKAGES_MODIFIED,
            translation_placeholders={"files": ", ".join(result["conflicts"])},
        )
    else:
        async_delete_issue(hass, DOMAIN, _ISSUE_PACKAGES_MODIFIED)

    if result["files"]:
        _LOGGER.debug(
            "Paczki YAML: zapisane=%s, bez zmian=%s, konflikty=%s, packages=%s",
            result["written"],
            result["kept"],
            result["conflicts"],
            result["packages_enabled"],
        )
    return result
