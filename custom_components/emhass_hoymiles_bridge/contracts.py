"""Semantyczna walidacja encji kontraktu mostu — czysta logika, bez HA.

Wzorzec: `ha-smart-storage-ems/contracts.py` (AGPL-3.0, jannowakk).
Implementacja własna, dopasowana do pól kontraktu tego mostu.

Wykrywa klasyczne pomyłki: cenę w polu mocy, `kW` zamiast `W`, wektor
za krótki albo z wartościami cen (zamiast watów), encję niedostępną.

Błędy krytyczne w encjach krytycznych blokują zapisy do falownika
(bramka `h:contract_invalid` w `applier.py`).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping

OK = "OK"
WARNING = "WARNING"
CRITICAL = "CRITICAL"
NOT_FOUND = "NOT_FOUND"
UNAVAILABLE = "UNAVAILABLE"
NOT_CONFIGURED = "NOT_CONFIGURED"

POWER = "power"
SOC = "soc"
STATUS = "status"
VECTOR_POWER = "vector_power"
VECTOR_PRICE = "vector_price"

# Słowa w nazwie encji sugerujące inną domenę niż deklarowana.
_POWER_COLLISIONS = ("price", "cena", "taryf", "rce", "koszt", "cost", "energy", "kwh")
_PRICE_COLLISIONS = ("load_power", "pv_power", "battery_power", "zuzycie", "consumption")


@dataclass(frozen=True)
class Contract:
    """Reguła walidacji jednego pola kontraktu."""

    key: str
    label: str
    kind: str
    critical: bool = False
    domains: tuple[str, ...] = ("sensor",)
    forbidden_units: tuple[str, ...] = ()
    collision_words: tuple[str, ...] = ()
    vector_attr: str | None = None
    min_points: int = 0
    min_peak: float | None = None
    max_peak: float | None = None
    scalar_max: float | None = None


CONTRACTS: tuple[Contract, ...] = (
    Contract(
        key="p_batt_forecast",
        label="Prognoza mocy baterii",
        kind=POWER,
        critical=True,
        forbidden_units=("pln", "zł", "/kwh"),
        collision_words=_POWER_COLLISIONS,
        scalar_max=50000.0,
    ),
    Contract(
        key="soc_batt_forecast",
        label="Prognoza SOC baterii",
        kind=SOC,
        critical=True,
        forbidden_units=("pln", "zł", "w", "kw"),
        scalar_max=100.0,
    ),
    Contract(
        key="p_grid_forecast",
        label="Prognoza mocy sieci",
        kind=POWER,
        critical=True,
        forbidden_units=("pln", "zł", "/kwh"),
        collision_words=_POWER_COLLISIONS,
        scalar_max=50000.0,
    ),
    Contract(
        key="optim_status",
        label="Status optymalizacji EMHASS",
        kind=STATUS,
        critical=True,
    ),
    Contract(
        key="soc_now",
        label="Bieżący SOC baterii",
        kind=SOC,
        critical=True,
        forbidden_units=("pln", "zł", "w", "kw"),
        scalar_max=100.0,
    ),
    Contract(
        key="p_load_forecast",
        label="Prognoza zużycia domu",
        kind=VECTOR_POWER,
        vector_attr="forecasts",
        min_points=24,
        min_peak=15.0,
        forbidden_units=("pln", "zł", "/kwh"),
        collision_words=_POWER_COLLISIONS,
    ),
    Contract(
        key="price_sensor",
        label="Prognoza cen energii",
        kind=VECTOR_PRICE,
        vector_attr="forecast",
        min_points=24,
        max_peak=10.0,
        forbidden_units=(),
        collision_words=_PRICE_COLLISIONS,
    ),
)


def _result(
    status: str,
    *,
    issue: str | None = None,
    unit: Any = None,
    state: Any = None,
    device_class: Any = None,
) -> dict[str, Any]:
    return {
        "status": status,
        "issue": issue,
        "unit": unit,
        "state": state,
        "device_class": device_class,
    }


def _numeric(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number and abs(number) != float("inf") else None


def _vector_values(rows: Any) -> list[float]:
    """Wartości wektora — obsługuje skalary oraz słowniki EMHASS."""
    values: list[float] = []
    for row in rows:
        candidates = row.values() if isinstance(row, Mapping) else (row,)
        for candidate in candidates:
            number = _numeric(candidate)
            if number is not None:
                values.append(number)
                break
    return values


def validate_contract(
    contract: Contract,
    entity_id: str | None,
    state: Any,
    attributes: Mapping[str, Any],
) -> dict[str, Any]:
    """Waliduj jedną encję. `state`/`attributes` pochodzą z HA (słownik)."""
    attrs = attributes or {}
    unit = attrs.get("unit_of_measurement")
    device_class = attrs.get("device_class")
    if not entity_id:
        return _result(NOT_CONFIGURED, issue="pole kontraktu nie zostało ustawione")
    if str(state).lower() in ("unavailable", "unknown", "none", "null", ""):
        return _result(
            UNAVAILABLE,
            issue=f"encja {entity_id} jest niedostępna (stan: {state})",
            unit=unit,
            state=state,
            device_class=device_class,
        )
    if entity_id.split(".")[0] not in contract.domains:
        return _result(
            WARNING,
            issue=f"nieprawidłowa domena encji (oczekiwano: {', '.join(contract.domains)})",
            unit=unit,
            state=state,
            device_class=device_class,
        )
    if device_class and contract.kind in (POWER, VECTOR_POWER, SOC):
        forbidden = ("monetary",) if contract.kind == SOC else ("monetary", "energy")
        if str(device_class).lower() in forbidden:
            return _result(
                CRITICAL,
                issue=f"kolizja klasy '{device_class}' z domeną '{contract.kind}'",
                unit=unit,
                state=state,
                device_class=device_class,
            )
    unit_text = str(unit or "").lower()
    if contract.kind == VECTOR_PRICE:
        # 'PLN/kWh' i 'zł/kWh' są poprawne. Odrzucamy tylko jawnie moc.
        if unit_text.replace(" ", "") in ("w", "kw", "va", "kva", "mw", "watt", "kilowatt"):
            return _result(
                CRITICAL,
                issue=f"jednostka mocy '{unit}' w polu cen energii",
                unit=unit,
                state=state,
                device_class=device_class,
            )
    else:
        for forbidden in contract.forbidden_units:
            if forbidden.lower() in unit_text:
                return _result(
                    CRITICAL,
                    issue=f"jednostka '{unit}' nie pasuje do domeny '{contract.kind}'",
                    unit=unit,
                    state=state,
                    device_class=device_class,
                )
    if contract.kind in (POWER, VECTOR_POWER) and unit_text in ("kw", "kilowatt"):
        return _result(
            WARNING,
            issue="jednostka 'kW' zamiast 'W' — wartości wymagają ×1000",
            unit=unit,
            state=state,
            device_class=device_class,
        )
    lowered = entity_id.lower()
    for word in contract.collision_words:
        if word in lowered:
            return _result(
                CRITICAL,
                issue=f"nazwa encji zawiera '{word}' — podejrzenie omyłkowego przypisania",
                unit=unit,
                state=state,
                device_class=device_class,
            )

    if contract.kind == VECTOR_POWER or contract.kind == VECTOR_PRICE:
        rows = attrs.get(contract.vector_attr or "")
        if not isinstance(rows, (list, tuple)):
            return _result(
                WARNING,
                issue=f"brak atrybutu wektora '{contract.vector_attr}'",
                unit=unit,
                state=state,
                device_class=device_class,
            )
        if len(rows) < contract.min_points:
            return _result(
                WARNING,
                issue=f"wektor ma {len(rows)} próbek (oczekiwano min. {contract.min_points})",
                unit=unit,
                state=state,
                device_class=device_class,
            )
        values = _vector_values(rows)
        if not values:
            return _result(
                WARNING,
                issue="wektor nie zawiera wartości liczbowych",
                unit=unit,
                state=state,
                device_class=device_class,
            )
        peak = max(values)
        if contract.min_peak is not None and peak < contract.min_peak:
            return _result(
                CRITICAL,
                issue=(
                    f"maksimum wektora {peak:.2f} jest zbyt małe dla mocy w W "
                    "— to prawdopodobnie ceny lub kW"
                ),
                unit=unit,
                state=state,
                device_class=device_class,
            )
        if contract.max_peak is not None and peak > contract.max_peak:
            return _result(
                CRITICAL,
                issue=(
                    f"maksimum wektora {peak:.2f} jest zbyt wysokie dla ceny zł/kWh "
                    "— to prawdopodobnie moc w W"
                ),
                unit=unit,
                state=state,
                device_class=device_class,
            )
        return _result(OK, unit=unit, state=state, device_class=device_class)

    if contract.kind != STATUS:
        number = _numeric(state)
        if number is None:
            return _result(
                WARNING,
                issue="stan encji nie jest liczbą",
                unit=unit,
                state=state,
                device_class=device_class,
            )
        if contract.scalar_max is not None and number > contract.scalar_max:
            return _result(
                WARNING,
                issue=f"wartość {number} wykracza poza spodziewany zakres (≤ {contract.scalar_max})",
                unit=unit,
                state=state,
                device_class=device_class,
            )
    return _result(OK, unit=unit, state=state, device_class=device_class)


def validate_all(
    config: Mapping[str, str | None],
    states: Mapping[str, tuple[Any, Mapping[str, Any]]],
) -> dict[str, dict[str, Any]]:
    """Waliduj wszystkie skonfigurowane pola.

    `states`: entity_id → (state, attributes). Brak wpisu traktujemy jako
    encję nieobecną (NOT_FOUND).
    """
    results: dict[str, dict[str, Any]] = {}
    for contract in CONTRACTS:
        entity_id = config.get(contract.key)
        if not entity_id:
            results[contract.key] = {
                **_result(NOT_CONFIGURED, issue="pole kontraktu nie zostało ustawione"),
                "entity_id": None,
                "label": contract.label,
                "critical": contract.critical,
            }
            continue
        state, attributes = states.get(entity_id, (None, {}))
        if state is None:
            result = _result(
                NOT_FOUND,
                issue=f"encja {entity_id} nie istnieje w Home Assistant",
            )
        else:
            result = validate_contract(contract, entity_id, state, attributes)
        results[contract.key] = {
            **result,
            "entity_id": entity_id,
            "label": contract.label,
            "critical": contract.critical,
        }
    return results


def critical_errors(results: Mapping[str, Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Błędy blokujące zapisy (tylko encje krytyczne)."""
    blocking = (CRITICAL, NOT_FOUND, UNAVAILABLE, NOT_CONFIGURED)
    return [
        {
            "key": key,
            "label": item.get("label") or key,
            "entity_id": item.get("entity_id"),
            "status": item.get("status"),
            "issue": item.get("issue") or "naruszenie kontraktu semantycznego",
        }
        for key, item in results.items()
        if item.get("critical") and item.get("status") in blocking
    ]


def worst_status(results: Mapping[str, Mapping[str, Any]]) -> str:
    """Stan agregowany: `critical` tylko dla błędów blokujących zapisy."""
    blocking = (CRITICAL, NOT_FOUND, UNAVAILABLE, NOT_CONFIGURED)
    critical = [item for item in results.values() if item.get("critical")]
    if any(item.get("status") in blocking for item in critical):
        return "critical"
    if any(item.get("status") != OK for item in results.values()):
        return WARNING.lower()
    return OK.lower()
