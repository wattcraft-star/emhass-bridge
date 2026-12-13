"""E10 — czysta logika warstwy cen EMHASS (bez importów Home Assistant).

Most nie zna taryfy energii, operatora ani sposobu wyceny. Zna tylko
**kontrakt**: dowolny sensor publikujący listę prognozy cen w atrybucie
`forecast` o kształcie:

    [{"start": "2026-10-19T21:15:00+02:00",
      "end":   "2026-10-19T21:30:00+02:00",
      "buy":   1.1123,
      "sell":  0.9875}, ...]

Źródłem może być adapter Polish Energy Prices, dowolna taryfa/operator
(zakup dynamiczny lub statyczny, sprzedaż rynkowa RCE albo stała RCEM)
albo dowolna inna integracja o tym samym kształcie danych.

Ten moduł:
* normalizuje wpisy (odrzuca `None`, niepoprawne znaczniki, wartości
  nienumeryczne),
* buduje runtime payload EMHASS (`load_cost_forecast`,
  `prod_price_forecast`) w formacie słownika znacznik -> cena,
* sprawdza, czy pokrycie horyzontu jest wystarczające.

Ostatni punkt jest ważny: dokumentacja EMHASS ostrzega, że brakujące
okno jest **po cichu** dopełniane ostatnią znaną ceną, co daje plan
wyceniony błędnie. Dlatego brak pokrycia to błąd, nie ostrzeżenie.

Moduł jest testowalny offline przez `tests/test_prices_logic.py`.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone, tzinfo
from statistics import median
from typing import Any, Mapping, Sequence

# Profiling typowego dnia — wypełnianie ogona horyzontu, gdy dostawca cen
# nie opublikował jeszcze cen na kolejny dzień ( PSE publikuje je
# codziennie ok. 13:40–14:50 czasu lokalnego, więc przez ~14 h na dobę
# pełne 24-godzinne pokrycie nie istnieje).
#
# Profil to cena z TEJ SAMEJ godziny doby z poprzednich dni. Reguła działa
# dla każdej taryfy:
#   * taryfa statyczna peak/offpeak -> profil odtwarza taryfę dokładnie
#     (dziś o 03:00 jest tak samo drogo jak jutro o 03:00),
#   * taryfa dynamiczna -> profil jest najlepszą prostą estymacją
#     jutrzejszego kształtu cen (zamiast płaskiej ceny, która zabija
#     sygnał cenowy w funkcji celu MPC).
PROFILE_SLOT_MIN = 15
PROFILE_DAYS = 3

# Wartości, które oznaczają "brak danych" w stanie encji.
INVALID_STATES = ("unknown", "unavailable", "none", "")

# Klucze, których oczekujemy w każdym wpisie prognozy.
KEY_START = "start"
KEY_END = "end"
KEY_BUY = "buy"
KEY_SELL = "sell"

# Klucze atrybutu `detailedForecast` w integracji Solcast (HACS) — horyzont
# prognozy PV w krokach 30-minutowych: `period_start`, `pv_estimate`.
KEY_DETAILED_FORECAST = "detailedForecast"
KEY_PERIOD_START = "period_start"
KEY_PV_ESTIMATE = "pv_estimate"

# Tryb wyceny sprzedaży. `rce` = cena rynkowa w horyzoncie; każda inna
# wartość (np. `rcem` — średnia miesięczna) = jedna stawka na cały okres.
SALE_MODE_RCE = "rce"
SALE_MODE_BUY = "buy"

# Domyślny horyzont optymalizacji (h) — pokrycie prognozy, którego wymagamy.
DEFAULT_HORIZON_H = 24.0

# Minimalne pokrycie (h) — poniżej tej wartości plan byłby wyceniony na
# uzupełnionych danych, więc nie wolno go wysłać.
MIN_HORIZON_H = 6.0

# Tolerancja na niedokładne okno pokrycia (h). Progresja cen RCE bywa
# niekompletna na samym końcu doby; 15 min tolerancji nie zmieni wyceny.
COVERAGE_TOLERANCE_H = 0.25


class PriceDataError(ValueError):
    """Dane cenowe nie nadają się do wysłania do EMHASS."""


def to_float(value: Any) -> float | None:
    """Liczba albo None (None, '', 'null', 'none', 'unknown', NaN)."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str):
        stripped = value.strip()
        if stripped.lower() in ("", "none", "null", "unknown", "unavailable"):
            return None
        try:
            parsed = float(stripped)
        except ValueError:
            return None
    else:
        try:
            parsed = float(value)
        except (TypeError, ValueError):
            return None
    if parsed != parsed:  # NaN
        return None
    if parsed in (float("inf"), float("-inf")):
        return None
    return parsed


