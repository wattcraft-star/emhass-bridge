#!/usr/bin/env python3
"""Wektory offline E10 — czysta logika warstwy cen (bez Home Assistant).

Uruchomienie:  python3 tests/test_prices_logic.py

Zakres: normalizacja prognozy cen z dowolnego sensora (kształt
`forecast`), odrzucanie `None` i wartości nienumerycznych, budowa runtime
payloadu EMHASS (`load_cost_forecast`, `prod_price_forecast`), walidacja
pokrycia horyzontu z przerwą na lukę, format znaczników z offsetem.
"""
from __future__ import annotations

import importlib.util
import pathlib
import sys
from datetime import datetime as _dt
from datetime import timedelta as _td
from datetime import timezone as _tz

sys.dont_write_bytecode = True  # testy nie zostawiają __pycache__ w drzewie

_HERE = pathlib.Path(__file__).resolve().parent
_PRICES_PATH = (
    _HERE.parent / "custom_components" / "emhass_hoymiles_bridge" / "prices.py"
)

_spec = importlib.util.spec_from_file_location("bridge_prices_logic", _PRICES_PATH)
assert _spec is not None and _spec.loader is not None, _PRICES_PATH
prices = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = prices
_spec.loader.exec_module(prices)
sys.modules["prices"] = prices

# Ładuj moduł pv_forecast (funkcje PV wyodrębnione z prices.py)
_PVF_PATH = _HERE.parent / "custom_components" / "emhass_hoymiles_bridge" / "pv_forecast.py"
_spec_pvf = importlib.util.spec_from_file_location("bridge_pv_forecast_logic", _PVF_PATH)
assert _spec_pvf is not None and _spec_pvf.loader is not None, _PVF_PATH
pvf = importlib.util.module_from_spec(_spec_pvf)
sys.modules[_spec_pvf.name] = pvf
_spec_pvf.loader.exec_module(pvf)

PASSED = 0


def check(label: str, condition: bool) -> None:
    """Jedna asercja wektora z etykietą."""
    global PASSED
    if not condition:
        raise AssertionError(f"FAIL: {label}")
    PASSED += 1
    print(f"OK  {label}")


def entry(start: str, buy, sell, end: str | None = None) -> dict:
    """Wpis prognozy w formacie integracji cenowej."""
    out = {"start": start, "buy": buy, "sell": sell}
    if end is not None:
        out["end"] = end
    return out


# ---------------------------------------------------------------------------
# Parsowanie znaczników
# ---------------------------------------------------------------------------
now = prices.parse_timestamp("2026-10-19T21:15:00+02:00")
check("parse_timestamp z offsetem", now is not None)
check("parse_timestamp zachowuje offset", now.utcoffset().total_seconds() == 7200)

utc_naive = prices.parse_timestamp("2026-10-19T21:15:00")
check("parse_timestamp bez offsetu czyta jako UTC", utc_naive is not None)
check(
    "parse_timestamp bez offsetu daje UTC",
    utc_naive.utcoffset().total_seconds() == 0,
)

zulu = prices.parse_timestamp("2026-10-19T21:15:00Z")
check("parse_timestamp akceptuje Z", zulu is not None)
check("parse_timestamp Z daje UTC", zulu.utcoffset().total_seconds() == 0)

check("parse_timestamp odrzuca śmieci", prices.parse_timestamp("nie-data") is None)
check("parse_timestamp odrzuca None", prices.parse_timestamp(None) is None)
check("parse_timestamp odrzuca pusty string", prices.parse_timestamp("") is None)
check("parse_timestamp odrzuca liczbę", prices.parse_timestamp(12345) is None)

# ---------------------------------------------------------------------------
# Konwersja liczb
# ---------------------------------------------------------------------------
check("_to_float liczba", prices.to_float(1.5) == 1.5)
check("_to_float tekst liczbowy", prices.to_float("1.5") == 1.5)
check("_to_float None", prices.to_float(None) is None)
check("_to_float 'null'", prices.to_float("null") is None)
check("_to_float 'none'", prices.to_float("none") is None)
check("_to_float 'unknown'", prices.to_float("unknown") is None)
check("_to_float ''", prices.to_float("") is None)
check("_to_float 'abc'", prices.to_float("abc") is None)
check("_to_float bool True odrzucone", prices.to_float(True) is None)
check("_to_float bool False odrzucone", prices.to_float(False) is None)
check("_to_float NaN", prices.to_float(float("nan")) is None)
check("_to_float inf", prices.to_float(float("inf")) is None)

# ---------------------------------------------------------------------------
# Normalizacja pojedynczego wpisu
# ---------------------------------------------------------------------------
ok_entry = prices.normalize_entry(
    entry("2026-10-19T21:15:00+02:00", 1.1123, 0.9875, "2026-10-19T21:30:00+02:00")
)
check("normalize_entry zwraca wpis", ok_entry is not None)
check("normalize_entry zachowuje buy", ok_entry["buy"] == 1.1123)
check("normalize_entry zachowuje sell", ok_entry["sell"] == 0.9875)
check(
    "normalize_entry parsuje start",
    ok_entry["start"].isoformat() == "2026-10-19T21:15:00+02:00",
)

no_end = prices.normalize_entry(entry("2026-10-19T21:15:00+02:00", 1.0, 0.5))
check("normalize_entry uzupełnia brak end", no_end is not None)
check(
    "normalize_entry domyślne end = 15 min",
    (no_end["end"] - no_end["start"]).total_seconds() == 900,
)

