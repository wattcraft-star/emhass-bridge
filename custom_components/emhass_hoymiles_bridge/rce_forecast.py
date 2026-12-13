"""Warstwa danych dla prognozy cen RCE (Polska) — rynek PSE.

**To jest moduł rynkowo-specyficzny.** Most EMHASS↔Hoymiles pozostaje
uniwersalny: ten moduł jest opcjonalny i włącza się go świadomie.

Źródła (oba darmowe, bez tokenu):

* **ceny RCE** — API PSE `https://api.raporty.pse.pl/api/rce-pln`.
  Zwraca ceny 15-minutowe w groszach (`rce_pln` w PLN/MWh) z polem
  `business_date`. Historia sięga 2024-06-14.
* **nasłonecznienie** — Open-Meteo: `archive-api` (ERA5, historia) i `api`
  (prognoza). Bezpłatne, bez klucza API.

Pobieranie historii jest stronicowane (`nextLink`), a wynik trzymany jest w
`Store` Home Assistanta, więc trening wykonuje się raz na dobę, a nie w
każdym cyklu optymalizacji.
"""
from __future__ import annotations

import logging
import time
from datetime import date, datetime, timedelta
from typing import Any, Mapping

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store

from .const import (
    PRICE_FORECAST_STORE_KEY,
    PRICE_FORECAST_STORE_VERSION,
)
from .lear_forecast import (
    DEFAULT_TRAIN_DAYS,
    SLOT_MINUTES,
    PriceForecaster,
    PriceSample,
)

_LOGGER = logging.getLogger(__name__)

PSE_RCE_URL = "https://api.raporty.pse.pl/api/rce-pln"
OPEN_METEO_ARCHIVE = "https://archive-api.open-meteo.com/v1/archive"
OPEN_METEO_FORECAST = "https://api.open-meteo.com/v1/forecast"

# Ile rekordów na stronę w API PSE (2000 rekordów ≈ 21 dni).
PSE_PAGE_SIZE = 2000
# Maksymalna liczba stron na jedno pobranie (historia 180 dni ≈ 9 stron).
PSE_MAX_PAGES = 30
# Ile kwadratów na dobę ma rynek RCE.
SLOTS_PER_DAY = 96

# Archiwum ERA5 ma opóźnienie kilku dni — ostatnie dni są nieaktualne
# albo niekompletne. Pobieramy je tylko do `today - ERA5_LAG_DAYS`, a
# pozostałe dni w oknie treningowym mają cenę bez nasłonecznienia
# (wiersze bez GHI są pomijane w regresji, ale wchodzą do profili cen).
ERA5_LAG_DAYS = 7

# Jak długo ważna jest prognoza nasłonecznienia z Open-Meteo. Prognoza
# zmienia się kilka razy na dobę, więc odpytywanie co 15 min byłoby
# marnowaniem — wystarczy co 2 h.
GHI_FORECAST_TTL_S = 7200

# Jak często odświeżać model (dni). Pełne pobranie 180 dni to ~9 stron
# API PSE; raz na tydzień to średnio ~1,3 zapytania dziennie.
TRAIN_REFRESH_DAYS = 7

# Cache w pamięci procesu: (mono) -> (mono, dane)
_GHI_FORECAST_CACHE: dict[str, tuple[float, dict[tuple[str, str], float]]] = {}


class RceForecastData:
    """Pobrane dane rynkowe: ceny (15 min) i nasłonecznienie (godzina)."""

    def __init__(self) -> None:
        self.prices: dict[tuple[str, str], float] = {}
        self.ghi: dict[tuple[str, str], float] = {}

    def days(self) -> list[str]:
        """Posortowane dni obecne w danych cenowych."""
        return sorted({day for day, _ in self.prices})


