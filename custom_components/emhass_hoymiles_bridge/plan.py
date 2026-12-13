"""Czysta logika mostu EMHASS↔Hoymiles — bez importów Home Assistant.

Parytet 1:1 ze stroną odczytu plików referencyjnych (katalog `reference/`):

* `emhass_hm_bridge_sensors.yaml` — tryb sprzętowy, obciążenie, właściciel
  i konflikt automatyki, sensor odpowiedzi fizycznej (zdarzenie weryfikatora);
* `emhass_hm_bridge_emhass.yaml` — plan EMHASS (stan + atrybuty), bramka
  świeżości, progi stopu z trajektorii horyzontu, cykl uzbrojenia.

Wszystkie funkcje są czyste (stdlib only) — testowalne offline przez
`tests/test_plan_logic.py` bez instalowania Home Assistant.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Mapping, Sequence

# Współczynnik efektywności rozładowania (parytet RCM: 0.95).
# Używany do capa BMS dla grid_discharge: P_bms_dis = V * I_max * 0.95.
DISCHARGE_EFFICIENCY_FACTOR = 0.95

# Zestawy i mapy parytetowe (pliki 2 i 3).
INVALID_STATES = ("unknown", "unavailable", "none", "")
OPTIM_OK = ("Optimal", "Optimal_Inaccurate")
MODE_CODE_MAP = {0: "self_use", 3: "off_grid", 4: "grid_charge", 5: "grid_discharge"}
# Parytet z const.EPISODE_MODES — plan.py jest ładowany także bez pakietu
# (testy offline), więc nie importuje const.
EPISODE_MODES = ("grid_charge", "grid_discharge")
# Parytet z const: wykonalność epizodu i próg ponownego uzbrojenia (wariant B).
EPISODE_MIN_GAP_PP = 5.0
# Parytet z const.STOP_REARM_PP (3,0 pp od 27.11 — mniej zapisów przy dryfie planu).
STOP_REARM_PP = 3.0
STOP_REARM_TOL_PP = 1.0
STOP_WRITE_EPSILON_PP = 0.5

# Stałe liczbowe parytetowe.
IDLE_POWER_W = 100.0
DEFAULT_SOC_FLOOR = 20.0
CHARGE_STOP_FALLBACK = 100.0
CHARGE_STOP_MIN = 10.0
CHARGE_STOP_MAX = 100.0
DISCHARGE_STOP_MAX = 99.0
AGE_MISSING_S = 999999.0
FRESH_MIN_AGE_S = -5.0
FRESH_MAX_AGE_S = 2700.0  # bramka B: max wiek danych z EMHASS (2 cykle continual_publish 1800 s)
# Tolerancja proweniencji: jak długo kontrakt może być starszy od ostatniej
# optymalizacji, zanim uznamy treść planu za nieaktualną. Pokrywa czas
# potrzebny na dostarczenie publikacji do HA (WebSocket) po zakończeniu
# optymalizacji.
PROVENANCE_SLACK_S = 300.0


# --------------------------------------------------------------------------
# Konwersje — odpowiedniki filtrów Jinja (float / int / is_number).
# --------------------------------------------------------------------------
def to_float(value: Any, default: Any = 0.0) -> Any:
    """Odpowiednik filtra `| float(default)`."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def is_number(value: Any) -> bool:
    """Odpowiednik testu `is_number`."""
    try:
        float(value)
    except (TypeError, ValueError):
        return False
    return True


def _int_code(raw: Any, default: int = -1) -> int:
    """Odpowiednik filtra `| int(-1)` (int() albo rzut przez float)."""
    try:
        return int(str(raw))
    except (TypeError, ValueError):
        try:
            return int(float(raw))
        except (TypeError, ValueError):
            return default


def _norm(raw: Any) -> Any:
    """Brak encji czytamy jak `states()` — 'unknown' (nigdy None)."""
    return "unknown" if raw is None else raw


# --------------------------------------------------------------------------
# Encje pojedyncze (plik 2).
# --------------------------------------------------------------------------
def hardware_mode_state(code_raw: Any) -> str:
    """Kod trybu EMS → nazwa ('Hoymiles EMS Hardware Mode')."""
    return MODE_CODE_MAP.get(_int_code(code_raw), "unknown")


def hardware_mode_available(
    mode_raw: Any, generation_raw: Any, supported_raw: Any
) -> bool:
    """Availability sensora trybu (plik 2): liczby + supported > 0,5."""
    return (
        is_number(mode_raw)
        and is_number(generation_raw)
        and to_float(supported_raw, 0.0) > 0.5
    )


def actual_load_power(l1: Any, l2: Any, l3: Any) -> int | None:
    """Suma dodatnich części faz ('Hoymiles Actual Load Power'); None = brak."""
    values: list[float] = []
    for raw in (l1, l2, l3):
        parsed = to_float(raw, None)
        if parsed is None:
            return None
        values.append(max(parsed, 0.0))
    return int(round(sum(values)))


def control_owner(balancing_on: bool, write_active_on: bool) -> tuple[str, str]:
    """(stan, owner_code) — 'Hoymiles EMS Control Owner' (plik 2)."""
    if balancing_on:
        return "Balansowanie", "balancing"
    if write_active_on:
        return "EMHASS", "emhass"
    return "Brak aktywnej automatyki", "manual"


def control_conflict(balancing_on: bool, write_active_on: bool) -> bool:
    """'Hoymiles EMS Control Conflict' — jednoczesny zapis obu automatyk."""
    return bool(balancing_on) and bool(write_active_on)