bad_end = prices.normalize_entry(
    entry("2026-10-19T21:15:00+02:00", 1.0, 0.5, "2026-10-19T21:00:00+02:00")
)
check(
    "normalize_entry naprawia end <= start",
    (bad_end["end"] - bad_end["start"]).total_seconds() == 900,
)

partial = prices.normalize_entry(entry("2026-10-19T21:15:00+02:00", None, 0.5))
check("normalize_entry dopuszcza buy=None gdy sell jest liczbą", partial is not None)
check("normalize_entry buy=None zostaje None", partial["buy"] is None)

no_prices = prices.normalize_entry(entry("2026-10-19T21:15:00+02:00", None, None))
check("normalize_entry odrzuca wpis bez żadnej ceny", no_prices is None)

no_start = prices.normalize_entry(entry("nie-data", 1.0, 0.5))
check("normalize_entry odrzuca wpis bez start", no_start is None)

check("normalize_entry odrzuca nie-słownik", prices.normalize_entry("tekst") is None)
check("normalize_entry odrzuca None", prices.normalize_entry(None) is None)

# ---------------------------------------------------------------------------
# Normalizacja całej prognozy
# ---------------------------------------------------------------------------
raw = [
    entry("2026-10-19T21:30:00+02:00", 1.0, 0.5),
    entry("2026-10-19T21:15:00+02:00", 1.1, 0.6),
    entry("nie-data", 1.0, 0.5),
    entry("2026-10-19T21:45:00+02:00", None, None),
]
norm = prices.normalize_forecast(raw)
check("normalize_forecast odrzuca śmieci", len(norm) == 2)
check(
    "normalize_forecast sortuje rosnąco",
    norm[0]["start"] < norm[1]["start"],
)
check("normalize_forecast z pustą listą", prices.normalize_forecast([]) == [])
check("normalize_forecast z None", prices.normalize_forecast(None) == [])
check("normalize_forecast ze stringiem", prices.normalize_forecast("tekst") == [])

# ---------------------------------------------------------------------------
# Pokrycie horyzontu
# ---------------------------------------------------------------------------
base = prices.parse_timestamp("2026-10-19T21:15:00+02:00")


def series(count: int, *, step_min: int = 15, buy=1.0, sell=0.5, start=None):
    """Prognoza z `count` wpisów co `step_min` minut."""
    out = []
    t0 = start or base
    for i in range(count):
        s = t0 + prices.timedelta(minutes=step_min * i)
        e = s + prices.timedelta(minutes=step_min)
        out.append(
            {
                "start": s,
                "end": e,
                "buy": buy,
                "sell": sell,
            }
        )
    return out


full = series(96)  # 24 h przy 15 min
ok, missing = prices.coverage(full, now=base, horizon_h=24.0)
check("coverage pełne 24 h przechodzi", ok is True)
check("coverage pełne brak luki", missing == 0.0)

half = series(48)  # 12 h
ok, missing = prices.coverage(half, now=base, horizon_h=24.0)
check("coverage 12 h nie wystarcza dla 24 h", ok is False)
check("coverage raportuje brak ~12 h", abs(missing - 12.0) < 0.01)

ok, missing = prices.coverage(empty := [], now=base, horizon_h=24.0)
check("coverage pustej prognozy nie przechodzi", ok is False)
check("coverage pustej prognozy raportuje pełny brak", abs(missing - 24.0) < 0.01)

# Luka w danych przerywa ciągłość — EMHASS wypełniłby ją ostatnią ceną.
gapped = series(48) + series(48, start=base + prices.timedelta(hours=13))
ok, missing = prices.coverage(gapped, now=base, horizon_h=24.0)
check("coverage z luką nie przechodzi", ok is False)

# Tolerancja: brakujące 15 min to jeszcze OK.
almost = series(95)
ok, missing = prices.coverage(almost, now=base, horizon_h=24.0)
check("coverage z brakiem 15 min przechodzi (tolerancja)", ok is True)
check("coverage toleruje brak 15 min", missing <= 0.25)

# Horyzont krótszy niż dane.
ok, missing = prices.coverage(full, now=base, horizon_h=6.0)
check("coverage krótszego horyzontu przechodzi", ok is True)

# ---------------------------------------------------------------------------
# Budowa payloadu
# ---------------------------------------------------------------------------
payload = prices.build_price_payload(full, now=base, horizon_h=24.0)
check("payload ma load_cost_forecast", "load_cost_forecast" in payload)
check("payload ma prod_price_forecast", "prod_price_forecast" in payload)
check(
    "payload load_cost_forecast ma 96 punktów",
    len(payload["load_cost_forecast"]) == 96,
)
check(
    "payload prod_price_forecast ma 96 punktów",
    len(payload["prod_price_forecast"]) == 96,
)

first_stamp = "2026-10-19T21:15:00+02:00"
check(
    "payload używa formatu z offsetem",
    first_stamp in payload["load_cost_forecast"],
)
check(
    "payload traktuje znacznik jako tekst (nie datetime)",
    isinstance(next(iter(payload["load_cost_forecast"])), str),
)
check(
    "payload buy = 1.0",
    payload["load_cost_forecast"][first_stamp] == 1.0,
)
check(
    "payload sell = 0.5",
    payload["prod_price_forecast"][first_stamp] == 0.5,
)

