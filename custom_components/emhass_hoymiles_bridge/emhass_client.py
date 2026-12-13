"""E10 — klient API EMHASS: wykrywanie add-onu, optymalizacja, publikacja.

Most nie zna taryfy energii ani operatora. Zna tylko **kontrakt**: publikuje
do EMHASS plan (przez encje HA) i odbiera go z powrotem. Ten moduł obsługuje
wyłącznie warstwę transportową:

* wykrycie adresu API EMHASS (z konfiguracji albo przez API Supervisor),
* wywołanie akcji optymalizacji z runtime payloadem cen,
* wywołanie akcji publikacji encji do HA.

Warstwa cen (budowa payloadu) jest w `prices.py` — czysta logika, testowalna
offline. Ten plik to wyłącznie warstwa Home Assistant.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timedelta
from functools import partial
from typing import Any, Mapping

import aiohttp

from homeassistant.const import STATE_OFF, STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.util import dt as dt_util

from .const import (
    CONF_EMHASS_API_TOKEN,
    CONF_EMHASS_URL,
    CONF_OPTIMIZE_ACTION,
    CONF_OPTIMIZE_HORIZON_H,
    CONF_OPTIMIZATION_STEP_MIN,
    DEFAULT_OPTIMIZATION_STEP_MIN,
    CONF_PRICE_FALLBACK,
    CONF_PRICE_FORECAST_ENABLED,
    CONF_PRICE_TAIL_SOURCE,
    CONF_PRICE_FORECAST_PV_AZIMUTH,
    CONF_PRICE_FORECAST_PV_TILT,
    CONF_PRICE_FORECAST_PV_KWP,
    CONF_PRICE_FORECAST_PV_SOURCE,
    CONF_PRICE_FORECAST_PV_EFFICIENCY,
    CONF_PRICE_FORECAST_USE_OWN_PV,
    CONF_INVERTER_RATED_POWER_KW,
    CONF_PRICE_FORECAST_PV_USE_OPENMETEO_FALLBACK,
    CONF_PRICE_FORECAST_LONGITUDE,
    CONF_PRICE_FORECAST_LATITUDE,
    CONF_PV_FORECAST_ENABLED,
    CONF_PV_FORECAST_SENSOR,
    CONF_SOC_NOW,
    CONF_SELL_PRICE_MODE,
    SELL_MODE_NONE,
    CONF_BUY_PRICE_MODE,
    BUY_MODE_AUTO,
    BUY_MODE_RCE,
    ENTITY_PEP_PRICE_FORECAST,
    ENTITY_PEP_SELL_PRICE,
    CONTRACT_PROBE_ENTITY,
    DEFAULT_EMHASS_API_TOKEN,
    DEFAULT_EMHASS_URL,
    DEFAULT_OPTIMIZE_ACTION,
    DEFAULT_OPTIMIZE_HORIZON_H,
    DEFAULT_PRICE_FALLBACK,
    DEFAULT_PRICE_FORECAST_ENABLED,
    DEFAULT_PRICE_TAIL_SOURCE,
    DEFAULT_PRICE_FORECAST_PV_AZIMUTH,
    DEFAULT_PRICE_FORECAST_PV_TILT,
    DEFAULT_PRICE_FORECAST_PV_SOURCE,
    DEFAULT_INVERTER_RATED_POWER_KW,
    DEFAULT_PRICE_FORECAST_PV_USE_OPENMETEO_FALLBACK,
    DEFAULT_PRICE_FORECAST_PV_EFFICIENCY,
    DEFAULT_PRICE_FORECAST_USE_OWN_PV,
    DEFAULT_PV_FORECAST_ENABLED,
    DEFAULT_PV_FORECAST_SENSOR,
    DEFAULT_SOC_NOW,
    DOMAIN,
    OPTIMIZE_ACTION_DAYAHEAD,
    PV_FORECAST_SOURCE_SOLAR_FORECAST,
    PV_FORECAST_SWITCH,
)
from . import costfun as costfun_logic
from . import publish_status as publish_logic
from .plan import to_float
from .pv_forecast import (
    build_pv_payload,
    classify_pv_forecast_sources,
    fetch_forecast_solar_pv,
    fetch_openmeteo_pv,
    merge_pv_forecasts,
    normalize_pv_forecast,
    pv_forecast_blocker,
    pv_to_ghi_equivalent,
)
from .prices import (
    KEY_BUY,
    KEY_START,
    SALE_MODE_RCE,
    PROFILE_DAYS,
    PriceDataError,
    build_price_payload,
    build_sell_series,
    build_typical_day_profile,
    buys_at_market_price,
    coverage,
    fill_price_tail,
    fill_with_prediction,
    format_timestamp,
    KEY_PV_ESTIMATE,
    KEY_PERIOD_START,
    parse_timestamp,
    PROFILE_SLOT_MIN,
    normalize_forecast,
    summarize_payload,
)
from .prices_forecast import (
    build_same_weekday_profile,
    normalize_rdn_forecast,
)

_LOGGER = logging.getLogger(__name__)

# Port API EMHASS w add-onie (ten sam, co w supervisor_get_addon: network).
DEFAULT_EMHASS_PORT = 5000

# Timeout pojedynczego żądania do EMHASS [s]. Optymalizacja day-ahead
# potrafi trwać kilkanaście sekund (PV + solver), więc duży zapas.
REQUEST_TIMEOUT_S = 120

# Ile razy próbujemy wykryć add-on EMHASS, zanim poddamy.
DISCOVERY_ATTEMPTS = 3

# Ponowienia żądania, gdy klient WebSocket EMHASS właśnie się podłącza
# (po restarcie Core). Timeout reconnectu w EMHASS to 15 s, a samo
# połączenie dochodzi do skutku po ok. 60 s — stąd cztery próby
# z narastającym odstępem (łącznie ~90 s).
RECONNECT_ATTEMPTS = 4
RECONNECT_BACKOFF_S = (15, 30, 45)

# Maksymalny wiek stanu SOC [s], przy którym wysyłamy go jako `soc_init`.
# Mostek liczy plan co 15 min, więc starsza wartość to już inny stan
# baterii — wolimy nie wysyłać nic, niż wpisać do planu nieaktualny SOC.
SOC_INIT_MAX_AGE_S = 1800


def _is_retryable_status(status: int) -> bool:
    """Czy odpowiedź EMHASS jest warta ponowienia?

    * **5xx** — błąd po stronie add-onu. Najczęstszy przypadek: klient
      WebSocket EMHASS nie dołączył jeszcze do Core po restarcie
      (wewnętrzny timeout 15 s, wyjątek „Reconnection timed out"), więc
      pierwsze żądanie kończy się HTTP 500, a następne przechodzą.
      Odpowiedź 5xx nie zawiera w sobie przyczyny — to generyczna
      strona błędu Flaska — więc rozpoznajemy ją po statusie.
    * **4xx** — błąd żądania albo konfiguracji (np. „Passed data from
      CSV is not long enough"). Powtórzenie identycznego żądania nic
      nie da, więc przerywamy od razu.
    """
    return status >= 500


class EmhassUnavailableError(Exception):
    """EMHASS nie odpowiada albo nie jest skonfigurowany."""


async def async_set_pv_forecast_switch(hass: HomeAssistant, enabled: bool) -> bool:
    """Ustaw przełącznik wysyłki prognozy PV w opcjach integracji.

    Przełącznik żyje teraz w opcjach wpisu konfiguracyjnego mostu (nie w
    YAML-owym input_boolean). Aktualizacja opcji przeładowuje integrację
    (poza ustawieniami EV), więc przełącznik aktualizuje się w UI integracji.

    Dla kompatybilności wstecznej: jeśli encja `input_boolean.emhass_pv_forecast_enabled`
    wciąż istnieje (stara paczka YAML), aktualizujemy też jej stan.

    :return: True, gdy stan opcji jest teraz zgodny z `enabled`.
    """
    entries = hass.config_entries.async_entries("emhass_hoymiles_bridge")
    if entries:
        entry = entries[0]
        new_options = {**entry.options, CONF_PV_FORECAST_ENABLED: bool(enabled)}
        hass.config_entries.async_update_entry(entry, options=new_options)
    # Backward compat: aktualizuj też input_boolean, jeśli wciąż istnieje.
    state = hass.states.get(PV_FORECAST_SWITCH)
    if state is not None:
        target = STATE_ON if enabled else STATE_OFF
        if state.state != target:
            try:
                await hass.services.async_call(
                    "input_boolean",
                    "turn_on" if enabled else "turn_off",
                    {"entity_id": PV_FORECAST_SWITCH},
                    blocking=True,
                )
            except Exception as err:  # noqa: BLE001 — helper może nie istnieć
                _LOGGER.debug(
                    "Nie udało się ustawić %s na %s: %s",
                    PV_FORECAST_SWITCH,
                    target,
                    err,
                )
    return True


class EmhassClient:
    """Transport do API EMHASS (add-on lub samodzielny kontener)."""

    def __init__(self, hass: HomeAssistant) -> None:
        """Klient powiązany z instancją HA."""
        self.hass = hass
        self._url: str | None = None
        # Raport z ostatniego przebiegu warstwy cen (pokrycie horyzontu,
        # źródło wypełnienia ogona) — do pokazania w encji statusu.
        self.last_price_report: dict[str, Any] = {}
        self.last_pv_report: dict[str, Any] = {}
        # Ostatni faktycznie użyty `costfun` (i powód wyboru) do atrybutów
        # selektora funkcji celu.
        self.last_costfun: dict[str, Any] | None = None
        # Moment (UTC) ostatniej **zakończonej** optymalizacji EMHASS.
        # Źródło proweniencji planu: publikacja kontraktu starsza niż ten
        # znacznik oznacza, że plan w HA pochodzi ze starszego przebiegu.
        self.last_optim_at: datetime | None = None

    # ------------------------------------------------------------- adres API
    @property
    def url(self) -> str | None:
        """Wyznaczony adres API EMHASS albo None."""
        return self._url

    def configured_url(self) -> str:
        """Adres z konfiguracji wpisu (pusty = brak jawnego ustawienia)."""
        entries = self.hass.config_entries.async_entries("emhass_hoymiles_bridge")
        for entry in entries:
            value = entry.options.get(
                CONF_EMHASS_URL, entry.data.get(CONF_EMHASS_URL, "")
            )
            if value:
                return str(value).rstrip("/")
        return DEFAULT_EMHASS_URL

    def configured_api_token(self) -> str:
        """Token API EMHASS z konfiguracji wpisu (pusty = brak uwierzytelnienia)."""
        entries = self.hass.config_entries.async_entries("emhass_hoymiles_bridge")
        for entry in entries:
            value = entry.options.get(
                CONF_EMHASS_API_TOKEN, entry.data.get(CONF_EMHASS_API_TOKEN, "")
            )
            if value:
                return str(value).strip()
        return DEFAULT_EMHASS_API_TOKEN

    def _auth_headers(self) -> dict[str, str]:
        """Nagłówki uwierzytelnienia dla EMHASS v0.18.11+."""
        token = self.configured_api_token()
        if token:
            return {"Authorization": f"Bearer {token}"}
        return {}

    def soc_now_entity(self) -> str:
        """Encja z bieżącym SOC baterii (opcja mostu, domyślnie BMS)."""
        entries = self.hass.config_entries.async_entries(DOMAIN)
        for entry in entries:
            value = entry.options.get(CONF_SOC_NOW, entry.data.get(CONF_SOC_NOW, ""))
            if value:
                return str(value)
        return DEFAULT_SOC_NOW

    def _soc_init(self) -> float | None:
        """Bieżący SOC jako ułamek 0..1 albo None (nie wysyłamy).

        None, gdy encja nie istnieje, nie ma stanu liczbowego, jest starsza
        niż `SOC_INIT_MAX_AGE_S` albo wartość wypada poza zakres — wtedy
        EMHASS liczy plan od `battery_target_state_of_charge`, tak jak
        dotąd, zamiast od nieaktualnej liczby.
        """
        state = self.hass.states.get(self.soc_now_entity())
        if state is None:
            return None
        try:
            value = float(state.state)
        except (TypeError, ValueError):
            return None
        if state.attributes.get("unit_of_measurement") == "%" or value > 1.0:
            value /= 100.0
        if not 0.0 <= value <= 1.0:
            return None
        age_s = (_now() - state.last_updated).total_seconds()
        if age_s > SOC_INIT_MAX_AGE_S:
            return None
        return round(value, 4)

    async def async_resolve_url(self) -> str | None:
        """Adres API EMHASS: konfiguracja → wykrycie add-onu → None."""
        configured = self.configured_url()
        if configured:
            self._url = configured
            return self._url
        discovered = await self.async_discover_url()
        if discovered:
            self._url = discovered
            return self._url
        self._url = None
        return None

    async def async_discover_url(self) -> str | None:
        """Wykryj add-on EMHASS przez integrację `hassio`.

        Integracja `hassio` w Core zna listę zainstalowanych add-onów
        Supervisora wraz z ich slugiem. Nazwa hosta add-onu w sieci
        wewnętrznej Supervisora to slug z podkreśleniami zamienionymi na
        myślniki (`5b918bf2_emhass` -> `5b918bf2-emhass`), a port API
        bierzemy z deklaracji `network` add-onu.

        Wszystko jest chronione wyjątkiem — brak integracji `hassio`
        (Docker standalone, testy) nie może wywrócić integracji mostu.
        """
        try:
            from homeassistant.components import hassio as hassio_module
        except ImportError:
            _LOGGER.info(
                "Wykrycie add-onu EMHASS: integracja hassio niedostępna — "
                "ustaw adres API w opcjach integracji"
            )
            return None

        try:
            addons = hassio_module.get_addons_list(self.hass)
        except Exception as err:  # noqa: BLE001 - wykrywanie jest best-effort
            _LOGGER.info(
                "Wykrycie add-onu EMHASS: nie udało się pobrać listy "
                "add-onów (%s) — ustaw adres API w opcjach integracji",
                err,
            )
            return None

        url = self._url_from_addons(addons)
        if url:
            _LOGGER.info("Wykryto add-on EMHASS pod adresem %s", url)
            return url
        _LOGGER.info(
            "Wykrycie add-onu EMHASS: brak add-onu o nazwie zawierającej "
            "'emhass' — ustaw adres API w opcjach integracji"
        )
        return None

    def _url_from_addons(self, addons: Any) -> str | None:
        """Adres API EMHASS z listy add-onów Supervisora.

        `get_addons_list()` zwraca listę słowników z kluczami m.in.
        `slug`, `name` i `network` (mapa `port/tcp` -> port). Nazwa hosta
        w sieci Supervisora to slug z `_` zamienionymi na `-`.
        """
        if not isinstance(addons, (list, tuple)):
            return None
        for addon in addons:
            if not isinstance(addon, dict):
                continue
            slug = str(addon.get("slug", ""))
            name = f"{addon.get('name', '')} {slug}".lower()
            if "emhass" not in name:
                continue
            if not slug:
                continue
            hostname = slug.replace("_", "-")
            port = DEFAULT_EMHASS_PORT
            network = addon.get("network")
            if isinstance(network, dict):
                for key, value in network.items():
                    if key.endswith("/tcp") and isinstance(value, int):
                        port = value
                        break
            return f"http://{hostname}:{port}"
        return None

    # ------------------------------------------------------------ żądania HTTP
    async def async_post_action(
        self, action: str, payload: dict[str, Any] | None = None
    ) -> str:
        """POST /action/<action> → tekst odpowiedzi.

        Przy restarcie Core klient WebSocket EMHASS traci połączenie, a
        jego kolejna próba kończy się timeoutem 15 s i wyjątkiem
        „Reconnection timed out" — z perspektywy API add-onu objawia się
        to HTTP 500 z generyczną stroną błędu Flaska (przyczyny nie da
        się odczytać z odpowiedzi). Dlatego każdą odpowiedź 5xx ponawiamy
        z narastającym odstępem, zamiast czekać do następnego cyklu
        15-minutowego. Odpowiedzi 4xx (błąd żądania albo konfiguracji)
        przerywają od razu — powtórzenie nic by nie dało.
        """
        url = self._url or await self.async_resolve_url()
        if not url:
            raise EmhassUnavailableError(
                "brak adresu API EMHASS (ustaw w opcjach integracji)"
            )
        session = async_get_clientsession(self.hass)
        endpoint = f"{url}/action/{action}"
        last_error: str = ""
        for attempt in range(RECONNECT_ATTEMPTS):
            try:
                async with session.post(
                    endpoint,
                    json=payload or {},
                    headers=self._auth_headers(),
                    timeout=aiohttp.ClientTimeout(total=REQUEST_TIMEOUT_S),
                ) as response:
                    body = await response.text()
                    if response.status == 200:
                        return body
                    last_error = f"HTTP {response.status}: {body[:200]}"
                    if not _is_retryable_status(response.status):
                        raise EmhassUnavailableError(
                            f"EMHASS {action} zwrócił {last_error}"
                        )
            except aiohttp.ClientError as err:
                last_error = f"nieosiągalny: {err}"
            except TimeoutError as err:
                last_error = f"przekroczył {REQUEST_TIMEOUT_S} s: {err}"
            if attempt < RECONNECT_ATTEMPTS - 1:
                delay = RECONNECT_BACKOFF_S[
                    min(attempt, len(RECONNECT_BACKOFF_S) - 1)
                ]
                _LOGGER.warning(
                    "EMHASS %s: %s — ponawiam za %s s",
                    action, last_error, delay,
                )
                await asyncio.sleep(delay)
        raise EmhassUnavailableError(f"EMHASS {action} nie powiodło się: {last_error}")

    async def _async_get_json_result(
        self, path: str, *, timeout_s: float = 60.0
    ) -> tuple[Any | None, str | None]:
        """GET /api/v1/<path> → (JSON, None) albo (None, powód niepowodzenia).

        `async_get_json` oddaje samo JSON i gubi przyczynę — dla planu chcemy
        wiedzieć, czy to brak URL-a, HTTP != 200, timeout, błąd sieci czy
        niepoprawny JSON. Powód jest krótkim tekstem do logu; treści
        odpowiedzi nie doklejamy (log ma zostać czytelny).
        """
        url = self._url or await self.async_resolve_url()
        if not url:
            return None, "brak adresu EMHASS (URL nie skonfigurowany)"
        session = async_get_clientsession(self.hass)
        try:
            async with session.get(
                f"{url}/{path.lstrip('/')}",
                headers=self._auth_headers(),
                timeout=aiohttp.ClientTimeout(total=timeout_s),
            ) as response:
                if response.status != 200:
                    return None, f"HTTP {response.status}"
                try:
                    return await response.json(), None
                except aiohttp.ContentTypeError as err:
                    return None, f"odpowiedź nie jest JSON: {err}"
                except ValueError as err:
                    return None, f"niepoprawny JSON: {err}"
        except TimeoutError as err:
            return None, f"timeout po {timeout_s:g} s: {err}"
        except aiohttp.ClientError as err:
            return None, f"błąd połączenia: {type(err).__name__}: {err}"

    async def async_get_json(self, path: str) -> dict[str, Any] | None:
        """GET /api/v1/<path> → JSON albo None."""
        data, _reason = await self._async_get_json_result(path)
        return data

    async def async_get_emhass_config(self) -> dict[str, Any] | None:
        """GET /get-config → pełna konfiguracja EMHASS (top-level keys).

        Używane do odczytu `optimization_time_step` (w minutach) —
        pojedyncze źródło prawdy dla kroku optymalizacji. Endpoint
        zwraca dict z kluczami konfiguracji (nie pod /api/v1/).
        """
        url = self._url or await self.async_resolve_url()
        if not url:
            return None
        session = async_get_clientsession(self.hass)
        try:
            async with session.get(
                f"{url}/get-config",
                headers=self._auth_headers(),
                timeout=aiohttp.ClientTimeout(total=30),
            ) as response:
                if response.status != 200:
                    return None
                return await response.json()
        except (aiohttp.ClientError, TimeoutError, ValueError):
            return None

    # ------------------------------------------------------- optymalizacja
    async def async_run_optimization(self) -> dict[str, Any]:
        """Optymalizacja EMHASS z prognozą cen.

        Kolejność: budowa payloadu cen → optymalizacja → wymuszenie
        publikacji. Sama optymalizacja **nie wystarcza**: przy włączonym
        `continual_publish` EMHASS zapisuje wynik do plików i wrzuca go do
        HA dopiero własną pętlą (co 30 min) — plan w dashboardzie pozostawał
        wtedy o jeden cykl za stary, z nieaktualnymi cenami. Dlatego po
        przebiegu sprawdzamy świeżość kontraktu i w razie potrzeby wołamy
        `publish-data`.

        `publish-data` pozostaje też osobną usługą, bo po restarcie Home
        Assistant encje planu znikaja (publikowane przez WebSocket bez
        wpisu w rejestrze encji) i trzeba je odtworzyc.
        """
        _LOGGER.warning("async_run_optimization: START")
        result: dict[str, Any] = {"result": "failed"}
        optim_started_at = _now()

        payload: dict[str, Any] = {}

        # --- warstwa cen -------------------------------------------------
        try:
            prices, price_report = await self.async_build_price_payload()
        except PriceDataError as err:
            if not self._price_fallback():
                raise
            # Awaria dostawcy cen nie może wyłączać planu. Optymalizacja
            # zachodzi bez runtime parametrów cen, więc EMHASS używa własnej
            # konfiguracji taryfy (`load_cost_forecast_method`). Plan pozostaje
            # świeży, a most zachowuje kontrakt — tylko wycena jest przybliżona.
            _LOGGER.warning(
                "Warstwa cen niedostępna (%s) — optymalizacja bez runtime cen, "
                "EMHASS użyje własnej konfiguracji taryfy",
                err,
            )
            result["price_fallback"] = True
            result["price_reason"] = str(err)
            self.last_price_report = {
                "coverage": "fallback",
                "reason": str(err),
            }
        else:
            if prices is None:
                result["reason"] = "price_layer_disabled"
                self.last_price_report = {"coverage": "disabled"}
                return result
            payload.update(prices)
            result["price_summary"] = summarize_payload(prices)
            result.update(price_report)
            self.last_price_report = dict(price_report)
            if price_report.get("coverage") in ("short", "tail_filled"):
                _LOGGER.info(
                    "Ogon horyzontu cen wypełniony (brakuje %.2f h): "
                    "zakup=%s, sprzedaż=%s",
                    price_report.get("missing_h", 0.0),
                    price_report.get("buy_tail_source", "?"),
                    price_report.get("sell_tail_source", "?"),
                )

        # --- warstwa prognozy PV -----------------------------------------
        # Wysyłana tylko przy włączonym `emhass_pv_forecast_enabled` —
        # wtedy EMHASS nie pobiera prognozy sam (limit API Solcast).
        # Gdy przełącznik jest wyłączony albo wskazane źródło jest wadliwe,
        # `pv_power_forecast` nie trafia do payloadu w ogóle, a EMHASS
        # używa własnej metody prognozy.
        if await self._sync_pv_forecast_switch():
            try:
                pv = await self.async_build_pv_payload()
            except PriceDataError as err:
                # Brak prognozy PV nie blokuje optymalizacji — EMHASS użyje
                # własnej metody prognozy.
                _LOGGER.warning(
                    "Prognoza PV niedostępna (%s) — EMHASS użyje własnej metody "
                    "prognozy",
                    err,
                )
                result["pv_reason"] = str(err)
            else:
                if pv is not None:
                    payload["pv_power_forecast"] = pv
                    result["pv_points"] = len(pv)
                    for key, value in self.last_pv_report.items():
                        result[f"pv_{key}"] = value
        else:
            result["pv_reason"] = "wysyłka prognozy PV wyłączona"

        # --- funkcja celu EMHASS -----------------------------------------
        # Domyślnie `keep` — bez parametru w payloadcie, czyli dokładnie
        # tak jak dotąd (EMHASS używa konfiguracji add-onu). Dopiero wybór
        # `auto`/`cost`/`profit`/`self-consumption` przejmuje costfun.
        selected = self.hub.cost_function if self.hub else costfun_logic.KEEP
        costfun, reason = costfun_logic.resolve_cost_function(
            payload.get("load_cost_forecast"),
            payload.get("prod_price_forecast"),
            selected,
            now=dt_util.now(),
        )
        self.last_costfun = {
            "value": costfun,
            "reason": reason,
            "at": _now().isoformat(),
        }
        result["costfun"] = costfun or costfun_logic.KEEP
        result["costfun_reason"] = reason
        if costfun:
            payload["costfun"] = costfun

        # --- stan początkowy baterii ------------------------------------
        # Bez `soc_init` EMHASS przyjmuje `battery_target_state_of_charge`
        # jako punkt startowy — plan zaczynał się od fikcyjnych 60 %.
        # `soc_final` celowo nie wysyłamy: EMHASS ustawi je wtedy równe
        # `soc_init`, czyli horyzont domknie się tam, gdzie bateria jest
        # realnie, bez sztucznego celu 60 % na końcu doby.
        soc_init = self._soc_init()
        if soc_init is not None:
            payload["soc_init"] = soc_init
            result["soc_init"] = soc_init
        else:
            result["soc_init_reason"] = "brak lub nieświeży SOC"

        # --- dynamiczna podłoga SOC (przełącznik mostu) -------------------
        # Przy przełączniku ON nadpisujemy parametry baterii na czas tego
        # biegu (runtimeparams). Przy OFF EMHASS zostaje przy własnym
        # configu — żadnego z poniższych kluczy nie wysyłamy.
        if self.hub is not None and self.hub.dynamic_soc_floor_enabled:
            dyn = self.hub.dynamic_soc_floor_result()
            if dyn:
                floor_ratio = round(float(dyn["floor"]) / 100.0, 4)
                payload["battery_minimum_state_of_charge"] = floor_ratio
                payload["battery_soc_deficit_threshold"] = floor_ratio
                payload["battery_soc_deficit_cost"] = (
                    1.0 if dyn["winter"] else 0.4
                )
                try:
                    soc_pct = float(self.hub.plan().soc_now)
                except (TypeError, ValueError, AttributeError):
                    soc_pct = 0.0
                soc_pct = min(max(soc_pct, 0.0), 100.0)
                final_ratio = (
                    floor_ratio
                    if dyn["winter"]
                    else max(1.0 - soc_pct / 100.0, floor_ratio)
                )
                payload["soc_final"] = round(final_ratio, 4)
                result["dynamic_soc_floor"] = dyn["floor"]
                result["dynamic_soc_floor_reason"] = dyn["reason"]

        # --- parametry runtime dla naive-mpc-optim -------------------------
        # EMHASS traktuje `prediction_horizon` jako liczbę kroków czasowych
        # (nie godzin). Krok optymalizacji jest wybierany w opcjach mostu —
        # to samo źródło prawdy, co harmonogram MPC w hub.py.
        try:
            time_step_min = int(
                self._option(CONF_OPTIMIZATION_STEP_MIN, DEFAULT_OPTIMIZATION_STEP_MIN)
            )
        except (TypeError, ValueError):
            time_step_min = DEFAULT_OPTIMIZATION_STEP_MIN
        if time_step_min <= 0:
            time_step_min = DEFAULT_OPTIMIZATION_STEP_MIN
        horizon_h = self._horizon_h()
        prediction_horizon = int(round(horizon_h * 60.0 / time_step_min))
        if prediction_horizon < 1:
            prediction_horizon = 1
        payload["optimization_time_step"] = time_step_min
        payload["prediction_horizon"] = prediction_horizon
        result["prediction_horizon"] = prediction_horizon
        result["time_step_min"] = time_step_min

        action = self._optimize_action()
        body = await self.async_post_action(action, payload)
        result["action"] = action
        result["optimize_body"] = body[:400]
        result["result"] = "optimized"
        # Znacznik proweniencji: plan w HA ma pochodzić z tego przebiegu.
        # Ustawiamy go **po** wymuszonym `publish-data`, aby publikacja
        # kontraktu nastąpiła nie wcześniej niż sam przebieg.
        publish = await self.async_ensure_published(fresh_after=optim_started_at)
        # `published` zostaje jako alias dotychczasowego pola (kompatybilność),
        # ale wynik niesie też jawny status i powód — bez mylenia go z błędem.
        result["published"] = publish["confirmed"]
        result["published_confirmed"] = publish["confirmed"]
        result["publish_status"] = publish["status"]
        result["publish_note"] = publish["note"]
        try:
            result["plan_fresh"] = (
                bool(self.hub.plan().emhass_fresh) if self.hub else None
            )
        except Exception:  # noqa: BLE001 — brak planu nie psuje wyniku optymalizacji
            result["plan_fresh"] = None
        # Odśwież plan profit, żeby sensory z zyskiem (current_slot / horizon)
        # miały dane z cost_profit z /api/v1/plan po każdej optymalizacji.
        _LOGGER.debug("async_run_optimization: hub = %s, hub.async_refresh_plan_profit = %s, hub is None = %s", self.hub, getattr(self.hub, 'async_refresh_plan_profit', None), self.hub is None)
        if self.hub is not None:
            _LOGGER.debug("async_run_optimization: calling hub.async_refresh_plan_profit()")
            await self.hub.async_refresh_plan_profit(force=True)
        else:
            _LOGGER.debug("async_run_optimization: hub is None, skipping async_refresh_plan_profit")
        self.last_optim_at = _now()
        if self.hub is not None:
            summary = {
                key: result.get(key)
                for key in (
                    "result", "costfun", "costfun_reason", "publish_status",
                    "plan_fresh", "soc_init", "prediction_horizon",
                    "time_step_min", "coverage", "missing_h", "pv_points",
                    "price_fallback", "dynamic_soc_floor",
                )
            }
            summary["last_optim_at"] = self.last_optim_at.isoformat()
            self.hub.set_last_emhass_result(summary)
            self.hub.record_decision(
                "emhass_mpc",
                str(result.get("result", "failed")),
                str(result.get("costfun_reason") or result.get("reason") or ""),
                {
                    "costfun": result.get("costfun"),
                    "publish_status": result.get("publish_status"),
                    "plan_fresh": result.get("plan_fresh"),
                    "soc_init": result.get("soc_init"),
                    "prediction_horizon": result.get("prediction_horizon"),
                },
            )
        return result

    async def async_build_pv_payload(self) -> dict[str, float] | None:
        """Runtime payload prognozy PV (None = nie wysyłamy).

        Wysyłamy tylko wtedy, gdy użytkownik włączył przełącznik
        `emhass_pv_forecast_enabled` — czyli gdy ma własne źródło prognozy
        PV w HA (np. integrację Solcast z HACS). Dzięki temu EMHASS nie
        pobiera prognozy sam i nie zuzywa limitu API podwojnie.

        Gdy przełącznik jest wyłączony, EMHASS używa własnej metody
        prognozy (`weather_forecast_method`).

        Źródło może być listą sensorów — integracja Solcast trzyma osobne
        encje na dziś i na jutro, a horyzont EMHASS musi być ciągły.
        Opcja `price_forecast_pv_source` wybiera źródło: `solcast` (encje
        HA) albo `forecast.solar` (zewnętrzne API, bez encji w HA).
        """
        if not self._pv_forecast_enabled():
            return None

        source = self._pv_forecast_source()
        entries: list[dict[str, Any]] = []

        if source == PV_FORECAST_SOURCE_SOLAR_FORECAST:
            kwp = self._price_forecast_pv_kwp()
            if kwp <= 0:
                raise PriceDataError(
                    "forecast.solar: nie ustawiono mocy instalacji PV (kWp)"
                )
            latitude, longitude = self._price_forecast_coordinates()
            tilt = float(
                self._option(
                    CONF_PRICE_FORECAST_PV_TILT,
                    DEFAULT_PRICE_FORECAST_PV_TILT,
                )
            )
            azimuth = float(
                self._option(
                    CONF_PRICE_FORECAST_PV_AZIMUTH,
                    DEFAULT_PRICE_FORECAST_PV_AZIMUTH,
                )
            )
            entries = await fetch_forecast_solar_pv(
                async_get_clientsession(self.hass),
                latitude,
                longitude,
                tilt,
                azimuth,
                kwp * 1000.0,
                now=_now(),
                horizon_h=self._horizon_h(),
                tz=dt_util.get_default_time_zone(),
            )
            if not entries:
                raise PriceDataError("forecast.solar nie zwrócił prognozy PV")
        else:
            sensor_ids = self._pv_forecast_sensors()
            if not sensor_ids:
                return None
            for sensor_id in sensor_ids:
                state = self.hass.states.get(sensor_id)
                if state is None:
                    raise PriceDataError(f"brak encji prognozy PV: {sensor_id}")
                raw = state.attributes.get("detailedForecast")
                if raw is None:
                    raise PriceDataError(
                        f"encja {sensor_id} nie ma atrybutu `detailedForecast`"
                    )
                normalized = normalize_pv_forecast(
                    raw,
                    source=sensor_id,
                    unit=state.attributes.get("unit_of_measurement"),
                )
                entries.extend(normalized)

        primary_points = len(entries)
        report: dict[str, Any] = {"primary_points": primary_points}

        # --- Fallback Open-Meteo: uzupełnij brakujące sloty PV ---------------
        # Solcast i forecast.solar dostarczają tylko ok. 2 dni prognozy.
        # Jeśli horyzont jest dłuższy, brakujące godziny wypełniamy
        # z Open-Meteo.
        # Fallback ma sens wyłącznie wtedy, gdy primary (Solcast) nie pokrywa
        # całego horyzontu — merge_pv_forecasts dokleja wyłącznie ogon po
        # ostatnim slocie primary, więc przy pełnym pokryciu zapytanie byłoby
        # zbędne (i tylko generowało wpisy o błędach Open-Meteo w logu).
        if bool(self._option(CONF_PRICE_FORECAST_PV_USE_OPENMETEO_FALLBACK, DEFAULT_PRICE_FORECAST_PV_USE_OPENMETEO_FALLBACK)):
            try:
                kwp = self._price_forecast_pv_kwp()
                now = _now()
                horizon_h = self._horizon_h()
                horizon_end = now + timedelta(hours=horizon_h)
                primary_end = max(
                    (entry["start"] for entry in entries), default=None
                )
                if primary_end is not None and primary_end >= horizon_end:
                    _LOGGER.debug(
                        "Fallback Open-Meteo PV pominięty — primary pokrywa "
                        "horyzont do %s",
                        primary_end.isoformat(),
                    )
                elif kwp > 0:
                    latitude, longitude = self._price_forecast_coordinates()
                    tilt = float(
                        self._option(
                            CONF_PRICE_FORECAST_PV_TILT,
                            DEFAULT_PRICE_FORECAST_PV_TILT,
                        )
                    )
                    azimuth = float(
                        self._option(
                            CONF_PRICE_FORECAST_PV_AZIMUTH,
                            DEFAULT_PRICE_FORECAST_PV_AZIMUTH,
                        )
                    )
                    session = async_get_clientsession(self.hass)
                    tz = dt_util.get_default_time_zone()
                    # Moc AC falownika ogranicza clipping w modelu pvlib.
                    # Ta sama wartość, której używa reszta mostu.
                    rated_kw = self._option(
                        CONF_INVERTER_RATED_POWER_KW,
                        DEFAULT_INVERTER_RATED_POWER_KW,
                    )
                    try:
                        ac_power_w = float(rated_kw) * 1000.0
                    except (TypeError, ValueError):
                        ac_power_w = None
                    fallback_entries = await fetch_openmeteo_pv(
                        session,
                        latitude=latitude,
                        longitude=longitude,
                        peak_power_w=kwp * 1000.0,
                        now=now,
                        horizon_h=horizon_h,
                        tz=tz,
                        tilt_deg=tilt,
                        azimuth_deg=azimuth,
                        ac_power_w=ac_power_w,
                        hass=self.hass,
                    )
                    if fallback_entries:
                        entries = merge_pv_forecasts(
                            entries,
                            fallback_entries,
                            horizon_end=horizon_end,
                            tz=tz,
                            step_min=PROFILE_SLOT_MIN,
                        )
                        report["fallback_points"] = len(fallback_entries)
                        report["fallback_peak_w"] = round(
                            max(e["power"] for e in fallback_entries), 1
                        )
                        report["tail_points"] = len(entries) - primary_points
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning(
                    "Fallback Open-Meteo PV nie powiódł się: %s", err
                )

        self.last_pv_report = report
        return build_pv_payload(
            entries, now=_now(), horizon_h=self._horizon_h()
        )

    async def async_ensure_published(
        self, fresh_after: datetime | None = None
    ) -> dict[str, Any]:
        """Upewnij się, że encje planu EMHASS istnieją i są świeże w HA.

        Encje EMHASS (`sensor.p_batt_forecast` i pozostałe) są publikowane
        przez WebSocket **bez wpisu w rejestrze encji** — dlatego znikają
        przy każdym restarcie Core i odtwarzają się dopiero przy
        ponownej publikacji. Przy restarcie WebSocket klienta EMHASS
        pierwsza próba publikacji potrafi się urwać w połowie (klient
        właśnie się podłącza), zostawiając plan bez encji.

        Ten fallback wykrywa brak encji **albo ich nieświeżość** i ponawia
        publikację. Sama optymalizacja NIE wystarcza: przy włączonym
        `continual_publish` EMHASS zapisuje wynik do plików i wrzuca do HA
        dopiero własną pętlą (co 30 min) — plan w dashboardzie pozostawał
        wtedy o jeden cykl za stary, z nieaktualnymi cenami.

        :param fresh_after: znacznik czasu (UTC) sprzed optymalizacji —
            plan uznajemy za świeży tylko wtedy, gdy encja zmieniła się
            po tym momencie.
        :return: słownik `confirmed` / `status` / `note` (bez zmiany gwarancji).
        """
        def _classify(probe: Any, *, call_ok: bool = True) -> dict[str, Any]:
            return publish_logic.classify_publication(
                exists=probe is not None,
                state=probe.state if probe is not None else None,
                last_updated=(
                    getattr(probe, "last_updated", None) if probe is not None else None
                ),
                last_reported=(
                    getattr(probe, "last_reported", None) if probe is not None else None
                ),
                fresh_after=fresh_after,
                call_ok=call_ok,
            )

        probe = self.hass.states.get(CONTRACT_PROBE_ENTITY)
        first = _classify(probe)
        if first["confirmed"]:
            return first
        try:
            await self.async_post_action("publish-data", {})
        except EmhassUnavailableError as err:
            _LOGGER.warning("Nie udało się odtworzyć encji planu EMHASS: %s", err)
            return _classify(probe, call_ok=False)
        return _classify(self.hass.states.get(CONTRACT_PROBE_ENTITY))

    @staticmethod
    def _is_stale(state: Any, fresh_after: datetime | None) -> bool:
        """Czy encja planu jest starsza niż punkt odniesienia.

        `fresh_after` = None oznacza brak wymagania świeżości (sam restart
        HA — wystarczy, że encja istnieje).

        Uwaga — tu celowo **pierwszy** jest `last_updated`, a nie
        `last_reported` (odwrotnie niż przy pomiarze wieku w `hub.py`, bo to
        dwa różne pytania):

        * `last_reported` to moment **publikacji** — HA odświeża go przy
          każdym zapisie encji, nawet gdy wartość i atrybuty się nie zmieniły;
        * `last_updated` to moment **zmiany** stanu lub atrybutów — dla encji o
          stałej wartości (np. `optim_status` = „Optimal") zamarza na
          pierwszej publikacji.

        Pętla `continual_publish` w EMHSS-ie wrzuca do HA plik zapisany
        przez **poprzedni** przebieg, odświeżając wszystkie znaczniki czasu.
        Sam timestamp nie odróżnia więc „opublikowano świeżą treść" od
        „opublikowano stary plik". Dlatego po optymalizacji wymuszamy
        publikację (`publish-data`) **bezwarunkowo** — znacznik `last_updated`
        encji o stałej wartości pozostaje stary, więc warunek świeżości
        spełniony nie będzie i publikacja nastąpi zawsze. To jest tu
        pożądane: chcemy treść z plików właśnie zapisanych przez ten
        przebieg, a nie to, co EMHSS opublikował z pętli.
        """
        if fresh_after is None:
            return False
        stamp = getattr(state, "last_updated", None) or getattr(
            state, "last_reported", None
        )
        if stamp is None:
            return True
        return stamp < fresh_after

    async def async_build_price_payload(self) -> dict[str, Any] | None:
        """Runtime payload cen z sensora prognozy (None = warstwa wyłączona).

        Gdy opublikowana prognoza pokrywa cały horyzont — wysyłamy ją
        dokładnie. Gdy nie pokrywa (dostawca nie opublikował jeszcze cen
        na kolejny dzień), oganiamy horyzont wariantami:

        * **profil typowego dnia** (E) — cena z tej samej godziny doby
          z poprzednich dni, odczytana z historii sensora. Działa dla
          każdej taryfy: dla statycznej peak/offpeak odtwarza taryfę
          dokładnie, dla zmiennej daje realny sygnał cenowy zamiast
          płaskiej ceny,
        * **trzymana ostatnia cena** (D) — gdy profil jest niedostępny
          po stronie sprzedaży (rynek, brak struktury do zachowania),
        * **brak parametru** (A) — gdy nic nie da się wypełnić; wtedy
          EMHASS użyje własnej taryfy z konfiguracji add-onu.

        Zwraca (payload, raport). `payload` to `None`, gdy warstwa cen
        jest wyłączona (brak sensora w opcjach).
        """
        sensor_id = self._price_sensor()
        if not sensor_id:
            return None, {}
        state = self.hass.states.get(sensor_id)
        if state is None:
            raise PriceDataError(f"brak encji cenowej: {sensor_id}")
        raw = state.attributes.get("forecast")
        if raw is None:
            raise PriceDataError(
                f"encja {sensor_id} nie ma atrybutu `forecast`"
            )
        entries = normalize_forecast(raw)
        if not entries:
            raise PriceDataError("pusta prognoza cen")
        now = _now()
        horizon_h = self._horizon_h()
        sale_mode, sell_constant = self._sell_strategy()
        ok, missing_h = coverage(entries, now=now, horizon_h=horizon_h)
        if ok:
            payload = build_price_payload(
                entries,
                now=now,
                horizon_h=horizon_h,
                sell_enabled=self._sell_enabled(),
                sale_mode=sale_mode,
                sell_constant=sell_constant,
            )
            return payload, {"coverage": "full"}

        # --- ogon horyzontu nie pokryty przez opublikowane dane ---
        buy: dict[str, float] = {}
        for entry in entries:
            if entry[KEY_BUY] is not None:
                buy[format_timestamp(entry[KEY_START])] = entry[KEY_BUY]
        if not buy:
            raise PriceDataError("brak cen zakupu w prognozie")
        sell: dict[str, float] = {}
        if self._sell_enabled():
            sell = build_sell_series(
                entries, sale_mode=sale_mode, constant_price=sell_constant
            )
        horizon_end = now + timedelta(hours=horizon_h)
        tz = dt_util.get_default_time_zone()
        payload = {}
        report: dict[str, Any] = {
            "coverage": "short",
            "missing_h": round(missing_h, 2),
        }

        # --- ogon horyzontu nie pokryty przez opublikowane dane ---
        # Strona zakupu: najpierw przewidywane ceny (model LEAR-lite rynku RCE
        # — tylko gdy użytkownik kupuje po cenie rynkowej), potem profil
        # typowego dnia, a gdy i ten brak — taryfa EMHASS-a.
        tail_source = self._price_tail_source()
        market_by_prices = buys_at_market_price(buy, sell) if sell else False
        market_buy = market_by_prices
        mode = str(
            self._option(CONF_BUY_PRICE_MODE, BUY_MODE_AUTO) or ""
        ).strip().lower()
        if mode != BUY_MODE_AUTO:
            # jawny wybór trybu zakupu nadpisuje heurystykę RCE (ogon wypełniamy)
            market_buy = True
        # Ceny rynkowe w ogonie (LEAR) tylko dla strony wycenianej rynkowo:
        # sprzedaży, zakupu RCE albo jawnego wyboru `lear`.
        buy_market_price = mode == BUY_MODE_RCE or (
            mode == BUY_MODE_AUTO and market_by_prices
        )

        # LEAR (wewnętrzny, jeśli włączony i dostępny)
        predicted = (
            await self.async_predicted_prices()
            if sell or buy_market_price or tail_source == "lear"
            else {}
        )

        # Zewnętrzne źródło ogona (jeśli wybrane)
        rdn_entries = None
        # RDN (rdn.jest.pro) jest używany tylko wtedy, gdy sprzedaż jest
        # włączona — wypełnia ogon serii sprzedaży (i ewentualnie zakupu przy
        # zakupie po cenie rynkowej, co wymaga włączonej sprzedaży). Gdy
        # sprzedaż jest wyłączona, fetch byłby czystym odpadem (i tylko
        # zaśmiecał log przy braku DNS). Opcja `price_tail_source` może
        # zostać `rdn_jest_pro` — po prostu nie odpytujemy, gdy nie trzeba.
        if tail_source == "rdn_jest_pro" and sell:
            try:
                # Wspólny cache huba (odświeżany raz na godzinę) zamiast
                # strzału do RDN przy każdym przebiegu MPC.
                rdn_entries = (
                    await self.hub.async_rdn_entries()
                    if self.hub is not None
                    else await self.async_fetch_rdn_forecast(now, horizon_h)
                )
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("rdn.jest.pro niedostępne: %s — fallback", err)
                rdn_entries = None

        # Profil same_weekday (z historii recordera)
        buy_same_weekday = None
        sell_same_weekday = None
        if market_buy or not sell:
            buy_same_weekday = await self.async_same_weekday_profile(
                sensor_id, now
            )
        if sell:
            sell_same_weekday = await self.async_same_weekday_profile(
                self._price_sell_sensor(), now
            )

        # Profil typowego dnia (z historii recordera)
        buy_profile = None
        sell_profile = None
        if market_buy or not sell:
            buy_profile = await self.async_typical_day_profile(sensor_id)
        if sell:
            sell_profile = await self.async_typical_day_profile(
                self._price_sell_sensor()
            )

        # Strona zakupu
        if market_buy:
            filled, count, fallback, rdn_count, source_used = fill_price_tail(
                buy,
                tail_source,
                horizon_end,
                tz=tz,
                step_min=15,  # PROFILE_SLOT_MIN
                typical_profile=buy_profile,
                predicted=(
                    predicted
                    if buy_market_price or tail_source == "lear"
                    else None
                ),
                rdn_entries=rdn_entries,
                same_weekday_profile=buy_same_weekday,
            )
            payload["load_cost_forecast"] = filled
            report["buy_tail_source"] = source_used if count else "emhass_tariff"
            report["buy_tail_steps"] = count
            report["buy_tail_fallback_steps"] = fallback
            report["buy_tail_rdn_steps"] = rdn_count
        else:
            # Taryfa statyczna — EMHASS używa własnej taryfy
            report["buy_tail_source"] = "emhass_tariff"

        # Strona sprzedaży (zawsze dynamiczna)
        if sell:
            filled, count, fallback, rdn_count, source_used = fill_price_tail(
                sell,
                tail_source,
                horizon_end,
                tz=tz,
                step_min=15,  # PROFILE_SLOT_MIN
                typical_profile=sell_profile,
                predicted=predicted,
                rdn_entries=rdn_entries,
                same_weekday_profile=sell_same_weekday,
            )
            payload["prod_price_forecast"] = filled
            report["sell_tail_source"] = source_used if count else "none"
            report["sell_tail_steps"] = count
            report["sell_tail_fallback_steps"] = fallback
            report["sell_tail_rdn_steps"] = rdn_count

        # --- czy ogon faktycznie domyka horyzont -------------------------
        # `fill_price_tail` dopełnia serię do `horizon_end`, więc
        # sukces wypełnienia poznajemy po tym, że ostatni klucz sięga końca
        # horyzontu. Strona zakupu na taryfie EMHASS (`emhass_tariff`) jest
        # pokryta samą konfiguracją EMHASS-a, niezależnie od długości
        # horyzontu — dlatego nie wymaga własnej serii w payloadzie.
        def _reaches_end(series: Mapping[str, float] | None) -> bool:
            if not series:
                return False
            try:
                last = max(datetime.fromisoformat(key) for key in series)
            except (ValueError, TypeError):
                return False
            return last >= horizon_end - timedelta(minutes=PROFILE_SLOT_MIN)

        buy_covered = (
            _reaches_end(payload.get("load_cost_forecast"))
            if market_buy
            else True
        )
        sell_covered = (
            _reaches_end(payload.get("prod_price_forecast")) if sell else True
        )
        if buy_covered and sell_covered:
            # Surowa prognoza była krótka, ale ogon został wypełniony —
            # warstwa cen jest kompletna, więc status nie jest degradacją.
            # (Strona zakupu może być obsługiwana przez taryfę EMHASS-a:
            # wtedy `payload` jest pusty, ale to zamierzone — EMHASS używa
            # własnej konfiguracji taryfy, więc nie ma czego wysyłać.)
            report["coverage"] = "tail_filled"
            report["tail_filled"] = True
            return payload, report

        if not payload:
            raise PriceDataError(
                f"pokrycie horyzontu niewystarczające: brakuje {missing_h:.2f} h"
            )
        return payload, report

    async def async_prices_at_slots(self, entity_id: str, day: date) -> dict[str, float]:
        """Ceny danego dnia per slot (HH:MM) z historii sensora w recorderze.

        Stan encji obowiązuje do następnej zmiany, więc wartości
        „trzymamy" do przodu — tak jak zrobiłaby to integracja cen.
        Źródło: lokalny recorder, **bez zapytania do dostawcy cen**.
        """
        samples = await self.async_price_history(entity_id)
        if not samples:
            return {}
        out: dict[str, float] = {}
        last: float | None = None
        index = 0
        for slot_index in range(96):
            slot = f"{(slot_index * 15) // 60:02d}:{(slot_index * 15) % 60:02d}"
            moment = datetime.combine(
                day, datetime.strptime(slot, "%H:%M").time(), tzinfo=dt_util.DEFAULT_TIME_ZONE
            )
            while index < len(samples) and samples[index][0] <= moment:
                last = samples[index][1]
                index += 1
            if last is not None:
                out[slot] = last
        return out

    async def async_price_history(
        self, entity_id: str
    ) -> list[tuple[datetime, float]]:
        """Historia stanu sensora ceny z recordera: [(znacznik UTC, cena)]."""
        if not entity_id:
            return []
        try:
            from homeassistant.components.recorder import get_instance
            from homeassistant.components.recorder.history import (
                get_significant_states,
            )
        except ImportError:
            return []
        now = _now()
        start = now - timedelta(days=3)
        try:
            recorder = get_instance(self.hass)
            states = await recorder.async_add_executor_job(
                partial(
                    get_significant_states,
                    self.hass,
                    start,
                    now,
                    [entity_id],
                    None,   # filters
                    True,   # include_start_time_state
                    True,   # significant_changes_only
                    False,  # minimal_response — obiekty State
                )
            )
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Historia sensora %s niedostępna: %s", entity_id, err)
            return []
        out: list[tuple[datetime, float]] = []
        for item in states.get(entity_id) or []:
            value = to_float(getattr(item, "state", None))
            if value is None:
                continue
            out.append((item.last_changed, value))
        out.sort(key=lambda pair: pair[0])
        return out

    def _price_forecast_solar_source(self) -> str:
        """Źródło nasłonecznienia dla modelu cen: 'own_pv' albo 'weather_api'."""
        if not self._price_forecast_use_own_pv():
            return "weather_api"
        if not self._price_forecast_pv_kwp():
            return "weather_api"
        if not self._pv_forecast_sensors():
            return "weather_api"
        return "own_pv"

    def _price_forecast_coordinates(self) -> tuple[float, float]:
        """Współrzędne, w których mierzymy Słońce (domyślnie lokalizacja HA).

        Wartość 0.0 w obu polach oznacza „użyj lokalizacji Home Assistanta".
        """
        latitude = self._option(CONF_PRICE_FORECAST_LATITUDE, 0) or 0
        longitude = self._option(CONF_PRICE_FORECAST_LONGITUDE, 0) or 0
        try:
            latitude = float(latitude)
            longitude = float(longitude)
        except (TypeError, ValueError):
            return self.hass.config.latitude, self.hass.config.longitude
        if latitude == 0.0 and longitude == 0.0:
            return self.hass.config.latitude, self.hass.config.longitude
        return latitude, longitude

    def _price_forecast_pv_kwp(self) -> float:
        """Moc szczytowa instalacji PV [kWp] (0 = nieznana)."""
        try:
            return float(self._option(CONF_PRICE_FORECAST_PV_KWP, 0) or 0)
        except (TypeError, ValueError):
            return 0.0

    def _price_forecast_use_own_pv(self) -> bool:
        """Czy używać własnej prognozy PV jako źródła nasłonecznienia."""
        return bool(
            self._option(
                CONF_PRICE_FORECAST_USE_OWN_PV,
                DEFAULT_PRICE_FORECAST_USE_OWN_PV,
            )
        )

    async def _own_pv_ghi_equivalent(self) -> dict[tuple[str, str], float]:
        """Nasłonecznienie (GHI) odtworzone z własnej prognozy PV.

        Model cen uczył się na natężeniu (W/m²) z archiwum pogodowego, więc
        moc PV trzeba przeliczyć na tę samą skalę: dzielimy przez moc
        szczytową, sprawność i zysk pochylonej powierzchni. Przybliżenie
        wystarczy — model jest odporny na ±50 % błąd tej zmiennej.
        """
        kwp = self._price_forecast_pv_kwp()
        if kwp <= 0:
            return {}
        tilt = float(self._option(CONF_PRICE_FORECAST_PV_TILT, DEFAULT_PRICE_FORECAST_PV_TILT))
        azimuth = float(
            self._option(
                CONF_PRICE_FORECAST_PV_AZIMUTH, DEFAULT_PRICE_FORECAST_PV_AZIMUTH
            )
        )
        efficiency = float(
            self._option(
                CONF_PRICE_FORECAST_PV_EFFICIENCY,
                DEFAULT_PRICE_FORECAST_PV_EFFICIENCY,
            )
        )
        latitude, longitude = self._price_forecast_coordinates()
        out: dict[tuple[str, str], float] = {}
        for sensor_id in self._pv_forecast_sensors():
            state = self.hass.states.get(sensor_id)
            if state is None:
                continue
            raw = state.attributes.get("detailedForecast")
            if not isinstance(raw, list):
                continue
            for entry in raw:
                if not isinstance(entry, Mapping):
                    continue
                period = entry.get(KEY_PERIOD_START)
                power_kw = to_float(entry.get(KEY_PV_ESTIMATE))
                if period is None or power_kw is None:
                    continue
                moment = parse_timestamp(period)
                if moment is None:
                    continue
                local = moment.astimezone(dt_util.DEFAULT_TIME_ZONE)
                ghi = pv_to_ghi_equivalent(
                    power_kw * 1000.0,
                    kwp=kwp,
                    efficiency=efficiency,
                    day=local.date(),
                    hour=local.hour + local.minute / 60.0,
                    latitude=latitude,
                    longitude=longitude,
                    tilt_deg=tilt,
                    azimuth_deg=azimuth,
                )
                if ghi > 0:
                    out[(local.date().isoformat(), local.strftime("%H:%M"))] = ghi
        return out

    async def async_predicted_prices(self) -> dict[str, float]:
        """Przewidziane ceny RCE na cały horyzont (ISO timestamp → PLN/kWh).

        Puste gdy opcja jest wyłączona, model nie jest wytrenowany albo
        prognoza się nie udała. Wtedy ogon wypełniają profile historyczne.
        """
        if not self._price_forecast_enabled():
            return {}
        try:
            from . import rce_forecast
        except ImportError:
            return {}
        forecaster = await rce_forecast.async_load_forecaster(self.hass)
        if forecaster is None:
            return {}
        now = _now()
        horizon_end = now + timedelta(hours=self._horizon_h())
        # Ceny dnia poprzedzającego z recordera (bez zapytań do dostawcy cen).
        prev_by_day: dict[date, dict[str, float]] = {}
        yesterday = now.date() - timedelta(days=1)
        prev_prices = await self.async_prices_at_slots(
            self._price_sensor(), yesterday
        )
        if prev_prices:
            prev_by_day[yesterday] = prev_prices
        latitude, longitude = self._price_forecast_coordinates()
        # Nasłonecznienie: albo z własnej prognozy PV (przeliczonej na
        # natężenie), albo z zewnętrznego API pogodowego.
        solar: dict[tuple[str, str], float] = {}
        if self._price_forecast_solar_source() == "own_pv":
            solar = await self._own_pv_ghi_equivalent()
        try:
            return await rce_forecast.async_predict_horizon(
                self.hass,
                forecaster,
                latitude=latitude,
                longitude=longitude,
                start=now,
                end=horizon_end,
                prev_prices_by_day=prev_by_day,
                solar=solar or None,
            )
        except Exception as err:  # noqa: BLE001 — prognoza nie może zepsuć planu
            _LOGGER.warning("Prognoza cen na horyzont nieudana: %s", err)
            return {}

    async def async_typical_day_profile(self, entity_id: str) -> dict[int, float]:
        """Profil typowego dnia z historii sensora ceny (recorder).

        Pusty słownik, gdy historii nie ma — recorder niedostępny, encja
        świeża albo jej stany nie są liczbami. Wtedy caller schodzi na
        kolejny wariant wypełniania ogona.
        """
        if not entity_id:
            return {}
        try:
            from homeassistant.components.recorder import get_instance
            from homeassistant.components.recorder.history import (
                get_significant_states,
            )
        except ImportError:
            return {}
        now = _now()
        start = now - timedelta(days=PROFILE_DAYS)
        try:
            recorder = get_instance(self.hass)
            states = await recorder.async_add_executor_job(
                partial(
                    get_significant_states,
                    self.hass,
                    start,
                    now,
                    [entity_id],
                    None,   # filters
                    True,   # include_start_time_state
                    True,   # significant_changes_only
                    False,  # minimal_response — chcemy obiektów State
                )
            )
        except Exception as err:  # noqa: BLE001 — historia nie może zepsuć planu
            _LOGGER.debug("Historia sensora %s niedostępna: %s", entity_id, err)
            return {}
        samples: list[tuple[datetime, float]] = []
        for item in states.get(entity_id) or []:
            value = to_float(getattr(item, "state", None))
            if value is None:
                continue
            samples.append((item.last_changed, value))
        if not samples:
            return {}
        return build_typical_day_profile(
            samples,
            tz=dt_util.get_default_time_zone(),
            days=PROFILE_DAYS,
            now=now,
        )

    def _sell_strategy(self) -> tuple[str, float | None]:
        """(tryb wyceny sprzedaży, stawka stała).

        Tryb odczytujemy z atrybutu `sale_mode` sensora ceny sprzedaży.
        `rce` = cena rynkowa w horyzoncie (domyślne). Każdy inny tryb
        (np. `rcem` — średnia miesięczna) oznacza stawkę stałą: bierzemy
        wtedy bieżącą wartość z tego sensora (a NIE serię z `forecast`,
        bo dostawca może tam podawać zawsze cenę rynkową).
        """
        sensor_id = self._price_sell_sensor()
        if not sensor_id:
            return SALE_MODE_RCE, None
        state = self.hass.states.get(sensor_id)
        if state is None:
            return SALE_MODE_RCE, None
        raw_mode = state.attributes.get("sale_mode")
        mode = str(raw_mode).strip().lower() if raw_mode else SALE_MODE_RCE
        constant = to_float(state.state, None)
        if mode == SALE_MODE_RCE:
            return SALE_MODE_RCE, None
        return mode, constant

    async def async_publish_data(self) -> dict[str, Any]:
        """Sama publikacja encji EMHASS do HA (bez optymalizacji)."""
        body = await self.async_post_action("publish-data", {})
        return {"result": "published", "body": body[:200]}

    async def async_last_run(self) -> dict[str, Any] | None:
        """Ostatni przebieg optymalizacji z API EMHASS."""
        return await self.async_get_json("api/v1/last-run")

    async def async_get_plan(self) -> list[dict[str, Any]] | None:
        """Pobiera pełny plan z API EMHASS (lista slotów z cost_profit itd.)."""
        return await self.async_get_json("api/v1/plan")

    async def async_get_plan_detail(
        self,
    ) -> tuple[list[dict[str, Any]] | dict[str, Any] | None, str | None]:
        """Plan z API EMHASS razem z powodem niepowodzenia.

        `async_get_plan` zwraca `None` zarówno przy nieosiągalnym EMHASS, jak
        i przy odpowiedzi innej niż 200 czy niepoprawnym JSON — hub nie ma
        wtedy czym uzasadnić ostrzeżenia. Ta wersja zwraca `(plan, None)` albo
        `(None, powód)`.
        """
        return await self._async_get_json_result("api/v1/plan")

    # ------------------------------------------------------------- konfiguracja
    @property
    def price_sensor(self) -> str:
        """Sensor z prognozą cen (pusty = warstwa wyłączona)."""
        return self._price_sensor()

    @property
    def optimize_action(self) -> str:
        """Akcja optymalizacji EMHASS."""
        return self._optimize_action()

    @property
    def horizon_h(self) -> float:
        """Wymagane pokrycie horyzontu [h]."""
        return self._horizon_h()

    @property
    def sell_enabled(self) -> bool:
        """Czy dołączać prognozę ceny sprzedaży."""
        return self._sell_enabled()

    @property
    def buy_price_mode(self) -> str:
        """Tryb ceny zakupu (`auto`/`tariff`/`rce`) w adapterze PEP."""
        mode = str(
            self._option(CONF_BUY_PRICE_MODE, BUY_MODE_AUTO) or BUY_MODE_AUTO
        ).strip().lower()
        return mode if mode in (BUY_MODE_AUTO, "tariff", "rce") else BUY_MODE_AUTO

    @property
    def price_fallback(self) -> bool:
        """Czy optymalizacja ma działać mimo awarii warstwy cen."""
        return self._price_fallback()

    @property
    def price_sell_sensor(self) -> str:
        """Sensor z bieżącą ceną sprzedaży (źródło trybu i stawki stałej)."""
        return self._price_sell_sensor()

    @property
    def pv_forecast_enabled(self) -> bool:
        """Czy most wysyła prognozę PV do EMHASS."""
        return self._pv_forecast_enabled()

    @property
    def pv_forecast_sensor(self) -> str:
        """Sensor z horyzontem prognozy PV."""
        return self._pv_forecast_sensor()

    @property
    def pv_forecast_sensors(self) -> list[str]:
        """Lista sensorów z horyzontem prognozy PV."""
        return self._pv_forecast_sensors()

    def _entry(self):
        """Wpis konfiguracyjny mostu (pierwszy)."""
        entries = self.hass.config_entries.async_entries("emhass_hoymiles_bridge")
        return entries[0] if entries else None

    def _option(self, key: str, default: Any) -> Any:
        """Wartość opcji z wpisu (data → options)."""
        entry = self._entry()
        if entry is None:
            return default
        value = entry.options.get(key, entry.data.get(key, default))
        return default if value in (None, "") else value

    def _price_sensor(self) -> str:
        """Syntetyczny sensor prognozy PEP — jedyne źródło cen."""
        return ENTITY_PEP_PRICE_FORECAST

    def _price_sell_sensor(self) -> str:
        """Syntetyczny sensor ceny sprzedaży PEP."""
        return ENTITY_PEP_SELL_PRICE

    def _price_tail_source(self) -> str:
        """Wybrane źródło ogona cen (rdn_jest_pro / same_weekday / typical_day / hold_last)."""
        return str(
            self._option(CONF_PRICE_TAIL_SOURCE, DEFAULT_PRICE_TAIL_SOURCE)
        ).strip()

    async def async_fetch_rdn_forecast(
        self, now: datetime, horizon_h: float
    ) -> list[dict[str, Any]]:
        """Pobierz prognozę RDN z rdn.jest.pro (proxy RCE)."""
        import aiohttp

        url = "https://rdn.jest.pro/v1/predictions"
        session = async_get_clientsession(self.hass)
        try:
            async with session.get(url, timeout=aiohttp.ClientTimeout(total=10)) as resp:
                if resp.status != 200:
                    _LOGGER.warning("rdn.jest.pro: HTTP %s", resp.status)
                    return []
                raw = await resp.json()
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("rdn.jest.pro: błąd pobierania: %s", err)
            return []

        from .prices_forecast import normalize_rdn_forecast

        tz = dt_util.get_default_time_zone()
        return normalize_rdn_forecast(raw, now=now, horizon_h=horizon_h, tz=tz)

    async def async_same_weekday_profile(self, entity_id: str, target: datetime) -> dict[int, float]:
        """Profil cenowy z tego samego dnia tygodnia sprzed tygodnia."""
        if not entity_id:
            return {}
        try:
            from homeassistant.components.recorder import get_instance
            from homeassistant.components.recorder.history import (
                get_significant_states,
            )
        except ImportError:
            return {}
        now = _now()
        start = now - timedelta(days=14)  # 2 tygodnie wstecz
        try:
            recorder = get_instance(self.hass)
            states = await recorder.async_add_executor_job(
                partial(
                    get_significant_states,
                    self.hass,
                    start,
                    now,
                    [entity_id],
                    None,
                    True,
                    True,
                    False,
                )
            )
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Historia sensora %s niedostępna: %s", entity_id, err)
            return {}
        samples: list[tuple[datetime, float]] = []
        for st in (states.get(entity_id) or []):
            try:
                samples.append((st.last_updated, float(st.state)))
            except (TypeError, ValueError):
                continue
        from .prices_forecast import build_same_weekday_profile

        tz = dt_util.get_default_time_zone()
        return build_same_weekday_profile(samples, target, tz)

    def _optimize_action(self) -> str:
        """Akcja optymalizacji EMHASS."""
        return str(self._option(CONF_OPTIMIZE_ACTION, DEFAULT_OPTIMIZE_ACTION))

    def _horizon_h(self) -> float:
        """Wymagane pokrycie horyzontu [h]."""
        try:
            return float(self._option(CONF_OPTIMIZE_HORIZON_H, DEFAULT_OPTIMIZE_HORIZON_H))
        except (TypeError, ValueError):
            return DEFAULT_OPTIMIZE_HORIZON_H

    def _sell_enabled(self) -> bool:
        """Czy dołączać prognozę ceny sprzedaży (wg `sell_price_mode`)."""
        mode = str(
            self._option(CONF_SELL_PRICE_MODE, SELL_MODE_NONE) or ""
        ).strip().lower()
        return mode != SELL_MODE_NONE

    def _price_fallback(self) -> bool:
        """Czy optymalizacja ma działać mimo awarii warstwy cen."""
        return bool(
            self._option(CONF_PRICE_FALLBACK, DEFAULT_PRICE_FALLBACK)
        )

    def _price_forecast_enabled(self) -> bool:
        """Czy przewidywać ceny na kolejny dzień (rynek RCE, opcjonalnie)."""
        return bool(
            self._option(CONF_PRICE_FORECAST_ENABLED, DEFAULT_PRICE_FORECAST_ENABLED)
        )

    def _pv_forecast_source(self) -> str:
        """Wybrane źródło prognozy PV: `solcast` albo `forecast.solar`."""
        return str(
            self._option(
                CONF_PRICE_FORECAST_PV_SOURCE,
                DEFAULT_PRICE_FORECAST_PV_SOURCE,
            )
        ).strip()

    def _pv_forecast_enabled(self) -> bool:
        """Czy użytkownik włączył wysyłanie prognozy PV do EMHASS.

        Przełącznik żyje teraz w opcjach wpisu konfiguracyjnego mostu. Dla
        kompatybilności wstecznej: jeśli encja `input_boolean.emhass_pv_forecast_enabled`
        wciąż istnieje (stara paczka YAML), jej stan ma pierwszeństwo (pozwala
        to zachować zachowanie z YAML bez natychmiastowej migracji).
        """
        # Preferuj opcję z config entry (nowy mechanizm).
        entry = self._entry()
        if entry is not None:
            val = entry.options.get(CONF_PV_FORECAST_ENABLED)
            if val is not None:
                return bool(val)
            # Backward compat: sprawdź też w data
            val = entry.data.get(CONF_PV_FORECAST_ENABLED)
            if val is not None:
                return bool(val)
        # Backward compat: jeśli istnieje stara encja input_boolean, użyj jej
        state = self.hass.states.get(PV_FORECAST_SWITCH)
        if state is not None:
            return state.state == STATE_ON
        # Brak opcji i brak helpera → domyślnie wyłączony
        return DEFAULT_PV_FORECAST_ENABLED

    async def _sync_pv_forecast_switch(self) -> bool:
        """Czy wysyłać prognozę PV? (i wyłącz przełącznik, gdy się nie da.)

        Przełącznik włącza użytkownik, ale most pilnuje, żeby nie wysyłać
        śmieci: jeśli wskazane źródło prognozy nie istnieje albo nie ma
        atrybutu `detailedForecast`, przełącznik zostaje **wyłączony**, a
        prognozę PV liczy sam EMHASS (`weather_forecast_method`) — czyli
        zostaje oryginalny mechanizm add-onu.

        Encja, która istnieje, ale ma stan `unknown`/`unavailable`, jest
        uznana za chwilowo niedostępną (integracja jeszcze się nie
        odświeżyła) — z niej nie wyłączamy przełącznika.

        Dla źródła `forecast.solar` encji nie ma w ogóle — warunkiem jest
        ustawiona moc instalacji (kWp > 0).
        """
        if not self._pv_forecast_enabled():
            return False
        if self._pv_forecast_source() == PV_FORECAST_SOURCE_SOLAR_FORECAST:
            if self._price_forecast_pv_kwp() <= 0:
                _LOGGER.warning(
                    "Źródło prognozy PV forecast.solar bez mocy instalacji "
                    "(kWp) — wyłączam %s, prognozę PV policzy EMHASS",
                    PV_FORECAST_SWITCH,
                )
                await async_set_pv_forecast_switch(self.hass, False)
                return False
            return True
        sensor_ids = self._pv_forecast_sensors()
        disable, broken = pv_forecast_blocker(sensor_ids, self.hass.states.get)
        if disable:
            if broken:
                _LOGGER.warning(
                    "Źródło prognozy PV niezdatne do użytku: %s — wyłączam "
                    "%s, prognozę PV policzy EMHASS",
                    ", ".join(broken),
                    PV_FORECAST_SWITCH,
                )
            else:
                _LOGGER.info(
                    "Nie wskazano źródła prognozy PV — prognozę policzy EMHASS"
                )
            await async_set_pv_forecast_switch(self.hass, False)
            return False
        _valid, _broken, transient = classify_pv_forecast_sources(
            sensor_ids, self.hass.states.get
        )
        if transient:
            _LOGGER.info(
                "Źródło prognozy PV chwilowo niedostępne: %s — ten cykl "
                "pomija prognozę PV, EMHASS użyje własnej metody",
                ", ".join(transient),
            )
            return False
        return True

    def _pv_forecast_sensor(self) -> str:
        """Sensor z horyzontem prognozy PV."""
        return str(
            self._option(CONF_PV_FORECAST_SENSOR, DEFAULT_PV_FORECAST_SENSOR)
        ).strip()

    def _pv_forecast_sensors(self) -> list[str]:
        """Lista sensorów z horyzontem prognozy PV.

        Wartość może być pojedynczym entity_id, listą albo tekstem z
        przecinkami — integracja Solcast trzyma osobne encje na dziś
        i na jutro, a horyzont EMHASS musi być ciągły.
        """
        raw = self._option(CONF_PV_FORECAST_SENSOR, DEFAULT_PV_FORECAST_SENSOR)
        if isinstance(raw, (list, tuple)):
            values: list[Any] = list(raw)
        else:
            values = str(raw).split(",")
        return [str(v).strip() for v in values if str(v).strip()]


def _now():
    """Aktualny czas UTC (aware)."""
    return dt_util.utcnow()