# Stany rekordu b2, w których cykl balansowania trwa (zatrzask własności EMS).
# Parytet z upstreamowym `input_boolean.hoymiles_battery_balancing_active`
# (1.5.7/1.5.8): własność obejmuje też hold, nie tylko czas działania skryptów.
BALANCING_CYCLE_STATES = frozenset(
    {
        "REQUESTED",
        "OWNER_ACQUIRED",
        "SNAPSHOT_VALID",
        "APPLYING",
        "OPERATIONAL",
        "SLOW",
        "HOLD_ARMING",
        "HOLDING",
        "ABORT_REQUESTED",
        "RESTORING",
        "RESTORED",
        "RESTORE_FAILED",
        "RECOVERY_REQUIRED",
    }
)


def balancing_cycle_active(active_on: bool, transaction_state: Any) -> bool:
    """Czy cykl balansowania trwa (własność EMS), łącznie z holdem.

    `active_on` to szablon aktywności skryptów; `transaction_state` to
    sparsowany rekord b2. Gdy sensor transakcji jest niedostępny, zostaje
    samo `active_on` (awaria YAML-a nie może zablokować mostu na zawsze).
    """
    if active_on:
        return True
    return str(transaction_state or "") in BALANCING_CYCLE_STATES


GRID_LOSS_VOLTAGE_THRESHOLD_V = 50.0


def grid_loss_state(
    grid_voltages: Sequence[Any],
    work_status: Any,
    dsp_faults: Any,
    *,
    voltage_threshold: float = GRID_LOSS_VOLTAGE_THRESHOLD_V,
) -> str | None:
    """Wykryj realny zanik sieci (wyspa) niezależnie od rejestru 4300.

    Zwraca marker: ``'island'`` (work status „Praca wyspowa"),
    ``'fault'`` (DSP safety fault „Zanik sieci") albo ``'voltage'`` (wszystkie
    fazy poniżej progu). ``None`` = brak sygnału zaniku.
    Precedencja: island > fault > voltage.
    """
    status = _norm(work_status)
    if status == "Praca wyspowa":
        return "island"
    faults = "" if dsp_faults is None else str(dsp_faults)
    if "Zanik sieci" in faults:
        return "fault"
    voltages = list(grid_voltages or [])
    if voltages and all(is_number(v) for v in voltages):
        if all(to_float(v, 9999.0) < voltage_threshold for v in voltages):
            return "voltage"
    return None


# --------------------------------------------------------------------------
# Plan EMHASS (plik 3) — wejścia, wynik, progi stopu.
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class DecisionSlot:
    """Bieżący slot planu EMHASS z `/api/v1/plan` w formacie kontraktu.

    Publikacja EMHASS zaczyna się od `ceil(now, krok)` — o :15/:45 pomija
    slot już trwający. API ma pełny plan od początku bieżącego slotu, więc
    decyzja mostu bierze ten slot, a nie pierwszy slot publikacji.
    """

    timestamp: str
    p_batt_w: float
    p_grid_w: float | None
    p_batt_seq: tuple[dict[str, Any], ...]
    soc_batt_seq: tuple[dict[str, Any], ...]
    p_grid_seq: tuple[dict[str, Any], ...] = ()


@dataclass(frozen=True)
class PlanInput:
    """Wejścia planu: surowe stany kontraktu + wiek + podłoga SOC + tryb + osie."""

    p_batt_raw: Any = None
    soc_batt_raw: Any = None
    p_grid_raw: Any = None
    optim_raw: Any = None
    age_max_s: float = AGE_MISSING_S
    floor_soc: float = DEFAULT_SOC_FLOOR
    soc_now_raw: Any = None
    hw_mode: Any = None
    grid_loss: Any = None  # marker zaniku sieci: 'island'/'fault'/'voltage' lub None
    p_batt_seq: Sequence[Any] = field(default_factory=list)
    soc_batt_seq: Sequence[Any] = field(default_factory=list)
    p_grid_seq: Sequence[Any] = field(default_factory=list)
    # Wiek treści planu względem ostatniej optymalizacji mostu (s).
    # Różny od `age_max_s`: ten mierzy *kiedy* opublikowano, ten — *z jakiego
    # przebiegu* pochodzi treść. EMHASS publikuje plan 30-min krokiem po
    # optymalizacji, więc świeży plan ma proweniencję ≈ wiek publikacji.
    plan_age_s: float = 0.0
    # Czy most zna moment ostatniej optymalizacji (bez tego sygnału brak).
    optim_known: bool = False
    # Moc znamionowa układu [kW] = moc jednego falownika * liczba maszyn.
    # Służy jako mianownik 100 % dla rejestru 4304/4306.
    system_power_kw: float = 10.0
    # BMS limits (parytet RCM Optimizer) — do capa mocy.
    max_charge_current_a: float | None = None
    max_discharge_current_a: float | None = None
    battery_voltage_v: float | None = None
    # Czy dane BMS są świeże (wiek <= BMS_DATA_MAX_AGE_S).
    bms_data_fresh: bool = False
    # Bieżący slot z /api/v1/plan (None → decyzja z publikacji).
    decision_slot: DecisionSlot | None = None


@dataclass(frozen=True)
class PlanResult:
    """Wynik planu: stan + komplet atrybutów sensora planu."""

    state: str
    detail: str
    emhass_fresh: bool
    emhass_age_s: int
    power_percent: float
    charge_stop_soc: float | None
    discharge_stop_soc: float | None
    soc_now: float
    p_batt_w: float
    p_grid_w: float
    plan_age_s: int = 0


def _is_seq(value: Any) -> bool:
    return isinstance(value, (list, tuple))