# sell_enabled=False (sprzedaż stała / RCEM) — brak prod_price_forecast.
payload_nosell = prices.build_price_payload(
    full, now=base, horizon_h=24.0, sell_enabled=False
)
check("payload bez sprzedaży nie ma prod_price_forecast", "prod_price_forecast" not in payload_nosell)
check("payload bez sprzedaży ma load_cost_forecast", "load_cost_forecast" in payload_nosell)

# Wpisy z buy=None (zakup dynamiczny bez danych RCE) są pomijane.
with_none = list(full)
with_none[0] = dict(with_none[0], buy=None)
with_none[1] = dict(with_none[1], buy=None)
payload_none = prices.build_price_payload(with_none, now=base, horizon_h=24.0)
check(
    "payload pomija wpisy z buy=None",
    len(payload_none["load_cost_forecast"]) == 94,
)
check(
    "payload pomija wpisy z buy=None także ze sprzedażą",
    len(payload_none["prod_price_forecast"]) == 96,
)

# Wszystkie buy=None → błąd (brak cen zakupu).
all_none = [dict(e, buy=None) for e in full]
try:
    prices.build_price_payload(all_none, now=base, horizon_h=24.0)
    check("payload rzuca błąd gdy brak cen zakupu", False)
except prices.PriceDataError:
    check("payload rzuca błąd gdy brak cen zakupu", True)

# Za małe pokrycie → błąd, nie wysyłamy nic.
try:
    prices.build_price_payload(half, now=base, horizon_h=24.0)
    check("payload rzuca błąd przy za małym pokryciu", False)
except prices.PriceDataError as err:
    check("payload rzuca błąd przy za małym pokryciu", True)
    check(
        "błąd pokrycia nazywa brak godzin",
        "pokrycie" in str(err),
    )

# Pusta prognoza → błąd.
try:
    prices.build_price_payload([], now=base, horizon_h=24.0)
    check("payload rzuca błąd dla pustej prognozy", False)
except prices.PriceDataError:
    check("payload rzuca błąd dla pustej prognozy", True)

# ---------------------------------------------------------------------------
# Podsumowanie payloadu (log / odpowiedź usługi)
# ---------------------------------------------------------------------------
summary = prices.summarize_payload(payload)
check("summary ma load_cost_forecast", "load_cost_forecast" in summary)
check(
    "summary liczy punkty",
    summary["load_cost_forecast"]["points"] == 96,
)
check("summary podaje min", summary["load_cost_forecast"]["min"] == 1.0)
check("summary podaje max", summary["load_cost_forecast"]["max"] == 1.0)
check("summary podaje first", summary["load_cost_forecast"]["first"] == first_stamp)
check(
    "summary pomija pustą sekcję",
    "prod_price_forecast" not in prices.summarize_payload(
        {"prod_price_forecast": {}}
    ),
)
check("summary pustego payloadu", prices.summarize_payload({}) == {})

# ---------------------------------------------------------------------------
# Scenariusze awarii dostawcy cen (dla decyzji: fallback czy twarde wejście)
# ---------------------------------------------------------------------------
# Zamrożona prognoza (dostawca przestal publikować 3 dni temu).
frozen = series(96, start=base - prices.timedelta(days=3))
ok, missing = prices.coverage(frozen, now=base, horizon_h=24.0)
check("zamrożona prognoza nie przechodzi pokrycia", ok is False)
check("zamrożona prognoza raportuje pełny brak", abs(missing - 24.0) < 0.01)

# Luka w horyzoncie — EMHASS wypełniłby ją ostatnią ceną.
holed = series(48) + series(48, start=base + prices.timedelta(hours=13))
ok, missing = prices.coverage(holed, now=base, horizon_h=24.0)
check("luka w horyzoncie nie przechodzi pokrycia", ok is False)
check("luka raportuje brak do końca dnia", missing > 10.0)

# Za krótka prognoza (dostawca nie publikuje na 2 doby).
short = series(20)
ok, missing = prices.coverage(short, now=base, horizon_h=24.0)
check("za krótka prognoza nie przechodzi pokrycia", ok is False)
check("za krótka prognoza raportuje brak", missing > 18.0)

# Żadna prognoza wcale.
ok, missing = prices.coverage([], now=base, horizon_h=24.0)
check("brak prognozy nie przechodzi pokrycia", ok is False)

# Wszystkie trzy scenariusze muszą dawać PriceDataError przy budowie payloadu,
# bo to one sterują decyzją: fallback (optymalizacja bez cen) albo twarde
# wejście (plan nie powstaje).
for label, entries in (
    ("zamrożona", frozen),
    ("z luką", holed),
    ("za krótka", short),
):
    try:
        prices.build_price_payload(entries, now=base, horizon_h=24.0)
        check(f"{label} prognoza → błąd (fallback)", False)
    except prices.PriceDataError:
        check(f"{label} prognoza → błąd (fallback)", True)

# ---------------------------------------------------------------------------
# Wycena sprzedaży: rynkowa (rce) vs stała (rcem)
# ---------------------------------------------------------------------------
# Tryb rce: cena z każdego kroku horyzontu.
sell_rce = prices.build_sell_series(full, sale_mode="rce")
check("rce: seria z pełnej prognozy", len(sell_rce) == 96)
check("rce: wartości z wpisów", sell_rce[first_stamp] == 0.5)

