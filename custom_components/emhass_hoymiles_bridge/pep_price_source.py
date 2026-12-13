"""Czysta logika adaptera cen Polish Energy Prices (bez importów HA).

PEP publikuje dwie odrębne encje:

* kupno — atrybut ``forecast`` z godzinnymi wpisami
  ``{start, end, price_gross, zone}``,
* sprzedaż — atrybut ``Ceny kolejnych okresów`` z 15-min wpisami
  ``{start, cena_netto, rce_netto}``.

Most oczekuje JEDNEGO sensora z atrybutem ``forecast`` złożonym z
15-min wpisów ``{start, end, buy, sell}``. Ten moduł łączy oba źródła
i zwraca gotową listę oraz metadane. Nie wysyła nic do HA — testowalny
offline przez ``tests/test_pep_price_source_logic.py``.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Mapping, Sequence

from . import prices as price_logic

KEY_START = "start"
KEY_END = "end"
KEY_BUY = "buy"
KEY_SELL = "sell"

ATTR_PEP_FORECAST = "forecast"
ATTR_PEP_UPCOMING = "Ceny kolejnych okresów"
ATTR_PEP_PRICE_GROSS = "price_gross"
ATTR_PEP_CENA_NETTO = "cena_netto"
ATTR_PEP_RCE_NETTO = "rce_netto"
ATTR_PEP_CORRECTION = "Współczynnik korygujący"

SLOT_MIN = 15
SLOTS_PER_HOUR = 60 // SLOT_MIN

BUY_MODE_AUTO = "auto"
BUY_MODE_TARIFF = "tariff"
BUY_MODE_RCE = "rce"
BUY_MODES = (BUY_MODE_AUTO, BUY_MODE_TARIFF, BUY_MODE_RCE)

SELL_MODE_NONE = "none"
SELL_MODE_RCE = "rce"
SELL_MODE_RCE_X1_23 = "rce_x1_23"
SELL_MODE_RCEM = "rcem"
SELL_MODE_FIXED = "fixed"
SELL_MODE_BUY = "buy"
SELL_MODES = (
    SELL_MODE_NONE,
    SELL_MODE_RCE,
    SELL_MODE_RCE_X1_23,
    SELL_MODE_RCEM,
    SELL_MODE_FIXED,
    SELL_MODE_BUY,
)


def _as_float(value: Any) -> float | None:
    return price_logic.to_float(value)


def sell_mode_normalize(value: Any) -> str:
    """Tryb sprzedaży z opcji (bezpieczny fallback)."""
    text = str(value or "").strip().lower()
    return text if text in SELL_MODES else SELL_MODE_RCE


def buy_mode_normalize(value: Any) -> str:
    """Tryb zakupu z opcji (bezpieczny fallback)."""
    text = str(value or "").strip().lower()
    return text if text in BUY_MODES else BUY_MODE_AUTO


def buy_series_by_mode(
    slots: Sequence[Mapping[str, Any]],
    sell_state: Any,
    *,
    mode: str = BUY_MODE_AUTO,
    margin: float = 0.0,
    multiplier: float = 1.23,
) -> dict[str, float]:
    """Ceny zakupu wg trybu: tariff zostawia price_gross, rce z PEP."""
    if mode != BUY_MODE_RCE:
        return {}
    raw = sell_state.attributes.get(ATTR_PEP_UPCOMING) if sell_state is not None else None
    if not isinstance(raw, Sequence) or isinstance(raw, str):
        return {}
    rce: dict[str, float] = {}
    for entry in raw:
        if not isinstance(entry, Mapping):
            continue
        start = price_logic.parse_timestamp(entry.get(KEY_START))
        value = _as_float(entry.get(ATTR_PEP_RCE_NETTO))
        if start is not None and value is not None:
            rce[start.isoformat()] = value
    out: dict[str, float] = {}
    for slot in slots:
        start = str(slot.get(KEY_START))
        value = rce.get(start)
        if value is None:
            continue
        # Ujemna RCE przy zakupie jest pożądana (dopłata za konsumpcję),
        # więc nie ucinamy do zera. Kolejność: (RCE + marża) × mnożnik.
        out[start] = round((value + margin) * multiplier, 6)
    return out


def _end_from_start(start: datetime) -> datetime:
    return start + timedelta(minutes=SLOT_MIN)


def expand_buy_forecast(
    raw_forecast: Any,
) -> list[dict[str, Any]]:
    """Godzinny ``forecast`` PEP → 15-min sloty z ceną zakupu."""
    if not isinstance(raw_forecast, Sequence) or isinstance(raw_forecast, str):
        return []
    out: list[dict[str, Any]] = []
    for entry in raw_forecast:
        if not isinstance(entry, Mapping):
            continue
        start = price_logic.parse_timestamp(entry.get(KEY_START))
        end = price_logic.parse_timestamp(entry.get(KEY_END))
        buy = _as_float(entry.get(ATTR_PEP_PRICE_GROSS))
        if start is None or buy is None:
            continue
        if end is None or end <= start:
            end = start + timedelta(minutes=60)
        cursor = start
        while cursor < end:
            out.append(
                {
                    KEY_START: cursor.isoformat(),
                    KEY_END: _end_from_start(cursor).isoformat(),
                    KEY_BUY: buy,
                    KEY_SELL: None,
                }
            )
            cursor += timedelta(minutes=SLOT_MIN)
    out.sort(key=lambda item: str(item[KEY_START]))
    return out


def sell_series_by_start(
    raw_upcoming: Any,
    *,
    mode: str = SELL_MODE_RCE,
    fixed_price: float | None = None,
    correction: float = 1.23,
) -> dict[str, float]:
    """15-min wpisy PEP → mapa ``start ISO -> sell`` wg trybu."""
    if mode == SELL_MODE_NONE:
        return {}
    if mode in (SELL_MODE_FIXED, SELL_MODE_RCEM):
        fixed = _as_float(fixed_price)
        if fixed is None:
            return {}
        if not isinstance(raw_upcoming, Sequence) or isinstance(raw_upcoming, str):
            return {}
        out: dict[str, float] = {}
        for entry in raw_upcoming:
            if not isinstance(entry, Mapping):
                continue
            start = price_logic.parse_timestamp(entry.get(KEY_START))
            if start is not None:
                out[start.isoformat()] = fixed
        return out
    if not isinstance(raw_upcoming, Sequence) or isinstance(raw_upcoming, str):
        return {}
    out: dict[str, float] = {}
    for entry in raw_upcoming:
        if not isinstance(entry, Mapping):
            continue
        start = price_logic.parse_timestamp(entry.get(KEY_START))
        if start is None:
            continue
        if mode == SELL_MODE_RCE:
            value = _as_float(entry.get(ATTR_PEP_RCE_NETTO))
        elif mode == SELL_MODE_RCE_X1_23:
            value = _as_float(entry.get(ATTR_PEP_CENA_NETTO))
            if value is None:
                raw = _as_float(entry.get(ATTR_PEP_RCE_NETTO))
                value = None if raw is None else round(raw * correction, 6)
        else:
            value = None
        if value is None:
            continue
        out[start.isoformat()] = value
    return out


def build_guard_sell_map(
    sell_state: Any, *, correction: float = 1.23
) -> dict[str, float]:
    """Ceny sprzedaży dla guardu: zawsze `cena_netto` (RCE × korekta).

    Działa niezależnie od `sell_price_mode`: przy `none` most nie wysyła
    `prod_price_forecast` do EMHASS, ale guard nadal ma cenę rynkową,
    żeby nie blokować eksportu na stałe (fail-closed przy braku danych).
    """
    raw = (
        sell_state.attributes.get(ATTR_PEP_UPCOMING)
        if sell_state is not None
        else None
    )
    return sell_series_by_start(
        raw,
        mode=SELL_MODE_RCE_X1_23,
        fixed_price=None,
        correction=correction,
    )


def build_combined_forecast(
    buy_state: Any,
    sell_state: Any,
    *,
    sell_mode: str = SELL_MODE_RCE,
    fixed_price: float | None = None,
    buy_mode: str = BUY_MODE_AUTO,
    buy_margin: float = 0.0,
    buy_multiplier: float = 1.23,
    sell_buy_factor: float = 1.0,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Połącz dwa stany PEP w forecast mostu + metadane."""
    buy_raw = buy_state.attributes.get(ATTR_PEP_FORECAST) if buy_state is not None else None
    slots = expand_buy_forecast(buy_raw)
    buy_override = buy_series_by_mode(
        slots,
        sell_state,
        mode=buy_mode,
        margin=buy_margin,
        multiplier=buy_multiplier,
    )
    for slot in slots:
        value = buy_override.get(str(slot[KEY_START]))
        if value is not None:
            slot[KEY_BUY] = value

    sell_raw = (
        sell_state.attributes.get(ATTR_PEP_UPCOMING) if sell_state is not None else None
    )
    correction_raw = (
        sell_state.attributes.get(ATTR_PEP_CORRECTION) if sell_state is not None else None
    )
    correction = _as_float(correction_raw)
    if correction is None or correction <= 0:
        correction = 1.23
    guard_sell = build_guard_sell_map(sell_state, correction=correction)
    sell = sell_series_by_start(
        sell_raw,
        mode=sell_mode,
        fixed_price=fixed_price,
        correction=correction,
    )
    constant_sell = None
    if sell_mode in (SELL_MODE_FIXED, SELL_MODE_RCEM):
        constant_sell = _as_float(fixed_price)
    for slot in slots:
        value = constant_sell if constant_sell is not None else sell.get(
            str(slot[KEY_START])
        )
        if value is not None:
            slot[KEY_SELL] = value
    if sell_mode == SELL_MODE_BUY:
        # Net metering: cena oddanej energii = cena zakupu w danej strefie
        # (× współczynnik opustu, jeśli ustawiony).
        factor = sell_buy_factor if sell_buy_factor > 0 else 1.0
        for slot in slots:
            buy_value = slot.get(KEY_BUY)
            slot[KEY_SELL] = (
                None if buy_value is None else round(float(buy_value) * factor, 6)
            )

    buy_values = [
        slot[KEY_BUY] for slot in slots if slot.get(KEY_BUY) is not None
    ]
    sell_values = [
        slot[KEY_SELL] for slot in slots if slot.get(KEY_SELL) is not None
    ]
    meta = {
        "slot_count": len(slots),
        "resolution_min": SLOT_MIN,
        "buy_mode": buy_mode,
        "sell_mode": sell_mode,
        "sell_buy_factor": (
            sell_buy_factor if sell_mode == SELL_MODE_BUY else None
        ),
        "guard_sell_mode": SELL_MODE_RCE_X1_23,
        "guard_sell_by_start": guard_sell,
        "buy_source": str(getattr(buy_state, "entity_id", "") or ""),
        "sell_source": str(getattr(sell_state, "entity_id", "") or ""),
        "correction": correction,
        "buy_available": bool(buy_values),
        "sell_available": bool(sell_values) or sell_mode == SELL_MODE_NONE,
    }
    if buy_values:
        meta["buy_min"] = round(min(buy_values), 4)
        meta["buy_max"] = round(max(buy_values), 4)
    if sell_values:
        meta["sell_min"] = round(min(sell_values), 4)
        meta["sell_max"] = round(max(sell_values), 4)
    return slots, meta


def current_prices(
    slots: Sequence[Mapping[str, Any]], now: datetime
) -> tuple[float | None, float | None]:
    """Cena buy/sell obejmująca ``now`` (do stanu encji)."""
    parsed: list[dict[str, Any]] = []
    for slot in slots:
        item = dict(slot)
        start = price_logic.parse_timestamp(item.get(KEY_START))
        end = price_logic.parse_timestamp(item.get(KEY_END))
        if start is None or end is None:
            continue
        item[KEY_START] = start
        item[KEY_END] = end
        parsed.append(item)
    buy, sell, _ = price_logic.price_at(parsed, now)
    return buy, sell