def _traj_ok(seq: Any, sseq: Any) -> bool:
    """Warunek ważności pary osi horyzontu (długość + pierwszy element)."""
    if not _is_seq(seq) or not _is_seq(sseq) or len(seq) == 0:
        return False
    if len(seq) != len(sseq):
        return False
    first_p, first_s = seq[0], sseq[0]
    if not isinstance(first_p, Mapping) or not isinstance(first_s, Mapping):
        return False
    return (
        first_p.get("p_batt_forecast") is not None
        and first_s.get("soc_batt_forecast") is not None
    )


def _stop_soc(
    seq: Any, sseq: Any, *, charge: bool, floor: float, pb: float | None
) -> float | None:
    """Próg stopu bieżącego epizodu (parytet atrybutów planu, plik 3).

    Ładowanie: koniec przebiegu pb < 0; fallback 100; clampa 10–100.
    Rozładowanie: koniec przebiegu pb > 0; fallback podłoga SOC; clampa
    podłoga–99. Poza epizodem odpowiedniego kierunku — None.
    Zły kształt horyzontu → progi bezpieczne (fallbacki), zgodnie z umową.
    """
    traj_ok = _traj_ok(seq, sseq)
    scan_k: int | None = None
    if traj_ok:
        for index in range(1, len(seq)):
            item = seq[index]
            if not isinstance(item, Mapping):
                traj_ok = False
                break
            value = to_float(item.get("p_batt_forecast"), 0.0)
            reached = value >= 0 if charge else value <= 0
            if reached:
                scan_k = index
                break

    soc_end: float | None = None
    if traj_ok:
        end_k = scan_k - 1 if scan_k is not None else len(seq) - 1
        if end_k >= 0 and len(sseq) > end_k:
            item = sseq[end_k]
            if isinstance(item, Mapping):
                soc_end = to_float(item.get("soc_batt_forecast"), None)

    if charge:
        if pb is None or pb >= 0:
            return None
        raw_stop = soc_end if soc_end is not None else CHARGE_STOP_FALLBACK
        return float(round(min(max(raw_stop, CHARGE_STOP_MIN), CHARGE_STOP_MAX)))
    if pb is None or pb <= 0:
        return None
    raw_stop = soc_end if soc_end is not None else floor
    return float(round(min(max(raw_stop, floor), DISCHARGE_STOP_MAX)))