# Tryb rcem: jedna stawka powielona na cały horyzont.
sell_rcem = prices.build_sell_series(full, sale_mode="rcem", constant_price=0.61)
check("rcem: tyle samo punktów co horyzont", len(sell_rcem) == 96)
check("rcem: stawka powielona", sell_rcem[first_stamp] == 0.61)
check("rcem: wszystkie punkty tej samej wartości", len(set(sell_rcem.values())) == 1)

# Tryb stały bez stawki → pusta seria (EMHASS użyje ceny z własnego configu).
sell_none = prices.build_sell_series(full, sale_mode="rcem", constant_price=None)
check("rcem bez stawki → pusta seria", sell_none == {})

# Nieznany tryb (np. przyszła wartość) → traktowany jak stały.
sell_other = prices.build_sell_series(full, sale_mode="rcem_v2", constant_price=0.7)
check("nieznany tryb → stała stawka", len(sell_other) == 96 and sell_other[first_stamp] == 0.7)

# Payload z trybem rce: sell z prognozy.
p_rce = prices.build_price_payload(full, now=base, horizon_h=24.0, sale_mode="rce")
check("payload rce: sell z prognozy", p_rce["prod_price_forecast"][first_stamp] == 0.5)

# Payload z trybem rcem: sell = jedna stawka.
p_rcem = prices.build_price_payload(
    full, now=base, horizon_h=24.0, sale_mode="rcem", sell_constant=0.61
)
check("payload rcem: sell = stawka stała", p_rcem["prod_price_forecast"][first_stamp] == 0.61)
check(
    "payload rcem: sell jednolity na horyzoncie",
    len(set(p_rcem["prod_price_forecast"].values())) == 1,
)

# Payload z trybem rcem bez stawki: brak prod_price_forecast w ogóle.
p_rcem_nostake = prices.build_price_payload(
    full, now=base, horizon_h=24.0, sale_mode="rcem", sell_constant=None
)
check("payload rcem bez stawki: brak prod_price_forecast", "prod_price_forecast" not in p_rcem_nostake)

# sell_enabled=False → nigdy nie ma prod_price_forecast (nawet w trybie rce).
p_off = prices.build_price_payload(
    full, now=base, horizon_h=24.0, sell_enabled=False, sale_mode="rce"
)
check("payload sell_enabled=False: brak prod_price_forecast", "prod_price_forecast" not in p_off)
check("payload sell_enabled=False: load_cost_forecast jest", "load_cost_forecast" in p_off)

# Wpisy z buy=None są pomijane także w serii stałej (horyzont = kroki zakupu).
mixed = list(full)
mixed[0] = dict(mixed[0], buy=None)
mixed[1] = dict(mixed[1], buy=None)
p_mixed = prices.build_price_payload(
    mixed, now=base, horizon_h=24.0, sale_mode="rcem", sell_constant=0.61
)
check(
    "rcem: serie zgodne z krokami zakupu",
    len(p_mixed["prod_price_forecast"]) == len(p_mixed["load_cost_forecast"]) == 94,
)

# ---------------------------------------------------------------------------
# Warstwa prognozy PV (detailedForecast z integracji Solcast HACS)
# ---------------------------------------------------------------------------
# Kształt danych z integracji Solcast: {period_start, pv_estimate, ...}
detailed = [
    {
        "period_start": "2026-10-20T14:00:00+02:00",
        "pv_estimate": 100.0,
        "pv_estimate10": 90.0,
        "pv_estimate90": 120.0,
    },
    {
        "period_start": "2026-10-20T14:30:00+02:00",
        "pv_estimate": 250.5,
        "pv_estimate10": 200.0,
        "pv_estimate90": 300.0,
    },
    {
        "period_start": "2026-10-20T15:00:00+02:00",
        "pv_estimate": 400.0,
        "pv_estimate10": 380.0,
        "pv_estimate90": 420.0,
    },
]
norm_pv = prices.normalize_pv_forecast(detailed)
check("normalize_pv_forecast: 3 pozycje", len(norm_pv) == 3)
check("normalize_pv_forecast: sortuje rosnąco", norm_pv[0]["start"] < norm_pv[2]["start"])
check(
    "normalize_pv_forecast: czyta pv_estimate",
    norm_pv[1]["power"] == 250.5,
)
check(
    "normalize_pv_forecast: end = start + 30 min",
    (norm_pv[0]["end"] - norm_pv[0]["start"]).total_seconds() == 1800,
)
check(
    "normalize_pv_forecast: pomija śmieci",
    prices.normalize_pv_forecast([{"period_start": "zly", "pv_estimate": 1}]) == [],
)
check(
    "normalize_pv_forecast: pomija wpisy bez pv_estimate",
    prices.normalize_pv_forecast([{"period_start": "2026-10-20T14:00:00+02:00"}]) == [],
)
check("normalize_pv_forecast: pustka", prices.normalize_pv_forecast([]) == [])

# build_pv_payload — słownik znacznik -> moc
pv_payload = prices.build_pv_payload(
    norm_pv, now=prices.parse_timestamp("2026-10-20T13:50:00+02:00")
)
check("build_pv_payload: 3 punkty", len(pv_payload) == 3)
check(
    "build_pv_payload: znacznik z offsetem",
    "2026-10-20T14:00:00+02:00" in pv_payload,
)
check(
    "build_pv_payload: wartość mocy",
    pv_payload["2026-10-20T14:30:00+02:00"] == 250.5,
)

