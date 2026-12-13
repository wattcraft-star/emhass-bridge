"""Logika prognozy PV (fotowoltaika) — wyodrębniona z prices.py, prices_forecast.py i price_forecast.py.

Moduł jest czysty (bez importów Home Assistant), testowalny offline.
Warstwa HTTP (pobieranie z forecast.solar i Open-Meteo) jest w emhass_client.py.

Funkcje:
* normalize_pv_forecast — normalizacja danych PV z encji (Solcast kW→W)
* build_pv_payload — słownik znacznik → moc PV [W] dla EMHASS
* _is_kilowatt_source — rozpoznawanie źródła podającego kW
* solar_position / plane_gain — uproszczony model słoneczny (dla modelu LEAR-cen)
* pv_to_ghi_equivalent — moc PV → natężenie poziome [W/m²]
* fetch_forecast_solar_pv — prognoza PV z forecast.solar
* solar_elevation_deg — elewacja Słońca (wykrycie wschodu/zachodu)
* fetch_openmeteo_pv — prognoza PV z Open-Meteo + model pvlib
* merge_pv_forecasts — łączenie primary + fallback ogon
* classify_pv_forecast_sources / pv_forecast_blocker — walidacja źródeł PV
"""

from __future__ import annotations

import logging
import math

_LOGGER = logging.getLogger(__name__)

from datetime import date, datetime, timedelta, timezone, tzinfo
from statistics import median
from typing import Any, Mapping, Sequence

try:
    from .prices import (
        KEY_DETAILED_FORECAST,
        KEY_END,
        KEY_PERIOD_START,
        KEY_PV_ESTIMATE,
        KEY_START,
        PROFILE_SLOT_MIN,
        PriceDataError,
        format_timestamp,
        parse_timestamp,
        to_float,
    )
except ImportError:  # testy ładują moduł bez kontekstu pakietu
    from prices import (  # type: ignore[no-redef]
        KEY_DETAILED_FORECAST,
        KEY_END,
        KEY_PERIOD_START,
        KEY_PV_ESTIMATE,
        KEY_START,
        PROFILE_SLOT_MIN,
        PriceDataError,
        format_timestamp,
        parse_timestamp,
        to_float,
    )

# Parametry modelu PVWatts (domyślne z pvlib)
PVLIB_GAMMA_PDC = -0.0035
PVLIB_SYSTEM_LOSSES = 0.86
PVLIB_ALBEDO = 0.2

# pvlib / pandas — chroniony import, moduł ma działać też bez tych zależności
try:  # pvlib jest zależnością manifestu; import chroniony na wypadek awarii
    import pandas as _pd
    import pvlib as _pvlib
except ImportError:  # pragma: no cover - środowisko bez pvlib
    _pd = None
    _pvlib = None


def _is_kilowatt_source(source: str, unit: str | None = None) -> bool:
    """Czy źródło podaje moc w kilowatach?

    Jednostki mocy w danych źródłowych nie da się wziąć z encji — tam
    często stoi jednostka energii dobowej (Solcast: "kWh"), a `pv_estimate`
    to moc. Dlatego:

    * jawna jednostka mocy "kW" → przeskalowujemy (niezależnie od
      integracji),
    * jawna jednostka mocy "W" → nie przeskalowujemy,
    * jednostka energii ("kWh") albo brak jednostki → rozpoznajemy
      integrację Solcast (HACS) po prefixie encji, bo to jedyne znane
      nam źródło publikujące `pv_estimate` w kW.
    """
    normalized = (unit or "").strip().lower().replace(" ", "")
    if normalized in ("kw", "w"):
        return normalized == "kw"
    return "solcast" in (source or "").lower()