def compute_plan(inp: PlanInput) -> PlanResult:
    """Plan EMHASS: stan + detail + komplet atrybutów (parytet pliku 3).

    Gdy jest bieżący slot z `/api/v1/plan` (`decision_slot`), to on wyznacza
    decyzję: moc, sieć i trajektorię stopu. Publikacja EMHASS pomija slot
    już trwający przy publikacjach o :15/:45, więc jej stan może wskazywać
    następny slot. Brak slotu API → dotychczasowa ścieżka z publikacji.
    """
    decision = inp.decision_slot
    p_raw = _norm(decision.p_batt_w if decision is not None else inp.p_batt_raw)
    s_raw = _norm(inp.soc_batt_raw)
    g_raw = _norm(
        decision.p_grid_w
        if decision is not None and decision.p_grid_w is not None
        else inp.p_grid_raw
    )
    o_raw = _norm(inp.optim_raw)
    soc_raw = _norm(inp.soc_now_raw)
    hw = _norm(inp.hw_mode)
    grid_loss = inp.grid_loss
    # Osie stopu: przy decyzji z API zaczynamy od bieżącego slotu, nie od
    # pierwszego slotu publikacji (który bywa już następnym slotem).
    p_seq = decision.p_batt_seq if decision is not None else inp.p_batt_seq
    s_seq = decision.soc_batt_seq if decision is not None else inp.soc_batt_seq

    missing = any(raw in INVALID_STATES for raw in (p_raw, s_raw, g_raw, o_raw))
    age_max = inp.age_max_s
    fresh = FRESH_MIN_AGE_S <= age_max <= FRESH_MAX_AGE_S
    # Prowieniencja treści: plan starszy niż ostatnia optymalizacja mostu.
    # Osobny sygnał od `fresh`: publikacja może być świeża (znacznik czasu
    # na nowo), a treść wciąż pochodzić ze starszego przebiegu.
    plan_age = inp.plan_age_s if inp.optim_known else 0.0
    plan_stale = inp.optim_known and plan_age > PROVENANCE_SLACK_S
    hw_invalid = hw in INVALID_STATES
    soc_invalid = soc_raw in INVALID_STATES
    optim_ok = o_raw in OPTIM_OK
    floor = inp.floor_soc

    pb = to_float(p_raw, 0.0)
    soc_now = to_float(soc_raw, 0.0)

    # --- BMS cap calculation (parytet RCM Optimizer) ---
    # Obliczamy limity BMS tylko gdy mamy dane i są świeże.
    bms_charge_limit_pp: float | None = None
    bms_discharge_limit_pp: float | None = None
    if inp.bms_data_fresh and inp.battery_voltage_v is not None and inp.battery_voltage_v > 0:
        v = inp.battery_voltage_v
        sys_p = inp.system_power_kw
        if inp.max_charge_current_a is not None and inp.max_charge_current_a > 0:
            bms_charge_kw = v * inp.max_charge_current_a / 1000.0
            bms_charge_limit_pp = min(100.0, bms_charge_kw / sys_p * 100.0)
        if inp.max_discharge_current_a is not None and inp.max_discharge_current_a > 0:
            bms_discharge_kw = v * inp.max_discharge_current_a / 1000.0 * DISCHARGE_EFFICIENCY_FACTOR
            bms_discharge_limit_pp = min(100.0, bms_discharge_kw / sys_p * 100.0)

    if (
        missing
        or not fresh
        or not optim_ok
        or hw_invalid
        or hw == "off_grid"
        or grid_loss
        or soc_invalid
    ):
        state = "standby"
    elif abs(pb) < IDLE_POWER_W or (soc_now <= floor and pb >= 0):
        state = "self_use"
    elif pb < 0:
        # grid_charge: wymagamy świeżych danych BMS (parytet RCM)
        if not inp.bms_data_fresh or bms_charge_limit_pp is None:
            state = "standby"
            detail = "bms_limit_stale"
        else:
            state = "grid_charge"
    elif to_float(g_raw, 0.0) >= 0.0:
        # p_batt > 0, ale plan nie przewiduje eksportu (p_grid >= 0):
        # bateria ma pokryć dom, a nie oddawać energię do sieci. Tryb
        # `self_use` realizuje dokładnie to — falownik zasila dom z
        # baterii i nie eksportuje. Wymuszony `grid_discharge` (tryb 5)
        # wypchnąłby do sieci każdą nadwyżkę ponad chwilowe obciążenie.
        state = "self_use"
    else:
        # grid_discharge: wymagamy świeżych danych BMS
        if not inp.bms_data_fresh or bms_discharge_limit_pp is None:
            state = "standby"
            detail = "bms_limit_stale"
        else:
            state = "grid_discharge"

    if missing:
        detail = "missing_inputs"
    elif not fresh:
        detail = f"stale_inputs:{int(round(age_max))}s"
    elif plan_stale:
        detail = f"plan_stale:{int(round(plan_age))}s"
    elif not optim_ok:
        detail = f"optim_status:{o_raw}"
    elif hw_invalid:
        detail = "mode_unknown"
    elif hw == "off_grid":
        detail = "off_grid"
    elif grid_loss:
        detail = f"grid_loss:{grid_loss}"
    elif soc_invalid:
        detail = "soc_missing"
    elif abs(pb) < IDLE_POWER_W:
        detail = "idle"
    elif soc_now <= floor and pb >= 0:
        detail = "soc_floor"
    elif pb < 0:
        # detail dla grid_charge: charge, ale jeśli BMS stale -> bms_limit_stale (ustawione wyżej)
        if state == "grid_charge":
            detail = "charge"
        elif state == "standby" and "bms_limit_stale" not in (detail or ""):
            detail = "bms_limit_stale"
    else:
        if state == "grid_discharge":
            detail = "discharge"
        elif state == "self_use":
            detail = "discharge_to_load"
        elif state == "standby" and "bms_limit_stale" not in (detail or ""):
            detail = "bms_limit_stale"

    pb_horizon = to_float(p_raw, None) if p_raw not in INVALID_STATES else None
    charge_stop = _stop_soc(
        p_seq, s_seq, charge=True, floor=floor, pb=pb_horizon
    )
    discharge_stop = _stop_soc(
        p_seq, s_seq, charge=False, floor=floor, pb=pb_horizon
    )

    # Oblicz power_percent z capem BMS
    raw_pp = abs(to_float(p_raw, 0.0)) / (inp.system_power_kw * 10.0)
    capped_pp = min(max(raw_pp, 0.0), 100.0)
    if state == "grid_charge" and bms_charge_limit_pp is not None:
        capped_pp = min(capped_pp, bms_charge_limit_pp)
    elif state == "grid_discharge" and bms_discharge_limit_pp is not None:
        capped_pp = min(capped_pp, bms_discharge_limit_pp)

    return PlanResult(
        state=state,
        detail=detail,
        emhass_fresh=fresh,
        emhass_age_s=int(round(age_max)),
        power_percent=float(round(capped_pp, 1)),
        charge_stop_soc=charge_stop,
        discharge_stop_soc=discharge_stop,
        soc_now=to_float(soc_raw, -1.0),
        p_batt_w=to_float(p_raw, 0.0),
        p_grid_w=to_float(g_raw, 0.0),
        plan_age_s=int(round(plan_age)),
    )


# --------------------------------------------------------------------------
# Trajektoria planu (nastepne bloki) — kontrakt kanoniczny aurora 1.5.8.
# --------------------------------------------------------------------------
# Tryb planu mostu -> (akcja, polityka) w formacie aurory. Para musi byc
# spojna z tabela akcji karty, inaczej trajektoria zostaje odrzucona jako
# niepoprawna. Znaczenia: rce = sprzedaz energii po cenie rynkowej RCE,
# tariff = ladowanie z sieci w oknie niskiej ceny.
PLAN_ACTION_BY_MODE: dict[str, tuple[str, str]] = {
    "grid_discharge": ("rce_export", "rce"),
    "grid_charge": ("tariff_battery_charge", "tariff"),
    "self_use": ("none", "none"),
    "standby": ("none", "none"),
}


def _parse_iso(value: Any) -> datetime | None:
    """ISO 8601 -> datetime (naive lub z przesunieniem); None gdy nieparsowalne."""
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def _slot_number(
    slot: Mapping[str, Any], primary: str, fallback: str
) -> Any:
    """Wartość slotu API: nowe klucze EMHASS + fallback na małe litery."""
    value = slot.get(primary)
    return value if value is not None else slot.get(fallback)