async def async_fetch_rce_prices(
    hass: HomeAssistant, start: date, end: date
) -> dict[tuple[str, str], float]:
    """Ceny RCE z API PSE: {('YYYY-MM-DD', 'HH:MM'): PLN/kWh}."""
    session = async_get_clientsession(hass)
    filt = f"business_date ge '{start.isoformat()}' and business_date le '{end.isoformat()}'"
    url = (
        f"{PSE_RCE_URL}?$select=dtime,rce_pln,business_date"
        f"&$filter={filt}&$first={PSE_PAGE_SIZE}"
    )
    out: dict[tuple[str, str], float] = {}
    pages = 0
    while url and pages < PSE_MAX_PAGES:
        try:
            async with session.get(
                url, headers={"Accept": "application/json"}, timeout=60
            ) as response:
                response.raise_for_status()
                payload = await response.json()
        except Exception as err:  # noqa: BLE001 — brak danych nie może zepsuć planu
            _LOGGER.warning("PSE: pobieranie cen nieudane (%s)", err)
            break
        for record in payload.get("value") or []:
            stamp = str(record.get("dtime") or "")
            day = str(record.get("business_date") or "")
            if len(stamp) < 16 or not day:
                continue
            out[(day, stamp[11:16])] = float(record["rce_pln"]) / 1000.0
        next_link = payload.get("nextLink")
        url = next_link.replace("&amp;", "&") if next_link else None
        pages += 1
    _LOGGER.info("PSE: pobrano %s kwadratów cenowych z %s stron", len(out), pages)
    return out


async def async_fetch_ghi_history(
    hass: HomeAssistant, start: date, end: date, latitude: float, longitude: float
) -> dict[tuple[str, str], float]:
    """Nasłonecznienie GHI z Open-Meteo ERA5: {('YYYY-MM-DD', 'HH:MM'): W/m²}."""
    session = async_get_clientsession(hass)
    url = (
        f"{OPEN_METEO_ARCHIVE}?latitude={latitude}&longitude={longitude}"
        f"&start_date={start.isoformat()}&end_date={end.isoformat()}"
        "&hourly=shortwave_radiation&timezone=Europe%2FWarsaw"
    )
    try:
        async with session.get(
            url, headers={"Accept": "application/json"}, timeout=60
        ) as response:
            response.raise_for_status()
            payload = await response.json()
    except Exception as err:  # noqa: BLE001
        _LOGGER.warning("Open-Meteo: pobieranie historii nasłonecznienia nieudane (%s)", err)
        return {}
    hourly = payload.get("hourly") or {}
    out: dict[tuple[str, str], float] = {}
    for stamp, value in zip(hourly.get("time") or [], hourly.get("shortwave_radiation") or []):
        if not stamp or value is None:
            continue
        out[(stamp[:10], stamp[11:16])] = float(value)
    _LOGGER.info("Open-Meteo: pobrano %s godzin nasłonecznienia", len(out))
    return out


async def async_fetch_ghi_forecast(
    hass: HomeAssistant, latitude: float, longitude: float, days: int = 3
) -> dict[tuple[str, str], float]:
    """Prognoza nasłonecznienia na najbliższe dni (Open-Meteo).

    Wynik jest cache'owany na `GHI_FORECAST_TTL_S` — optymalizacja działa
    co 15 min, a prognoza pogody zmienia się kilka razy na dobę.
    """
    key = f"{latitude:.3f},{longitude:.3f},{days}"
    now = time.monotonic()
    cached = _GHI_FORECAST_CACHE.get(key)
    if cached and now - cached[0] < GHI_FORECAST_TTL_S:
        return cached[1]
    session = async_get_clientsession(hass)
    url = (
        f"{OPEN_METEO_FORECAST}?latitude={latitude}&longitude={longitude}"
        f"&hourly=shortwave_radiation&forecast_days={days}"
        "&timezone=Europe%2FWarsaw"
    )
    try:
        async with session.get(
            url, headers={"Accept": "application/json"}, timeout=45
        ) as response:
            response.raise_for_status()
            payload = await response.json()
    except Exception as err:  # noqa: BLE001
        _LOGGER.warning("Open-Meteo: pobieranie prognozy nasłonecznienia nieudane (%s)", err)
        return cached[1] if cached else {}
    hourly = payload.get("hourly") or {}
    out: dict[tuple[str, str], float] = {}
    for stamp, value in zip(hourly.get("time") or [], hourly.get("shortwave_radiation") or []):
        if not stamp or value is None:
            continue
        out[(stamp[:10], stamp[11:16])] = float(value)
    _GHI_FORECAST_CACHE[key] = (now, out)
    return out