def normalize_pv_forecast(
    raw: Any, *, source: str = "", unit: str | None = None
) -> list[dict[str, Any]]:
    """Horyzont prognozy PV → posortowana lista {start, end, power}.

    Akceptuje dwa kształty danych:

    * atrybut `detailedForecast` integracji Solcast (HACS) — lista obiektów
      `{period_start, pv_estimate, pv_estimate10, pv_estimate90}`,
    * lista `{start, end, ...}` w formacie zgodnym z prognozą cen.

    EMHASS oczekuje **watów**. Integracja Solcast publikuje `pv_estimate`
    w **kilowatach** (`0.1405` = 140.5 W), więc bez konwersji plan byłby
    zaniżony 1000 razy.

    `source` to identyfikator encji źródłowej, a `unit` — jej jednostka
    (`unit_of_measurement`). Jednostki mocy nie da się wziąć z samej
    encji: u Solcasta stoi tam "kWh" o energii dobowej, a `pv_estimate`
    to moc. Skalę ustalamy więc po obu: jawna jednostka mocy ma
    pierwszeństwo, a poza nią rozpoznajemy Solcast po prefixie encji.
    """
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        return []
    out: list[dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, Mapping):
            continue
        start_raw = item.get(KEY_START, item.get(KEY_PERIOD_START))
        start = parse_timestamp(start_raw)
        if start is None:
            continue
        power = to_float(item.get(KEY_PV_ESTIMATE))
        if power is None:
            continue
        end = parse_timestamp(item.get(KEY_END))
        if end is None or end <= start:
            end = start + timedelta(minutes=30)
        # Solcast publikuje pv_estimate w kW (moc chwilowa), nie kWh.
        # README: "data in kW — these are power sensors, not energy sensors"
        # Przeskalowujemy kW → W (×1000).
        scale = 1000.0 if _is_kilowatt_source(source, unit) else 1.0
        out.append({"start": start, "end": end, "power": power * scale})
    out.sort(key=lambda e: e["start"])
    return out


def solar_position(
    day: date,
    hour: float,
    latitude: float,
    longitude: float,
) -> tuple[float, float]:
    """Pozycja Słońca: elewacja i azymut [rad] dla podanego dnia i godziny.

    Model uproszczony (spencer), wystarczający do obliczenia gainu pochylonej
    powierzchni w modelu LEAR-cen.
    """
    gamma = 2 * math.pi * (day.timetuple().tm_yday - 1) / 365.0
    eqtime = (
        229.18
        * (
            0.000075
            + 0.001868 * math.cos(gamma)
            - 0.032077 * math.sin(gamma)
            - 0.014615 * math.cos(2 * gamma)
            - 0.040849 * math.sin(2 * gamma)
        )
    )
    decl = 0.006918
    decl += -0.399912 * math.cos(gamma)
    decl += 0.070257 * math.sin(gamma)
    decl += -0.006758 * math.cos(2 * gamma)
    decl += 0.000907 * math.sin(2 * gamma)
    decl += -0.002697 * math.cos(3 * gamma)
    decl += 0.001480 * math.sin(3 * gamma)
    time_offset = eqtime + 4.0 * longitude - 60.0 * _local_utc_offset_hours()
    true_solar_minutes = hour * 60.0 + time_offset
    hour_angle = math.radians(true_solar_minutes / 4.0 - 180.0)
    lat = math.radians(latitude)
    cos_zenith = math.sin(lat) * math.sin(decl) + math.cos(lat) * math.cos(decl) * math.cos(
        hour_angle
    )
    cos_zenith = max(-1.0, min(1.0, cos_zenith))
    zenith = math.acos(cos_zenith)
    elevation = math.pi / 2.0 - zenith
    sin_az = -math.sin(hour_angle) * math.cos(decl)
    cos_az = (math.sin(decl) - math.sin(lat) * cos_zenith) / (
        math.cos(lat) * math.sin(zenith) or 1e-9
    )
    azimuth = math.atan2(sin_az, cos_az)
    if azimuth < 0:
        azimuth += 2 * math.pi
    return elevation, azimuth


def _local_utc_offset_hours() -> float:
    """Przesunięcie lokalnej strefy czasowej względem UTC [h]."""
    try:
        from homeassistant.util import dt as dt_util

        return dt_util.now().utcoffset() or dt_util.timedelta(hours=0).total_seconds() / 3600
    except Exception:  # noqa: BLE001 — moduł ma działać też bez HA
        return 1.0