def decision_slot_from_api(
    slots: Sequence[Any], now: datetime
) -> DecisionSlot | None:
    """Wybierz slot `/api/v1/plan`, który obejmuje `now`.

    Zwraca `None`, gdy plan jest pusty, `now` leży poza horyzontem albo
    bieżący slot nie ma mocy baterii — wtedy most korzysta z publikacji.
    Sekwencje są przycięte do bieżącego slotu, żeby progi stopu liczyły
    się od teraz (a nie od początku horyzontu).
    """
    parsed: list[tuple[datetime, Mapping[str, Any]]] = []
    for raw in slots or []:
        if not isinstance(raw, Mapping):
            continue
        start = _parse_iso(raw.get("timestamp"))
        if start is None:
            continue
        if start.tzinfo is None and now.tzinfo is not None:
            start = start.replace(tzinfo=now.tzinfo)
        elif start.tzinfo is not None and now.tzinfo is None:
            now = now.replace(tzinfo=start.tzinfo)
        parsed.append((start, raw))
    if not parsed:
        return None
    parsed.sort(key=lambda item: item[0])

    step = timedelta(minutes=30)
    deltas = [
        later[0] - earlier[0]
        for earlier, later in zip(parsed, parsed[1:])
        if later[0] > earlier[0]
    ]
    if deltas:
        step = min(deltas)

    current_index: int | None = None
    for index, (start, _raw) in enumerate(parsed):
        if start <= now < start + step:
            current_index = index
            break
    if current_index is None:
        return None

    current = parsed[current_index][1]
    p_now = to_float(_slot_number(current, "P_batt", "p_batt"), None)
    if p_now is None:
        return None

    p_seq: list[dict[str, Any]] = []
    soc_seq: list[dict[str, Any]] = []
    g_seq: list[dict[str, Any]] = []
    for start, raw in parsed[current_index:]:
        power = to_float(_slot_number(raw, "P_batt", "p_batt"), None)
        if power is None:
            break
        soc = to_float(_slot_number(raw, "SOC_opt", "soc_opt"), None)
        grid = to_float(_slot_number(raw, "P_grid", "p_grid"), None)
        p_seq.append({"date": start.isoformat(), "p_batt_forecast": power})
        soc_seq.append(
            {
                "date": start.isoformat(),
                "soc_batt_forecast": (
                    soc * 100.0
                    if soc is not None and abs(soc) <= 1.5
                    else soc
                ),
            }
        )
        g_seq.append({"date": start.isoformat(), "p_grid_forecast": grid})
    return DecisionSlot(
        timestamp=parsed[current_index][0].isoformat(),
        p_batt_w=float(p_now),
        p_grid_w=to_float(_slot_number(current, "P_grid", "p_grid"), None),
        p_batt_seq=tuple(p_seq),
        soc_batt_seq=tuple(soc_seq),
        p_grid_seq=tuple(g_seq),
    )


def _soc_by_timestamp(seq: Sequence[Any]) -> dict[float, float]:
    """SOC z sekwencji EMHASS: {epoch: soc}.

    Klucz po czasie, nie po tekście daty — publikacja i `/api/v1/plan`
    używają różnych formatów (offset vs `Z`), a to te same sloty.
    """
    out: dict[float, float] = {}
    for raw in seq or []:
        if not isinstance(raw, Mapping):
            continue
        date = raw.get("date")
        soc = to_float(raw.get("soc_batt_forecast"), None)
        parsed = _parse_iso(date) if isinstance(date, str) else None
        if parsed is not None and soc is not None:
            out[parsed.timestamp()] = soc
    return out


def _soc_at(date: Any, soc_ts: Mapping[float, float]) -> float | None:
    """SOC dla znacznika slotu (None, gdy data nierozpoznana lub brak wpisu)."""
    parsed = _parse_iso(date) if isinstance(date, str) else None
    if parsed is None:
        return None
    return soc_ts.get(parsed.timestamp())


def _timeline_stop_soc(
    items: Sequence[tuple[str, float]],
    soc_ts: Mapping[float, float],
    index: int,
    floor: float,
) -> float | None:
    """Próg stopu epizodu zaczynającego się w `index`.

    Bierze SOC ostatniego slotu bieżącego przebiegu ładowania (moc < 0) lub
    rozładowania (moc > 0) — parytet `_stop_soc`, ale liczony per slot
    timeline, nie tylko dla bieżącej decyzji.
    """
    power = items[index][1]
    if power == 0:
        return None
    charge = power < 0
    end = index
    while end + 1 < len(items):
        nxt = items[end + 1][1]
        if (nxt < 0) if charge else (nxt > 0):
            end += 1
        else:
            break
    soc = _soc_at(items[end][0], soc_ts)
    if charge:
        raw = soc if soc is not None else CHARGE_STOP_FALLBACK
        return float(round(min(max(raw, CHARGE_STOP_MIN), CHARGE_STOP_MAX)))
    raw = soc if soc is not None else floor
    return float(round(min(max(raw, floor), DISCHARGE_STOP_MAX)))