def build_samples(
    prices: dict[tuple[str, str], float],
    ghi: dict[tuple[str, str], float],
) -> list[PriceSample]:
    """Zbuduj obserwacje treningowe z cen i nasłonecznienia.

    Obserwacja to: dzień, slot, cena, cena wczoraj o tej samej porze oraz
    nasłonecznienie w tym slocie. Brakujące dane (np. święta bez handlu)
    są pomijane.
    """
    days = sorted({day for day, _ in prices})
    if not days:
        return []
    out: list[PriceSample] = []
    for index, day in enumerate(days):
        previous = days[index - 1] if index else None
        for slot_index in range(SLOTS_PER_DAY):
            slot = f"{(slot_index * SLOT_MINUTES) // 60:02d}:{(slot_index * SLOT_MINUTES) % 60:02d}"
            price = prices.get((day, slot))
            if price is None:
                continue
            day_date = date.fromisoformat(day)
            prev_price = None
            prev_dow = day_date.weekday()
            if previous:
                prev_price = prices.get((previous, slot))
                prev_dow = date.fromisoformat(previous).weekday()
            out.append(
                PriceSample(
                    dow=day_date.weekday(),
                    slot=slot,
                    price=price,
                    prev_dow=prev_dow,
                    prev_price=prev_price,
                    ghi=ghi.get((day, slot)),
                )
            )
    return out


def _store(hass: HomeAssistant) -> Store:
    return Store(hass, PRICE_FORECAST_STORE_VERSION, PRICE_FORECAST_STORE_KEY)


async def async_load_forecaster(hass: HomeAssistant) -> PriceForecaster | None:
    """Wczytaj wytrenowany model z cache."""
    data = await _store(hass).async_load()
    if not data:
        return None
    try:
        return PriceForecaster.from_dict(data)
    except (KeyError, TypeError, ValueError) as err:
        _LOGGER.warning("Model prognozy cen uszkodzony w cache: %s", err)
        return None


async def async_save_forecaster(
    hass: HomeAssistant, forecaster: PriceForecaster
) -> None:
    """Zapisz wytrenowany model do cache."""
    await _store(hass).async_save(forecaster.to_dict())


async def async_train_forecaster(
    hass: HomeAssistant,
    *,
    latitude: float,
    longitude: float,
    days: int = DEFAULT_TRAIN_DAYS,
) -> PriceForecaster | None:
    """Pobierz historię i dopasuj model.

    Wywoływane raz na tydzień w tle — pobranie kilkunastu stron API PSE
    i jednej strony Open-Meteo trwa kilkanaście sekund.

    Nasłonecznienie bierzemy tylko do `ERA5_LAG_DAYS` wstecz — archiwum
    reanalizy ma opóźnienie i ostatnie dni są nieaktualne.
    """
    today = date.today()
    start = today - timedelta(days=days)
    prices = await async_fetch_rce_prices(hass, start, today)
    if not prices:
        return None
    ghi = await async_fetch_ghi_history(
        hass,
        start,
        today - timedelta(days=ERA5_LAG_DAYS),
        latitude,
        longitude,
    )
    samples = build_samples(prices, ghi)
    forecaster = PriceForecaster.train(samples)
    if forecaster is None:
        _LOGGER.warning("Model prognozy cen: za mało danych treningowych")
        return None
    # Ostatnie dni cen w cache — potrzebne do reszty autoregresyjnej.
    for day in sorted({day for day, _ in prices})[-3:]:
        forecaster.recent_prices[day] = {
            slot: value for (d, slot), value in prices.items() if d == day
        }
    _LOGGER.info(
        "Model prognozy cen wytrenowany: %s obserwacji, beta=%s",
        forecaster.trained_samples,
        [round(b, 5) for b in forecaster.beta],
    )
    await async_save_forecaster(hass, forecaster)
    return forecaster