def plane_gain(
    day: date,
    hour: float,
    latitude: float,
    longitude: float,
    tilt_deg: float,
    azimuth_deg: float,
) -> float:
    """Zysk pochylonej powierzchni względem powierzchni poziomej.

    Uproszczony model PVWatts (Dobos i in. 2011): składowa bezpośrednia
    (cos kąta padania / cos zenitu), rozproszona od powierzchni poziomej
    oraz odbicie od gruntu. Wartość wskazuje, ile razy płaska powierzchnia
    dostaje więcej promieniowania niż pochylona.
    """
    elevation, azimuth = solar_position(day, hour, latitude, longitude)
    if elevation <= 0:
        return 0.0
    tilt = math.radians(tilt_deg)
    panel_azimuth = math.radians(azimuth_deg)
    cos_zenith = math.cos(math.pi / 2.0 - elevation)
    cos_incidence = math.cos(math.pi / 2.0 - elevation) * math.cos(tilt) + math.sin(
        math.pi / 2.0 - elevation
    ) * math.sin(tilt) * math.cos(azimuth - panel_azimuth)
    cos_incidence = max(cos_incidence, 0.0)
    cos_zenith = max(cos_zenith, 0.05)
    # masa powietrza (Kasten–Young) i transmisja atmosferyczna
    air_mass = 1.0 / (cos_zenith + 0.50572 * (96.07995 - cos_zenith) ** -1.6364)
    tau = 0.7 ** (air_mass**0.678)
    beam = (1.0 / 1.0) * (cos_incidence / cos_zenith) * (1.0 - tau**8)
    diffuse = (tau**5 / 0.15) * (1.0 - math.cos(tilt))
    ground = (0.2 / 0.2) * (1.0 - math.cos(tilt)) / 2.0
    return max(beam + diffuse + ground, 0.05)


def pv_to_ghi_equivalent(
    power_w: float,
    *,
    kwp: float,
    efficiency: float,
    day: date,
    hour: float,
    latitude: float,
    longitude: float,
    tilt_deg: float,
    azimuth_deg: float,
) -> float:
    """Moc instalacji PV → równoważne natężenie poziome [W/m²].

    `power_w` — oczekiwana moc PV w tym slocie.
    `kwp` — moc szczytowa instalacji [kWp].
    `efficiency` — sprawność systemu (moduły × temperatura × falownik),
    uwzględniająca też przycięcie mocy przez falownik.

    Model cen uczył się na natężeniu (W/m²) z archiwum pogodowego, więc
    przeliczenie musi dawać tę samą skalę. Wystarczy przybliżenie —
    model jest odporny na ±50 % błąd w tej zmiennej.
    """
    if power_w <= 0 or kwp <= 0 or efficiency <= 0:
        return 0.0
    gain = plane_gain(day, hour, latitude, longitude, tilt_deg, azimuth_deg)
    if gain <= 0:
        return 0.0
    return power_w / (kwp * 1000.0 * efficiency * gain)


def build_pv_payload(
    entries: Sequence[Mapping[str, Any]],
    *,
    now: datetime,
    horizon_h: float = 24.0,
) -> dict[str, float]:
    """`pv_power_forecast` — słownik znacznik -> moc PV [W].

    Format słownika pozwala EMHASS dopasować rozdzielczość do
    `optimization_time_step`. Wpisy spoza horyzontu (przeszłe) są
    pomijane — EMHASS potrzebuje wyłącznie przyszłości.
    """
    if not entries:
        raise PriceDataError("brak horyzontu prognozy PV")
    out: dict[str, float] = {}
    now_utc = now.astimezone(timezone.utc)
    for entry in entries:
        start = entry["start"]
        start_utc = start.astimezone(timezone.utc)
        if start_utc < now_utc - timedelta(minutes=1):
            continue
        out[format_timestamp(start)] = float(entry["power"])
    if not out:
        raise PriceDataError("brak przyszłych pozycji prognozy PV")
    return out