def plan_timeline(inp: PlanInput) -> list[dict[str, Any]]:
    """Trajektoria planu EMHASS jako kolejne bloki kanoniczne.

    Zrodlo: sekwencja `battery_scheduled_power` z encji kontraktu EMHASS
    (`p_batt_forecast`) — lista krokow czasowych z mocą akumulatora.
    Krok dodatni = rozladanie do sieci (sprzedaz), ujemny = ladowanie z sieci,
    zerowy = zuzycie wlasne.
    """
    items: list[tuple[str, float]] = []
    for raw in inp.p_batt_seq or []:
        if not isinstance(raw, Mapping):
            continue
        date = raw.get("date")
        power = to_float(raw.get("p_batt_forecast"), None)
        if isinstance(date, str) and power is not None:
            items.append((date, power))
    if not items:
        return []
    soc_map = _soc_by_timestamp(inp.soc_batt_seq)
    # Mapa p_grid per slot (z publikacji sensor.p_grid_forecast albo z
    # /api/v1/plan). Służy do przetłumaczenia trybu EMHASS na tryb mostu
    # (wariant A): grid_discharge → self_use, gdy p_grid >= 0.
    p_grid_seq = inp.p_grid_seq
    if inp.decision_slot is not None and getattr(inp.decision_slot, "p_grid_seq", None):
        p_grid_seq = inp.decision_slot.p_grid_seq
    # Normalizujemy daty do UTC epoch, żeby dopasować sloty niezależnie od
    # tego, czy pochodzą z publikacji (offset +01:00) czy z /api/v1/plan (Z).
    grid_map: dict[float, float] = {}
    for raw in p_grid_seq or []:
        if not isinstance(raw, Mapping):
            continue
        date = raw.get("date")
        # Klucz z /api/v1/plan może być pod "timestamp" zamiast "date".
        if date is None:
            date = raw.get("timestamp")
        grid = to_float(raw.get("p_grid_forecast"), None)
        if grid is None:
            grid = to_float(raw.get("p_grid"), None)
        parsed = _parse_iso(date) if isinstance(date, str) else None
        if parsed is not None and grid is not None:
            grid_map[parsed.timestamp()] = grid
    # Fallback: jeśli nie ma dedykowanej sekwencji, użyj mapy z DecisionSlot
    # (p_grid_seq był tam zbudowany) — inp.p_grid_seq już ją zawiera.
    blocks: list[dict[str, Any]] = []
    for index, (date, power) in enumerate(items):
        start = _parse_iso(date)
        if start is None:
            continue
        if index + 1 < len(items):
            end = _parse_iso(items[index + 1][0])
        else:
            end = None
        if end is None or end <= start:
            end = start + timedelta(hours=1)
        if power > 0:
            mode = "grid_discharge"
        elif power < 0:
            mode = "grid_charge"
        else:
            mode = "self_use"
        # Tryb mostu (wariant A): grid_discharge tylko gdy p_grid < 0.
        start_dt = _parse_iso(date)
        grid_val = grid_map.get(start_dt.timestamp()) if start_dt is not None else None
        if power > 0 and (grid_val is None or grid_val >= 0.0):
            bridge_mode = "self_use"
        elif power > 0:
            bridge_mode = "grid_discharge"
        elif power < 0:
            bridge_mode = "grid_charge"
        else:
            bridge_mode = "self_use"
        action, policy = PLAN_ACTION_BY_MODE[mode]
        block: dict[str, Any] = {
            "starts_at": date,
            "ends_at": end.isoformat(),
            "selected_action": action,
            "selected_policy": policy,
            "mode": mode,
            "bridge_mode": bridge_mode,
            "power_w": round(power, 1),
        }
        soc = _soc_at(date, soc_map)
        if soc is not None:
            block["soc"] = round(soc, 1)
        stop_soc = _timeline_stop_soc(items, soc_map, index, inp.floor_soc)
        if stop_soc is not None:
            block["stop_soc"] = stop_soc
        if grid_val is not None:
            block["p_grid_w"] = round(grid_val, 1)
        blocks.append(block)
    return blocks


def _readback(value: float | None) -> float | None:
    """Readback z encji: None lub wartość ujemna = nieznany."""
    if value is None:
        return None
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed >= 0 else None


def _timeline_rearm(
    desired: str,
    soc: float | None,
    stop_rb: float | None,
    stop_target: float | None,
) -> bool:
    """Czy bateria doszła do zatrzasku, a plan chce więcej (wariant B)."""
    if soc is None or stop_rb is None or stop_target is None:
        return False
    if desired == "grid_charge":
        reached = soc >= stop_rb - STOP_REARM_TOL_PP
        wants_more = stop_target - stop_rb >= STOP_REARM_PP
    else:
        reached = soc <= stop_rb + STOP_REARM_TOL_PP
        wants_more = stop_rb - stop_target >= STOP_REARM_PP
    return reached and wants_more


