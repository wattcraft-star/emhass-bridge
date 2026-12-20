"""EMHASS Hoymiles Bridge — konfiguracja wpisu (E2: odczyt; E3: setery; E4: transakcja; E10: ceny)."""
from __future__ import annotations

import json
import logging
from datetime import timedelta
from pathlib import Path
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
)
from homeassistant.helpers import selector

from .applier import TransactionApplier
from .assets import async_install_assets
from .balancing_shadow_runtime import BalancingShadowRuntime
from .const import (
    DOMAIN,
    LEGACY_OPTION_KEYS,
    SERVICE_BACKFILL_LEDGER,
    SERVICE_INSTALL_ASSETS,
    SERVICE_PUBLISH_DATA,
    SERVICE_RUN_OPTIMIZATION,
)
from .emhass_client import EmhassClient, EmhassUnavailableError
from .hub import BridgeHub
from .prices import PriceDataError
from .resources import async_sync_frontend_resource
from .setters import SetterRunner

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[str] = [
    "binary_sensor",
    "button",
    "number",
    "select",
    "sensor",
    "switch",
]

_SCHEMA_RUN = vol.Schema({})
_SCHEMA_PUBLISH = vol.Schema({})
_SCHEMA_INSTALL_ASSETS = vol.Schema(
    {
        vol.Optional("overwrite", default=False): selector.BooleanSelector()
    }
)
_SCHEMA_BACKFILL = vol.Schema(
    {
        vol.Optional("days", default=14): vol.All(
            int, vol.Range(min=1, max=60)
        )
    }
)

# Zasób frontendu dowozimy razem z integracją: HACS instaluje wyłącznie
# custom_components, więc bez tego użytkownik musiałby kopiować JS ręcznie.
_FRONTEND_URL = f"/{DOMAIN}_frontend"
_FRONTEND_KEY = f"{DOMAIN}_frontend_registered"
_FRONTEND_JS = "emhass-bridge-dashboard.js"