def solar_elevation_deg(
    latitude_deg: float,
    longitude_deg: float,
    when_utc: datetime,
) -> float:
    """Oblicza elewację Słońca w stopniach dla podanej pozycji i czasu UTC.

    Uproszczony model (dokładność ~1-2 stopnia), wystarczający do wykrycia
    wschodu/zachodu słońca. Nie wymaga zewnętrznych bibliotek.
    """
    lat_rad = math.radians(latitude_deg)
    # Dzień roku (1-365/366)
    n = when_utc.timetuple().tm_yday
    # Deklinacja Słońca w radianach (wzór Cooper)
    dec_rad = math.radians(23.45 * math.sin(math.radians(360.0 * (284 + n) / 365.0)))
    # Czas słoneczny w godzinach (korygujemy długość geograficzną)
    # UTC -> czas lokalny słoneczny: hour + longitude/15
    utc_hour = when_utc.hour + when_utc.minute / 60.0 + when_utc.second / 3600.0
    solar_hour = utc_hour + longitude_deg / 15.0
    hour_angle_rad = math.radians(15.0 * (solar_hour - 12.0))
    # Elewacja
    sin_elev = (
        math.sin(lat_rad) * math.sin(dec_rad)
        + math.cos(lat_rad) * math.cos(dec_rad) * math.cos(hour_angle_rad)
    )
    sin_elev = max(-1.0, min(1.0, sin_elev))
    return math.degrees(math.asin(sin_elev))


def _forecast_solar_timestamp(raw: Any, tz: tzinfo) -> datetime | None:
    """Znacznik czasu z forecast.solar → aware datetime.

    API zwraca czasy **lokalne** bez strefy. `parse_timestamp` traktuje
    brak strefy jako UTC (kontrakt EMHASS), więc tutaj uzupełniamy ją
    strefą lokalną.
    """
    if isinstance(raw, datetime):
        return raw if raw.tzinfo is not None else raw.replace(tzinfo=tz)
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=tz)
    return parsed


async def fetch_forecast_solar_pv(
    session: Any,
    latitude: float,
    longitude: float,
    declination: float,
    azimuth: float,
    peak_power_w: float,
    *,
    now: datetime,
    horizon_h: float,
    tz: tzinfo,
) -> list[dict[str, Any]]:
    """Prognoza PV z forecast.solar (darmowe API, bez klucza API).

    Zwraca listę {start, end, power} w W, w siatce `PROFILE_SLOT_MIN`,
    dla horyzontu od `now` do `now + horizon_h`.

    Konwencje API:

    * `az` przyjmuje -180…180, gdzie 0 = południe. Home Assistant podaje
      azymut od północy (0…360), więc `azimuth` jest tu w konwencji HA
      i konwersja odbywa się w tej funkcji,
    * moc instalacji podaje się w kWp, a argument jest w watach,
    * `?format=start-end` zwraca `result.watts` jako listę
      `{start, end, value}`. Pierwszy i ostatni interwał bywa niepełny
      (świt/zmierzch) — sloty liczymy jako średnią ważoną pokryciem,
      żeby nie dublować mocy i nie zaniżać skrajnych slotów zerami.
    """
    if peak_power_w <= 0:
        return []
    azimuth_fs = ((float(azimuth) - 180.0 + 180.0) % 360.0) - 180.0
    url = (
        f"https://api.forecast.solar/estimate/{latitude}/{longitude}/"
        f"{declination}/{azimuth_fs:.1f}/{peak_power_w / 1000.0:.3f}"
        "?format=start-end"
    )
    try:
        async with session.get(url, timeout=15) as resp:
            if resp.status != 200:
                _LOGGER.warning("forecast.solar: HTTP %s", resp.status)
                return []
            data = await resp.json()
    except Exception as err:  # noqa: BLE001
        _LOGGER.warning("forecast.solar: %s", err)
        return []

    result = data.get("result") if isinstance(data, Mapping) else None
    if not isinstance(result, Mapping):
        return []
    watts = result.get("watts")

    raw_items: list[tuple[Any, Any, Any]] = []
    if isinstance(watts, Mapping):
        for raw_start, entry in watts.items():
            if isinstance(entry, Mapping):
                raw_items.append((raw_start, entry.get("end"), entry.get("value")))
            else:
                raw_items.append((raw_start, None, entry))
    elif isinstance(watts, Sequence) and not isinstance(watts, (str, bytes)):
        for entry in watts:
            if isinstance(entry, Mapping):
                raw_items.append(
                    (entry.get("start"), entry.get("end"), entry.get("value"))
                )

    step = timedelta(minutes=PROFILE_SLOT_MIN)
    lower = now - timedelta(minutes=1)
    horizon_end = now + timedelta(hours=horizon_h)
    buckets: dict[datetime, list[tuple[float, float]]] = {}
    for raw_start, raw_end, raw_power in raw_items:
        start = _forecast_solar_timestamp(raw_start, tz)
        if start is None:
            continue
        end = _forecast_solar_timestamp(raw_end, tz)
        if end is None or end <= start:
            end = start + step
        power = to_float(raw_power)
        if power is None:
            continue
        power = max(0.0, power)
        slot = start.replace(second=0, microsecond=0)
        slot -= timedelta(minutes=slot.minute % PROFILE_SLOT_MIN)
        while slot < end:
            slot_end = slot + step
            overlap = (min(end, slot_end) - max(start, slot)).total_seconds()
            if overlap > 0:
                buckets.setdefault(slot, []).append((power, overlap))
            slot = slot_end

    out: list[dict[str, Any]] = []
    for slot, samples in sorted(buckets.items()):
        slot_end = slot + step
        if slot_end <= lower or slot > horizon_end:
            continue
        weight = sum(item[1] for item in samples)
        if weight <= 0:
            continue
        out.append(
            {
                "start": slot,
                "end": slot_end,
                "power": sum(power * w for power, w in samples) / weight,
            }
        )
    return out