# Pozycje przeszłe są pomijane (EMHASS potrzebuje tylko przyszłości).
pv_future = prices.build_pv_payload(
    norm_pv, now=prices.parse_timestamp("2026-10-20T14:45:00+02:00")
)
check("build_pv_payload: pomija przeszłe", len(pv_future) == 1)
check(
    "build_pv_payload: zostaje najbliższa przyszłość",
    "2026-10-20T15:00:00+02:00" in pv_future,
)

# Brak przyszłych pozycji = błąd (nie wysyłamy pustego payloadu).
try:
    prices.build_pv_payload(
        norm_pv, now=prices.parse_timestamp("2026-10-20T23:00:00+02:00")
    )
    check("build_pv_payload: błąd gdy brak przyszłości", False)
except prices.PriceDataError:
    check("build_pv_payload: błąd gdy brak przyszłości", True)

# Pusta prognoza = błąd.
try:
    prices.build_pv_payload([], now=base)
    check("build_pv_payload: błąd dla pustej listy", False)
except prices.PriceDataError:
    check("build_pv_payload: błąd dla pustej listy", True)

# --- Jednostki: integracja Solcast (HACS) podaje pv_estimate w kW ---
# Dane testowe: 250.5 kW = 250500 W
solcast_src = "sensor.solcast_pv_forecast_prognoza_na_dzisiaj"
norm_kw = prices.normalize_pv_forecast(detailed, source=solcast_src)
check(
    "Solcast: pv_estimate w kW przeskalowane do W",
    norm_kw[1]["power"] == 250500.0,
)
check(
    "Solcast: pierwsza pozycja też przeskalowana",
    norm_kw[0]["power"] == 100000.0,
)

# Jawna jednostka mocy ma pierwszeństwo przed rozpoznaniem po nazwie encji.
norm_unit_kw = prices.normalize_pv_forecast(detailed, source="sensor.pv", unit="kW")
check(
    "jednostka kW przeskalowuje niezależnie od nazwy encji",
    norm_unit_kw[1]["power"] == 250500.0,
)
norm_unit_w = prices.normalize_pv_forecast(
    detailed, source=solcast_src, unit="W"
)
check(
    "jawna jednostka W ma pierwszeństwo nad heurystyką Solcast",
    norm_unit_w[1]["power"] == 250.5,
)
# Jednostka energii (Solcast: "kWh") nie jest jednostką mocy — heurystyka działa.
norm_unit_kwh = prices.normalize_pv_forecast(
    detailed, source=solcast_src, unit="kWh"
)
check(
    "jednostka energii (kWh) nie blokuje heurystyki Solcast",
    norm_unit_kwh[1]["power"] == 250500.0,
)

# Pozostałe źródła (bez „solcast" w identyfikatorze) traktujemy jako waty.
norm_w = prices.normalize_pv_forecast(detailed, source="sensor.pv_forecast")
check(
    "inne źródło: wartości bez przeskalowania",
    norm_w[1]["power"] == 250.5,
)

# Bez identyfikatora źródła — też bez skalowania (brak podstaw do zgadywania).
norm_none = prices.normalize_pv_forecast(detailed)
check("brak źródła: wartości bez przeskalowania", norm_none[1]["power"] == 250.5)

# Skalowanie dotyczy tylko mocy, nie znaczników czasu.
check(
    "Solcast: znaczniki czasu nietknięte przez skalowanie",
    norm_kw[0]["start"] == norm_w[0]["start"],
)

# --- Znaczniki czasu jako obiekt datetime (jak w runtime HA) ---
# Integracja Solcast zwraca `period_start` jako datetime, nie tekst —
# poprzednia wersja odrzucała wszystkie pozycje.

check(
    "parse_timestamp akceptuje datetime z offsetem",
    prices.parse_timestamp(_dt(2026, 10, 20, 16, 0, tzinfo=_tz(_td(hours=2))))
    is not None,
)
check(
    "parse_timestamp akceptuje datetime naive (czas lokalny)",
    prices.parse_timestamp(_dt(2026, 10, 20, 16, 0)) is not None,
)
check(
    "parse_timestamp: datetime z offsetem zachowuje offset",
    prices.parse_timestamp(_dt(2026, 10, 20, 16, 0, tzinfo=_tz(_td(hours=2)))).utcoffset()
    == _td(hours=2),
)
check("parse_timestamp odrzuca listę", prices.parse_timestamp([]) is None)
check("parse_timestamp odrzuca liczbę", prices.parse_timestamp(12345) is None)

# Pełna ścieżka: dane jak z runtime HA (datetime w polu period_start).
runtime_raw = [
    {
        "period_start": _dt(2026, 10, 20, 16, 0, tzinfo=_tz(_td(hours=2))),
        "pv_estimate": 0.1405,
        "pv_estimate10": 0.0969,
        "pv_estimate90": 0.189,
    },
    {
        "period_start": _dt(2026, 10, 20, 16, 30, tzinfo=_tz(_td(hours=2))),
        "pv_estimate": 0.25,
        "pv_estimate10": 0.2,
        "pv_estimate90": 0.3,
    },
]
norm_rt = prices.normalize_pv_forecast(runtime_raw, source=solcast_src)
check("runtime: 2 pozycje po normalizacji", len(norm_rt) == 2)
check(
    "runtime: kW przeskalowane do W",
    norm_rt[0]["power"] == 140.5,
)
check(
    "runtime: znacznik zachowany",
    norm_rt[0]["start"].isoformat() == "2026-10-20T16:00:00+02:00",
)