async def _async_register_frontend(hass: HomeAssistant) -> None:
    """Serwuj JS integracji i zarejestruj go w Lovelace.

    Najpierw zasób w kolekcji Lovelace (tryb storage) przez publiczne API;
    gdy to niedostępne, fallback do ``add_extra_js_url``. Gdy i to zawiedzie,
    zostaje droga ręczna (README) — most działa dalej.
    """
    if hass.data.get(_FRONTEND_KEY):
        return
    try:
        from homeassistant.components.http import StaticPathConfig
    except ImportError as err:  # pragma: no cover - zależy od wersji HA
        _LOGGER.warning("Frontend mostu niedostępny (%s) — dodaj JS ręcznie", err)
        return
    folder = Path(__file__).parent / "frontend"
    if not folder.is_dir():
        return
    # Wersja w URL wymusza świeży bundle po każdej aktualizacji.
    try:
        version = await hass.async_add_executor_job(
            lambda: json.loads(
                (Path(__file__).with_name("manifest.json")).read_text(
                    encoding="utf-8"
                )
            ).get("version", "")
        )
    except Exception:  # noqa: BLE001 - frontend nie może zepsuć setupu
        version = ""
    url = f"{_FRONTEND_URL}/{_FRONTEND_JS}" + (f"?v={version}" if version else "")
    try:
        await hass.http.async_register_static_paths(
            [StaticPathConfig(_FRONTEND_URL, str(folder), False)]
        )
    except Exception as err:  # noqa: BLE001 - frontend nie może zepsuć setupu
        _LOGGER.warning("Nie udało się udostępnić JS mostu: %s", err)
        return
    try:
        synced = await async_sync_frontend_resource(hass, url)
    except Exception as err:  # noqa: BLE001
        _LOGGER.warning("Nie udało się zsynchronizować zasobu Lovelace: %s", err)
        synced = False
    if not synced:
        try:
            from homeassistant.components.frontend import add_extra_js_url
        except ImportError as err:  # pragma: no cover - zależy od wersji HA
            _LOGGER.warning("Frontend mostu niedostępny (%s) — dodaj JS ręcznie", err)
            return
        try:
            add_extra_js_url(hass, url)
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Nie udało się zarejestrować JS mostu: %s", err)
            return
    hass.data[_FRONTEND_KEY] = True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Utwórz hub, dodaj platformy, podłącz listenery, setery i transakcję."""
    hub = BridgeHub(hass, entry)
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = hub
    await _async_register_frontend(hass)
    try:
        await async_install_assets(hass)
    except Exception as err:  # noqa: BLE001 - instalator nie może zepsuć setupu
        _LOGGER.warning("Instalator pakietów YAML nieudany: %s", err)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    await hub.async_setup()
    runner = SetterRunner(hub)
    hub.setter_runner = runner
    runner.async_register()
    entry.async_on_unload(runner.async_unregister)
    applier = TransactionApplier(hub)
    hub.applier = applier
    applier.async_register()
    applier.async_start()
    entry.async_on_unload(applier.async_stop)
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    entry.async_on_unload(hub.async_unload)

    # E10 — klient EMHASS (warstwa cen + wyzwalanie optymalizacji).
    client = EmhassClient(hass)
    hub.emhass_client = client
    client.hub = hub
    # Ogon cen sprzedaży dla dashboardu (RDN odświeżany raz na godzinę).
    hub.async_start_price_tail()
    # Cień balansowania (Faza 2): porównuje decyzje Pythona z YAML-em, ale
    # nie wykonuje żadnych zapisów do EMS.
    shadow_runtime = BalancingShadowRuntime(hub)
    hub.balancing_shadow = shadow_runtime
    await shadow_runtime.async_setup()
    entry.async_on_unload(shadow_runtime.async_stop)
    entry.async_on_unload(_async_register_services(hass, client))
    entry.async_on_unload(_async_register_price_forecast_job(hass, entry))
    return True


def _async_register_price_forecast_job(hass: HomeAssistant, entry: ConfigEntry):
    """Zaplanuj trening modelu prognozy cen (opcjonalnie, rynek RCE).

    Trening pobiera kilkanaście stron API PSE i jedną stronę Open-Meteo, więc
    dzieje się raz na tydzień w tle — nie w każdym cyklu optymalizacji.
    """
    from homeassistant.helpers.event import async_track_time_interval

    async def _async_train(_now=None) -> None:
        from . import rce_forecast

        try:
            await rce_forecast.async_train_forecaster(
                hass,
                latitude=hass.config.latitude,
                longitude=hass.config.longitude,
            )
        except Exception as err:  # noqa: BLE001 — trening nie może zepsuć mostu
            _LOGGER.warning("Trening modelu prognozy cen nieudany: %s", err)

    async def _async_maybe_train(_now=None) -> None:
        """Trenuj tylko gdy opcja jest włączona i model jest nieaktualny."""
        if not entry.options.get("price_forecast_enabled") and not entry.data.get(
            "price_forecast_enabled"
        ):
            return
        await _async_train()

    entry.async_on_unload(
        async_track_time_interval(hass, _async_maybe_train, timedelta(days=7))
    )
    hass.async_create_task(_async_maybe_train())
    return lambda: None


def _async_register_services(hass: HomeAssistant, client: EmhassClient):
    """Zarejestruj usługi warstwy cen i optymalizacji (E10)."""

    async def _async_run_optimization(call: ServiceCall) -> ServiceResponse:
        """Uruchom optymalizację EMHASS z prognozą cen i opublikuj encje."""
        try:
            return await client.async_run_optimization()
        except PriceDataError as err:
            _LOGGER.warning("Warstwa cen: %s", err)
            return {"result": "price_error", "reason": str(err)}
        except EmhassUnavailableError as err:
            _LOGGER.warning("EMHASS niedostępny: %s", err)
            return {"result": "unavailable", "reason": str(err)}

    async def _async_publish_data(call: ServiceCall) -> ServiceResponse:
        """Opublikuj encje planu EMHASS do HA (bez optymalizacji)."""
        try:
            return await client.async_publish_data()
        except EmhassUnavailableError as err:
            _LOGGER.warning("EMHASS niedostępny: %s", err)
            return {"result": "unavailable", "reason": str(err)}

    async def _async_refresh_plan_profit(call: ServiceCall) -> ServiceResponse:
        """Ręczne odświeżanie cache'u zysku planu."""
        domain_data = hass.data.get(DOMAIN, {})
        hub = None
        for entry_id, hub_instance in domain_data.items():
            if hasattr(hub_instance, 'async_refresh_plan_profit'):
                hub = hub_instance
                break
        if hub is None:
            return {"result": "error", "reason": "hub not found"}
        try:
            await hub.async_refresh_plan_profit(force=True)
            return {"result": "ok", "slots": len(hub.plan_profit_slots or [])}
        except Exception as e:
            return {"result": "error", "reason": str(e)}

    async def _async_backfill_ledger(call: ServiceCall) -> ServiceResponse:
        """Uzupełnij bilans energii ze statystyk recordera."""
        domain_data = hass.data.get(DOMAIN, {})
        hub = next(
            (
                item
                for item in domain_data.values()
                if hasattr(item, "async_backfill_ledger")
            ),
            None,
        )
        if hub is None:
            return {"result": "error", "reason": "hub not found"}
        return await hub.async_backfill_ledger(days=call.data.get("days", 14))

    async def _async_install_assets(call: ServiceCall) -> ServiceResponse:
        """Ręczna instalacja/aktualizacja pakietów YAML mostu."""
        return await async_install_assets(
            hass, overwrite=bool(call.data.get("overwrite"))
        )

    def _async_unload() -> None:
        """Wyrejestruj usługi (sprzątanie przy unload wpisu)."""
        hass.services.async_remove(DOMAIN, SERVICE_RUN_OPTIMIZATION)
        hass.services.async_remove(DOMAIN, SERVICE_PUBLISH_DATA)
        hass.services.async_remove(DOMAIN, SERVICE_INSTALL_ASSETS)
        hass.services.async_remove(DOMAIN, SERVICE_BACKFILL_LEDGER)

    hass.services.async_register(
        DOMAIN,
        SERVICE_RUN_OPTIMIZATION,
        _async_run_optimization,
        schema=_SCHEMA_RUN,
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN,
        "refresh_plan_profit",
        _async_refresh_plan_profit,
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_PUBLISH_DATA,
        _async_publish_data,
        schema=_SCHEMA_PUBLISH,
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_INSTALL_ASSETS,
        _async_install_assets,
        schema=_SCHEMA_INSTALL_ASSETS,
        supports_response=SupportsResponse.ONLY,
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_BACKFILL_LEDGER,
        _async_backfill_ledger,
        schema=_SCHEMA_BACKFILL,
        supports_response=SupportsResponse.ONLY,
    )
    return _async_unload


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Migracja wpisu: usuń klucze usuniętej warstwy Energy Wallet.

    Zostawione w opcjach wskazywałyby na nieistniejące encje
    (`sensor.energy_wallet_*`) i powodowały ostrzeżenia w HA/Spook.
    Migracja nigdy nie blokuje setupu: błąd trafia do logu jako warning.
    """
    try:
        legacy_present = bool(
            (set(entry.data) | set(entry.options)) & LEGACY_OPTION_KEYS
        )
        # Ponawiaj także przy minor_version >= 2, jeśli klucze nadal są
        # (np. poprzednia migracja ustawiła wersję, ale nie usunęła opcji).
        if entry.version != 1 or (entry.minor_version >= 2 and not legacy_present):
            return True
        removed = sorted(
            (set(entry.data) | set(entry.options)) & LEGACY_OPTION_KEYS
        )
        options = {
            key: value
            for key, value in entry.options.items()
            if key not in LEGACY_OPTION_KEYS
        }
        try:
            hass.config_entries.async_update_entry(
                entry, options=options, minor_version=2
            )
        except TypeError:  # starsza wersja HA bez minor_version
            hass.config_entries.async_update_entry(entry, options=options)
        if removed:
            _LOGGER.info("Migracja wpisu mostu: usunięto opcje %s", removed)
    except Exception as err:  # noqa: BLE001 - migracja nie może zablokować mostu
        _LOGGER.warning("Migracja wpisu mostu nieudana (pomijam): %s", err)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Wyrejestruj platformy i wpis."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)
    return unload_ok


async def _async_options_updated(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Zmiana opcji = bezpieczne przeładowanie wpisu.

    Wyjątek: same ustawienia EV (id encji ładowarki, encja z mocą,
    przełącznik automatycznego sterowania) — nie dotyką kontraktu ani
    warstwy cen, więc wystarczy odświeżyć stan mostu. Bez tego wyjątku
    przełącznik w dashboardzie znikałby na chwilę przy każdej zmianie.
    """
    hub = hass.data.get(DOMAIN, {}).get(entry.entry_id)
    if hub is not None and hub.apply_ev_options(entry.options):
        return
    await hass.config_entries.async_reload(entry.entry_id)