def planned_write_blocks(
    inp: PlanInput,
    *,
    cadence_s: float,
    power_deadband_pp: float,
    horizon_h: float = 24.0,
    charge_pp_rb: float | None = None,
    discharge_pp_rb: float | None = None,
    charge_stop_rb: float | None = None,
    discharge_stop_rb: float | None = None,
) -> int:
    """Ile bloków EEPROM zapisze most w ciągu `horizon_h`, gdyby był uzbrojony.

    Symuluje transakcje na osi planu: tryb + moc + próg SOC. Każdy seter
    (moc, próg, tryb) to osobny zapis całego bloku 4300–4306, więc wynik jest
    liczbą bloków, nie transakcji. Próg SOC jest zatrzaskiwany przy wejściu
    w epizod (wariant B) — dryf celu w trakcie epizodu nie liczy się jako
    zapis; ponowny zapis tylko po dojściu SOC do zatrzasku, gdy plan chce
    więcej (`STOP_REARM_PP`). Bramka E jest modelowana przez `cadence_s`.

    `*_rb` to bieżące readbacki rejestrów 4304/4303 (moc w pp, próg w SOC);
    None lub wartość ujemna = nieznany. Bez readbacków symulacja zakłada
    pierwszy zapis przy wejściu w epizod.
    """
    hw_mode = _norm(inp.hw_mode)
    if hw_mode in INVALID_STATES or hw_mode == "off_grid":
        return 0
    blocks = plan_timeline(inp)
    if not blocks:
        return 0
    first_start = _parse_iso(blocks[0].get("starts_at"))
    if first_start is None:
        return 0
    cutoff = first_start.timestamp() + horizon_h * 3600.0

    state_mode = str(hw_mode)
    power_rb = {
        "grid_charge": _readback(charge_pp_rb),
        "grid_discharge": _readback(discharge_pp_rb),
    }
    stop_rb = {
        "grid_charge": _readback(charge_stop_rb),
        "grid_discharge": _readback(discharge_stop_rb),
    }
    total = 0
    last_write_ts: float | None = None
    rated_pp = inp.system_power_kw * 10.0
    # SOC wchodzący w slot: dla pierwszego slotu bieżący SOC, dla kolejnych
    # SOC końcowy poprzedniego slotu (seria EMHASS to wartości na koniec
    # interwału). Do re-arm używamy SOC końcowego bieżącego slotu.
    prev_soc = to_float(inp.soc_now_raw, None)
    if prev_soc is not None and prev_soc < 0:
        prev_soc = None

    for block in blocks:
        start = _parse_iso(block.get("starts_at"))
        if start is None:
            continue
        ts = start.timestamp()
        if ts >= cutoff:
            continue
        desired = str(block.get("bridge_mode") or "self_use")
        soc_enter = prev_soc
        soc_end = to_float(block.get("soc"), None)
        if soc_end is not None:
            prev_soc = soc_end
        stop_target = to_float(block.get("stop_soc"), None)
        if desired in EPISODE_MODES:
            gap = -1.0
            if soc_enter is not None and stop_target is not None:
                gap = (
                    stop_target - soc_enter
                    if desired == "grid_charge"
                    else soc_enter - stop_target
                )
            if gap < EPISODE_MIN_GAP_PP:
                desired = "self_use"

        if desired == "self_use":
            if state_mode == "self_use":
                continue
            count = 1
        else:
            power_target = (
                abs(to_float(block.get("power_w"), 0.0)) / rated_pp
                if rated_pp > 0
                else -1.0
            )
            current_power = power_rb[desired]
            power_write = (
                current_power is None
                or abs(power_target - current_power) >= power_deadband_pp
            )
            mode_write = desired != state_mode
            current_stop = stop_rb[desired]
            stop_write = (
                stop_target is not None
                and (
                    current_stop is None
                    or abs(stop_target - current_stop) >= STOP_WRITE_EPSILON_PP
                )
                and (
                    mode_write
                    or _timeline_rearm(
                        desired,
                        soc_end if soc_end is not None else soc_enter,
                        current_stop,
                        stop_target,
                    )
                )
            )
            count = int(power_write) + int(stop_write) + int(mode_write)
            if count == 0:
                continue

        if last_write_ts is not None and ts - last_write_ts < cadence_s:
            continue
        total += count
        last_write_ts = ts
        if desired == "self_use":
            state_mode = "self_use"
        else:
            if power_write:
                power_rb[desired] = power_target
            if stop_write:
                # Most zapisuje PEŁNY `plan.stop_target` (np. 98), nie
                # zatrzask+1 — po zapisie readback = cel, więc kolejne
                # re-army w tym samym planie nie występują. Re-army w
                # rzeczywistości biorą się z re-optymalizacji EMHASS
                # (zmiana stop_target między planami), których symulacja
                # jednego planu nie widzi.
                stop_rb[desired] = float(round(stop_target))
            if mode_write:
                state_mode = desired
    return total


def plan_attributes(result: PlanResult) -> dict[str, Any]:
    """Atrybuty sensora planu — kolejność i nazwy jak w pliku 3 (typ natywny).

    Kolejność kluczy jest **zgodna z aurorą 1.5.8** (parytet 1:1 z
    `reference/emhass_hm_bridge_emhass.yaml`) — nie wolno jej zmieniać.
    """
    return {
        "detail": result.detail,
        "emhass_fresh": result.emhass_fresh,
        # Wiek w pełnych minutach: surowe sekundy zmieniały się przy każdym
        # odczycie, więc encja planu zapisywała się kilka razy na sekundę.
        "emhass_age_s": _round_min(result.emhass_age_s),
        "power_percent": result.power_percent,
        "charge_stop_soc": result.charge_stop_soc,
        "discharge_stop_soc": result.discharge_stop_soc,
        "soc_now": result.soc_now,
        "p_batt_w": result.p_batt_w,
        "p_grid_w": result.p_grid_w,
    }