# ---------------------------------------------------------------------------
# Klasyfikacja źródeł prognozy PV i decyzja o wyłączeniu przełącznika
# ---------------------------------------------------------------------------
# Most nie zna encji żadnej konkretnej integracji — użytkownik wskazuje
# własne źródło w opcjach. Gdy nie wskaże albo wskaże złą encję, przełącznik
# wysyłki PV ma zostać wyłączony, a prognozę PV liczy sam EMHASS.


class _FakeState:
    """Minimalny stan encji HA (tylko pola, z których korzystamy)."""

    def __init__(self, state="2.76", attributes=None):
        self.state = state
        self.attributes = attributes or {}


_GOOD = "sensor.pv_forecast_dzisiaj"
_GOOD2 = "sensor.pv_forecast_jutro"
_WRONG = "sensor.temperature_ living"
_MISSING = "sensor.brak_ encji"

_STATES = {
    _GOOD: _FakeState(
        attributes={"detailedForecast": [{"period_start": "x", "pv_estimate": 0.1}]}
    ),
    _GOOD2: _FakeState(
        attributes={"detailedForecast": [{"period_start": "y", "pv_estimate": 0.2}]}
    ),
    _WRONG: _FakeState(state="21.5", attributes={"unit_of_measurement": "°C"}),
    "sensor.pv_unavailable": _FakeState(state="unavailable", attributes={}),
    "sensor.pv_unknown": _FakeState(state="unknown", attributes={}),
}


def _states_get(entity_id):
    return _STATES.get(entity_id)


# --- classify_pv_forecast_sources ------------------------------------------
valid, broken, transient = pvf.classify_pv_forecast_sources(
    [_GOOD, _GOOD2], _states_get
)
check("źródła: poprawne rozpoznane", valid == [_GOOD, _GOOD2])
check("źródła: brak wadliwych", broken == [])
check("źródła: brak chwilowo niedostępnych", transient == [])

valid, broken, transient = pvf.classify_pv_forecast_sources(
    [_GOOD, _MISSING], _states_get
)
check("źródła: encja nieistniejąca jest wadliwa", broken == [_MISSING])
check("źródła: poprawna encja nadal poprawna", valid == [_GOOD])

valid, broken, transient = pvf.classify_pv_forecast_sources(
    [_WRONG], _states_get
)
check("źródła: encja bez detailedForecast jest wadliwa", broken == [_WRONG])
check("źródła: encja bez detailedForecast nie jest poprawna", valid == [])

valid, broken, transient = pvf.classify_pv_forecast_sources(
    ["sensor.pv_unavailable"], _states_get
)
check("źródła: unavailable to chwilowe, nie błąd", transient == ["sensor.pv_unavailable"])
check("źródła: unavailable nie jest wadliwa", broken == [])

valid, broken, transient = pvf.classify_pv_forecast_sources(
    ["sensor.pv_unknown"], _states_get
)
check("źródła: unknown to chwilowe, nie błąd", transient == ["sensor.pv_unknown"])

# --- pv_forecast_blocker ----------------------------------------------------
disable, why = pvf.pv_forecast_blocker([], _states_get)
check("bloker: brak encji → wyłącz", disable is True)
check("bloker: brak encji → brak encji w powodzie", why == [])

disable, why = pvf.pv_forecast_blocker([_GOOD], _states_get)
check("bloker: poprawna encja → nie wyłączaj", disable is False)
check("bloker: poprawna encja → brak powodu", why == [])

disable, why = pvf.pv_forecast_blocker([_WRONG], _states_get)
check("bloker: zła encja → wyłącz", disable is True)
check("bloker: zła encja → wymieniona w powodzie", why == [_WRONG])

disable, why = pvf.pv_forecast_blocker([_GOOD, _WRONG], _states_get)
check("bloker: jedna zła encja z listy → wyłącz", disable is True)
check("bloker: powód wskazuje złą encję", why == [_WRONG])

disable, why = pvf.pv_forecast_blocker(
    ["sensor.pv_unavailable"], _states_get
)
check("bloker: chwilowo niedostępna → nie wyłączaj", disable is False)

# ---------------------------------------------------------------------------
# Profil typowego dnia — wypełnianie ogona horyzontu (wariant E)
# ---------------------------------------------------------------------------
# Dostawca cen publikuje ceny na kolejny dzień dopiero ok. 13:40–14:50,
# więc przez ~14 h na dobę pełne 24-godzinne pokrycie nie istnieje. Ogon
# wypełniamy profilem: cena z TEJ SAMEJ godziny doby z poprzednich dni.
# Reguła działa dla każdej taryfy — dla statycznej peak/offpeak odtwarza
# taryfę dokładnie, dla zmiennej daje realny sygnał zamiast płaskiej ceny.

CEST = _tz(_td(hours=2))
NOW = _dt(2026, 10, 21, 10, 30, tzinfo=CEST)