async def async_predict_tomorrow(
    hass: HomeAssistant,
    forecaster: PriceForecaster,
    *,
    latitude: float,
    longitude: float,
    tomorrow: date,
    prev_prices: Mapping[str, float] | None = None,
    solar: Mapping[tuple[str, str], float] | None = None,
    horizon_slots: int = SLOTS_PER_DAY,
) -> dict[str, float]:
    """Przewidz ceny na jutro: {'HH:MM': PLN/kWh}.

    `prev_prices` — ceny dnia poprzedzającego per slot (z wczoraj), użyte
    do reszty autoregresyjnej. Źródłem jest historia sensora cen w HA
    (recorder) — **bez dodatkowego zapytania do API PSE**.

    `solar` — nasłonecznienie (W/m²) na jutro, jeśli mamy je z własnej
    instalacji PV. Gdy brak — pobieramy z API pogodowego.
    """
    if solar is None:
        solar = await async_fetch_ghi_forecast(hass, latitude, longitude, days=3)
    if prev_prices is None:
        prev_prices = forecaster.previous_day_prices(tomorrow.isoformat())
    dow = tomorrow.weekday()
    prev_dow = (tomorrow - timedelta(days=1)).weekday()
    out: dict[str, float] = {}
    for slot_index in range(horizon_slots):
        slot = f"{(slot_index * SLOT_MINUTES) // 60:02d}:{(slot_index * SLOT_MINUTES) % 60:02d}"
        value = forecaster.predict(
            dow,
            slot,
            prev_price=prev_prices.get(slot),
            prev_dow=prev_dow,
            ghi=solar.get((tomorrow.isoformat(), slot)),
        )
        if value is not None:
            out[slot] = value
    return out


async def async_predict_horizon(
    hass: HomeAssistant,
    forecaster: PriceForecaster,
    *,
    latitude: float,
    longitude: float,
    start: datetime,
    end: datetime,
    prev_prices_by_day: Mapping[date, Mapping[str, float]] | None = None,
    solar: Mapping[tuple[str, str], float] | None = None,
) -> dict[str, float]:
    """Przewidz ceny na cały horyzont: {'ISO timestamp': PLN/kWh}.

    Dni liczone są po kolei. Ceny dnia poprzedniego biorą się z
    `prev_prices_by_day` (recorder), a gdy ich brak — z prognozy
    poprzedniego dnia (łańcuch autoregresyjny). `solar` to nasłonecznienie
    (W/m²) per (dzień ISO, slot); gdy brak — pobierane z Open-Meteo.
    """
    days: list[date] = []
    day = start.date()
    while day <= end.date():
        days.append(day)
        day += timedelta(days=1)
    if solar is None:
        solar = await async_fetch_ghi_forecast(
            hass, latitude, longitude, days=len(days) + 1
        )
    tz = start.tzinfo
    out: dict[str, float] = {}
    previous: Mapping[str, float] = {}
    for index, day in enumerate(days):
        day_iso = day.isoformat()
        dow = day.weekday()
        prev_dow = (day - timedelta(days=1)).weekday()
        supplied = (prev_prices_by_day or {}).get(day - timedelta(days=1))
        if supplied:
            previous = supplied
        elif index == 0:
            previous = forecaster.previous_day_prices(day_iso) or {}
        current: dict[str, float] = {}
        for slot_index in range(SLOTS_PER_DAY):
            minutes = slot_index * SLOT_MINUTES
            slot = f"{minutes // 60:02d}:{minutes % 60:02d}"
            value = forecaster.predict(
                dow,
                slot,
                prev_price=previous.get(slot),
                prev_dow=prev_dow,
                ghi=solar.get((day_iso, slot)),
            )
            if value is None:
                continue
            current[slot] = value
            moment = datetime(
                day.year,
                day.month,
                day.day,
                minutes // 60,
                minutes % 60,
                tzinfo=tz,
            )
            out[moment.isoformat()] = value
        previous = current
    return out