def _round_min(seconds: float) -> int:
    """Wiek w pełnych minutach — atrybut nie zmienia się co sekundę."""
    return int(max(0.0, seconds) // 60) * 60


def _minutes_label(seconds: float) -> str:
    """Wiek jako pełne minuty — powód degradacji nie zmienia się co sekundę."""
    return f"{int(max(0.0, seconds) // 60)}min"


def status_attributes(
    result: PlanResult, reasons: Sequence[str]
) -> dict[str, Any]:
    """Atrybuty encji statusu mostu (diagnostyka — poza kontraktem aurory).

    `plan_age_s` to wiek **treści** planu względem ostatniej optymalizacji
    mostu — sygnał, którego nie da się odczytać z samego czasu publikacji
    (publikacja odświeża wszystkie znaczniki naraz, nawet gdy treść jest
    stara).
    """
    return {
        "reasons": list(reasons),
        "contract_age_s": _round_min(result.emhass_age_s),
        "plan_age_s": _round_min(result.plan_age_s),
        "plan_state": result.state,
        "plan_detail": result.detail,
    }


# --------------------------------------------------------------------------
# Status diagnostyczny (decyzja nr 4 z E0) i cykl uzbrojenia.
# --------------------------------------------------------------------------
def status_reasons(inp: PlanInput, *, conflict_on: bool) -> list[str]:
    """Powody degradacji mostu (lista; pusta = 'ready')."""
    reasons: list[str] = []
    missing = any(
        _norm(raw) in INVALID_STATES
        for raw in (inp.p_batt_raw, inp.soc_batt_raw, inp.p_grid_raw, inp.optim_raw)
    )
    fresh = FRESH_MIN_AGE_S <= inp.age_max_s <= FRESH_MAX_AGE_S
    if missing:
        reasons.append("contract_missing")
    elif not fresh:
        reasons.append("contract_stale:" + _minutes_label(inp.age_max_s))
    else:
        # Treść planu starsza niż ostatnia optymalizacja mostu — publikacja
        # była świeża, ale plan pochodzi ze starszego przebiegu.
        if inp.optim_known and inp.plan_age_s > PROVENANCE_SLACK_S:
            reasons.append("plan_stale:" + _minutes_label(inp.plan_age_s))
        if _norm(inp.optim_raw) not in OPTIM_OK:
            reasons.append(f"optim_status:{_norm(inp.optim_raw)}")
    if _norm(inp.hw_mode) in INVALID_STATES:
        reasons.append("mode_unknown")
    elif _norm(inp.hw_mode) == "off_grid":
        reasons.append("off_grid")
    if inp.grid_loss:
        reasons.append(f"grid_loss:{inp.grid_loss}")
    if _norm(inp.soc_now_raw) in INVALID_STATES:
        reasons.append("soc_missing")
    if conflict_on:
        reasons.append("control_conflict")
    return reasons


def status_state(reasons: Sequence[str]) -> str:
    """Stan sensora statusu: 'ready' albo 'degraded:<powody>'."""
    return "ready" if not reasons else "degraded:" + ",".join(reasons)


def auto_arm_allowed(*, auto_arm_on: bool, conflict_on: bool, hw_mode: Any,
                    grid_loss: Any = None) -> bool:
    """Warunki auto-uzbrojenia +30 s (parytet automatyzacji: tryb != off_grid).

    Uwaga: nieznany tryb przechodzi — dokładnie jak `not is_state(..., 'off_grid')`
    w YAML; uzbrojenie i tak wymaga świeżych danych przy pierwszej transakcji.
    Realny zanik sieci (grid_loss) blokuje uzbrojenie — analogicznie do
    trybu ``off_grid``.
    """
    return (
        bool(auto_arm_on)
        and not conflict_on
        and _norm(hw_mode) != "off_grid"
        and not grid_loss
    )


# --------------------------------------------------------------------------
# Sensor odpowiedzi fizycznej — mapowanie zdarzenia weryfikatora (plik 2).
# --------------------------------------------------------------------------
_UNDEFINED = object()


def _event_attr(
    data: Mapping[str, Any], key: str, default: Any, *, boolean: bool = False
) -> Any:
    """Odpowiednik filtra `default(x, true)` / `default(x)` z Jinja."""
    value = data.get(key, _UNDEFINED)
    if value is _UNDEFINED:
        return default
    if boolean and not value:
        return default
    return value


def parse_physical_response(
    data: Mapping[str, Any] | None,
) -> tuple[str, dict[str, Any]]:
    """(stan, atrybuty) sensora 'Hoymiles Parallel Aggregate Physical Response'."""
    src: Mapping[str, Any] = data if isinstance(data, Mapping) else {}
    state = _event_attr(src, "result", "not_evaluable", boolean=True)
    attrs: dict[str, Any] = {
        "phase": _event_attr(src, "phase", "complete", boolean=True),
        "reason": _event_attr(src, "reason", "missing_event_data", boolean=True),
        "transaction_id": _event_attr(src, "transaction_id", "", boolean=True),
        "owner": _event_attr(src, "owner", "unknown", boolean=True),
        "transaction_started_epoch": _event_attr(
            src, "transaction_started_epoch", None
        ),
        "latched_esp_uptime_seconds": _event_attr(
            src, "latched_esp_uptime_seconds", None
        ),
        "pending_at": _event_attr(src, "pending_at", None),
        "evidence_scope": "aggregate_system_power",
        "configuration_acknowledgement_scope": "master_fc03",
        "individual_inverter_acknowledgement": "unavailable",
        "formula": "P_battery = P_grid + P_load - P_pv",
        "transition_grace_seconds": 20,
        "candidate_generations": 5,
        "required_stable_generations": 3,
        "detected_inverters": _event_attr(src, "detected_inverters", None),
        "latched_machine_type": _event_attr(src, "latched_machine_type", None),
        "topology_known": _event_attr(src, "topology_known", False),
        "requires_parallel_proof": _event_attr(src, "requires_parallel_proof", False),
        "authoritative_expected_power": _event_attr(
            src, "authoritative_expected_power", False
        ),
        "expected_power_kw": _event_attr(src, "expected_power_kw", None),
        "observed_median_power_kw": _event_attr(src, "observed_median_power_kw", None),
        "observed_spread_kw": _event_attr(src, "observed_spread_kw", None),
        "sampled_transition_peak_kw": _event_attr(
            src, "sampled_transition_peak_kw", None
        ),
        "sampled_transition_observed": _event_attr(
            src, "sampled_transition_observed", False
        ),
        "sampled_transition_scope": (
            "best_effort_post_master_ack_boundaries_and_complete_candidates"
        ),
        "verification_horizon_seconds": _event_attr(
            src, "verification_horizon_seconds", 135
        ),
        "stable_window_start": _event_attr(src, "stable_window_start", None),
        "tolerance_kw": _event_attr(src, "tolerance_kw", None),
        "sample_count": _event_attr(src, "sample_count", 0),
        "samples_kw": _event_attr(src, "samples_kw", [], boolean=True),
        "grid_samples_kw": _event_attr(src, "grid_samples_kw", [], boolean=True),
        "baseline_generation": _event_attr(src, "baseline_generation", None),
        "collection_baseline_generation": _event_attr(
            src, "collection_baseline_generation", None
        ),
        "final_generation": _event_attr(src, "final_generation", None),
        "completed_at": _event_attr(src, "completed_at", None),
    }
    return state, attrs
