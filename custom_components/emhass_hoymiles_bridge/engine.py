"""Czysta logika rdzenia EMS (E4) — bez importów Home Assistant.

Parytet 1:1 ze źródłem `reference/emhass_hm_bridge_emhass.yaml` (plik 3):

* `desired_mode` — epizod tylko gdy wykonalny (próg stopu odległy od SOC
  >= 5,0 pp); poza epizodem `self_use`; tryb sprzętowy nieznany lub
  `off_grid` → `none` (most stoi). Tryb epizodu jest **zatrzaskiwany**:
  trzymamy go, dopóki plan prosi o ten sam rodzaj epizodu — zbliżanie się
  baterii do progu SOC nie wyrzuca mostu z ładowania (charge → self_use →
  charge co kilkanaście minut). Decyzja o zatrzasku bierze znak `P_batt`
  (surowy intent), nie stan po wariancie A — inaczej rozładowanie do domu
  (`self_use`) trzymałoby `grid_charge` bez końca,
* deadbandy oceny: zmiana trybu — dowolna; moc >= 5,0 pp; próg SOC jest
  zatrzaskiwany przy wejściu w epizod (wariant B) — dryf progu w trakcie
  epizodu nie wywołuje transakcji, a ponowny zapis następuje tylko po
  dojściu baterii do zatrzasku, gdy plan chce więcej,
* bramki A–E: uzbrojenie/balansowanie/znacznik/tryb (A), świeżość kontraktu
  tylko dla epizodów (B), deadbandy (C), preflight 430x (D), kadencja
  >= 300 s od ostatniego zapisu (E) albo krótki backoff po nieudanej próbie
  (wariant A — próba bez zapisu nie zużywa EEPROM),
* zapisy parametrów (params-first): moc >= 0,1 pp, próg SOC >= 0,5 pp
  wyłącznie przy wejściu w epizod lub ponownym uzbrojeniu progu,
  wyłącznie gdy odpowiedni readback >= 0,
* potwierdzenie parametrów (mode-last): moc <= 0,5 pp, próg <= 1,0 pp
  (tylko gdy próg był zapisywany); wyjście w `self_use` nie wymaga
  zgodności parametrów,
* bezpiecznik G: budżet dobowy < 20 bloków EEPROM.

Moduł jest testowalny offline przez `tests/test_engine_logic.py`.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from .const import (
    BLOCKED_HW_MODES,
    BMS_DATA_MAX_AGE_S,
    DEFAULT_FUSE_CADENCE_S,
    EPISODE_MIN_GAP_PP,
    EPISODE_MODES,
    FUSE_DAILY_BUDGET,
    PARAM_POWER_EPSILON_PP,
    PARAM_STOP_EPSILON_PP,
    PARAMS_OK_POWER_TOL_PP,
    PARAMS_OK_STOP_TOL_PP,
    SERVICE_SET_EMS_FORCE_CHARGE_SOC,
    SERVICE_SET_EMS_FORCE_DISCHARGE_SOC,
    SERVICE_SET_EMS_MAXIMUM_CHARGE_POWER,
    SERVICE_SET_EMS_MAXIMUM_DISCHARGE_POWER,
    STOP_REARM_PP,
    STOP_REARM_TOL_PP,
    DEFAULT_POWER_DEADBAND_PP,
    SLOT_END_NO_POWER_WRITE_S,
)
from .plan import IDLE_POWER_W, to_float


def mode_blocked(hw_mode: str) -> bool:
    """Tryb sprzętowy nieznany lub `off_grid` — most stoi (plik 3)."""
    return hw_mode in BLOCKED_HW_MODES or hw_mode == "off_grid"


@dataclass(frozen=True)
class TransactionView:
    """Wejścia oceny transakcji — świeże odczyty zebrane z huba."""

    plan_state: str
    plan_fresh: bool
    plan_power_pp: float
    plan_charge_stop: float
    plan_discharge_stop: float
    plan_soc_now: float
    hw_mode: str
    armed: bool
    balancing: bool
    write_active: bool
    charge_pp_rb: float
    discharge_pp_rb: float
    charge_stop_rb: float
    discharge_stop_rb: float
    power_deadband_pp: float = DEFAULT_POWER_DEADBAND_PP
    fuse_cadence_s: float = DEFAULT_FUSE_CADENCE_S
    bms_data_fresh: bool = True
    plan_p_batt_w: float = 0.0
    floor_soc: float = 0.0
    soc_guard_active: bool = False
    slot_remaining_s: float | None = None
    price_guard_block: str | None = None
    price_guard_reason: str | None = None
    offgrid_emergency: bool = False
    import_guard_active: bool = False

    @property
    def blocked(self) -> bool:
        """Tryb nieznany / `off_grid` — bramka A + `desired_mode == 'none'`."""
        return mode_blocked(self.hw_mode)


@dataclass(frozen=True)
class ModeLatch:
    """Zatrzask epizodu — tryb ładowania/rozładowania trzymany do zmiany.

    `mode` = tryb epizodu (`grid_charge` / `grid_discharge`), `stop` = próg
    zapisany przy wejściu do epizodu. Pusty zatrzask (`mode=""`) oznacza:
    most nie jest w epizodzie.
    """

    mode: str = ""
    stop: float = -1.0


def _raw_episode_kind(p_batt_w: float) -> str | None:
    """Surowy intent planu z znaku mocy baterii (przed wariantem A).

    Wariant A tłumaczy rozładowanie do domu na `self_use`, więc stan
    `plan_state` nie odróżnia „bateria do domu" od „bezczynności". Zatrzask
    epizodu potrzebuje surowego intentu: znak `P_batt` mówi, czy plan prosi
    o ładowanie, o rozładowanie, czy milczy.
    """
    if p_batt_w > IDLE_POWER_W:
        return "grid_discharge"
    if p_batt_w < -IDLE_POWER_W:
        return "grid_charge"
    return None


def resolve_mode(
    view: TransactionView, latch: ModeLatch | None = None
) -> tuple[str, ModeLatch]:
    """Tryb docelowy + nowy zatrzask epizodu (wariant B dla trybu).

    Zatrzask: tryb epizodu utrzymywany jest tak długo, jak plan prosi o ten
    sam rodzaj epizodu (albo nie prosi o żaden). Dzięki temu:

    * próg wykonalności (5 pp) ocenia **wejście** do epizodu, a nie każdą
      ocenę — bateria dochodząca do progu nie wyrzuca mostu z epizodu
      (wcześniej tryb skakał charge → self_use → charge co ~10 min),
    * chwilowa zmiana bieżącego slotu planu (plan milczy o epizodzie) nie
      przerywa trwającego epizodu.

    Wyjście z epizodu: plan prosi o **inny** rodzaj epizodu (ładowanie ↔
    rozładowanie) albo tryb sprzętowy jest zablokowany.

    Decyzja o zatrzasku opiera się na **surowym** signale planu (znak
    `P_batt`), nie na stanie po wariancie A. Wariant A tłumaczy rozładowanie
    do domu na `self_use`, więc stan `plan_state` nie odróżniał „bateria do
    domu" od „bezczynności" i zatrzask trzymał `grid_charge` bez końca
    (2026-11-13).
    """
    if view.blocked:
        return "none", ModeLatch()
    kind = view.plan_state if view.plan_state in EPISODE_MODES else None
    # Price guard: odrzuca wejście ORAZ trwanie epizodu, którego dotyczy.
    blocked = view.price_guard_block
    if blocked and (
        blocked == kind or (latch is not None and blocked == latch.mode)
    ):
        return "self_use", ModeLatch()
    raw_kind = _raw_episode_kind(view.plan_p_batt_w)
    if latch is not None and latch.mode:
        if raw_kind is None or raw_kind == latch.mode:
            # Plan milczy o epizodzie albo prosi o ten sam — trzymamy tryb.
            return latch.mode, latch
        # Inny rodzaj epizodu: bieżący się kończy, oceniamy wejście.
    if kind is None:
        return "self_use", ModeLatch()
    if view.plan_soc_now < 0:
        return "self_use", ModeLatch()
    if kind == "grid_charge":
        gap = view.plan_charge_stop - view.plan_soc_now
        stop = view.plan_charge_stop
    else:
        gap = view.plan_soc_now - view.plan_discharge_stop
        stop = view.plan_discharge_stop
    if gap < EPISODE_MIN_GAP_PP:
        return "self_use", ModeLatch()
    return kind, ModeLatch(mode=kind, stop=stop)


def desired_mode(
    view: TransactionView, latch: ModeLatch | None = None
) -> str:
    """Tryb docelowy transakcji (parytet skryptu `apply_plan`).

    Epizod (`grid_charge`/`grid_discharge`) wyłącznie gdy wykonalny: SOC
    znany (>= 0) i próg stopu odległy o >= 5,0 pp — albo gdy trwa już
    epizod danego rodzaju (zatrzask). Poza epizodem `self_use`; tryb
    nieznany/`off_grid` → `none`.
    """
    return resolve_mode(view, latch)[0]


@dataclass(frozen=True)
class TransactionPlan:
    """Wynik oceny: tryb docelowy + deadbandy + wskazania readbacków."""

    desired_mode: str
    mode_change: bool
    power_change: bool
    stop_change: bool
    needs_write: bool
    power_rb: float
    stop_rb: float
    stop_target: float
    latch: ModeLatch = ModeLatch()
    blocked_by: str | None = None


def _stop_rearm(
    desired: str, soc_now: float, stop_rb: float, stop_target: float
) -> bool:
    """Czy bateria doszła do zatrzasku, a plan chce więcej (wariant B).

    Ładowanie: SOC >= zatrzask - tolerancja i cel wyżej o >= STOP_REARM_PP.
    Rozładowanie: SOC <= zatrzask + tolerancja i cel niżej o >= STOP_REARM_PP.
    """
    if soc_now < 0:
        return False
    if desired == "grid_charge":
        reached = soc_now >= stop_rb - STOP_REARM_TOL_PP
        wants_more = stop_target - stop_rb >= STOP_REARM_PP
    else:
        reached = soc_now <= stop_rb + STOP_REARM_TOL_PP
        wants_more = stop_rb - stop_target >= STOP_REARM_PP
    return reached and wants_more


def evaluate(
    view: TransactionView, latch: ModeLatch | None = None
) -> TransactionPlan:
    """Ocena deadbandów (parytet zmiennych skryptu `apply_plan`)."""
    desired, new_latch = resolve_mode(view, latch)
    # Pod koniec slotu zmiana mocy nie ma sensu: za chwilę zmieni się tryb
    # albo slot się zakończy. Pomijamy ją też po to, żeby nie przesuwać kotwicy
    # kadencji tuż przed przejściem (e:cadence blokowało self-use o 8 minut).
    near_slot_end = (
        view.slot_remaining_s is not None
        and 0.0 < view.slot_remaining_s < SLOT_END_NO_POWER_WRITE_S
    )
    # Opcja B: przy <300 s do końca slotu nie wchodzimy w nowy epizod z
    # trybu nie-epizodowego (self_use). Zatrzask trwającego epizodu i wyjście
    # z niego pozostają nienaruszone (decyzja z 12.11).
    blocked_by: str | None = None
    if (
        near_slot_end
        and desired in EPISODE_MODES
        and desired != view.hw_mode
        and view.hw_mode not in EPISODE_MODES
    ):
        blocked_by = "near_slot_end"
        desired = "self_use"
        new_latch = ModeLatch()
    power_rb = -1.0
    stop_rb = -1.0
    stop_target = -1.0
    if desired == "grid_charge":
        power_rb = view.charge_pp_rb
        stop_rb = view.charge_stop_rb
        stop_target = view.plan_charge_stop
    elif desired == "grid_discharge":
        power_rb = view.discharge_pp_rb
        stop_rb = view.discharge_stop_rb
        stop_target = view.plan_discharge_stop
    mode_change = desired != "none" and desired != view.hw_mode
    power_change = (
        desired in EPISODE_MODES
        and power_rb >= 0
        and abs(view.plan_power_pp - power_rb) >= view.power_deadband_pp
        and not near_slot_end
    )
    # Wariant B: próg SOC jest zatrzaskiwany przy wejściu w epizod. Dryf
    # progu w trakcie epizodu nie jest powodem transakcji. Ponowny zapis
    # tylko wtedy, gdy bateria dojdzie do zatrzasku, a plan chce więcej.
    stop_change = (
        desired in EPISODE_MODES
        and stop_rb >= 0
        and stop_target >= 0
        and abs(stop_target - stop_rb) >= PARAM_STOP_EPSILON_PP
        and (
            mode_change
            or _stop_rearm(desired, view.plan_soc_now, stop_rb, stop_target)
        )
    )
    return TransactionPlan(
        desired_mode=desired,
        mode_change=mode_change,
        power_change=power_change,
        stop_change=stop_change,
        needs_write=mode_change or power_change or stop_change,
        power_rb=power_rb,
        stop_rb=stop_rb,
        stop_target=stop_target,
        latch=new_latch,
        blocked_by=blocked_by,
    )


def gate_reasons(
    view: TransactionView,
    plan: TransactionPlan,
    *,
    preflight: list[str],
    last_write_epoch: float,
    now_epoch: float,
    retry_after_epoch: float = 0.0,
) -> list[str]:
    """Powody wstrzymania transakcji — bramki A–F (pusta lista = otwarte).

    Kody: `a:` uzbrojenie/balansowanie/znacznik/tryb, `b:` świeżość
    kontraktu (epizody), `c:` deadbandy, `d:` preflight 430x, `e:` kadencja
    (`e:cadence` od ostatniego zapisu albo `e:retry_backoff` po nieudanej
    próbie), `f:` świeżość danych BMS (epizody), `i:` zabezpieczenie SOC.
    """
    reasons: list[str] = []
    if (
        view.price_guard_block
        and view.price_guard_block in EPISODE_MODES
        and view.price_guard_block == plan.desired_mode
    ):
        reasons.append(
            f"j:price_guard:{view.price_guard_reason or view.price_guard_block}"
        )
    if not view.armed:
        reasons.append("a:not_armed")
    if view.balancing:
        reasons.append("a:balancing_active")
    if view.offgrid_emergency:
        reasons.append("a:offgrid_emergency")
    if view.import_guard_active:
        reasons.append("k:import_guard")
    if view.write_active:
        reasons.append("a:write_active")
    if view.blocked:
        reasons.append(f"a:hw_mode:{view.hw_mode or 'empty'}")
    if not view.plan_fresh and plan.desired_mode != "self_use":
        reasons.append("b:contract_stale")
    # Bramka F: dane BMS muszą być świeże dla epizodów (parytet RCM).
    if not view.bms_data_fresh and plan.desired_mode in EPISODE_MODES:
        reasons.append("f:bms_data_stale")
    if not plan.needs_write and not plan.blocked_by:
        reasons.append("c:no_change")
    if plan.blocked_by:
        reasons.append(f"c:{plan.blocked_by}")
    if view.soc_guard_active:
        from . import soc_guard as soc_guard_logic

        if not soc_guard_logic.write_allowed(
            desired_mode=plan.desired_mode,
            hw_mode=view.hw_mode,
            guard_active=True,
        ):
            reasons.append(
                f"i:soc_below_floor:{view.plan_soc_now:.1f}/{view.floor_soc:.1f}"
            )
    reasons.extend(f"d:{reason}" for reason in preflight)
    if retry_after_epoch > 0:
        # Wariant A: po nieudanej próbie obowiązuje krótki backoff zamiast
        # pełnej kadencji — próba bez zapisu nie zużywa EEPROM.
        if now_epoch < retry_after_epoch:
            reasons.append("e:retry_backoff")
    elif last_write_epoch > 0 and (now_epoch - last_write_epoch) < view.fuse_cadence_s:
        reasons.append("e:cadence")
    return reasons


def fuse_reasons(
    writes_today: int, budget: int = FUSE_DAILY_BUDGET, *, planned: int = 1
) -> list[str]:
    """Bezpiecznik G — dobowy budżet bloków EEPROM (domyślnie 20).

    `planned` to liczba bloków, które bieżąca transakcja zapisze. Dzięki
    temu budżet nie jest przekraczany o całą transakcję.
    """
    planned = max(1, planned)
    if writes_today + planned > budget:
        if planned == 1:
            return [f"daily_budget:{writes_today}/{budget}"]
        return [f"daily_budget:{writes_today}+{planned}/{budget}"]
    return []


@dataclass(frozen=True)
class ParamWrite:
    """Pojedynczy zapis parametru (params-first)."""

    service: str
    value: float


def param_writes(view: TransactionView, plan: TransactionPlan) -> list[ParamWrite]:
    """Zapisy parametrów przed trybem (parytet czterech gałęzi skryptu).

    Progi zapisu: moc >= 0,1 pp, próg SOC >= 0,5 pp; wyłącznie gdy
    odpowiedni readback >= 0. Wartość progu SOC zapisywana po `round(0)`
    (semantyka Jinja/Python — zaokrąglanie bankierskie).
    """
    writes: list[ParamWrite] = []
    power = to_float(view.plan_power_pp, 0.0)
    # Domknięcie guardu z `evaluate()`: przy <300 s do końca slotu nie
    # zapisujemy mocy — za chwilę przyjdzie nowy slot i nadpisze ją. Próg SOC
    # zapisujemy dalej (podlega innej semantyce niż moc).
    near_slot_end = (
        view.slot_remaining_s is not None
        and 0.0 < view.slot_remaining_s < SLOT_END_NO_POWER_WRITE_S
    )
    if plan.desired_mode == "grid_charge":
        if (
            not near_slot_end
            and view.charge_pp_rb >= 0
            and abs(power - view.charge_pp_rb) >= PARAM_POWER_EPSILON_PP
        ):
            writes.append(
                ParamWrite(SERVICE_SET_EMS_MAXIMUM_CHARGE_POWER, power)
            )
        stop = to_float(view.plan_charge_stop, -1.0)
        if (
            plan.stop_change
            and view.charge_stop_rb >= 0
            and abs(stop - view.charge_stop_rb) >= PARAM_STOP_EPSILON_PP
        ):
            writes.append(
                ParamWrite(
                    SERVICE_SET_EMS_FORCE_CHARGE_SOC, float(round(stop))
                )
            )
    elif plan.desired_mode == "grid_discharge":
        if (
            not near_slot_end
            and view.discharge_pp_rb >= 0
            and abs(power - view.discharge_pp_rb) >= PARAM_POWER_EPSILON_PP
        ):
            writes.append(
                ParamWrite(SERVICE_SET_EMS_MAXIMUM_DISCHARGE_POWER, power)
            )
        stop = to_float(view.plan_discharge_stop, -1.0)
        if (
            plan.stop_change
            and view.discharge_stop_rb >= 0
            and abs(stop - view.discharge_stop_rb) >= PARAM_STOP_EPSILON_PP
        ):
            writes.append(
                ParamWrite(
                    SERVICE_SET_EMS_FORCE_DISCHARGE_SOC, float(round(stop))
                )
            )
    return writes


def params_ok_reasons(
    desired: str,
    power_want: float,
    stop_want: float,
    power_rb_now: float | None,
    stop_rb_now: float | None,
    *,
    check_stop: bool = True,
) -> list[str]:
    """Potwierdzenie parametrów po zapisach (mode-last).

    `self_use` nie wymaga zgodności parametrów; epizody: moc ±0,5 pp,
    próg SOC ±1,0 pp — ale tylko gdy próg był w tej transakcji zapisywany
    (`check_stop=False` przy samej zmianie mocy, bo zatrzask może się
    różnić od bieżącego celu planu). `*_rb_now` to świeże odczyty PO
    setterach (brak readbacku = -999 → powód braku zgodności).
    """
    if desired == "self_use":
        return []
    reasons: list[str] = []
    pp = to_float(power_rb_now, -999.0)
    st = to_float(stop_rb_now, -999.0)
    if abs(pp - to_float(power_want, 0.0)) > PARAMS_OK_POWER_TOL_PP:
        reasons.append(f"power:{pp}")
    if (
        check_stop
        and abs(st - to_float(stop_want, -1.0)) > PARAMS_OK_STOP_TOL_PP
    ):
        reasons.append(f"stop:{st}")
    return reasons


def confirmed_writes(
    writes: Sequence[Mapping[str, Any]],
    mode_outcome: Mapping[str, Any] | None,
) -> int:
    """Liczba potwierdzonych bloków EEPROM (każdy seter = jeden blok).

    Parametr (moc lub próg SOC) i tryb to osobne wywołania seterów, a każdy
    z nich zapisuje cały blok 4300–4306. Licznik budżetu musi to odzwierciedlać.
    """
    count = sum(1 for item in writes if item.get("outcome") == "ok")
    if mode_outcome is not None and mode_outcome.get("outcome") == "ok":
        count += 1
    return count