def _pvlib_series(
    hourly: Mapping[str, list],
    *,
    latitude: float,
    longitude: float,
    peak_power_w: float,
    ac_power_w: float,
    tilt_deg: float,
    azimuth_deg: float,
    tz: tzinfo,
    start: datetime,
    end: datetime,
) -> list[dict[str, Any]]:
    """Moc AC [W] co `PROFILE_SLOT_MIN` minut — łańcuch pvlib.

    Godzinowe szeregi Open-Meteo (UTC) są interpolowane do siatki 15-min,
    a następnie przeliczane modelem fizycznym:

    * `solarposition.get_solarposition` — pozycja Słońca,
    * `irradiance.get_total_irradiance` (Hay-Davies) — POA na płaszczyźnie
      paneli z nachylenia i azymutu,
    * `temperature.faiman` — temperatura ogniwa (wiatr, temperatura powietrza),
    * `pvsystem.pvwatts_dc` — moc DC z współczynnikiem temperaturowym,
    * `inverter.pvwatts` — sprawność i ograniczenie mocą AC falownika.

    Noc jest zwracana jako 0 W (nie pomijana) — inaczej EMHASS „trzyma”
    ostatnią niezerową moc PV przez całą noc.
    """
    frame = _pd.DataFrame(
        {
            "ghi": hourly["shortwave_radiation"],
            "dni": hourly["direct_normal_irradiance"],
            "dhi": hourly["diffuse_radiation"],
            "temp_air": hourly["temperature_2m"],
            "wind": hourly["wind_speed_10m"],
        },
        index=_pd.DatetimeIndex(_pd.to_datetime(hourly["time"])).tz_localize("UTC"),
    ).sort_index()
    frame = frame[~frame.index.duplicated(keep="first")]

    grid = _pd.date_range(
        frame.index[0],
        frame.index[-1],
        freq=f"{15}min",
        tz="UTC",
    )
    frame = (
        frame.reindex(frame.index.union(grid))
        .interpolate(method="time")
        .reindex(grid)
        .ffill()
        .bfill()
        .fillna(0.0)
    )

    position = _pvlib.solarposition.get_solarposition(grid, latitude, longitude)
    poa = _pvlib.irradiance.get_total_irradiance(
        tilt_deg,
        azimuth_deg,
        position["apparent_zenith"],
        position["azimuth"],
        frame["dni"],
        frame["ghi"],
        frame["dhi"],
        dni_extra=_pvlib.irradiance.get_extra_radiation(grid),
        albedo=PVLIB_ALBEDO,
        model="haydavies",
    )["poa_global"].clip(lower=0.0)

    cell_temp = _pvlib.temperature.faiman(poa, frame["temp_air"], frame["wind"])
    dc = _pvlib.pvsystem.pvwatts_dc(
        poa,
        cell_temp,
        pdc0=peak_power_w,
        gamma_pdc=PVLIB_GAMMA_PDC,
    ).clip(lower=0.0) * PVLIB_SYSTEM_LOSSES
    ac = _pvlib.inverter.pvwatts(dc, pdc0=ac_power_w).clip(lower=0.0)

    start_utc = start.astimezone(timezone.utc)
    end_utc = end.astimezone(timezone.utc)
    out: list[dict[str, Any]] = []
    for ts, power in ac.items():
        if ts < start_utc or ts > end_utc:
            continue
        slot_start = ts.tz_convert(tz)
        out.append(
            {
                "start": slot_start,
                "end": slot_start + timedelta(minutes=15),
                "power": float(power),
            }
        )
    return out