def _samples_static(days=3):
    """Historia taryfy statycznej: offpeak 00:00–06:00, peak 06:00–22:00.

    Uwzględnia dzisiejszy dzień do godziny `now` — tak wygląda historia
    w recorderze: zmiana taryfy zapisuje się jako nowy stan encji, więc
    o 06:00 jest próbka, a nie „stan z wczoraj trwający w nieskończoność".
    """
    out = []
    for day in range(1, days + 1):
        base = _dt(2026, 10, 21, 0, 0, tzinfo=CEST) - _td(days=day)
        out.append((base, 0.5863))
        out.append((base + _td(hours=6), 1.1123))
        out.append((base + _td(hours=22), 0.5863))
    today = _dt(2026, 10, 21, 0, 0, tzinfo=CEST)
    out.append((today, 0.5863))
    out.append((today + _td(hours=6), 1.1123))
    return out


prof_static = prices.build_typical_day_profile(
    _samples_static(), tz=CEST, days=3, now=NOW
)
check(
    "profil: slot 03:00 ma cenę offpeak",
    prices.profile_price(prof_static, _dt(2026, 10, 22, 3, 0, tzinfo=CEST))
    == 0.5863,
)
check(
    "profil: slot 07:00 ma cenę peak",
    prices.profile_price(prof_static, _dt(2026, 10, 22, 7, 0, tzinfo=CEST))
    == 1.1123,
)
check(
    "profil: slot 23:00 wraca do offpeak",
    prices.profile_price(prof_static, _dt(2026, 10, 22, 23, 0, tzinfo=CEST))
    == 0.5863,
)
check(
    "profil: obejmuje wszystkie sloty doby",
    len(prof_static) == 96,
)

# Forward-fill: wartość zapisana w danej chwili obowiązuje do następnego
# wpisu — stan encji trwa do zmiany.
prof_ff = prices.build_typical_day_profile(
    [
        (_dt(2026, 10, 21, 0, 0, tzinfo=CEST), 0.5),
        (_dt(2026, 10, 21, 6, 0, tzinfo=CEST), 1.5),
    ],
    tz=CEST,
    days=3,
    now=NOW,
)
check(
    "profil: forward-fill — wartość trwa do następnego wpisu",
    prices.profile_price(prof_ff, _dt(2026, 10, 21, 3, 0, tzinfo=CEST)) == 0.5,
)
check(
    "profil: forward-fill — po zmianie jest nowa wartość",
    prices.profile_price(prof_ff, _dt(2026, 10, 21, 7, 0, tzinfo=CEST)) == 1.5,
)

# Próbka sprzed okna historii zasiania wartość na początku okna, ale nie
# przewleka reszty dni — mediana ją odrzuca.
stare = [
    (_dt(2026, 10, 1, 0, 0, tzinfo=CEST), 9.99),
    (_dt(2026, 10, 20, 0, 0, tzinfo=CEST), 0.5),
]
prof_old = prices.build_typical_day_profile(
    stare, tz=CEST, days=3, now=NOW
)
check(
    "profil: próbka sprzed okna nie przewleka reszty dni (mediana)",
    prices.profile_price(prof_old, _dt(2026, 10, 21, 6, 0, tzinfo=CEST)) == 0.5,
)

# Taryfa dynamiczna: mediana z kilku dni dla tego samego slotu.
def _samples_dynamic():
    out = []
    for day, base_price in ((1, 0.40), (2, 0.50), (3, 0.60)):
        base = _dt(2026, 10, 21, 3, 0, tzinfo=CEST) - _td(days=day)
        out.append((base, base_price))
    out.append((_dt(2026, 10, 21, 3, 0, tzinfo=CEST), 0.50))
    return out


prof_dyn = prices.build_typical_day_profile(
    _samples_dynamic(), tz=CEST, days=3, now=NOW
)
check(
    "profil: taryfa dynamiczna — mediana z dni",
    abs(
        prices.profile_price(prof_dyn, _dt(2026, 10, 22, 3, 0, tzinfo=CEST)) - 0.50
    )
    < 1e-9,
)

# Mediana odrzuca pojedynczy odstęp, średnia by go przewlekła.
prof_outlier = prices.build_typical_day_profile(
    [
        (_dt(2026, 10, 21, 3, 0, tzinfo=CEST), 0.50),
        (_dt(2026, 10, 20, 3, 0, tzinfo=CEST), 0.50),
        (_dt(2026, 10, 19, 3, 0, tzinfo=CEST), 0.50),
        (_dt(2026, 10, 18, 3, 0, tzinfo=CEST), 9.99),
    ],
    tz=CEST,
    days=3,
    now=NOW,
)
check(
    "profil: mediana odrzuca pojedynczy odstęp",
    prices.profile_price(
        prof_outlier, _dt(2026, 10, 21, 3, 0, tzinfo=CEST)
    )
    == 0.50,
)

# Brak próbki w danym slocie → slot nieobecny w profilu.
prof_empty = prices.build_typical_day_profile([], tz=CEST, days=3, now=NOW)
check("profil: brak historii → pusty profil", prof_empty == {})
check(
    "profil: lookup w pustym profilu → None",
    prices.profile_price(prof_empty, NOW) is None,
)

# ---------------------------------------------------------------------------
# Wypełnianie ogona horyzontu (wariant E) i trzymanie ostatniej (wariant D)
# ---------------------------------------------------------------------------
published = {
    "2026-10-21T20:00:00+02:00": 1.1123,
    "2026-10-21T20:15:00+02:00": 1.1123,
    "2026-10-21T20:30:00+02:00": 1.1123,
}
# Ogon przechodzi przez przejście peak (do 22:00) -> offpeak (od 22:00).
horizon_end = _dt(2026, 10, 21, 20, 30, tzinfo=CEST) + _td(hours=6)