def parse_timestamp(raw: Any) -> datetime | None:
    """Znacznik czasu jako aware datetime.

    Akceptuje:
    * tekst ISO 8601 z offsetem (lub bez — wtedy UTC, zgodnie z kontraktem
      EMHASS),
    * gotowy obiekt `datetime` (tak zwraca integracja Solcast przez
      atrybut `detailedForecast` — tam `period_start` jest datetime, nie
      tekstem).

    Brak informacji o strefie w obiekcie `datetime` oznacza czas
    lokalny HA — strefę uzupełniamy strefą systemu.
    """
    if isinstance(raw, datetime):
        if raw.tzinfo is None:
            return raw.astimezone()
        return raw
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
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def normalize_entry(raw: Any) -> dict[str, Any] | None:
    """Jeden wpis prognozy → {start, end, buy, sell} albo None.

    Odrzucamy wpisy bez poprawnego znacznika `start` oraz wpisy, w których
    żadna cena nie jest liczbą. Pojedyncza cena `None` (np. `buy` przy
    zakupie dynamicznym bez danych RCE) **nie** odrzuca wpisu — brakuje
    wtedy tylko tej serii cen.
    """
    if not isinstance(raw, Mapping):
        return None
    start = parse_timestamp(raw.get(KEY_START))
    if start is None:
        return None
    end = parse_timestamp(raw.get(KEY_END))
    if end is None or end <= start:
        end = start + timedelta(minutes=15)
    buy = to_float(raw.get(KEY_BUY))
    sell = to_float(raw.get(KEY_SELL))
    if buy is None and sell is None:
        return None
    return {
        KEY_START: start,
        KEY_END: end,
        KEY_BUY: buy,
        KEY_SELL: sell,
    }


def normalize_forecast(raw: Any) -> list[dict[str, Any]]:
    """Cała prognoza → posortowana lista znormalizowanych wpisów."""
    if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
        return []
    out: list[dict[str, Any]] = []
    for item in raw:
        entry = normalize_entry(item)
        if entry is not None:
            out.append(entry)
    out.sort(key=lambda e: e[KEY_START])
    return out


def price_at(
    entries: Sequence[Mapping[str, Any]], now: datetime
) -> tuple[float | None, float | None, datetime | None]:
    """Cena buy/sell z wpisu obejmującego `now` (+ znacznik początku wpisu)."""
    for entry in entries:
        start = entry.get(KEY_START)
        end = entry.get(KEY_END)
        if start is None or end is None:
            continue
        if start <= now < end:
            return (
                to_float(entry.get(KEY_BUY)),
                to_float(entry.get(KEY_SELL)),
                start,
            )
    return None, None, None


def format_timestamp(value: datetime) -> str:
    """Znacznik w formacie akceptowanym przez EMHASS (offset wliczony)."""
    return value.isoformat()


def coverage(
    entries: Sequence[Mapping[str, Any]],
    *,
    now: datetime,
    horizon_h: float = DEFAULT_HORIZON_H,
) -> tuple[bool, float]:
    """(czy pokrycie wystarcza, brakujące godziny).

    Pokrycie liczymy jako najdłuższy spójny przedział od `now` do końca
    ostatniego ciągłego wpisu. Luka w danych przerywa ciągłość — bo
    EMHASS wypełniłby lukę ostatnią ceną.
    """
    if not entries:
        return False, horizon_h
    target_end = now + timedelta(hours=horizon_h)
    reached = now
    for entry in entries:
        start = entry[KEY_START]
        if start > reached + timedelta(minutes=1):
            break  # luka — dalsze wpisy nie tworzą już spójnego pokrycia
        if entry[KEY_END] > reached:
            reached = entry[KEY_END]
        if reached >= target_end:
            return True, 0.0
    missing_h = (target_end - reached).total_seconds() / 3600.0
    return missing_h <= COVERAGE_TOLERANCE_H, max(missing_h, 0.0)