async def fetch_openmeteo_pv(
    session: Any,
    latitude: float,
    longitude: float,
    peak_power_w: float,
    *,
    now: datetime,
    horizon_h: float,
    tz: tzinfo,
    tilt_deg: float = 30.0,
    azimuth_deg: float = 180.0,
    ac_power_w: float | None = None,
    hass: Any = None,
) -> list[dict[str, Any]]:
    """Prognoza PV z Open-Meteo przeliczona modelem pvlib.

    Open-Meteo jest **fallbackiem**: używany tylko dla slotów, których nie
    pokrywa źródło główne (Solcast / forecast.solar). Zwraca listę
    {start, end, power} w W na siatce 15-minut, od `now` do `now + horizon_h`.

    :param ac_power_w: moc AC falownika [W] — ogranicza clipping; domyślnie
        moc szczytowa instalacji.
    :param hass: instancja Home Assistant — gdy podana, obliczenia pandas
        idą w executorze, poza pętlą zdarzeń.
    """
    if _pvlib is None or _pd is None:
        _LOGGER.warning(
            "pvlib niedostępny — fallback Open-Meteo wyłączony "
            "(sprawdź requirements w manifest.json)"
        )
        return []

    import math as _math

    days = min(16, int(_math.ceil((horizon_h + 24.0) / 24.0)) + 1)
    url = (
        "https://api.open-meteo.com/v1/forecast"
        f"?latitude={latitude:.5f}&longitude={longitude:.5f}"
        "&hourly=shortwave_radiation,direct_normal_irradiance,"
        "diffuse_radiation,temperature_2m,wind_speed_10m"
        f"&forecast_days={days}&timezone=UTC"
    )
    try:
        async with session.get(url, timeout=20) as resp:
            if resp.status != 200:
                _LOGGER.warning("Open-Meteo: HTTP %s", resp.status)
                return []
            data = await resp.json()
    except Exception as err:  # noqa: BLE001
        _LOGGER.warning("Open-Meteo nieosiągalny: %s", err)
        return []

    hourly = data.get("hourly") if isinstance(data, dict) else None
    if not isinstance(hourly, dict) or not hourly.get("time"):
        return []

    horizon_end = now + timedelta(hours=horizon_h)
    kwargs: dict[str, Any] = {
        "latitude": latitude,
        "longitude": longitude,
        "peak_power_w": peak_power_w,
        "ac_power_w": ac_power_w or peak_power_w,
        "tilt_deg": tilt_deg,
        "azimuth_deg": azimuth_deg,
        "tz": tz,
        "start": now,
        "end": horizon_end,
    }
    try:
        if hass is not None:
            series = await hass.async_add_executor_job(
                lambda: _pvlib_series(hourly, **kwargs)
            )
        else:
            series = _pvlib_series(hourly, **kwargs)
    except Exception as err:  # noqa: BLE001
        _LOGGER.warning("Model pvlib nie powiódł się: %s", err)
        return []

    if series:
        _LOGGER.info(
            "Open-Meteo (pvlib): %d slotów, szczyt %.0f W",
            len(series),
            max(entry["power"] for entry in series),
        )
    return series