filled, steps, fallback, _rdn, _src = prices.fill_price_tail(
    published, "typical_day", horizon_end,
    tz=CEST, typical_profile=prof_static
)
check("ogon: seria się wydłużyła", len(filled) == len(published) + steps)
check("ogon: liczba kroków zgodna z horyzontem", steps == 24)
check("ogon: faktyczne źródło to typical_day", _src == "typical_day")
check("ogon: brak slotów zastępczych", fallback == 0)
check(
    "ogon: godzina 21:00 dostaje cenę peak z profilu",
    abs(filled["2026-10-21T21:00:00+02:00"] - 1.1123) < 1e-9,
)
check(
    "ogon: godzina 23:00 dostaje cenę offpeak z profilu",
    abs(filled["2026-10-21T23:00:00+02:00"] - 0.5863) < 1e-9,
)
check(
    "ogon: godzina 02:00 (jutro) nadal offpeak",
    abs(filled["2026-10-22T02:00:00+02:00"] - 0.5863) < 1e-9,
)
check(
    "ogon: opublikowane ceny pozostają nietknięte",
    filled["2026-10-21T20:00:00+02:00"] == 1.1123,
)

# Pusta seria albo pusty profil → ogon nie powstaje.
filled2, steps2, fb2, _rdn2, _src2 = prices.fill_price_tail(
    {}, "typical_day", horizon_end,
    tz=CEST, typical_profile=prof_static
)
check("ogon: pusta seria bez zmian", filled2 == {} and steps2 == 0)
filled3, steps3, fb3, _rdn3, _src3 = prices.fill_price_tail(
    published, "typical_day", horizon_end,
    tz=CEST, typical_profile={}
)
check("ogon: pusty profil bez zmian", filled3 == published and steps3 == 0)

# Brakujące sloty profilu są zastępowane średnią profilu.
prof_partial = {0: 0.5}
filled4, steps4, fb4, _rdn4, _src4 = prices.fill_price_tail(
    published, "typical_day", horizon_end,
    tz=CEST, typical_profile=prof_partial
)
check("ogon: brakujące sloty policzone", fb4 == steps4 - 1)
check(
    "ogon: wartość zastępcza to średnia profilu",
    abs(filled4["2026-10-21T22:45:00+02:00"] - 0.5) < 1e-9,
)

# LEAR jako fallback RDN: gdy RDN nie ma ceny, używana jest przewidywana cena
# slotu (klucze pełnych znaczników ISO).
predicted: dict[str, float] = {}
cursor = _dt(2026, 10, 21, 20, 45, tzinfo=CEST)
while cursor <= horizon_end:
    predicted[cursor.isoformat()] = 0.5
    cursor += _td(minutes=15)
filled5, steps5, fb5, _rdn5, src5 = prices.fill_price_tail(
    published, "rdn_jest_pro", horizon_end, tz=CEST, predicted=predicted
)
check("ogon: RDN bez danych → fallback LEAR", src5 == "lear")
check("ogon: LEAR wypełnia cały ogon", steps5 == 24 and fb5 == 0)
check("ogon: wartość z LEAR", filled5["2026-10-21T21:00:00+02:00"] == 0.5)
filled6, _steps6, _fb6, _rdn6, src6 = prices.fill_price_tail(
    published, "hold_last", horizon_end, tz=CEST, predicted=predicted
)
check("ogon: jawne hold_last ignoruje LEAR", src6 == "hold_last")

# Wariant D: trzymanie ostatniej znanej ceny.
held, held_steps, _fb, _rdn, _src5 = prices.fill_price_tail(
    published, "hold_last", horizon_end, tz=CEST
)
check("trzymanie: seria się wydłużyła", len(held) == len(published) + held_steps)
check(
    "trzymanie: wszystkie nowe kroki mają ostatnią cenę",
    held["2026-10-22T02:00:00+02:00"] == 1.1123,
)
held2, held_steps2, _fb2, _rdn2, _src6 = prices.fill_price_tail({}, "hold_last", horizon_end, tz=CEST)
check("trzymanie: pusta seria bez zmian", held2 == {} and held_steps2 == 0)

# price_at: cena z wpisu obejmującego 'now'.
_at_entries = prices.normalize_forecast(
    [
        {
            "start": "2026-12-01T21:30:00+01:00",
            "end": "2026-12-01T21:45:00+01:00",
            "buy": 1.1123,
            "sell": 1.0218,
        }
    ]
)
_at_now = _dt(2026, 12, 1, 21, 40, tzinfo=_tz(_td(hours=1)))
_buy_at, _sell_at, _slot_at = prices.price_at(_at_entries, _at_now)
check("price_at: buy z bieżącego wpisu", abs(_buy_at - 1.1123) < 1e-9)
check("price_at: sell z bieżącego wpisu", abs(_sell_at - 1.0218) < 1e-9)
check("price_at: znacznik początku wpisu", _slot_at is not None)
_after = _dt(2026, 12, 1, 21, 50, tzinfo=_tz(_td(hours=1)))
check("price_at: poza wpisem → brak ceny", prices.price_at(_at_entries, _after) == (None, None, None))

print(f"\nPASSED {PASSED} assertions")