def build_sell_series(
    entries: Sequence[Mapping[str, Any]],
    *,
    sale_mode: str = SALE_MODE_RCE,
    constant_price: float | None = None,
) -> dict[str, float]:
    """`prod_price_forecast` — słownik znacznik -> cena sprzedaży.

    Tryb `rce` (cena rynkowa): bierzemy cenę z każdego kroku horyzontu.

    Tryby stałe (np. `rcem` — średnia miesięczna): stawka jest jedna dla
    całego okresu, więc powielamy ją na wszystkie kroki. **Nie ufamy
    wtedy polu `sell` z prognozy** — dostawcy cen mogą tam podawać
    zawsze cenę rynkową, niezależnie od
    własnego trybu wyceny. Stawka stała przychodzi z osobnego sensora
    (`constant_price`).

    Gdy w trybie stałym brak stawki, zwracamy pusty słownik — brak
    `prod_price_forecast` jest wtedy poprawnym wynikiem (EMHASS użyje
    ceny stałej z własnej konfiguracji).
    """
    if sale_mode in (SALE_MODE_RCE, SALE_MODE_BUY):
        out: dict[str, float] = {}
        for entry in entries:
            if entry[KEY_SELL] is not None:
                out[format_timestamp(entry[KEY_START])] = entry[KEY_SELL]
        return out

    if constant_price is None:
        return {}
    return {
        format_timestamp(entry[KEY_START]): constant_price
        for entry in entries
        if entry[KEY_BUY] is not None
    }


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


