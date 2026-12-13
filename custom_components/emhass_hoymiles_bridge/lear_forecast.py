"""Model LEAR-lite — prognoza ceny energii na kolejny dzień (czysta logika).

Problem: dostawca cen (np. PSE) publikuje ceny na **kolejny dzień** dopiero
po południu. Przez ok. 14 h na dobę pełne 24-godzinne pokrycie horyzontu
nie istnieje, a EMHASS wymaga pełnego pokrycia — inaczej plan nie powstaje.

Rozwiązanie: zamiast płaskiej medyany (która zabija sygnał cenowy w funkcji
celu MPC) przewidujemy cenę z modelu.

Model (wariant LEAR z Lago et al. 2021, *Applied Energy*, uproszczony):

    p̂(d, h) = α(dow, h) + β₀ + β₁·r(d−1, h) + β₂·s(d, h)

gdzie:

* `α(dow, h)` — profil bazowy: mediana historycznych cen dla danego
  **dnia tygodnia** i slotu 15-minutowego. To uwzględnia fakt, że weekendy
  mają inną strukturę i poziom cen (w niedzielę w południe cena RCE bywa
  zerowa, w poniedziałek ~0,34 zł/kWh),
* `r(d−1, h) = p(d−1, h) − α(dow(d−1), h)` — reszta ceny wczoraj o tej
  samej porze. To **autoregresja**: rynek ma inercję, dzień po dniu
  odchylenia są podobne. Cena wczoraj jest w chwili prognozy znana,
* `s(d, h) = GHI(d, h) − ḠHI(dow, h)` — odchylenie nasłonecznienia dnia
  od typowego dla danego dnia tygodnia. To **efekt merit order**: więcej
  fotowoltaiki w systemie → niższa cena (cena wyznacza koszt marginalny,
  a fotowoltaika wypycha elektrownie z oferty).

Współczynniki β dobierane metodą najmniejszych kwadratów na historii.

Moduł jest **czysty** — bez importów Home Assistant — i testowalny offline
przez `tests/test_price_forecast_logic.py`. Warstwa pobierania danych
(API PSE, Open-Meteo) jest w `rce_forecast.py`.

Referencje:
* Lago, Manz, Kipping, Lundström — *Forecasting day-ahead electricity prices:
  A review of state-of-the-art algorithms, best practices and an open-access
  benchmark*, Applied Energy 285 (2021) — model LEAR/LEAR2 i fARX.
* Sensfuß, Ragwitz, Genoese — merit order effect w rynku niemieckim
  (wpływ fotowoltaiki na cenę).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date
from statistics import median
from typing import Iterable, Mapping, Sequence

# Rozdzielczość slotu doby (minuty) — 96 slotów na dobę.
SLOT_MINUTES = 15
SLOTS_PER_DAY = 24 * 60 // SLOT_MINUTES

# Okno treningu (dni). 6 miesięcy obejmuje sezon, święta i oba typy dni
# tygodnia; dla rocznej zmienności cen wystarczyłoby więcej, ale koszt
# pobrania rośnie liniowo.
DEFAULT_TRAIN_DAYS = 180


@dataclass(frozen=True)
class PriceSample:
    """Obserwacja cenowa: dzień tygodnia, slot doby, cena, reszta wczoraj, GHI."""

    dow: int
    slot: str
    price: float
    prev_dow: int
    prev_price: float | None
    ghi: float | None


@dataclass
class PriceForecaster:
    """Wytrenowany model prognozy ceny na kolejny dzień.

    `price_profiles` — mediana ceny per (dzień tygodnia, slot).
    `ghi_profiles` — mediana nasłonecznienia per (dzień tygodnia, godzina).
    `beta` — współczynniki regresji: [wyraz wolny, reszta wczoraj, GHI].
    """

    price_profiles: dict[tuple[int, str], float] = field(default_factory=dict)
    ghi_profiles: dict[tuple[int, str], float] = field(default_factory=dict)
    beta: list[float] = field(default_factory=lambda: [0.0, 0.0, 0.0])
    trained_samples: int = 0
    # Ostatnie dni cen w formacie {'YYYY-MM-DD': {'HH:MM': cena}} — potrzebne
    # do wyliczenia reszty autoregresyjnej w chwili prognozy.
    recent_prices: dict[str, dict[str, float]] = field(default_factory=dict)

    def price_on(self, day: str, slot: str) -> float | None:
        """Cena z ostatnich dni (dzień, slot)."""
        return (self.recent_prices.get(day) or {}).get(slot)

    def previous_day_prices(self, day: str) -> dict[str, float]:
        """Ceny dnia poprzedzającego `day` (w formacie slot -> cena)."""
        days = sorted(self.recent_prices)
        earlier = [d for d in days if d < day]
        if not earlier:
            return {}
        return self.recent_prices[earlier[-1]]

    # --------------------------------------------------------------- trening
    @classmethod
    def train(
        cls,
        samples: Iterable[PriceSample],
        *,
        min_samples: int = 200,
    ) -> "PriceForecaster | None":
        """Dopasuj model do historii. None gdy za mało danych."""
        rows = [s for s in samples if s.price is not None]
        if len(rows) < min_samples:
            return None
        price_profiles = build_price_profiles(rows)
        ghi_profiles = build_ghi_profiles(rows)
        if not price_profiles:
            return None
        beta = _fit(rows, price_profiles, ghi_profiles)
        return cls(
            price_profiles=price_profiles,
            ghi_profiles=ghi_profiles,
            beta=beta,
            trained_samples=len(rows),
        )

    # ------------------------------------------------------------- prognoza
    def baseline(self, dow: int, slot: str) -> float | None:
        """Profil bazowy ceny (bez korekt)."""
        return self.price_profiles.get((dow, slot))

    def predict(
        self,
        dow: int,
        slot: str,
        *,
        prev_price: float | None = None,
        prev_dow: int | None = None,
        ghi: float | None = None,
    ) -> float | None:
        """Przewidziana cena dla slotu doby.

        `prev_price` — cena z wczoraj o tej samej porze (znana: opublikowana).
        `ghi` — nasłonecznienie tego slotu (z prognozy pogody).
        """
        base = self.price_profiles.get((dow, slot))
        if base is None:
            return None
        b0, b1, b2 = (self.beta + [0.0, 0.0, 0.0])[:3]
        value = base + b0
        if prev_price is not None:
            prev_base = None
            if prev_dow is not None:
                prev_base = self.price_profiles.get((prev_dow, slot))
            if prev_base is None:
                prev_base = base
            value += b1 * (prev_price - prev_base)
        if ghi is not None:
            hour = slot[:2]
            ghi_base = self.ghi_profiles.get((dow, hour))
            if ghi_base is None:
                ghi_base = 0.0
            value += b2 * (ghi - ghi_base)
        return value

    def to_dict(self) -> dict:
        """Serializacja do cache (JSON)."""
        return {
            "price_profiles": {
                f"{dow}|{slot}": value
                for (dow, slot), value in self.price_profiles.items()
            },
            "ghi_profiles": {
                f"{dow}|{slot}": value
                for (dow, slot), value in self.ghi_profiles.items()
            },
            "beta": list(self.beta),
            "trained_samples": self.trained_samples,
            "recent_prices": {
                day: dict(slots) for day, slots in self.recent_prices.items()
            },
        }

    @classmethod
    def from_dict(cls, data: Mapping) -> "PriceForecaster":
        """Odczyt z cache."""
        return cls(
            price_profiles={
                _split_key(key): float(value)
                for key, value in (data.get("price_profiles") or {}).items()
            },
            ghi_profiles={
                _split_key(key): float(value)
                for key, value in (data.get("ghi_profiles") or {}).items()
            },
            beta=[float(v) for v in (data.get("beta") or [0.0, 0.0, 0.0])],
            trained_samples=int(data.get("trained_samples") or 0),
            recent_prices={
                str(day): {str(slot): float(value) for slot, value in slots.items()}
                for day, slots in (data.get("recent_prices") or {}).items()
            },
        )


def _split_key(key: str) -> tuple[int, str]:
    """Klucz "dow|slot" → (dow, slot)."""
    dow, _, slot = str(key).partition("|")
    return int(dow), slot


def build_price_profiles(
    samples: Sequence[PriceSample],
) -> dict[tuple[int, str], float]:
    """Mediana ceny per (dzień tygodnia, slot doby).

    Mediana, nie średnia — pojedynczy skrajny kwadrat (np. cena ujemna przy
    nadprodukcji PV) nie powinien przesuwać całego profilu.
    """
    buckets: dict[tuple[int, str], list[float]] = {}
    for sample in samples:
        buckets.setdefault((sample.dow, sample.slot), []).append(sample.price)
    return {key: float(median(values)) for key, values in buckets.items()}


def build_ghi_profiles(
    samples: Sequence[PriceSample],
) -> dict[tuple[int, str], float]:
    """Mediana nasłonecznienia per (dzień tygodnia, godzina)."""
    buckets: dict[tuple[int, str], list[float]] = {}
    for sample in samples:
        if sample.ghi is None:
            continue
        buckets.setdefault((sample.dow, sample.slot[:2]), []).append(sample.ghi)
    return {key: float(median(values)) for key, values in buckets.items()}


def _fit(
    samples: Sequence[PriceSample],
    price_profiles: Mapping[tuple[int, str], float],
    ghi_profiles: Mapping[tuple[int, str], float],
) -> list[float]:
    """Regresja najmniejszych kwadratów: y = X·beta, bez macierzy odwrotnej.

    Y: cena minus profil bazowy.
    X: [1, reszta wczoraj, odchylenie nasłonecznienia].
    """
    rows: list[list[float]] = []
    targets: list[float] = []
    for sample in samples:
        base = price_profiles.get((sample.dow, sample.slot))
        if base is None:
            continue
        # Wiersze bez nasłonecznienia **pomijamy** w regresji. Imputacja
        # zera oznaczałaby „odchylenie równe medianie", co wprowadzałoby
        # systematyczny bias do współczynnika β₂. Profile cen od tych
        # wierszy korzystają (tam mediany liczymy tylko z dostępnych cen).
        if sample.ghi is None:
            continue
        lag = 0.0
        if sample.prev_price is not None:
            prev_base = price_profiles.get((sample.prev_dow, sample.slot), base)
            lag = sample.prev_price - prev_base
        ghi_base = ghi_profiles.get((sample.dow, sample.slot[:2]), 0.0)
        solar = sample.ghi - ghi_base
        rows.append([1.0, lag, solar])
        targets.append(sample.price - base)
    if len(rows) < 50:
        return [0.0, 0.0, 0.0]
    return _solve_least_squares(rows, targets)


def _solve_least_squares(
    rows: Sequence[Sequence[float]], targets: Sequence[float]
) -> list[float]:
    """Normalne równania (XᵀX)β = Xᵀy, rozwiązane eliminacją Gaussa."""
    size = len(rows[0])
    matrix = [
        [sum(row[i] * row[j] for row in rows) for j in range(size)]
        for i in range(size)
    ]
    vector = [sum(row[i] * target for row, target in zip(rows, targets)) for i in range(size)]
    augmented = [matrix[i] + [vector[i]] for i in range(size)]
    for col in range(size):
        pivot = max(range(col, size), key=lambda r: abs(augmented[r][col]))
        if abs(augmented[pivot][col]) < 1e-12:
            continue
        augmented[col], augmented[pivot] = augmented[pivot], augmented[col]
        for row in range(size):
            if row == col:
                continue
            factor = augmented[row][col] / augmented[col][col]
            for k in range(col, size + 1):
                augmented[row][k] -= factor * augmented[col][k]
    return [
        augmented[i][size] / augmented[i][i] if abs(augmented[i][i]) > 1e-12 else 0.0
        for i in range(size)
    ]


def slot_series(
    start_slot: str,
    count: int,
    *,
    step_minutes: int = SLOT_MINUTES,
) -> list[str]:
    """Lista slotów doby (HH:MM) zaczynając od `start_slot`."""
    from datetime import datetime, timedelta

    base = datetime.strptime(start_slot, "%H:%M")
    out = []
    for i in range(count):
        out.append((base + timedelta(minutes=step_minutes * i)).strftime("%H:%M"))
    return out
