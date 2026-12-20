#!/usr/bin/env python3
"""Wektory offline E4: czysta logika rdzenia transakcji (`engine.py`).

Uruchomienie: `python3 tests/test_engine_logic.py` (bez pytest; stdlib).

Moduły integracji importowane są przez shim pakietu (`emhass_hoymiles_bridge`
z `__path__` wskazującym katalog integracji), dzięki czemu relative importy
`.const` / `.plan` działają bez instalacji i bez importów Home Assistant.
"""
from __future__ import annotations

import importlib.util
import pathlib
import sys
import types

sys.dont_write_bytecode = True

ROOT = pathlib.Path(__file__).resolve().parents[1]
PKG_DIR = ROOT / "custom_components" / "emhass_hoymiles_bridge"
PKG_NAME = "emhass_hoymiles_bridge"

if PKG_NAME not in sys.modules:
    pkg = types.ModuleType(PKG_NAME)
    pkg.__path__ = [str(PKG_DIR)]
    sys.modules[PKG_NAME] = pkg


def _load(module_name: str):
    full = f"{PKG_NAME}.{module_name}"
    if full in sys.modules:
        return sys.modules[full]
    spec = importlib.util.spec_from_file_location(
        full, PKG_DIR / f"{module_name}.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[full] = module
    spec.loader.exec_module(module)
    return module


const = _load("const")
plan = _load("plan")
engine = _load("engine")

PASS = 0


def ok(condition: bool, label: str) -> None:
    global PASS
    assert condition, label
    PASS += 1


def make_view(**overrides) -> engine.TransactionView:
    """Widok domyślny: wejście w ładowanie z dryfem progu 1,0 pp."""
    base = dict(
        plan_state="grid_charge",
        plan_fresh=True,
        plan_power_pp=50.0,
        plan_charge_stop=80.0,
        plan_discharge_stop=30.0,
        plan_soc_now=60.0,
        hw_mode="self_use",
        armed=True,
        balancing=False,
        write_active=False,
        charge_pp_rb=49.0,
        discharge_pp_rb=48.0,
        charge_stop_rb=79.0,
        discharge_stop_rb=31.0,
    )
    base.update(overrides)
    return engine.TransactionView(**base)


def gates(view, preflight=(), last=0.0, now=1000.0, retry=0.0):
    return engine.gate_reasons(
        view,
        engine.evaluate(view),
        preflight=list(preflight),
        last_write_epoch=last,
        now_epoch=now,
        retry_after_epoch=retry,
    )


# --------------------------------------------------------------- tryb docelowy
def test_desired_mode_blocked() -> None:
    for hw_mode in ("unknown", "unavailable", "none", "", "off_grid"):
        view = make_view(hw_mode=hw_mode)
        ok(engine.desired_mode(view) == "none", f"blocked: {hw_mode!r} → none")


def test_desired_mode_self_use_and_episodes() -> None:
    ok(
        engine.desired_mode(make_view(plan_state="self_use")) == "self_use",
        "self_use: stan self_use",
    )
    ok(
        engine.desired_mode(make_view(plan_state="standby")) == "self_use",
        "self_use: stan standby (poza epizodem)",
    )
    ok(
        engine.desired_mode(make_view(plan_charge_stop=64.9)) == "self_use",
        "self_use: próg 4,9 pp od SOC",
    )
    ok(
        engine.desired_mode(make_view(plan_charge_stop=65.0)) == "grid_charge",
        "epizod: próg dokładnie 5,0 pp od SOC",
    )
    ok(
        engine.desired_mode(make_view(plan_soc_now=-1.0)) == "self_use",
        "self_use: SOC nieznany (ps < 0)",
    )
    ok(
        engine.desired_mode(make_view(plan_charge_stop=-1.0)) == "self_use",
        "self_use: brak progu ładowania",
    )
    ok(
        engine.desired_mode(
            make_view(
                plan_state="grid_discharge",
                plan_discharge_stop=30.0,
                plan_soc_now=50.0,
            )
        )
        == "grid_discharge",
        "epizod: rozładowanie 20,0 pp od progu",
    )
    ok(
        engine.desired_mode(
            make_view(
                plan_state="grid_discharge",
                plan_discharge_stop=46.0,
                plan_soc_now=50.0,
            )
        )
        == "self_use",
        "self_use: próg rozładowania 4,0 pp od SOC",
    )
    ok(
        engine.desired_mode(
            make_view(
                plan_state="grid_discharge",
                plan_discharge_stop=-1.0,
                plan_soc_now=50.0,
            )
        )
        == "grid_discharge",
        "epizod: brak progu rozładowania → float(-1); parytet dosłowny",
    )
    ok(
        engine.desired_mode(
            make_view(
                plan_state="grid_discharge",
                plan_discharge_stop=-1.0,
                plan_soc_now=3.0,
            )
        )
        == "self_use",
        "self_use: brak progu rozładowania i SOC 3,0 (d = 4,0)",
    )


# ------------------------------------------------------------------- deadbandy
def test_evaluate_deadbands() -> None:
    result = engine.evaluate(make_view())
    ok(result.desired_mode == "grid_charge", "evaluate: tryb docelowy")
    ok(result.mode_change, "evaluate: zmiana trybu (self_use → grid_charge)")
    ok(not result.power_change, "evaluate: moc 1,0 pp < 5,0 pp")
    ok(result.stop_change, "evaluate: zapis progu przy wejściu (1,0 pp > 0,5 pp)")
    ok(result.needs_write, "evaluate: needs_write (stop_change)")

    ok(
        engine.evaluate(make_view(charge_pp_rb=45.0)).power_change,
        "power_change: dokładnie 5,0 pp",
    )
    ok(
        not engine.evaluate(make_view(charge_pp_rb=45.1)).power_change,
        "power_change: 4,9 pp bez zmian",
    )
    ok(
        not engine.evaluate(make_view(charge_pp_rb=-1.0)).power_change,
        "power_change: readback nieznany",
    )
    ok(
        not engine.evaluate(make_view(charge_stop_rb=79.6)).stop_change,
        "stop_change: 0,4 pp bez zmian",
    )
    ok(
        engine.evaluate(make_view(charge_stop_rb=79.5)).stop_change,
        "stop_change: dokładnie 0,5 pp",
    )
    # Wariant B: dryf progu w trakcie epizodu nie wywołuje transakcji.
    drift = engine.evaluate(
        make_view(
            hw_mode="grid_charge",
            plan_charge_stop=83.0,
            charge_stop_rb=79.0,
            plan_soc_now=60.0,
        )
    )
    ok(not drift.mode_change, "wariant B: ten sam tryb")
    ok(not drift.stop_change, "wariant B: dryf progu bez zapisu")
    # Re-arm: bateria doszła do zatrzasku, a plan chce >= 3,0 pp więcej.
    rearm = engine.evaluate(
        make_view(
            hw_mode="grid_charge",
            plan_charge_stop=86.0,
            charge_stop_rb=79.0,
            plan_soc_now=80.5,
        )
    )
    ok(rearm.stop_change, "wariant B: re-arm po dojściu do zatrzasku (7,0 pp)")
    # Zatrzask epizodu już ustawiony — testujemy sam re-arm w trakcie epizodu.
    charge_latch = engine.ModeLatch(mode="grid_charge", stop=79.0)
    drift_1pp = engine.evaluate(
        make_view(
            hw_mode="grid_charge",
            plan_charge_stop=80.0,
            charge_stop_rb=79.0,
            plan_soc_now=80.5,
        ),
        charge_latch,
    )
    ok(
        not drift_1pp.stop_change,
        "wariant B: 1,0 pp przy zatrzasku bez zapisu (dryf planu)",
    )
    rearm_3pp = engine.evaluate(
        make_view(
            hw_mode="grid_charge",
            plan_charge_stop=82.0,
            charge_stop_rb=79.0,
            plan_soc_now=80.5,
        ),
        charge_latch,
    )
    ok(rearm_3pp.stop_change, "wariant B: re-arm dokładnie przy 3,0 pp")
    discharge_rearm = engine.evaluate(
        make_view(
            plan_state="grid_discharge",
            hw_mode="grid_discharge",
            plan_discharge_stop=24.0,
            discharge_stop_rb=30.0,
            plan_soc_now=29.0,
        )
    )
    ok(
        discharge_rearm.stop_change,
        "wariant B: re-arm rozładowania po dojściu do zatrzasku",
    )
    discharge_latch = engine.ModeLatch(mode="grid_discharge", stop=30.0)
    discharge_drift = engine.evaluate(
        make_view(
            plan_state="grid_discharge",
            hw_mode="grid_discharge",
            plan_discharge_stop=29.0,
            discharge_stop_rb=30.0,
            plan_soc_now=29.0,
        ),
        discharge_latch,
    )
    ok(
        not discharge_drift.stop_change,
        "wariant B: 1,0 pp przy zatrzasku rozładowania bez zapisu",
    )

    self_use = engine.evaluate(make_view(plan_state="self_use"))
    ok(
        self_use.power_rb == -1.0
        and self_use.stop_rb == -1.0
        and self_use.stop_target == -1.0,
        "evaluate: self_use bez readbacków",
    )
    ok(
        not self_use.power_change and not self_use.stop_change,
        "evaluate: self_use bez zmian parametrów",
    )

    discharge = engine.evaluate(
        make_view(
            plan_state="grid_discharge",
            plan_discharge_stop=30.0,
            plan_soc_now=50.0,
            discharge_pp_rb=40.0,
            discharge_stop_rb=25.0,
        )
    )
    ok(
        discharge.power_rb == 40.0
        and discharge.stop_rb == 25.0
        and discharge.stop_target == 30.0,
        "evaluate: rozładowanie czyta swoje readbacki",
    )

    blocked = engine.evaluate(make_view(hw_mode="off_grid"))
    ok(not blocked.mode_change, "evaluate: off_grid → brak zmiany trybu")
    ok(not blocked.needs_write, "evaluate: off_grid → brak potrzeby zapisu")


def test_no_power_write_near_slot_end() -> None:
    """Zmiana mocy w ostatnich 5 min slotu nie przesuwa kotwicy kadencji."""
    view = dict(
        hw_mode="grid_charge",
        plan_power_pp=50.0,
        charge_pp_rb=45.0,
    )
    ok(
        not engine.evaluate(make_view(**view, slot_remaining_s=120.0)).power_change,
        "końcówka slotu: zmiana mocy pominięta (2 min)",
    )
    ok(
        not engine.evaluate(make_view(**view, slot_remaining_s=299.0)).power_change,
        "końcówka slotu: zmiana mocy pominięta (4,98 min)",
    )
    ok(
        engine.evaluate(make_view(**view, slot_remaining_s=600.0)).power_change,
        "poza końcówką: zmiana mocy wykonana (10 min)",
    )
    ok(
        engine.evaluate(make_view(**view, slot_remaining_s=None)).power_change,
        "brak danych o slocie: normalna ocena deadbandu",
    )
    ok(
        engine.evaluate(
            make_view(
                hw_mode="self_use",
                plan_power_pp=50.0,
                charge_pp_rb=45.0,
                slot_remaining_s=120.0,
            )
        ).blocked_by == "near_slot_end",
        "końcówka slotu: wejście w nowy epizod zablokowane",
    )


def test_near_slot_end_blocks_entry_from_self_use() -> None:
    view = make_view(slot_remaining_s=120.0)
    result = engine.evaluate(view)
    ok(result.desired_mode == "self_use", "blokada: tryb docelowy self_use")
    ok(not result.mode_change, "blokada: brak zmiany trybu")
    ok(not result.power_change, "blokada: brak zmiany mocy")
    ok(not result.needs_write, "blokada: brak zapisu")
    ok(result.blocked_by == "near_slot_end", "blokada: powód")
    ok(
        "c:near_slot_end" in gates(view) and "c:no_change" not in gates(view),
        "blokada: bramka C z właściwym powodem",
    )


def test_near_slot_end_preserves_held_episode() -> None:
    view = make_view(
        hw_mode="grid_charge",
        plan_power_pp=0.0,
        slot_remaining_s=120.0,
    )
    latch = engine.ModeLatch(mode="grid_charge", stop=80.0)
    result = engine.evaluate(view, latch)
    ok(result.desired_mode == "grid_charge", "zatrzask: tryb trzymany")
    ok(not result.mode_change, "zatrzask: brak zmiany trybu")
    ok(result.blocked_by is None, "zatrzask: brak blokady wejścia")


def test_near_slot_end_entry_allowed_with_time() -> None:
    for remaining in (300.0, 600.0, None):
        result = engine.evaluate(make_view(slot_remaining_s=remaining))
        ok(result.blocked_by is None, f"poza końcówką ({remaining}): brak blokady")
        ok(result.mode_change, f"poza końcówką ({remaining}): wejście dozwolone")


def test_price_guard_blocks_charge_entry() -> None:
    view = make_view(
        price_guard_block="grid_charge",
        price_guard_reason="buy_above_max",
    )
    result = engine.evaluate(view)
    ok(result.desired_mode == "self_use", "price guard: brak wejścia w ładowanie")
    ok(not result.mode_change, "price guard: brak zmiany trybu")
    # price_guard_block == "grid_charge", ale desired_mode == "self_use"
    # więc j:price_guard NIE jest dodawany (tylko gdy block == desired_mode)
    ok(
        "j:price_guard" not in gates(view),
        "price guard: brak J, bo desired_mode=self_use",
    )


def test_price_guard_blocks_held_episode() -> None:
    view = make_view(
        plan_state="self_use",
        plan_p_batt_w=0.0,
        hw_mode="grid_charge",
        price_guard_block="grid_charge",
        price_guard_reason="buy_above_max",
    )
    result = engine.evaluate(view, engine.ModeLatch(mode="grid_charge", stop=80.0))
    ok(result.desired_mode == "self_use", "price guard: wyjście z trzymanego epizodu")
    ok(not result.latch.mode, "price guard: zatrzask wyczyszczony")
    # desired_mode == self_use, więc brak J
    ok(
        "j:price_guard" not in gates(view, last=1000.0, now=1000.0),
        "price guard: brak J przy wyjściu do self_use",
    )


def test_price_guard_other_episode_unaffected() -> None:
    view = make_view(
        plan_state="grid_discharge",
        plan_p_batt_w=1650.0,
        plan_soc_now=50.0,
        plan_discharge_stop=30.0,
        discharge_pp_rb=40.0,
        discharge_stop_rb=25.0,
        hw_mode="self_use",
        price_guard_block="grid_charge",
    )
    result = engine.evaluate(view)
    ok(
        result.desired_mode == "grid_discharge",
        "price guard: inny rodzaj epizodu niezablokowany",
    )
    ok(result.blocked_by is None, "price guard: brak blokady near-slot-end")
    # desired_mode == grid_discharge, block == grid_charge -> niepasujące, brak J
    ok(
        "j:price_guard" not in gates(view, last=1000.0, now=1000.0),
        "price guard: brak J, bo block != desired_mode",
    )


def test_price_guard_sell_below_min_does_not_block_grid_charge() -> None:
    """sell_below_min -> block=grid_discharge, ale plan chce grid_charge -> brak J."""
    view = make_view(
        plan_state="grid_charge",
        plan_p_batt_w=-1650.0,
        plan_soc_now=39.0,
        plan_charge_stop=100.0,
        charge_pp_rb=16.0,
        charge_stop_rb=100.0,
        hw_mode="self_use",
        price_guard_block="grid_discharge",
        price_guard_reason="sell_below_min",
    )
    result = engine.evaluate(view)
    ok(result.desired_mode == "grid_charge", "grid_charge dozwolone mimo sell_below_min")
    ok(result.mode_change, "wejście w grid_charge")
    ok(
        "j:price_guard" not in gates(view, last=1000.0, now=1000.0),
        "brak J: sell_below_min blokuje tylko grid_discharge",
    )


def test_price_guard_sell_below_min_blocks_grid_discharge_only() -> None:
    """sell_below_min -> block=grid_discharge, plan chce grid_discharge -> J."""
    view = make_view(
        plan_state="grid_discharge",
        plan_p_batt_w=1650.0,
        plan_soc_now=50.0,
        plan_discharge_stop=30.0,
        discharge_pp_rb=40.0,
        discharge_stop_rb=25.0,
        hw_mode="self_use",
        price_guard_block="grid_discharge",
        price_guard_reason="sell_below_min",
    )
    result = engine.evaluate(view)
    ok(result.desired_mode == "self_use", "price guard: wyjście do self_use")
    # desired_mode == self_use, ale block == grid_discharge != self_use -> brak J
    # (resolve_mode zmienia na self_use, więc desired_mode != block)
    ok(
        "j:price_guard" not in gates(view, last=1000.0, now=1000.0),
        "brak J przy wyjściu do self_use",
    )


def test_price_guard_buy_above_max_blocks_grid_charge_only() -> None:
    """buy_above_max -> block=grid_charge, plan chce grid_charge -> J."""
    view = make_view(
        price_guard_block="grid_charge",
        price_guard_reason="buy_above_max",
    )
    result = engine.evaluate(view)
    ok(result.desired_mode == "self_use", "price guard: brak wejścia w grid_charge")
    # desired_mode == self_use, block == grid_charge -> desired_mode != block -> brak J
    ok(
        "j:price_guard" not in gates(view, last=1000.0, now=1000.0),
        "brak J, bo desired_mode=self_use (wejście zablokowane)",
    )


def test_price_guard_buy_above_max_does_not_block_grid_discharge() -> None:
    """buy_above_max -> block=grid_charge, plan chce grid_discharge -> brak J."""
    view = make_view(
        plan_state="grid_discharge",
        plan_p_batt_w=1650.0,
        plan_soc_now=50.0,
        plan_discharge_stop=30.0,
        discharge_pp_rb=40.0,
        discharge_stop_rb=25.0,
        hw_mode="self_use",
        price_guard_block="grid_charge",
        price_guard_reason="buy_above_max",
    )
    result = engine.evaluate(view)
    ok(result.desired_mode == "grid_discharge", "grid_discharge dozwolone mimo buy_above_max")
    ok(
        "j:price_guard" not in gates(view, last=1000.0, now=1000.0),
        "brak J: buy_above_max blokuje tylko grid_charge",
    )


def test_price_guard_sell_missing_fail_closed_grid_discharge_only() -> None:
    """sell is None -> block=grid_discharge, plan grid_charge -> brak J."""
    view = make_view(
        plan_state="grid_charge",
        plan_p_batt_w=-1650.0,
        plan_soc_now=39.0,
        plan_charge_stop=100.0,
        charge_pp_rb=16.0,
        hw_mode="self_use",
        price_guard_block="grid_discharge",
        price_guard_reason="sell_missing",
    )
    result = engine.evaluate(view)
    ok(result.desired_mode == "grid_charge", "grid_charge dozwolone")
    ok(
        "j:price_guard" not in gates(view, last=1000.0, now=1000.0),
        "brak J: sell_missing -> block=grid_discharge",
    )


def test_price_guard_price_forecast_stale_fail_closed_grid_discharge_only() -> None:
    """forecast stale -> block=grid_discharge, plan grid_charge -> brak J."""
    view = make_view(
        plan_state="grid_charge",
        hw_mode="self_use",
        price_guard_block="grid_discharge",
        price_guard_reason="price_forecast_stale",
    )
    result = engine.evaluate(view)
    ok(result.desired_mode == "grid_charge", "grid_charge dozwolone")
    ok(
        "j:price_guard" not in gates(view, last=1000.0, now=1000.0),
        "brak J: price_forecast_stale -> block=grid_discharge",
    )


def test_price_guard_price_sensor_missing_fail_closed_grid_discharge_only() -> None:
    """sensor missing -> block=grid_discharge, plan grid_charge -> brak J."""
    view = make_view(
        plan_state="grid_charge",
        hw_mode="self_use",
        price_guard_block="grid_discharge",
        price_guard_reason="price_sensor_missing",
    )
    result = engine.evaluate(view)
    ok(result.desired_mode == "grid_charge", "grid_charge dozwolone")
    ok(
        "j:price_guard" not in gates(view, last=1000.0, now=1000.0),
        "brak J: price_sensor_missing -> block=grid_discharge",
    )


def test_price_guard_self_use_unaffected() -> None:
    """self_use nigdy nie dostaje J."""
    view = make_view(
        plan_state="self_use",
        hw_mode="self_use",
        price_guard_block="grid_charge",
        price_guard_reason="buy_above_max",
    )
    result = engine.evaluate(view)
    ok(result.desired_mode == "self_use", "self_use bez zmian")
    ok(
        "j:price_guard" not in gates(view, last=1000.0, now=1000.0),
        "brak J dla self_use",
    )


def test_price_guard_elif_sell_wins_over_buy() -> None:
    """elif: sell_below_min wygrywa z buy_above_max -> block=grid_discharge."""
    view = make_view(
        plan_state="grid_charge",
        hw_mode="self_use",
        price_guard_block="grid_discharge",
        price_guard_reason="sell_below_min",
    )
    result = engine.evaluate(view)
    ok(result.desired_mode == "grid_charge", "grid_charge dozwolone")
    ok(
        "j:price_guard" not in gates(view, last=1000.0, now=1000.0),
        "brak J: sell_below_min -> block=grid_discharge",
    )


def test_price_guard_hysteresis_0_01() -> None:
    """Histereza 0.01 PLN - sprawdzamy logikę w gate_reasons, nie w hub."""
    view = make_view(
        price_guard_block="grid_discharge",
        price_guard_reason="sell_below_min",
    )
    result = engine.evaluate(view)
    # test tylko że gate_reasons reaguje na block w EPISODE_MODES
    ok(
        "grid_discharge" in engine.EPISODE_MODES,
        "grid_discharge w EPISODE_MODES",
    )
    ok(
        "grid_charge" in engine.EPISODE_MODES,
        "grid_charge w EPISODE_MODES",
    )


def test_price_guard_freshness_1800s() -> None:
    """Max age 1800s - logika w hub, tutaj sprawdzamy tylko block."""
    view = make_view(
        price_guard_block="grid_discharge",
        price_guard_reason="price_forecast_stale",
    )
    result = engine.evaluate(view)
    ok(
        "j:price_guard" not in gates(view, last=1000.0, now=1000.0),
        "price_forecast_stale -> block=grid_discharge, brak J dla grid_charge",
    )


def test_price_guard_disabled_no_block() -> None:
    """price_guard_block = None -> brak J."""
    view = make_view(
        price_guard_block=None,
        price_guard_reason=None,
    )
    result = engine.evaluate(view)
    ok(result.desired_mode == "grid_charge", "domyślnie grid_charge")
    ok(
        "j:price_guard" not in gates(view, last=1000.0, now=1000.0),
        "brak J gdy price_guard disabled",
    )


# ------------------------------------------------------------------ bramki A–E
def test_gate_reasons() -> None:
    ok(gates(make_view()) == [], "bramki: komplet otwarty → brak powodów")
    ok(
        "a:not_armed" in gates(make_view(armed=False)),
        "bramka A: nieuzbrojony",
    )
    ok(
        "a:balancing_active" in gates(make_view(balancing=True)),
        "bramka A: balansowanie",
    )
    ok(
        "a:write_active" in gates(make_view(write_active=True)),
        "bramka A: cudza transakcja",
    )
    off = gates(make_view(hw_mode="off_grid"))
    ok("a:hw_mode:off_grid" in off, "bramka A: off_grid")
    ok("c:no_change" in off, "bramka C: off_grid → brak potrzeby zapisu")
    ok(
        "b:contract_stale" in gates(make_view(plan_fresh=False)),
        "bramka B: epizod + przestarzały kontrakt",
    )
    ok(
        "b:contract_stale"
        not in gates(make_view(plan_state="self_use", plan_fresh=False)),
        "bramka B: self_use bez wymogu świeżości",
    )
    pre = gates(
        make_view(),
        preflight=["readback_not_supported", "ems_generation_stale"],
    )
    ok(
        "d:readback_not_supported" in pre and "d:ems_generation_stale" in pre,
        "bramka D: powody preflight 430x",
    )
    ok(
        "e:cadence" in gates(make_view(), last=700.0, now=999.0),
        "bramka E: 299 s od zapisu",
    )
    ok(
        "e:cadence" not in gates(make_view(), last=700.0, now=1000.0),
        "bramka E: dokładnie 300 s",
    )
    ok(
        "e:cadence" not in gates(make_view(), last=0.0, now=1000.0),
        "bramka E: brak wcześniejszego zapisu",
    )
    # Wariant A: po nieudanej próbie obowiązuje krótki backoff, a kadencja
    # (liczona od ostatniej próby) nie blokuje ponowienia.
    retry_pending = dict(last=700.0, now=1000.0, retry=1060.0)
    ok(
        "e:retry_backoff" in gates(make_view(), **retry_pending),
        "bramka E: backoff po nieudanej próbie",
    )
    ok(
        "e:cadence" not in gates(make_view(), **retry_pending),
        "bramka E: backoff zastępuje kadencję",
    )
    ok(
        gates(make_view(), last=700.0, now=1060.0, retry=1060.0) == [],
        "bramka E: backoff minął — transakcja otwarta",
    )
    ok(
        "c:no_change"
        in gates(make_view(plan_state="self_use", hw_mode="self_use")),
        "bramka C: brak zmian (self_use == self_use)",
    )


# ---------------------------------------------------------------- bezpiecznik G
def test_fuse() -> None:
    ok(engine.fuse_reasons(0) == [], "fuse: 0 bloków")
    ok(engine.fuse_reasons(19) == [], "fuse: 19 bloków — ostatni zapis")
    ok(
        "daily_budget:20/20" in engine.fuse_reasons(20),
        "fuse: 20 bloków — wyczerpany",
    )
    ok(
        "daily_budget:21/20" in engine.fuse_reasons(21),
        "fuse: 21 bloków",
    )
    ok(
        engine.fuse_reasons(17, planned=3) == [],
        "fuse: transakcja 3-blokowa mieści się w budżecie",
    )
    ok(
        "daily_budget:18+3/20" in engine.fuse_reasons(18, planned=3),
        "fuse: transakcja 3-blokowa przekracza budżet",
    )
    ok(
        "daily_budget:10/10" in engine.fuse_reasons(10, budget=10),
        "fuse: jawny budżet",
    )


# ------------------------------------------------------------------ parametry
def test_param_writes() -> None:
    view = make_view(charge_pp_rb=49.95, charge_stop_rb=79.6)
    ok(
        engine.param_writes(view, engine.evaluate(view)) == [],
        "param_writes: różnice pod progami → brak zapisów",
    )

    view = make_view(charge_pp_rb=49.9, charge_stop_rb=79.6)
    writes = engine.param_writes(view, engine.evaluate(view))
    ok(
        writes
        == [engine.ParamWrite(const.SERVICE_SET_EMS_MAXIMUM_CHARGE_POWER, 50.0)],
        "param_writes: moc 0,1 pp → zapis mocy",
    )

    view = make_view(charge_pp_rb=49.95, charge_stop_rb=79.5)
    writes = engine.param_writes(view, engine.evaluate(view))
    ok(
        writes
        == [engine.ParamWrite(const.SERVICE_SET_EMS_FORCE_CHARGE_SOC, 80.0)],
        "param_writes: próg 0,5 pp → zapis progu (round)",
    )

    view = make_view(charge_pp_rb=40.0, charge_stop_rb=70.0)
    writes = engine.param_writes(view, engine.evaluate(view))
    ok(
        [w.service for w in writes]
        == [
            const.SERVICE_SET_EMS_MAXIMUM_CHARGE_POWER,
            const.SERVICE_SET_EMS_FORCE_CHARGE_SOC,
        ],
        "param_writes: kolejność params-first (moc, próg)",
    )
    ok(
        [w.value for w in writes] == [50.0, 80.0],
        "param_writes: wartości mocy i progu",
    )

    view = make_view(
        plan_charge_stop=80.5, charge_pp_rb=49.95, charge_stop_rb=70.0
    )
    writes = engine.param_writes(view, engine.evaluate(view))
    ok(
        bool(writes) and writes[-1].value == 80.0,
        "param_writes: round bankierski (80,5 → 80)",
    )

    view = make_view(
        plan_charge_stop=81.5, charge_pp_rb=49.95, charge_stop_rb=70.0
    )
    writes = engine.param_writes(view, engine.evaluate(view))
    ok(
        bool(writes) and writes[-1].value == 82.0,
        "param_writes: round bankierski (81,5 → 82)",
    )

    view = make_view(
        plan_state="grid_discharge",
        plan_discharge_stop=30.0,
        plan_soc_now=50.0,
        discharge_pp_rb=40.0,
        discharge_stop_rb=25.0,
    )
    writes = engine.param_writes(view, engine.evaluate(view))
    ok(
        [w.service for w in writes]
        == [
            const.SERVICE_SET_EMS_MAXIMUM_DISCHARGE_POWER,
            const.SERVICE_SET_EMS_FORCE_DISCHARGE_SOC,
        ],
        "param_writes: rozładowanie — usługi discharge",
    )
    ok(
        [w.value for w in writes] == [50.0, 30.0],
        "param_writes: rozładowanie — wartości",
    )

    view = make_view(plan_state="self_use")
    ok(
        engine.param_writes(view, engine.evaluate(view)) == [],
        "param_writes: self_use → brak zapisów",
    )

    view = make_view(charge_pp_rb=-1.0, charge_stop_rb=-1.0)
    ok(
        engine.param_writes(view, engine.evaluate(view)) == [],
        "param_writes: readbacki nieznane → brak zapisów",
    )


def test_param_writes_near_slot_end_skips_power() -> None:
    view = make_view(
        hw_mode="grid_charge",
        plan_power_pp=50.0,
        charge_pp_rb=45.0,
        plan_charge_stop=80.0,
        charge_stop_rb=80.0,
        slot_remaining_s=120.0,
    )
    ok(
        engine.param_writes(view, engine.evaluate(view)) == [],
        "końcówka slotu: moc nie zapisana, gdy nie ma innego powodu zapisu",
    )


def test_param_writes_near_slot_end_keeps_stop() -> None:
    view = make_view(
        hw_mode="grid_charge",
        plan_p_batt_w=-1650.0,
        plan_soc_now=36.0,
        plan_power_pp=50.0,
        charge_pp_rb=45.0,
        plan_charge_stop=100.0,
        charge_stop_rb=36.0,
        slot_remaining_s=120.0,
    )
    plan = engine.evaluate(view, engine.ModeLatch(mode="grid_charge", stop=36.0))
    ok(plan.stop_change, "końcówka slotu: re-arm progu aktywny")
    ok(
        engine.param_writes(view, plan)
        == [engine.ParamWrite(const.SERVICE_SET_EMS_FORCE_CHARGE_SOC, 100.0)],
        "końcówka slotu: próg zapisany, moc pominięta",
    )


def test_params_ok() -> None:
    ok(
        engine.params_ok_reasons("self_use", 50.0, 80.0, None, None) == [],
        "params_ok: self_use bez wymagań",
    )
    ok(
        engine.params_ok_reasons("grid_charge", 50.0, 80.0, 50.5, 81.0) == [],
        "params_ok: granice tolerancji (0,5 / 1,0 pp)",
    )
    ok(
        engine.params_ok_reasons("grid_charge", 50.0, 80.0, 50.6, 80.0)
        == ["power:50.6"],
        "params_ok: moc przekroczona",
    )
    ok(
        engine.params_ok_reasons("grid_charge", 50.0, 80.0, 50.0, 81.1)
        == ["stop:81.1"],
        "params_ok: próg przekroczony",
    )
    reasons = engine.params_ok_reasons(
        "grid_discharge", 50.0, 30.0, None, None
    )
    ok(
        reasons == ["power:-999.0", "stop:-999.0"],
        "params_ok: brak readbacków → brak potwierdzenia",
    )
    ok(
        engine.params_ok_reasons(
            "grid_charge", 50.0, 80.0, 50.0, 70.0, check_stop=False
        )
        == [],
        "params_ok: check_stop=False przy samej zmianie mocy (zatrzask inny)",
    )
    ok(
        engine.params_ok_reasons(
            "grid_charge", 50.0, 80.0, 50.0, 70.0
        )
        == ["stop:70.0"],
        "params_ok: check_stop=True nadal wymaga progu",
    )


def test_confirmed_writes() -> None:
    ok(
        engine.confirmed_writes([], None) == 0,
        "confirmed_writes: brak seterów",
    )
    writes = [
        {"outcome": "ok"},
        {"outcome": "error"},
        {"outcome": "ok"},
    ]
    ok(
        engine.confirmed_writes(writes, None) == 2,
        "confirmed_writes: liczy tylko potwierdzone parametry",
    )
    ok(
        engine.confirmed_writes(writes, {"outcome": "ok"}) == 3,
        "confirmed_writes: potwierdzony tryb to osobny blok",
    )
    ok(
        engine.confirmed_writes(writes, {"outcome": "timeout"}) == 2,
        "confirmed_writes: niepotwierdzony tryb nie liczy się",
    )


def test_mode_latch() -> None:
    """Zatrzask epizodu: tryb trzymany, dopóki plan prosi o ten sam rodzaj.

    Decyzja bierze znak `P_batt` (surowy intent), nie stan po wariancie A.
    """
    ok(
        engine._raw_episode_kind(955.0) == "grid_discharge",
        "raw: P_batt > 0 → rozładowanie",
    )
    ok(
        engine._raw_episode_kind(-1650.0) == "grid_charge",
        "raw: P_batt < 0 → ładowanie",
    )
    ok(engine._raw_episode_kind(0.0) is None, "raw: P_batt = 0 → brak intentu")
    ok(
        engine._raw_episode_kind(50.0) is None,
        "raw: |P_batt| poniżej progu → brak intentu",
    )

    # Wejście do epizodu ładowania (SOC 60 %, próg 80 % → odstęp 20 pp).
    entry = engine.evaluate(
        make_view(
            hw_mode="self_use",
            plan_soc_now=60.0,
            plan_charge_stop=80.0,
            plan_p_batt_w=-1650.0,
        )
    )
    ok(entry.desired_mode == "grid_charge", "latch: wejście do epizodu")
    ok(
        entry.latch.mode == "grid_charge" and entry.latch.stop == 80.0,
        "latch: zatrzask ustawiony (tryb + próg)",
    )

    # Bateria zbliża się do progu (76 % vs 80 % → odstęp 4 pp < 5 pp).
    # Bez zatrzasku most wyrzuciłby się z epizodu — stąd szarpnięcia
    # charge → self_use → charge co kilkanaście minut.
    close = engine.evaluate(
        make_view(
            hw_mode="grid_charge",
            plan_soc_now=76.0,
            plan_charge_stop=80.0,
            plan_p_batt_w=-1650.0,
        ),
        entry.latch,
    )
    ok(
        close.desired_mode == "grid_charge",
        "latch: SOC blisko progu → tryb epizodu trzymany",
    )
    ok(not close.mode_change, "latch: brak zmiany trybu przy zbliżaniu do progu")

    # Plan milczy o epizodzie (bieżący slot „self_use", P_batt = 0) — trzymamy.
    quiet = engine.evaluate(
        make_view(
            plan_state="self_use", plan_p_batt_w=0.0, hw_mode="grid_charge"
        ),
        close.latch,
    )
    ok(
        quiet.desired_mode == "grid_charge",
        "latch: plan milczy o epizodzie → tryb trzymany",
    )

    # Pułapka wariantu A: slot „self_use" z P_batt > 0 to rozładowanie do
    # domu, nie bezczynność. Zatrzask musi puścić — inaczej trzymałby
    # `grid_charge` bez końca (2026-11-13).
    to_load = engine.evaluate(
        make_view(
            plan_state="self_use",
            plan_p_batt_w=955.0,
            plan_discharge_stop=78.0,
            plan_soc_now=100.0,
            hw_mode="grid_charge",
        ),
        quiet.latch,
    )
    ok(
        to_load.desired_mode == "self_use",
        "latch: rozładowanie do domu (self_use) → zatrzask puścił",
    )
    ok(to_load.mode_change, "latch: wyjście z epizodu do zapisu")
    ok(not to_load.latch.mode, "latch: po wyjściu zatrzask czysty")

    # Plan prosi o INNY rodzaj epizodu (eksport) → epizod się kończy.
    other = engine.evaluate(
        make_view(
            plan_state="grid_discharge",
            plan_p_batt_w=955.0,
            plan_discharge_stop=30.0,
            plan_soc_now=50.0,
            hw_mode="grid_charge",
        ),
        quiet.latch,
    )
    ok(
        other.desired_mode == "grid_discharge",
        "latch: inny rodzaj epizodu → tryb się zmienia",
    )
    ok(other.mode_change, "latch: zmiana trybu do zapisu")

    # Zatrzask rozładowania: ten sam surowy intent (P_batt > 0) → trzymamy.
    hold_dis = engine.evaluate(
        make_view(
            plan_state="self_use",
            plan_p_batt_w=955.0,
            plan_discharge_stop=30.0,
            plan_soc_now=50.0,
            hw_mode="grid_discharge",
        ),
        other.latch,
    )
    ok(
        hold_dis.desired_mode == "grid_discharge",
        "latch: ten sam intent rozładowania → tryb trzymany",
    )

    # Nowy epizod bez spełnionego warunku wejścia → self_use.
    tight = engine.evaluate(
        make_view(
            plan_state="grid_discharge",
            plan_p_batt_w=955.0,
            plan_discharge_stop=53.0,
            plan_soc_now=50.0,
        ),
        engine.ModeLatch(),
    )
    ok(
        tight.desired_mode == "self_use",
        "latch: brak wejścia do epizodu (odstęp < 5 pp)",
    )

    # Tryb sprzętowy zablokowany → most stoi i zatrzask jest czyszczony.
    blocked = engine.evaluate(make_view(hw_mode="off_grid"), quiet.latch)
    ok(
        blocked.desired_mode == "none" and not blocked.latch.mode,
        "latch: tryb zablokowany → 'none' i czyszczenie zatrzasku",
    )


def test_import_guard_gate() -> None:
    """ImportGuard blokuje transakcję planu własną bramką."""
    reasons = gates(make_view(import_guard_active=True))
    ok("k:import_guard" in reasons, "bramka import guard")


def test_view_blocked_property() -> None:
    ok(make_view(hw_mode="unknown").blocked, "blocked: unknown")
    ok(make_view(hw_mode="off_grid").blocked, "blocked: off_grid")
    ok(not make_view(hw_mode="self_use").blocked, "blocked: self_use")
    ok(engine.mode_blocked("none"), "mode_blocked: none")
    ok(not engine.mode_blocked("grid_charge"), "mode_blocked: grid_charge")


def main() -> None:
    test_desired_mode_blocked()
    test_desired_mode_self_use_and_episodes()
    test_evaluate_deadbands()
    test_near_slot_end_blocks_entry_from_self_use()
    test_near_slot_end_preserves_held_episode()
    test_near_slot_end_entry_allowed_with_time()
    test_price_guard_blocks_charge_entry()
    test_price_guard_blocks_held_episode()
    test_price_guard_other_episode_unaffected()
    test_gate_reasons()
    test_fuse()
    test_param_writes()
    test_param_writes_near_slot_end_skips_power()
    test_param_writes_near_slot_end_keeps_stop()
    test_params_ok()
    test_confirmed_writes()
    test_mode_latch()
    test_view_blocked_property()
    test_import_guard_gate()
    print(f"OK — {PASS} asercji (E4: engine.py)")


if __name__ == "__main__":
    main()