def merge_pv_forecasts(
    primary: list[dict[str, Any]],
    fallback: list[dict[str, Any]],
    horizon_end: datetime,
    tz: tzinfo,
    step_min: int = 15,
) -> list[dict[str, Any]]:
    """Łączy dwa zestawy prognozy PV.

    Primary (Solcast / forecast.solar) ma pierwszeństwo i pokrywa początek
    horyzontu. Fallback (Open-Meteo) uzupełnia **tylko ogon** — sloty po
    ostatnim slocie primary. Nie wstawiamy fallbacku w środku zakresu
    primary, bo źródła mają różne kroki (Solcast 30 min, Open-Meteo 15 min)
    i EMHASS uśredniając je do jednego kroku zaniżałby produkcję.
    """
    if not primary:
        return fallback
    if not fallback:
        return primary

    primary_end = max(entry["start"] for entry in primary)

    merged: list[dict[str, Any]] = list(primary)

    # Dodaj z fallbacku wyłącznie sloty po ostatnim slocie primary.
    for entry in fallback:
        if entry["start"] > primary_end:
            merged.append(entry)

    merged.sort(key=lambda e: e["start"])
    _LOGGER.info(
        "Merged PV forecast: primary=%d, fallback tail=%d, total=%d",
        len(primary),
        len(merged) - len(primary),
        len(merged),
    )
    return merged


def classify_pv_forecast_sources(
    entity_ids: Sequence[str], states_get: Any
) -> tuple[list[str], list[str], list[str]]:
    """Źródła horyzontu PV → (poprawne, wadliwe, chwilowo_niedostępne).

    `states_get` to wywołanie `hass.states.get(entity_id)` — celowo
    przekazujemy je z zewnątrz, żeby funkcja pozostała czysta
    (testowalna offline, bez importów Home Assistant).

    Klasyfikacja:

    * **poprawne** — encja istnieje, ma realny stan i atrybut
      `detailedForecast` z listą pozycji,
    * **wadliwe** — brak encji w maszynie stanów albo encja nie ma
      atrybutu `detailedForecast`. To błąd konfiguracji: takiego
      źródła nie da się użyć, więc przełącznik wysyłki PV ma zostać
      wyłączony, a prognozę PV liczy sam EMHASS,
    * **chwilowo_niedostępne** — encja istnieje, ale jej stan to
      `unknown` albo `unavailable`. To zwykle integracja, która jeszcze
      się nie odświeżyła (start Home Assistant) — nie wolno z tego
      powodu wyłączać przełącznika, bo problem jest przemijający.
    """
    valid: list[str] = []
    broken: list[str] = []
    transient: list[str] = []
    for entity_id in entity_ids:
        state = states_get(entity_id)
        if state is None:
            broken.append(entity_id)
            continue
        raw_state = str(getattr(state, "state", "") or "")
        attributes = getattr(state, "attributes", None) or {}
        forecast = attributes.get(KEY_DETAILED_FORECAST)
        if isinstance(forecast, Sequence) and not isinstance(forecast, (str, bytes)):
            valid.append(entity_id)
            continue
        if raw_state.lower() in ("unknown", "unavailable"):
            transient.append(entity_id)
            continue
        broken.append(entity_id)
    return valid, broken, transient


def pv_forecast_blocker(
    entity_ids: Sequence[str], states_get: Any
) -> tuple[bool, list[str]]:
    """Czy przełącznik wysyłki prognozy PV ma zostać wyłączony?

    Zwraca (wyłącz, encje_z_problemem).

    * brak wskazanych encji → **wyłącz** (użytkownik nie ma źródła
      prognozy PV, prognozę liczy sam EMHASS),
    * którakolwiek wskazana encja jest wadliwa → **wyłącz**. Horyzont
      przekazywany do EMHASS musi być ciągły — luka w danych oznacza
      błąd po stronie EMHASS, a nie „mniejsza prognoza",
    * encja chwilowo niedostępna (`unknown`/`unavailable`, np. integracja
      jeszcze się nie odświeżyła po starcie HA) → **nie wyłączamy**;
      ten cykl po prostu pomija prognozę PV.
    """
    if not entity_ids:
        return True, []
    _valid, broken, _transient = classify_pv_forecast_sources(
        entity_ids, states_get
    )
    if broken:
        return True, broken
    return False, []


