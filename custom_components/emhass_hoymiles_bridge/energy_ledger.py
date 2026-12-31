"""Czysta logika bilansu energii i kosztów (bez Home Assistant).

Zainspirowane projektem jannowakk/ha-smart-storage-ems (licencja AGPL-3.0).
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class LedgerDelta:
    """Przyrost bilansu w jednym kroku."""

    import_kwh: float = 0.0
    export_kwh: float = 0.0
    cost: float = 0.0
    revenue: float = 0.0
    battery_charge_kwh: float = 0.0
    battery_discharge_kwh: float = 0.0

    @property
    def net(self) -> float:
        """Wynik pieniężny: przychód minus koszt."""
        return round(self.revenue - self.cost, 4)


def _number(value: object) -> float | None:
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _price(value: object) -> float:
    number = _number(value)
    return number if number is not None and number > 0 else 0.0


def counter_delta(previous: object, current: object) -> float:
    """Przyrost licznika kWh; spadek oznacza reset licznika (nowa doba)."""
    prev = _number(previous)
    cur = _number(current)
    if prev is None or cur is None or cur < 0:
        return 0.0
    return cur if cur < prev else cur - prev


def settle(
    import_delta_kwh: object,
    export_delta_kwh: object,
    buy_price: object,
    sell_price: object,
) -> LedgerDelta:
    """Wyceń przyrost importu i eksportu (ceny w PLN/kWh)."""
    imported = max(_number(import_delta_kwh) or 0.0, 0.0)
    exported = max(_number(export_delta_kwh) or 0.0, 0.0)
    return LedgerDelta(
        import_kwh=round(imported, 4),
        export_kwh=round(exported, 4),
        cost=round(imported * _price(buy_price), 4),
        revenue=round(exported * _price(sell_price), 4),
    )


def add(left: LedgerDelta, right: LedgerDelta) -> LedgerDelta:
    """Suma dwóch przyrostów bilansu."""
    return LedgerDelta(
        import_kwh=round(left.import_kwh + right.import_kwh, 4),
        export_kwh=round(left.export_kwh + right.export_kwh, 4),
        cost=round(left.cost + right.cost, 4),
        revenue=round(left.revenue + right.revenue, 4),
        battery_charge_kwh=round(
            left.battery_charge_kwh + right.battery_charge_kwh, 4
        ),
        battery_discharge_kwh=round(
            left.battery_discharge_kwh + right.battery_discharge_kwh, 4
        ),
    )


def day_changed(stored_day: object, today: object) -> bool:
    """Czy licznik dobowy pochodzi z innego dnia."""
    return str(stored_day or "") != str(today or "")


# ---------------------------------------------------------------- godziny
def hour_key(moment: object) -> str:
    """Klucz godziny w strefie lokalnej: ``YYYY-MM-DDTHH``."""
    return str(moment.strftime("%Y-%m-%dT%H"))


def empty_record(key: str) -> dict:
    """Pusty rekord godzinowy (sumy cen i liczba próbek do uśrednienia)."""
    return {
        "hour": key,
        "import_kwh": 0.0,
        "export_kwh": 0.0,
        "cost": 0.0,
        "revenue": 0.0,
        "buy_sum": 0.0,
        "sell_sum": 0.0,
        "samples": 0,
        "grid_samples": 0,
        "offgrid_samples": 0,
        "status": "ok",
        "battery_charge_kwh": 0.0,
        "battery_discharge_kwh": 0.0,
        "cheap_import_kwh": 0.0,
        "peak_import_kwh": 0.0,
        "coverage_s": 0.0,
        "offgrid_s": 0.0,
        "missing_price_samples": 0,
        "missing_sell_price_samples": 0,
        "last_epoch": None,
        "final": False,
    }


def _average(total: object, samples: int) -> float:
    return (float(total) / samples) if samples > 0 else 0.0


def _priced(record: dict) -> dict:
    """Przelicz koszt/przychód z sum cen i liczby próbek (idempotentnie)."""
    samples = int(record.get("samples") or 0)
    missing_buy = int(record.get("missing_price_samples") or 0)
    missing_sell = int(record.get("missing_sell_price_samples") or 0)
    buy = _average(record.get("buy_sum") or 0.0, max(samples - missing_buy, 0))
    sell = _average(record.get("sell_sum") or 0.0, max(samples - missing_sell, 0))
    imported = _number(record.get("import_kwh")) or 0.0
    exported = _number(record.get("export_kwh")) or 0.0
    offgrid_samples = int(record.get("offgrid_samples") or 0)
    coverage = _number(record.get("coverage_s")) or 0.0
    offgrid_s = _number(record.get("offgrid_s")) or 0.0
    if samples <= 0:
        status = "partial"
    elif offgrid_samples >= samples or (
        coverage > 0 and offgrid_s > 0 and offgrid_s >= coverage * 0.999
    ):
        status = "offline"
    elif (
        offgrid_samples > 0
        or offgrid_s > 0
        or missing_buy > 0
        or (missing_sell > 0 and exported > 0)
    ):
        status = "partial"
    else:
        status = "ok"
    return {
        **record,
        "cost": round(imported * buy, 4),
        "revenue": round(exported * sell, 4),
        "status": status,
    }


def add_flow(
    record: dict,
    delta: LedgerDelta,
    buy_price: object = 0.0,
    sell_price: object = 0.0,
    grid_connected: bool = True,
    battery_charge_kwh: object = 0.0,
    battery_discharge_kwh: object = 0.0,
    cheap_threshold: object = None,
    now_epoch: object = None,
) -> dict:
    """Dodaj przyrost energii i próbkę ceny do rekordu godzinowego."""
    last_epoch = _number(record.get("last_epoch"))
    now = _number(now_epoch)
    elapsed = 0.0
    if last_epoch is not None and now is not None and now > last_epoch:
        elapsed = min(now - last_epoch, 600.0)
    imported = delta.import_kwh
    threshold = _number(cheap_threshold)
    cheap = (
        imported
        if threshold is not None and _price(buy_price) <= threshold
        else 0.0
    )
    updated = {
        **record,
        "import_kwh": round(
            (_number(record.get("import_kwh")) or 0.0) + delta.import_kwh, 4
        ),
        "export_kwh": round(
            (_number(record.get("export_kwh")) or 0.0) + delta.export_kwh, 4
        ),
        "buy_sum": round(
            (_number(record.get("buy_sum")) or 0.0) + _price(buy_price), 4
        ),
        "sell_sum": round(
            (_number(record.get("sell_sum")) or 0.0) + _price(sell_price), 4
        ),
        "samples": int(record.get("samples") or 0) + 1,
        "grid_samples": int(record.get("grid_samples") or 0)
        + (1 if grid_connected else 0),
        "offgrid_samples": int(record.get("offgrid_samples") or 0)
        + (0 if grid_connected else 1),
        "battery_charge_kwh": round(
            (_number(record.get("battery_charge_kwh")) or 0.0)
            + max(_number(battery_charge_kwh) or 0.0, 0.0),
            4,
        ),
        "battery_discharge_kwh": round(
            (_number(record.get("battery_discharge_kwh")) or 0.0)
            + max(_number(battery_discharge_kwh) or 0.0, 0.0),
            4,
        ),
        "cheap_import_kwh": round(
            (_number(record.get("cheap_import_kwh")) or 0.0) + cheap, 4
        ),
        "peak_import_kwh": round(
            (_number(record.get("peak_import_kwh")) or 0.0)
            + max(imported - cheap, 0.0),
            4,
        ),
        "coverage_s": round(
            (_number(record.get("coverage_s")) or 0.0) + elapsed, 1
        ),
        "offgrid_s": round(
            (_number(record.get("offgrid_s")) or 0.0)
            + (0.0 if grid_connected else elapsed),
            1,
        ),
        "missing_price_samples": int(record.get("missing_price_samples") or 0)
        + (0 if _price(buy_price) > 0 else 1),
        "missing_sell_price_samples": int(record.get("missing_sell_price_samples") or 0)
        + (0 if _price(sell_price) > 0 else 1),
        "last_epoch": now if now is not None else record.get("last_epoch"),
        # Nowa próbka otwiera godzinę ponownie (późny przyrost).
        "final": False,
    }
    return _priced(updated)


def settle_hour(record: dict) -> dict:
    """Zamknij godzinę: koszt/przychód ze średniej ceny, znacznik final."""
    return _priced({**record, "final": True})


def upgrade_record(record: dict) -> dict:
    """Migracja starszych rekordów (v1 bez sum cen, v2 bez jakości)."""
    if "samples" in record:
        upgraded = dict(record)
        upgraded.setdefault("grid_samples", int(upgraded.get("samples") or 0))
        upgraded.setdefault("offgrid_samples", 0)
        upgraded.setdefault("battery_charge_kwh", 0.0)
        upgraded.setdefault("battery_discharge_kwh", 0.0)
        upgraded.setdefault("cheap_import_kwh", 0.0)
        upgraded.setdefault("peak_import_kwh", 0.0)
        upgraded.setdefault("coverage_s", 0.0)
        upgraded.setdefault("offgrid_s", 0.0)
        upgraded.setdefault("missing_price_samples", 0)
        upgraded.setdefault("missing_sell_price_samples", 0)
        upgraded.setdefault("last_epoch", None)
        return _priced(upgraded)
    upgraded = {**empty_record(str(record.get("hour") or "")), **record}
    imported = _number(record.get("import_kwh")) or 0.0
    exported = _number(record.get("export_kwh")) or 0.0
    upgraded["buy_sum"] = (
        (_number(record.get("cost")) or 0.0) / imported if imported > 0 else 0.0
    )
    upgraded["sell_sum"] = (
        (_number(record.get("revenue")) or 0.0) / exported if exported > 0 else 0.0
    )
    upgraded["samples"] = 1
    upgraded["final"] = True
    return _priced(upgraded)


def sum_records(records: dict, prefix: str) -> LedgerDelta:
    """Suma rekordów, których klucz zaczyna się od prefiksu (dzień/miesiąc)."""
    total = LedgerDelta()
    for key, record in (records or {}).items():
        if not str(key).startswith(str(prefix)):
            continue
        total = add(
            total,
            LedgerDelta(
                _number(record.get("import_kwh")) or 0.0,
                _number(record.get("export_kwh")) or 0.0,
                _number(record.get("cost")) or 0.0,
                _number(record.get("revenue")) or 0.0,
            ),
        )
    return total


def aggregate(records: dict) -> tuple[dict[str, LedgerDelta], dict[str, LedgerDelta]]:
    """Jeden przebieg po rekordach → sumy dzienne i miesięczne.

    Sumuje pojedynczym przebiegiem do kubełków dziennych i miesięcznych
    (bez alokacji `LedgerDelta` dla każdego rekordu), zamiast skanować
    całą mapę raz na prefiks jak `sum_records`. Wynik jest zaokrąglany
    do 4 miejsc na koniec grupy.
    """
    days: dict[str, list[float]] = {}
    months: dict[str, list[float]] = {}
    for key, record in (records or {}).items():
        text = str(key)
        day, month = text[:10], text[:7]
        imported = _number(record.get("import_kwh")) or 0.0
        exported = _number(record.get("export_kwh")) or 0.0
        cost = _number(record.get("cost")) or 0.0
        revenue = _number(record.get("revenue")) or 0.0
        bucket = days.get(day)
        if bucket is None:
            bucket = days[day] = [0.0, 0.0, 0.0, 0.0]
        bucket[0] += imported
        bucket[1] += exported
        bucket[2] += cost
        bucket[3] += revenue
        bucket = months.get(month)
        if bucket is None:
            bucket = months[month] = [0.0, 0.0, 0.0, 0.0]
        bucket[0] += imported
        bucket[1] += exported
        bucket[2] += cost
        bucket[3] += revenue
    return (
        {
            key: LedgerDelta(*(round(value, 4) for value in bucket))
            for key, bucket in days.items()
        },
        {
            key: LedgerDelta(*(round(value, 4) for value in bucket))
            for key, bucket in months.items()
        },
    )


@dataclass
class LedgerIndex:
    """Inkrementalne sumy dzienne/miesięczne i liczniki jakości godzin.

    Każdy kubełek to cztery liczby: [import_kwh, export_kwh, cost, revenue].
    Dzięki temu odczyt podsumowania nie skanuje historii rekordów.
    """

    days: dict[str, list[float]] = field(default_factory=dict)
    months: dict[str, list[float]] = field(default_factory=dict)
    # miesiąc -> [godziny, godziny_ok, godziny_offline, coverage_s]
    quality: dict[str, list[float]] = field(default_factory=dict)


def _bucket(store: dict[str, list[float]], key: str) -> list[float]:
    bucket = store.get(key)
    if bucket is None:
        bucket = store[key] = [0.0, 0.0, 0.0, 0.0]
    return bucket


def index_add(
    index: LedgerIndex, key: str, record: dict, sign: float = 1.0
) -> None:
    """Dodaj (lub odejmij) wkład jednego rekordu godzinowego do indeksu."""
    text = str(key)
    day, month = text[:10], text[:7]
    values = (
        _number(record.get("import_kwh")) or 0.0,
        _number(record.get("export_kwh")) or 0.0,
        _number(record.get("cost")) or 0.0,
        _number(record.get("revenue")) or 0.0,
    )
    for target, prefix in ((index.days, day), (index.months, month)):
        bucket = _bucket(target, prefix)
        for i, value in enumerate(values):
            bucket[i] += sign * value
    quality = _bucket(index.quality, month)
    quality[0] += sign
    if record.get("status") == "ok":
        quality[1] += sign
    if record.get("status") == "offline":
        quality[2] += sign
    quality[3] += sign * (_number(record.get("coverage_s")) or 0.0)


def index_replace(
    index: LedgerIndex, key: str, old: dict, new: dict
) -> None:
    """Podmień wkład rekordu (np. po zamknięciu godziny średnią ceną)."""
    index_add(index, key, old, -1.0)
    index_add(index, key, new, 1.0)


def index_from_records(records: dict) -> LedgerIndex:
    """Zbuduj indeks jednym przebiegiem (start HA / po backfillu)."""
    index = LedgerIndex()
    for key, record in (records or {}).items():
        index_add(index, key, record)
    return index


def index_delta(bucket: list[float] | None) -> LedgerDelta:
    if not bucket:
        return LedgerDelta()
    return LedgerDelta(*(round(value, 4) for value in bucket))


def index_quality(index: LedgerIndex, prefix: str) -> dict:
    """Jakość godzin miesiąca z liczników indeksu (zgodna z _ledger_quality)."""
    hours, ok, offline, coverage = _bucket(index.quality, str(prefix))
    return {
        "godziny": hours,
        "godziny_ok": ok,
        "godziny_offline": offline,
        "jakosc": round(ok / hours * 100, 0) if hours else 0.0,
        "pokrycie": (
            round(min(coverage / (hours * 3600) * 100, 100), 0)
            if hours
            else 0.0
        ),
    }


def battery_savings(
    charge_kwh: object,
    discharge_kwh: object,
    average_buy: object,
    average_sell: object,
) -> float:
    """Szacunek wartości pracy baterii: uniknięty zakup − utracona sprzedaż.

    To nie jest pełna symulacja SOC: wyceniamy przepustowość baterii średnimi
    cenami okresu. Wynik może być ujemny (ładowanie drożej niż oddawanie).
    """
    charged = max(_number(charge_kwh) or 0.0, 0.0)
    discharged = max(_number(discharge_kwh) or 0.0, 0.0)
    buy = _price(average_buy)
    sell = _price(average_sell)
    return round(discharged * buy - charged * sell, 2)


def month_prefix(moment: object) -> str:
    return str(moment.strftime("%Y-%m"))


def day_prefix(moment: object) -> str:
    return str(moment.strftime("%Y-%m-%d"))


def statistics_record(
    hour: str,
    import_kwh: object,
    export_kwh: object,
    buy_price: object,
    sell_price: object,
    battery_charge_kwh: object = 0.0,
    battery_discharge_kwh: object = 0.0,
) -> dict:
    """Rekord godzinowy odtworzony ze statystyk recordera (zamknięty)."""
    record = empty_record(hour)
    buy = _price(buy_price)
    sell = _price(sell_price)
    record.update(
        {
            "import_kwh": round(max(_number(import_kwh) or 0.0, 0.0), 4),
            "export_kwh": round(max(_number(export_kwh) or 0.0, 0.0), 4),
            "battery_charge_kwh": round(
                max(_number(battery_charge_kwh) or 0.0, 0.0), 4
            ),
            "battery_discharge_kwh": round(
                max(_number(battery_discharge_kwh) or 0.0, 0.0), 4
            ),
            "buy_sum": buy,
            "sell_sum": sell,
            "samples": 1,
            "grid_samples": 1,
            "coverage_s": 3600.0,
            "missing_price_samples": 0 if buy > 0 else 1,
            "missing_sell_price_samples": 0 if sell > 0 else 1,
            "final": True,
        }
    )
    return settle_hour(record)


def merge_statistics(records: dict, incoming: dict) -> dict:
    """Scal statystyczne godziny do mapy (statystyka wygrywa z live)."""
    merged = dict(records or {})
    for key, record in (incoming or {}).items():
        if record.get("final"):
            merged[str(key)] = record
    return merged


def prune(records: dict, moment: object, months: int = 13) -> dict:
    """Zostaw rekordy z ostatnich ``months`` miesięcy (włącznie z bieżącym)."""
    year = moment.year
    month = moment.month - int(months) + 1
    while month <= 0:
        month += 12
        year -= 1
    cutoff = f"{year:04d}-{month:02d}"
    return {
        key: value
        for key, value in (records or {}).items()
        if str(key)[:7] >= cutoff
    }
