#!/usr/bin/env python3
"""Wektory offline — model prognozy cen na kolejny dzień (LEAR-lite).

Uruchomienie:  python3 tests/test_price_forecast_logic.py

Moduł `price_forecast.py` jest czysty (bez importów Home Assistant), więc
testujemy go bezpośrednio.
"""
from __future__ import annotations

import importlib.util
import pathlib
import sys

sys.dont_write_bytecode = True  # testy nie zostawiają __pycache__ w drzewie

_HERE = pathlib.Path(__file__).resolve().parent
_ROOT = _HERE.parent / "custom_components" / "emhass_hoymiles_bridge"


def _load(name: str):
    """Wczytaj moduł integracji jako pakiet (żeby relative importy działały)."""
    spec = importlib.util.spec_from_file_location(name, _ROOT / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


prices = _load("prices")
pf = _load("lear_forecast")
pvf = _load("pv_forecast")

PASSED = 0


def check(label: str, condition: bool) -> None:
    """Jedna asercja wektora z etykietą."""
    global PASSED
    if not condition:
        raise AssertionError(f"FAIL: {label}")
    PASSED += 1
    print(f"OK  {label}")


def sample(dow, slot, price, prev_price=None, prev_dow=None, ghi=None):
    """Skrót do tworzenia obserwacji."""
    return pf.PriceSample(
        dow=dow,
        slot=slot,
        price=price,
        prev_dow=dow if prev_dow is None else prev_dow,
        prev_price=prev_price,
        ghi=ghi,
    )


# ---------------------------------------------------------------------------
# Profile: mediana per dzień tygodnia i slot
# ---------------------------------------------------------------------------
# Weekendy mają inną strukturę cen (w niedzielę w południe cena RCE bywa
# zerowa) — profil per dzień tygodnia musi to odwzorować.
tydzien = [sample(0, "12:00", 0.34), sample(0, "18:00", 0.90)]
sobota = [sample(5, "12:00", 0.02), sample(5, "18:00", 0.65)]
niedziela = [sample(6, "12:00", 0.00), sample(6, "18:00", 0.70)]

profiles = pf.build_price_profiles(tydzien + sobota + niedziela)
check("profil: slot dnia roboczego", profiles[(0, "12:00")] == 0.34)
check("profil: sobota ma inną wartość", profiles[(5, "12:00")] == 0.02)
check("profil: niedziela ma inną wartość", profiles[(6, "12:00")] == 0.00)
check("profil: godzina wieczorna różni się od południa", profiles[(0, "18:00")] == 0.90)

# Mediana, nie średnia — jeden skrajny kwadrat nie przesuwa profilu.
skrajne = [sample(0, "12:00", 0.34), sample(0, "12:00", 0.36), sample(0, "12:00", -0.20)]
check(
    "profil: mediana ignoruje pojedynczy odstęp",
    pf.build_price_profiles(skrajne)[(0, "12:00")] == 0.34,
)

# ---------------------------------------------------------------------------
# Profile nasłonecznienia
# ---------------------------------------------------------------------------
ghi_rows = [sample(0, "12:00", 0.3, ghi=300.0), sample(0, "12:30", 0.3, ghi=500.0)]
ghi_profiles = pf.build_ghi_profiles(ghi_rows)
check("profil GHI: godzina 12 ma medianę", ghi_profiles[(0, "12")] == 400.0)
check("profil GHI: brak slotu bez danych", (1, "12") not in ghi_profiles)

# ---------------------------------------------------------------------------
# Trening i prognoza
# ---------------------------------------------------------------------------
def _dataset(days=100):
    """Syntetyczny zbiór: cena zależy od dnia tygodnia, nasłonecznienia
    (i zmienności chmur w danym slocie — inaczej efekt merit order byłby
    nie do odskoczenia) oraz odchylenia wczoraj (autoregresja)."""
    rows = []
    base = {0: 0.60, 1: 0.60, 2: 0.60, 3: 0.60, 4: 0.60, 5: 0.50, 6: 0.45}
    for d in range(days):
        dow = d % 7
        # zmienność chmur w dniu — GHI różni się między dniami
        extra = (d % 5) * 40.0
        prev_price = None
        prev_dev = 0.0
        for slot, shape in (("03:00", 1.0), ("12:00", 0.5), ("18:00", 1.4)):
            ghi = (200.0 + extra) if slot == "12:00" else 0.0
            level = base[dow] * shape
            # odchylenie dnia: cena spada wraz z nasłonecznieniem
            dev = -0.0002 * ghi if ghi else 0.0
            if prev_price is not None:
                dev += 0.5 * prev_dev
            prev_dev = dev
            price = level + dev
            rows.append(sample(dow, slot, price, prev_price, dow, ghi))
            prev_price = price
    return rows


rows = _dataset(100)
model = pf.PriceForecaster.train(rows)
check("trening: model powstał", model is not None)
check("trening: liczba obserwacji", model.trained_samples == len(rows))

# Krótki zbiór → brak modelu (za mało danych).
check(
    "trening: za mało danych → None",
    pf.PriceForecaster.train(rows[:10], min_samples=200) is None,
)

# Wiersze BEZ nasłonecznienia są pomijane w regresji — inaczej dostawałyby
# odchylenie równe medianie, co wprowadzałoby bias do współczynnika β₂.
bez_ghi = [
    sample(r.dow, r.slot, r.price, r.prev_price, r.prev_dow, None) for r in rows
]
model_bez_ghi = pf.PriceForecaster.train(bez_ghi)
check("trening: dane bez GHI dają model (same profile)", model_bez_ghi is not None)
check(
    "trening: bez GHI współczynnik GHI jest zerowy",
    model_bez_ghi is not None and model_bez_ghi.beta[2] == 0.0,
)
check(
    "trening: bez GHI model przewiduje profil dnia tygodnia",
    model_bez_ghi is not None
    and model_bez_ghi.predict(5, "12:00")
    == model_bez_ghi.price_profiles.get((5, "12:00")),
)

# Prognoza: weekend ma niższy poziom niż dzień roboczy.
sobota_pred = model.predict(5, "12:00")
poniedzialek_pred = model.predict(0, "12:00")
check(
    "prognoza: weekend niżej niż dzień roboczy",
    sobota_pred is not None
    and poniedzialek_pred is not None
    and sobota_pred < poniedzialek_pred,
)

# Wpływ nasłonecznienia: więcej GHI → niższa cena (efekt merit order).
bez_slonec = model.predict(0, "12:00", ghi=200.0)
z_sloncem = model.predict(0, "12:00", ghi=600.0)
check(
    "prognoza: więcej Słońca → niższa cena (merit order)",
    bez_slonec is not None and z_sloncem is not None and z_sloncem < bez_slonec,
)

# Wpływ reszty wczoraj: podwyższona cena wczoraj podnosi jutrzejszą.
base_pred = model.predict(0, "18:00")
higher = model.predict(0, "18:00", prev_price=0.90, prev_dow=6)
check(
    "prognoza: wyższa cena wczoraj podnosi jutrzejszą",
    base_pred is not None and higher is not None and higher > base_pred,
)

# Brak danych w profilu → None (a nie zgadywanie).
check("prognoza: slot spoza profilu → None", model.predict(3, "07:13") is None)

# ---------------------------------------------------------------------------
# Serializacja (cache w Store)
# ---------------------------------------------------------------------------
dumped = model.to_dict()
restored = pf.PriceForecaster.from_dict(dumped)
check("cache: ta sama liczba profili", len(restored.price_profiles) == len(model.price_profiles))
check(
    "cache: ta sama wartość profilu",
    restored.price_profiles.get((0, "12:00")) == model.price_profiles.get((0, "12:00")),
)
check("cache: te same współczynniki", restored.beta == model.beta)
check(
    "cache: prognoza z odczytanego modelu == z modelu",
    restored.predict(5, "12:00") == model.predict(5, "12:00"),
)

# ---------------------------------------------------------------------------
# prices.py: wypełnianie ogona przewidzianymi cenami
# ---------------------------------------------------------------------------
from datetime import date, datetime, timedelta, timezone  # noqa: E402

CEST = timezone(timedelta(hours=2))
# Ogon zaczyna się po ostatnim opublikowanym kwadracie i przechodzi przez
# północ — tam właśnie leży prognoza na jutro.
published = {
    "2026-10-21T23:30:00+02:00": 0.80,
    "2026-10-21T23:45:00+02:00": 0.80,
}
predicted = {"00:00": 0.55, "00:15": 0.50, "00:30": 0.48}
horizon_end = datetime(2026, 10, 22, 1, 0, tzinfo=CEST)

filled, steps, fallback = prices.fill_with_prediction(
    published, predicted, tz=CEST, horizon_end=horizon_end
)
check("przewidywanie: seria wydłużona", len(filled) == len(published) + steps)
check("przewidywanie: 5 kroków ogona", steps == 5)
check("przewidywanie: 2 kroki bez prognozy", fallback == 2)
check(
    "przewidywanie: slot 00:00 dostał prognozę",
    abs(filled["2026-10-22T00:00:00+02:00"] - 0.55) < 1e-9,
)
check(
    "przewidywanie: slot 00:30 dostał prognozę",
    abs(filled["2026-10-22T00:30:00+02:00"] - 0.48) < 1e-9,
)
check(
    "przewidywanie: slot bez prognozy → ostatnia znana cena",
    abs(filled["2026-10-22T01:00:00+02:00"] - 0.80) < 1e-9,
)
check(
    "przewidywanie: opublikowane ceny nietknięte",
    filled["2026-10-21T23:30:00+02:00"] == 0.80,
)
empty_pred, empty_steps, _ = prices.fill_with_prediction(
    published, {}, tz=CEST, horizon_end=horizon_end
)
check("przewidywanie: brak prognozy → bez zmian", empty_pred == published and empty_steps == 0)

# ---------------------------------------------------------------------------
# prices.py: rozpoznanie zakupu po cenie rynkowej
# ---------------------------------------------------------------------------
# Taryfa statyczna (G12): zakup 1.1123, sprzedaż RCE ~0.58 → NIE rynek.
statyczna_buy = {f"2026-10-21T{h:02d}:00+02:00": 1.1123 for h in range(8)}
rynek_sell = {f"2026-10-21T{h:02d}:00+02:00": 0.58 for h in range(8)}
check(
    "rynek: taryfa statyczna rozpoznana jako nie-rynek",
    not prices.buys_at_market_price(statyczna_buy, rynek_sell),
)
# Zakup dynamiczny: cena zakupu == cena sprzedaży.
dynamic_buy = {f"2026-10-21T{h:02d}:00+02:00": 0.58 for h in range(8)}
check(
    "rynek: zakup po cenie rynkowej rozpoznany",
    prices.buys_at_market_price(dynamic_buy, rynek_sell),
)
# Za mało danych → nie rozpoznajemy.
check(
    "rynek: za mało punktów → nie rozpoznajemy",
    not prices.buys_at_market_price(
        {"a": 0.5, "b": 0.5}, {"a": 0.5, "b": 0.5}
    ),
)

# ---------------------------------------------------------------------------
# Geometria Słońca i przelicznik mocy PV → natężenie
# ---------------------------------------------------------------------------
# Weryfikacja analityczna: elewacja Słońca w południe w dniu równoszczą
# to 90° − szerokość geograficzna; lato +23,44°; zima −23,44°.
LAT, LON = 53.2831, 17.9600


def _elevation(day, hour):
    import math

    return math.degrees(pvf.solar_position(day, hour, LAT, LON)[0])


def _azimuth(day, hour):
    import math

    return math.degrees(pvf.solar_position(day, hour, LAT, LON)[1])


check(
    "geometria: równoszcz — elewacja w południe ≈ 90° − szerokość",
    abs(_elevation(date(2026, 3, 20), 12.0) - (90.0 - LAT)) < 1.0,
)
check(
    "geometria: lato — elewacja wyższa o ~23,4°",
    abs(_elevation(date(2026, 6, 21), 12.0) - (90.0 - LAT + 23.44)) < 1.0,
)
check(
    "geometria: zima — elewacja niższa o ~23,4°",
    abs(_elevation(date(2026, 12, 21), 12.0) - (90.0 - LAT - 23.44)) < 1.0,
)
check(
    "geometria: wschód — azymut ok. 90°",
    abs(_azimuth(date(2026, 10, 21), 6.0) - 90.0) < 15.0,
)
# O 12:00 zegarowym azymut nie jest jeszcze 180°: równość czasu
# słonecznego i długość geograficzna przesuwają południe słoneczne
# (tu ~12:14 czasu lokalnego), więc Słońce jest wtedy wschodniej.
check(
    "geometria: południe — azymut blisko 180°",
    abs(_azimuth(date(2026, 10, 21), 12.0) - 180.0) < 10.0,
)
check(
    "geometria: zachód — azymut ok. 270°",
    abs(_azimuth(date(2026, 10, 21), 18.0) - 270.0) < 15.0,
)
check(
    "geometria: w nocy elewacja ujemna",
    _elevation(date(2026, 10, 21), 2.0) < 0,
)

# Zysk pochylonej powierzchni: pozioma = 1, pochylona > 1 w południe.
gain_pozioma = pvf.plane_gain(date(2026, 6, 21), 12.0, LAT, LON, 0.0, 180.0)
gain_pochylona = pvf.plane_gain(date(2026, 6, 21), 12.0, LAT, LON, 30.0, 180.0)
check("zysk: powierzchnia pozioma daje ~1", abs(gain_pozioma - 1.0) < 0.15)
check("zysk: powierzchnia pochylona daje więcej", gain_pochylona > gain_pozioma)
check(
    "zysk: w nocy zysk jest zerowy",
    pvf.plane_gain(date(2026, 12, 21), 2.0, LAT, LON, 30.0, 180.0) == 0.0,
)

# Przelicznik: moc PV → równoważne natężenie.
ghi_rown = pvf.pv_to_ghi_equivalent(
    5000.0,
    kwp=20.0,
    efficiency=0.13,
    day=date(2026, 6, 21),
    hour=12.0,
    latitude=LAT,
    longitude=LON,
    tilt_deg=30.0,
    azimuth_deg=180.0,
)
check("przelicznik: wynik dodatni", ghi_rown > 0)
check(
    "przelicznik: moc zero → natężenie zero",
    pvf.pv_to_ghi_equivalent(
        0.0, kwp=20.0, efficiency=0.13, day=date(2026, 6, 21), hour=12.0,
        latitude=LAT, longitude=LON, tilt_deg=30.0, azimuth_deg=180.0,
    ) == 0.0,
)
check(
    "przelicznik: brak mocy szczytowej → zero",
    pvf.pv_to_ghi_equivalent(
        5000.0, kwp=0.0, efficiency=0.13, day=date(2026, 6, 21), hour=12.0,
        latitude=LAT, longitude=LON, tilt_deg=30.0, azimuth_deg=180.0,
    ) == 0.0,
)
# Większa sprawność → mniejsze natężenie (ta sama moc, lepsza instalacja).
ghi_wolna = pvf.pv_to_ghi_equivalent(
    5000.0, kwp=20.0, efficiency=0.20, day=date(2026, 6, 21), hour=12.0,
    latitude=LAT, longitude=LON, tilt_deg=30.0, azimuth_deg=180.0,
)
check("przelicznik: lepsza sprawność → niższe natężenie", ghi_wolna < ghi_rown)

print(f"\nPASSED {PASSED} assertions")