def build_pv_payload(
    entries: Sequence[Mapping[str, Any]],
    *,
    now: datetime,
    horizon_h: float = DEFAULT_HORIZON_H,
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


def build_price_payload(
    entries: Sequence[Mapping[str, Any]],
    *,
    now: datetime,
    horizon_h: float = DEFAULT_HORIZON_H,
    sell_enabled: bool = True,
    sale_mode: str = SALE_MODE_RCE,
    sell_constant: float | None = None,
) -> dict[str, Any]:
    """Runtime payload EMHASS: `load_cost_forecast` + `prod_price_forecast`.

    `load_cost_forecast` — cena zakupu energii z sieci (gross PLN/kWh).
    `prod_price_forecast` — cena sprzedaży nadmiaru PV do sieci.

    Format słownika (`{znacznik: cena}`) jest rekomendowany przez
    dokumentację EMHASS: pozwala na automatyczne dopasowanie rozdzielczości
    do `optimization_time_step` i obsługuje strefy czasowe poprawnie.

    Wpisy bez ceny zakupu (`buy is None`) są pomijane — EMHASS odrzuca
    `null` w prognozie. Wpisy bez ceny sprzedaży są pomijane tylko w
    `prod_price_forecast` (sprzedaż może nie być prognozowana).
    """
    if not entries:
        raise PriceDataError("brak pozycji prognozy cen")
    ok, missing_h = coverage(entries, now=now, horizon_h=horizon_h)
    if not ok:
        raise PriceDataError(
            f"pokrycie horyzontu niewystarczające: brakuje {missing_h:.2f} h"
        )

    buy: dict[str, float] = {}
    for entry in entries:
        if entry[KEY_BUY] is not None:
            buy[format_timestamp(entry[KEY_START])] = entry[KEY_BUY]

    if not buy:
        raise PriceDataError("brak cen zakupu w prognozie")

    payload: dict[str, Any] = {"load_cost_forecast": buy}
    if sell_enabled:
        sell = build_sell_series(
            entries, sale_mode=sale_mode, constant_price=sell_constant
        )
        if sell:
            payload["prod_price_forecast"] = sell
    return payload


def _floor_to_slot(moment: datetime) -> datetime:
    """Moment przycięty do początku slotu 15-minutowego (UTC)."""
    minute = moment.minute - (moment.minute % PROFILE_SLOT_MIN)
    return moment.replace(minute=minute, second=0, microsecond=0)


def build_typical_day_profile(
    samples: Sequence[tuple[datetime, float]],
    *,
    tz: tzinfo,
    days: int = PROFILE_DAYS,
    now: datetime | None = None,
) -> dict[int, float]:
    """Profil typowego dnia: slot doby (0..95) -> cena.

    `samples` — historia sensora ceny: pary (znacznik czasu aware, cena),
    w dowolnej kolejności. Wartość zapisana w danej chwili obowiązuje do
    następnego wpisu — stan encji trwa do zmiany (dla taryfy statycznej
    recorder zapisuje tylko momenty zmiany, nie każdy kwadrat).

    Dla każdego slotu 15-minutowego doby bierzemy **medianę** cen z
    ostatnich `days` dni, w których ten slot wystąpił. Mediana, nie
    średnia: próbka z początku okna (stan z chwili startu historii) bywa
    jednorazowym odstępem i nie powinna przewlekać reszty dni.

    `tz` — strefa lokalna instalacji; sloty doby liczymy w czasie
    lokalnym, bo taryfa jest lokalna.
    """
    now = now or datetime.now(timezone.utc)
    window_start = now - timedelta(days=days)
    ordered = sorted(
        (timestamp, float(value))
        for timestamp, value in samples
        if value is not None
    )
    collected: dict[int, list[float]] = {}
    index = 0
    current: float | None = None
    slot = _floor_to_slot(window_start)
    step = timedelta(minutes=PROFILE_SLOT_MIN)
    while slot <= now:
        while index < len(ordered) and ordered[index][0] <= slot:
            current = ordered[index][1]
            index += 1
        if current is not None:
            local = slot.astimezone(tz)
            key = local.hour * 4 + local.minute // PROFILE_SLOT_MIN
            collected.setdefault(key, []).append(current)
        slot += step
    return {
        key: float(median(values)) for key, values in collected.items()
    }


def profile_price(profile: Mapping[int, float], local_dt: datetime) -> float | None:
    """Cena profilu dla lokalnej chwili (None = brak slotu w profilu)."""
    if not profile:
        return None
    key = local_dt.hour * 4 + local_dt.minute // PROFILE_SLOT_MIN
    return profile.get(key)


def fill_price_tail(
    series: Mapping[str, float],
    source: str,
    horizon_end: datetime,
    *,
    tz: tzinfo,
    step_min: int = PROFILE_SLOT_MIN,
    predicted: Mapping[str, float] | None = None,
    rdn_entries: Sequence[Mapping[str, Any]] | None = None,
    same_weekday_profile: Mapping[int, float] | None = None,
    typical_profile: Mapping[int, float] | None = None,
) -> tuple[dict[str, float], int, int, int, str]:
    """Ogon horyzontu wypełniany z wybranego źródła (połączony wariant fill_price_tail / hold_last_tail / fill_price_tail_smart).

    Zwraca (seria, liczba kroków wypełnionych źródłem, liczba fallback,
            liczba kroków wypełnionych rdn.jest.pro, dominujące źródło).

    `source` — wybrane źródło ogona: "rdn_jest_pro", "same_weekday",
               "typical_day", "hold_last", "lear".

    Day-aware: dla każdego brakującego slotu wybiera najlepsze dostępne
    źródło na podstawie `source` i dostępnych danych. Łańcuch fallback:
    lear (tylko przy source="rdn_jest_pro" i przekazanym `predicted`)
    → same_weekday → typical → hold_last.

    `predicted` ma klucze pełnych znaczników ISO (start slotu), tak jak
    `ts_key` w pętli.
    """
    if not series:
        return {}, 0, 0, 0, "none"

    # Dla źródła typowego dnia brak profilu = brak wypełnienia (stare zachowanie fill_price_tail)
    if source == "typical_day" and not typical_profile:
        return dict(series), 0, 0, 0, "none"

    out = dict(series)
    last_key = max(out)
    try:
        cursor = datetime.fromisoformat(last_key)
    except ValueError:
        return out, 0, 0, 0, "none"

    step = timedelta(minutes=step_min)
    mean_typical = (
        float(median(list(typical_profile.values()))) if typical_profile else None
    )
    last_value = out[last_key]

    filled_source = 0
    fallback = 0
    filled_rdn = 0
    used: dict[str, int] = {}

    # Zbuduj mapę RDN: znacznik ISO → cena
    rdn_map: dict[str, float] = {}
    if rdn_entries:
        for entry in rdn_entries:
            try:
                ts = entry["start"]
                if isinstance(ts, datetime) and ts.tzinfo is not None:
                    ts = ts.astimezone(tz)
                rdn_map[ts.isoformat()] = float(entry["buy"])
            except (KeyError, ValueError, TypeError):
                continue

    cursor = cursor + step
    while cursor <= horizon_end:
        ts_key = format_timestamp(cursor)
        local = cursor.astimezone(tz)
        value = None
        rdn_used = False
        source_name: str | None = None

        if source == "rdn_jest_pro":
            # RDN jest godzinowe — szukaj po godzinie (floor do pełnej godziny)
            hour_key = cursor.replace(minute=0, second=0, microsecond=0).isoformat()
            if hour_key in rdn_map:
                value = rdn_map[hour_key]
                rdn_used = True
                source_name = "rdn_jest_pro"
        elif source == "same_weekday" and same_weekday_profile:
            value = profile_price(same_weekday_profile, local)
            source_name = "same_weekday"
        elif source == "typical_day" and typical_profile:
            value = profile_price(typical_profile, local)
            source_name = "typical_day"
        elif source == "hold_last":
            value = last_value
            source_name = "hold_last"
        elif source == "lear" and predicted:
            value = predicted.get(ts_key)
            source_name = "lear"

        if value is None:
            # Fallback: lear (RDN bez ceny) → same_weekday → typical → hold_last
            if predicted and source == "rdn_jest_pro":
                value = predicted.get(ts_key)
                if value is not None:
                    source_name = "lear"
            if value is None and same_weekday_profile:
                value = profile_price(same_weekday_profile, local)
                if value is not None:
                    source_name = "same_weekday"
            if value is None and typical_profile:
                value = profile_price(typical_profile, local)
                if value is not None:
                    source_name = "typical_day"
            if value is None:
                value = mean_typical if mean_typical is not None else last_value
                source_name = "hold_last"
                fallback += 1

        if value is None:
            value = last_value
            source_name = "hold_last"
            fallback += 1

        source_name = source_name or "hold_last"
        used[source_name] = used.get(source_name, 0) + 1
        out[ts_key] = value
        filled_source += 1
        if rdn_used:
            filled_rdn += 1
        cursor = cursor + step

    priority = ("rdn_jest_pro", "same_weekday", "typical_day", "hold_last", "lear")
    source_used = max(
        priority, key=lambda name: (used.get(name, 0), -priority.index(name))
    )
    return out, filled_source, fallback, filled_rdn, source_used


def fill_with_prediction(
    series: Mapping[str, float],
    predicted: Mapping[str, float],
    *,
    tz: tzinfo,
    horizon_end: datetime,
    step_min: int = PROFILE_SLOT_MIN,
) -> tuple[dict[str, float], int, int]:
    """Ogon horyzontu wypełniony **przewidzianymi** cenami.

    `predicted` — ceny na kolejny dzień w formacie {'HH:MM': cena}.
    Ogon zaczyna się po ostatnim opublikowanym kwadracie, więc pada na
    sloty dnia następnego — dokładnie tam, gdzie model ma prognozę.

    Zwraca (seria, liczba kroków wypełnionych prognozą, liczba kroków
    wypełnionych ostatnią znaną ceną).
    """
    if not series or not predicted:
        return dict(series), 0, 0
    out = dict(series)
    last_key = max(out)
    try:
        cursor = datetime.fromisoformat(last_key)
    except ValueError:
        return out, 0, 0
    last_value = out[last_key]
    step = timedelta(minutes=step_min)
    filled = 0
    fallback = 0
    cursor = cursor + step
    while cursor <= horizon_end:
        slot = cursor.strftime("%H:%M")
        value = predicted.get(slot)
        if value is None:
            value = last_value
            fallback += 1
        out[format_timestamp(cursor)] = value
        filled += 1
        cursor = cursor + step
    return out, filled, fallback


def buys_at_market_price(
    buy: Mapping[str, float], sell: Mapping[str, float], *, tolerance: float = 0.02
) -> bool:
    """Czy użytkownik kupuje energię po cenie rynkowej (RCE)?

    Model prognozy cen przewiduje **cenę rynkową RCE** — czyli cenę
    sprzedaży nadmiaru. Jest ona też ceną zakupu tylko wtedy, gdy taryfa
    zakupu jest dynamiczna (kupno po cenie rynkowej). Dla taryfy stałej
    (np. G12 Enea) cena zakupu jest stała i nie zależy od rynku — wtedy
    prognoza rynkowa byłaby błędna dla strony zakupu.

    Rozpoznajemy to po zbieżności opublikowanych cen: jeśli cena zakupu
    pokrywa się z ceną sprzedaży w większości kwadratów, zakup idzie po
    cenie rynkowej.
    """
    common = set(buy) & set(sell)
    if len(common) < 8:
        return False
    close = sum(
        1 for key in common if abs(buy[key] - sell[key]) <= tolerance
    )
    return close >= 0.8 * len(common)


def summarize_payload(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Krótki opis payloadu — do logu i do odpowiedzi usługi."""
    out: dict[str, Any] = {}
    for key in ("load_cost_forecast", "prod_price_forecast"):
        series = payload.get(key)
        if not isinstance(series, Mapping) or not series:
            continue
        values = [v for v in series.values() if isinstance(v, (int, float))]
        if not values:
            continue
        out[key] = {
            "points": len(series),
            "min": round(float(min(values)), 4),
            "max": round(float(max(values)), 4),
            "first": min(series),
            "last": max(series),
        }
    return out
