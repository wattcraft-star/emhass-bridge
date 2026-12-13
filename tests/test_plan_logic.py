#!/usr/bin/env python3
"""Wektory offline E2 — czysta logika mostu (bez Home Assistant).

Uruchomienie:  python3 tests/test_plan_logic.py

Zakres: plan EMHASS (stan, detail, atrybuty, progi stopu), tryb sprzętowy,
obciążenie, właściciel/konflikt, status, zdarzenie weryfikatora, auto-arm.
Parytet: reference/emhass_hm_bridge_sensors.yaml + ..._emhass.yaml (strona odczytu).
"""
from __future__ import annotations

import importlib.util
import pathlib
import sys

sys.dont_write_bytecode = True  # testy nie zostawiają __pycache__ w drzewie

_HERE = pathlib.Path(__file__).resolve().parent
_PLAN_PATH = (
    _HERE.parent / "custom_components" / "emhass_hoymiles_bridge" / "plan.py"
)

_spec = importlib.util.spec_from_file_location("bridge_plan_logic", _PLAN_PATH)
assert _spec is not None and _spec.loader is not None, _PLAN_PATH
plan = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = plan
_spec.loader.exec_module(plan)

PASSED = 0


def check(label: str, condition: bool) -> None:
    """Jedna asercja wektora z etykietą."""
    global PASSED
    if not condition:
        raise AssertionError(f"FAIL: {label}")
    PASSED += 1
    print(f"OK  {label}")


def inp(**kw):
    """PlanInput z domyślnymi, zdrowymi wejściami."""
    base = dict(
        p_batt_raw="-2000",
        soc_batt_raw="60",
        p_grid_raw="500",
        optim_raw="Optimal",
        age_max_s=10.0,
        floor_soc=20.0,
        soc_now_raw="50",
        hw_mode="self_use",
        grid_loss=None,
        p_batt_seq=[],
        soc_batt_seq=[],
        system_power_kw=10.0,
        max_charge_current_a=100.0,
        max_discharge_current_a=100.0,
        battery_voltage_v=51.2,
        bms_data_fresh=True,
    )
    base.update(kw)
    return plan.PlanInput(**base)


def pseq(*values):
    return [{"p_batt_forecast": v} for v in values]


def sseq(*values):
    return [{"soc_batt_forecast": v} for v in values]


def test_a_stan_planu():
    r = plan.compute_plan(inp())
    check("A1 epizod ładowania", r.state == "grid_charge" and r.detail == "charge")
    check("A2 świeżość i wiek", r.emhass_fresh is True and r.emhass_age_s == 10)
    r = plan.compute_plan(inp(p_batt_raw="100", p_grid_raw="-500"))
    check(
        "A3 |pb|=100 → nie idle, grid_discharge",
        r.state == "grid_discharge" and r.detail == "discharge",
    )
    r = plan.compute_plan(inp(p_batt_raw="99.9"))
    check("A4 |pb|=99,9 → self_use(idle)", r.state == "self_use" and r.detail == "idle")
    r = plan.compute_plan(inp(p_batt_raw="-99.9"))
    check("A5 |pb|=-99,9 → self_use(idle)", r.state == "self_use" and r.detail == "idle")
    r = plan.compute_plan(inp(soc_now_raw="20", floor_soc=20.0))
    check(
        "A6 SOC == podłoga, ładowanie → grid_charge(charge)",
        r.state == "grid_charge" and r.detail == "charge",
    )
    r = plan.compute_plan(inp(p_batt_raw="2000", soc_now_raw="20", floor_soc=20.0))
    check(
        "A6b SOC == podłoga, rozładowanie → self_use(soc_floor)",
        r.state == "self_use" and r.detail == "soc_floor",
    )
    r = plan.compute_plan(inp(soc_now_raw="20.5"))
    check("A7 SOC > podłoga → epizod", r.state == "grid_charge")
    r = plan.compute_plan(inp(age_max_s=2700.0))
    check("A8 wiek 2700 s → fresh", r.emhass_fresh is True and r.state == "grid_charge")
    r = plan.compute_plan(inp(age_max_s=2700.4))
    check(
        "A9 wiek 2700,4 s → stale",
        r.emhass_fresh is False
        and r.state == "standby"
        and r.detail == "stale_inputs:2700s",
    )
    r = plan.compute_plan(inp(age_max_s=-5.0))
    check("A10 wiek -5 s → fresh (tolerancja zegara)", r.emhass_fresh is True)
    r = plan.compute_plan(inp(age_max_s=-6.0))
    check(
        "A11 wiek -6 s → stale",
        r.emhass_fresh is False and r.detail == "stale_inputs:-6s",
    )
    r = plan.compute_plan(inp(p_batt_raw="unavailable"))
    check(
        "A12 brak wejścia → standby(missing_inputs)",
        r.state == "standby" and r.detail == "missing_inputs",
    )
    r = plan.compute_plan(inp(optim_raw="Infeasible"))
    check(
        "A13 optim_status → standby",
        r.state == "standby" and r.detail == "optim_status:Infeasible",
    )
    r = plan.compute_plan(inp(hw_mode="off_grid"))
    check("A14 off_grid → standby(off_grid)", r.state == "standby" and r.detail == "off_grid")
    r = plan.compute_plan(inp(grid_loss="voltage"))
    check("A15 grid_loss → standby(grid_loss:voltage)",
          r.state == "standby" and r.detail == "grid_loss:voltage")
    r = plan.compute_plan(inp(grid_loss="voltage", hw_mode="off_grid"))
    check("A16 off_grid ma pierwszeństwo nad grid_loss",
          r.state == "standby" and r.detail == "off_grid")
    r = plan.compute_plan(inp())
    check("A17 bez grid_loss → normalny plan", r.state == "grid_charge")
    r = plan.compute_plan(inp(hw_mode="unknown"))
    check(
        "A15 tryb nieznany → standby(mode_unknown)",
        r.state == "standby" and r.detail == "mode_unknown",
    )
    r = plan.compute_plan(inp(soc_now_raw="none"))
    check(
        "A16 brak SOC → standby(soc_missing)",
        r.state == "standby" and r.detail == "soc_missing",
    )
    r = plan.compute_plan(inp(p_batt_raw="unknown", age_max_s=5000.0))
    check("A17 kolejność powodów (missing przed stale)", r.detail == "missing_inputs")


def test_b_atrybuty():
    r = plan.compute_plan(inp(p_batt_raw="-250", p_grid_raw="1234"))
    check("B1 power_percent 2,5", r.power_percent == 2.5)
    check("B2 p_batt_w / p_grid_w", r.p_batt_w == -250.0 and r.p_grid_w == 1234.0)
    check("B3 soc_now", r.soc_now == 50.0)
    # Wyłączamy BMS cap, by testować czysty mianownik system_power_kw
    r = plan.compute_plan(inp(p_batt_raw="-10000", bms_data_fresh=False))
    check("B4 pp = 100 (domyślne 10 kW)", r.power_percent == 100.0)
    r = plan.compute_plan(inp(p_batt_raw="-20000", bms_data_fresh=False))
    check("B5 pp > 100 → clamp 100", r.power_percent == 100.0)
    r = plan.compute_plan(inp(p_batt_raw="0"))
    check(
        "B6 pb=0 → idle i progi poza epizodem (None)",
        r.state == "self_use"
        and r.detail == "idle"
        and r.charge_stop_soc is None
        and r.discharge_stop_soc is None,
    )
    r = plan.compute_plan(inp(soc_now_raw="unknown"))
    check("B7 soc_now=-1 przy braku", r.soc_now == -1.0)
    attrs = plan.plan_attributes(plan.compute_plan(inp()))
    check(
        "B8 klucze atrybutów planu (kolejność)",
        list(attrs)
        == [
            "detail",
            "emhass_fresh",
            "emhass_age_s",
            "power_percent",
            "charge_stop_soc",
            "discharge_stop_soc",
            "soc_now",
            "p_batt_w",
            "p_grid_w",
        ],
    )
    check(
        "B9 typy natywne atrybutów",
        isinstance(attrs["emhass_fresh"], bool)
        and isinstance(attrs["emhass_age_s"], int)
        and isinstance(attrs["power_percent"], float),
    )


def test_k_system_power_kw():
    """Sekcja K: parametr system_power_kw (mianownik 100 %).
    
    Sprawdza, że power_percent = |p_batt| / (system_power_kw * 10) * 100.
    Domyślna wartość 10.0 kW zachowuje zachowanie wstecznie kompatybilne.
    """
    # Wyłączamy BMS cap, by testować czysty mianownik system_power_kw
    # Domyślne 10 kW → 7500 W = 75 %
    r = plan.compute_plan(inp(p_batt_raw="-7500", bms_data_fresh=False))
    check("K1 domyślne 10 kW: 7500 W → 75 %", r.power_percent == 75.0)
    
    # 8 kW → 7500 W = 93.75 %
    r = plan.compute_plan(inp(p_batt_raw="-7500", system_power_kw=8.0, bms_data_fresh=False))
    check("K2 8 kW: 7500 W → 93.8 %", r.power_percent == 93.8)
    
    # 5 kW → 5000 W = 100 % (clamp)
    r = plan.compute_plan(inp(p_batt_raw="-5000", system_power_kw=5.0, bms_data_fresh=False))
    check("K3 5 kW: 5000 W → 100 %", r.power_percent == 100.0)
    
    # 12 kW → 6000 W = 50 %
    r = plan.compute_plan(inp(p_batt_raw="-6000", system_power_kw=12.0, bms_data_fresh=False))
    check("K4 12 kW: 6000 W → 50 %", r.power_percent == 50.0)
    
    # 20 kW → 10000 W = 50 %
    r = plan.compute_plan(inp(p_batt_raw="-10000", system_power_kw=20.0, bms_data_fresh=False))
    check("K5 20 kW: 10000 W → 50 %", r.power_percent == 50.0)
    
    # 15 kW → 7500 W = 50 %
    r = plan.compute_plan(inp(p_batt_raw="-7500", system_power_kw=15.0, bms_data_fresh=False))
    check("K6 15 kW: 7500 W → 50 %", r.power_percent == 50.0)
    
    # Różne system_power_kw z tą samą p_batt = różny power_percent
    r10 = plan.compute_plan(inp(p_batt_raw="-7500", system_power_kw=10.0, bms_data_fresh=False))
    r08 = plan.compute_plan(inp(p_batt_raw="-7500", system_power_kw=8.0, bms_data_fresh=False))
    r05 = plan.compute_plan(inp(p_batt_raw="-7500", system_power_kw=5.0, bms_data_fresh=False))
    check("K7 wyższa moc znamionowa → niższy procent", r10.power_percent < r08.power_percent < r05.power_percent)
    
    # Clamp do 100 % dla bardzo dużej p_batt względem system_power_kw
    r = plan.compute_plan(inp(p_batt_raw="-50000", system_power_kw=10.0, bms_data_fresh=False))
    check("K8 clamp 100 %", r.power_percent == 100.0)


def test_c_trajektoria():
    r = plan.compute_plan(
        inp(
            p_batt_raw="-2000",
            p_batt_seq=pseq(-2000, -1500, -1000, 500, 800),
            soc_batt_seq=sseq(40, 55, 70, 85, 90),
        )
    )
    check("C1 ładowanie: próg = SOC na końcu przebiegu", r.charge_stop_soc == 70.0)
    check("C1b rozładowanie poza epizodem → None", r.discharge_stop_soc is None)
    r = plan.compute_plan(
        inp(p_batt_raw="-2000", p_batt_seq=pseq(-2000, -1500), soc_batt_seq=sseq(40, 70))
    )
    check("C2 brak granicy → ostatni punkt", r.charge_stop_soc == 70.0)
    r = plan.compute_plan(
        inp(
            p_batt_raw="-2000",
            p_batt_seq=pseq(-2000, -1500, -1000, 500, 800),
            soc_batt_seq=sseq(40, 55, 70, 85),
        )
    )
    check("C3 niezgodna długość osi → fallback 100", r.charge_stop_soc == 100.0)
    r = plan.compute_plan(
        inp(
            p_batt_raw="-2000",
            p_batt_seq=[{"date": "x"}, {"p_batt_forecast": -1000}],
            soc_batt_seq=sseq(40, 70),
        )
    )
    check("C4 brak klucza w pierwszym elemencie → fallback 100", r.charge_stop_soc == 100.0)
    r = plan.compute_plan(
        inp(
            p_batt_raw="-2000",
            p_batt_seq=pseq(-2000, -1500, 100),
            soc_batt_seq=sseq(40, 5, 50),
        )
    )
    check("C5 clampa dolna 10", r.charge_stop_soc == 10.0)
    r = plan.compute_plan(
        inp(
            p_batt_raw="-2000",
            p_batt_seq=pseq(-2000, -1500, 100),
            soc_batt_seq=sseq(40, 150, 50),
        )
    )
    check("C6 clampa górna 100", r.charge_stop_soc == 100.0)
    r = plan.compute_plan(
        inp(
            p_batt_raw="-2000",
            p_batt_seq=pseq(-2000, -1500),
            soc_batt_seq=[{"soc_batt_forecast": 40}, {"soc_batt_forecast": None}],
        )
    )
    check("C7 brak wartości SOC na końcu → fallback 100", r.charge_stop_soc == 100.0)
    r = plan.compute_plan(
        inp(
            p_batt_raw="-2000",
            p_batt_seq=[
                {"p_batt_forecast": -2000},
                {"p_batt_forecast": -1500},
                "garbage",
            ],
            soc_batt_seq=sseq(40, 70, 90),
        )
    )
    check("C8 zły kształt osi → progi bezpieczne", r.charge_stop_soc == 100.0)
    r = plan.compute_plan(
        inp(
            p_batt_raw="2000",
            p_batt_seq=pseq(2000, 1500, 1000, -500),
            soc_batt_seq=sseq(60, 45, 30, 20),
        )
    )
    check("C9 rozładowanie: próg = SOC na końcu przebiegu", r.discharge_stop_soc == 30.0)
    check("C9b ładowanie poza epizodem → None", r.charge_stop_soc is None)
    r = plan.compute_plan(
        inp(
            p_batt_raw="2000",
            p_batt_seq=[{"date": "x"}, {"p_batt_forecast": -500}],
            soc_batt_seq=sseq(60, 45),
        )
    )
    check("C10 fallback progu = podłoga SOC", r.discharge_stop_soc == 20.0)
    r = plan.compute_plan(
        inp(p_batt_raw="2000", p_batt_seq=[], soc_batt_seq=[])
    )
    check("C11 puste osie: ładowanie 100 / rozładowanie podłoga", 
          plan.compute_plan(inp(p_batt_raw="-2000")).charge_stop_soc == 100.0
          and r.discharge_stop_soc == 20.0)
    r = plan.compute_plan(
        inp(
            p_batt_raw="2000",
            p_batt_seq=pseq(2000, 1500, -500),
            soc_batt_seq=sseq(60, 5, 20),
        )
    )
    check("C12 clampa dolna = podłoga", r.discharge_stop_soc == 20.0)
    r = plan.compute_plan(
        inp(
            p_batt_raw="2000",
            p_batt_seq=pseq(2000, 1500, -500),
            soc_batt_seq=sseq(60, 150, 20),
        )
    )
    check("C13 clampa górna 99", r.discharge_stop_soc == 99.0)
    r = plan.compute_plan(
        inp(
            p_batt_raw="2000",
            p_batt_seq=pseq(2000, 1500),
            soc_batt_seq=[{"soc_batt_forecast": 60}, {"soc_batt_forecast": None}],
        )
    )
    check("C14 brak SOC na końcu → fallback podłoga", r.discharge_stop_soc == 20.0)


def test_d_tryb_sprzetowy():
    mapping = [
        ("0", "self_use"),
        ("3", "off_grid"),
        ("4", "grid_charge"),
        ("5", "grid_discharge"),
        ("7", "unknown"),
        ("3.9", "off_grid"),
        ("abc", "unknown"),
        (None, "unknown"),
    ]
    for raw, expected in mapping:
        check(f"D kod {raw!r} → {expected}", plan.hardware_mode_state(raw) == expected)
    check("D avail: komplet liczb", plan.hardware_mode_available("4", "100", "1") is True)
    check(
        "D avail: supported = 0,5 → False",
        plan.hardware_mode_available("4", "100", "0.5") is False,
    )
    check(
        "D avail: supported = 0,6 → True",
        plan.hardware_mode_available("4", "100", "0.6") is True,
    )
    check(
        "D avail: generacja nie-liczba → False",
        plan.hardware_mode_available("4", "abc", "1") is False,
    )
    check(
        "D avail: brak kodu → False",
        plan.hardware_mode_available(None, "100", "1") is False,
    )


def test_e_obciazenie():
    check("E1 suma faz", plan.actual_load_power(100, 200, 300) == 600)
    check("E2 ujemne fazy → 0", plan.actual_load_power(-50, 200, 100) == 300)
    check(
        "E3 brak fazy → None (unavailable)",
        plan.actual_load_power("unavailable", 200, 100) is None,
    )
    check("E4 zaokrąglenie sumy", plan.actual_load_power(100.4, 100.6, 0) == 201)


def test_f_wlasciciel_konflikt():
    check(
        "F1 brak automatyki",
        plan.control_owner(False, False) == ("Brak aktywnej automatyki", "manual"),
    )
    check(
        "F2 balansowanie",
        plan.control_owner(True, False) == ("Balansowanie", "balancing"),
    )
    check("F3 EMHASS", plan.control_owner(False, True) == ("EMHASS", "emhass"))
    check(
        "F4 balansowanie ma priorytet",
        plan.control_owner(True, True) == ("Balansowanie", "balancing"),
    )
    check(
        "F5 konflikt = oba znaczniki",
        plan.control_conflict(True, True) is True
        and plan.control_conflict(True, False) is False
        and plan.control_conflict(False, True) is False,
    )


def test_g_status():
    check(
        "G1 zdrowo → ready",
        plan.status_state(plan.status_reasons(inp(), conflict_on=False)) == "ready",
    )
    reasons = plan.status_reasons(
        inp(p_batt_raw="unknown", hw_mode="unknown", soc_now_raw="unknown",
            age_max_s=999999.0),
        conflict_on=False,
    )
    check(
        "G2 braki zbiorczo",
        reasons == ["contract_missing", "mode_unknown", "soc_missing"],
    )
    check(
        "G3 stale",
        plan.status_reasons(inp(age_max_s=3200.0), conflict_on=False)
        == ["contract_stale:53min"],
    )
    check(
        "G4 optim",
        plan.status_reasons(inp(optim_raw="Infeasible"), conflict_on=False)
        == ["optim_status:Infeasible"],
    )
    check(
        "G5 konflikt",
        plan.status_reasons(inp(), conflict_on=True) == ["control_conflict"],
    )
    check(
        "G6 off_grid",
        plan.status_reasons(inp(hw_mode="off_grid"), conflict_on=False) == ["off_grid"],
    )
    check(
        "G7 grid_loss",
        plan.status_reasons(inp(grid_loss="voltage"), conflict_on=False)
        == ["grid_loss:voltage"],
    )
    check(
        "G8 bez grid_loss -> brak powodu",
        "grid_loss" not in ",".join(
            plan.status_reasons(inp(), conflict_on=False)),
    )
    check(
        "G7 format degradacji",
        plan.status_state(["a", "b"]) == "degraded:a,b"
        and plan.status_state([]) == "ready",
    )


def test_h_zdarzenie_weryfikatora():
    state, attrs = plan.parse_physical_response(None)
    check(
        "H1 pusty event → domyślne",
        state == "not_evaluable"
        and attrs["phase"] == "complete"
        and attrs["reason"] == "missing_event_data"
        and attrs["transaction_id"] == ""
        and attrs["owner"] == "unknown",
    )
    check(
        "H2 stałe schematu",
        attrs["evidence_scope"] == "aggregate_system_power"
        and attrs["configuration_acknowledgement_scope"] == "master_fc03"
        and attrs["individual_inverter_acknowledgement"] == "unavailable"
        and attrs["formula"] == "P_battery = P_grid + P_load - P_pv"
        and attrs["transition_grace_seconds"] == 20
        and attrs["candidate_generations"] == 5
        and attrs["required_stable_generations"] == 3,
    )
    check(
        "H3 domyślne horyzontu",
        attrs["verification_horizon_seconds"] == 135
        and attrs["sample_count"] == 0
        and attrs["samples_kw"] == []
        and attrs["topology_known"] is False,
    )
    payload = {
        "result": "verified",
        "phase": "transition",
        "reason": "ok",
        "transaction_id": "tx1",
        "expected_power_kw": 10.0,
        "samples_kw": [1.0, 2.0],
        "sample_count": 2,
        "topology_known": True,
        "authoritative_expected_power": True,
        "completed_at": "2026-10-18T20:00:00+00:00",
    }
    state, attrs = plan.parse_physical_response(payload)
    check(
        "H4 przekazanie pól",
        state == "verified"
        and attrs["phase"] == "transition"
        and attrs["transaction_id"] == "tx1"
        and attrs["expected_power_kw"] == 10.0
        and attrs["samples_kw"] == [1.0, 2.0],
    )
    check(
        "H5 pusty result → not_evaluable (default(true))",
        plan.parse_physical_response({"result": ""})[0] == "not_evaluable",
    )
    check(
        "H6 0,0 przechodzi (default bez boolean)",
        plan.parse_physical_response({"expected_power_kw": 0})[1]["expected_power_kw"] == 0,
    )
    check(
        "H7 nieznane klucze pomijane",
        "evil" not in plan.parse_physical_response({"evil": 1})[1],
    )


def test_i_auto_uzbrojenie():
    check(
        "I1 warunki OK",
        plan.auto_arm_allowed(auto_arm_on=True, conflict_on=False, hw_mode="self_use")
        is True,
    )
    check(
        "I2 konflikt blokuje",
        plan.auto_arm_allowed(auto_arm_on=True, conflict_on=True, hw_mode="self_use")
        is False,
    )
    check(
        "I3 off_grid blokuje",
        plan.auto_arm_allowed(auto_arm_on=True, conflict_on=False, hw_mode="off_grid")
        is False,
    )
    check(
        "I4 nieznany tryb przechodzi (parytet YAML)",
        plan.auto_arm_allowed(auto_arm_on=True, conflict_on=False, hw_mode="unknown")
        is True,
    )
    check(
        "I5 wyłączony auto_arm",
        plan.auto_arm_allowed(auto_arm_on=False, conflict_on=False, hw_mode="self_use")
        is False,
    )
    check(
        "I6 grid_loss blokuje auto-arm",
        plan.auto_arm_allowed(auto_arm_on=True, conflict_on=False,
                              hw_mode="self_use", grid_loss="voltage")
        is False,
    )
    check(
        "I7 brak grid_loss -> auto-arm OK",
        plan.auto_arm_allowed(auto_arm_on=True, conflict_on=False,
                              hw_mode="self_use", grid_loss=None)
        is True,
    )


def test_j_trajektoria_planu():
    """Sekcja J: trajektoria planu jako bloki kanoniczne (kontrakt aurora)."""
    check("J brak sekwencji -> brak blokow", plan.plan_timeline(inp()) == [])

    seq = [
        {"date": "2026-10-21T18:30:00+02:00", "p_batt_forecast": "-500"},
        {"date": "2026-10-21T19:30:00+02:00", "p_batt_forecast": "800"},
        {"date": "2026-10-21T20:30:00+02:00", "p_batt_forecast": "0"},
    ]
    soc = [
        {"date": "2026-10-21T18:30:00+02:00", "soc_batt_forecast": "55.5"},
        {"date": "2026-10-21T19:30:00+02:00", "soc_batt_forecast": "54.0"},
    ]
    blocks = plan.plan_timeline(inp(p_batt_seq=seq, soc_batt_seq=soc))
    check("J trzy bloki", len(blocks) == 3)
    check(
        "J blok 1: ladowanie z sieci -> tariff",
        blocks[0]["selected_action"] == "tariff_battery_charge"
        and blocks[0]["selected_policy"] == "tariff",
    )
    check(
        "J blok 2: sprzedaz -> rce",
        blocks[1]["selected_action"] == "rce_export"
        and blocks[1]["selected_policy"] == "rce",
    )
    check(
        "J blok 3: zuzycie wlasne -> none",
        blocks[2]["selected_action"] == "none"
        and blocks[2]["selected_policy"] == "none",
    )
    check(
        "J granice blokow sa ciagle",
        blocks[0]["ends_at"] == "2026-10-21T19:30:00+02:00"
        and blocks[1]["ends_at"] == "2026-10-21T20:30:00+02:00",
    )
    check("J ostatni blok ma +1h", blocks[2]["ends_at"] == "2026-10-21T21:30:00+02:00")
    check("J SOC dolaczony po dacie", blocks[0].get("soc") == 55.5)
    check("J SOC brak dla nieznanej daty", "soc" not in blocks[2])
    check("J moc w watach", blocks[1].get("power_w") == 800.0)
    check("J tryb planu w bloku", blocks[1].get("mode") == "grid_discharge")

    table = {
        "none": "none",
        "rce_export": "rce",
        "pv_charge_hold": "rce",
        "tariff_battery_charge": "tariff",
        "tariff_grid_support": "tariff",
        "tariff_grid_support_and_charge": "tariff",
        "rcm_absorb_pv": "rcm",
        "rcm_limit_export": "rcm",
        "rcm_pre_discharge": "rcm",
    }
    bad = [b for b in blocks if table.get(b["selected_action"]) != b["selected_policy"]]
    check("J wszystkie pary akcja/polityka sa poprawne", not bad)
    check(
        "J mapa trybow pokrywa wszystkie tryby planu",
        set(plan.PLAN_ACTION_BY_MODE) == {"grid_discharge", "grid_charge", "self_use", "standby"},
    )

    broken = plan.plan_timeline(
        inp(p_batt_seq=[{"date": "x"}, {"p_batt_forecast": "-1000"}, None])
    )
    check("J uszkodzone elementy pominiete", broken == [])

    mixed = plan.plan_timeline(
        inp(
            p_batt_seq=[
                {"date": "2026-10-21T18:30:00+02:00", "p_batt_forecast": "abc"},
                {"date": "2026-10-21T19:30:00+02:00", "p_batt_forecast": "100"},
            ]
        )
    )
    check("J element z nieparsowalna moca pominiety", len(mixed) == 1)


def test_l_bms_cap():
    """Sekcja L: BMS cap (limit prądem BMS × napięcie).
    
    Sprawdza, że power_percent jest ograniczony przez:
    - grid_charge: min(plan_pp, V * I_chg_max / (system_kW * 10))
    - grid_discharge: min(plan_pp, V * I_dis_max * 0.95 / (system_kW * 10))
    Gdy dane BMS brak/stale → state = 'standby', detail = 'bms_limit_stale'.
    """
    # Podstawowe dane: 10 kW system, 51.2 V, I_chg=100A, I_dis=100A
    # BMS charge limit = 51.2 * 100 / 1000 = 5.12 kW → 51.2 %
    # BMS discharge limit = 51.2 * 100 / 1000 * 0.95 = 4.864 kW → 48.6 %
    base_kw = dict(
        system_power_kw=10.0,
        battery_voltage_v=51.2,
        max_charge_current_a=100.0,
        max_discharge_current_a=100.0,
        bms_data_fresh=True,
    )
    
    # grid_charge: plan 7500 W (75 %), cap 51.2 % → capped 51.2 %
    r = plan.compute_plan(inp(p_batt_raw="-7500", **base_kw))
    check("L1 grid_charge capped by BMS", r.state == "grid_charge" and r.power_percent == 51.2)
    
    # grid_discharge: plan 7500 W (75 %), cap 48.6 % → capped 48.6 %
    r = plan.compute_plan(inp(p_batt_raw="7500", p_grid_raw="-500", **base_kw))
    check("L2 grid_discharge capped by BMS", r.state == "grid_discharge" and r.power_percent == 48.6)
    
    # self_use (|pb| < 100 W) → nie ma capu BMS
    r = plan.compute_plan(inp(p_batt_raw="50", **base_kw))
    check("L3 self_use nie ma BMS cap", r.state == "self_use" and r.power_percent == 0.5)
    
    # Brak danych BMS → standby, detail = bms_limit_stale
    r = plan.compute_plan(inp(p_batt_raw="-7500", **{**base_kw, "bms_data_fresh": False}))
    check("L4 brak BMS → standby bms_limit_stale", r.state == "standby" and r.detail == "bms_limit_stale")
    
    # Brak prądu ładowania → standby
    r = plan.compute_plan(inp(p_batt_raw="-7500", **{**base_kw, "max_charge_current_a": None}))
    check("L5 brak I_chg → standby bms_limit_stale", r.state == "standby" and r.detail == "bms_limit_stale")
    
    # Brak prądu rozładowania → standby
    r = plan.compute_plan(inp(p_batt_raw="7500", p_grid_raw="-500", **{**base_kw, "max_discharge_current_a": None}))
    check("L6 brak I_dis → standby bms_limit_stale", r.state == "standby" and r.detail == "bms_limit_stale")
    
    # Brak napięcia → standby
    r = plan.compute_plan(inp(p_batt_raw="-7500", **{**base_kw, "battery_voltage_v": None}))
    check("L7 brak V → standby bms_limit_stale", r.state == "standby" and r.detail == "bms_limit_stale")
    
    # Plan poniżej capu → nie jest obcinany
    r = plan.compute_plan(inp(p_batt_raw="-3000", **base_kw))  # 30 % < 51.2 %
    check("L8 plan poniżej capu → nieobcinany", r.power_percent == 30.0)
    
    # Plan powyżej capu → obcinany do capu
    r = plan.compute_plan(inp(p_batt_raw="-6000", **base_kw))  # 60 % > 51.2 %
    check("L9 plan powyżej capu → obcinany", r.power_percent == 51.2)
    
    # Różne napięcia → różne capy
    r50 = plan.compute_plan(inp(p_batt_raw="-7500", **{**base_kw, "battery_voltage_v": 50.0}))  # 50.0 %
    r52 = plan.compute_plan(inp(p_batt_raw="-7500", **{**base_kw, "battery_voltage_v": 52.0}))  # 52.0 %
    check("L10 wyższe napięcie → wyższy cap", r50.power_percent < r52.power_percent)
    
    # Discharge efficiency factor 0.95
    r = plan.compute_plan(inp(p_batt_raw="5000", p_grid_raw="-500", **base_kw))
    expected_dis = round(51.2 * 100 / 1000 * 0.95 / 10 * 100, 1)  # 48.6
    check("L11 discharge efficiency 0.95", r.power_percent == expected_dis)

    # Rozładowanie bez eksportu (p_grid >= 0) → self_use, więc brak BMS
    # nie blokuje decyzji i nie ma capa BMS.
    r = plan.compute_plan(
        inp(
            p_batt_raw="7500",
            p_grid_raw="500",
            **{**base_kw, "bms_data_fresh": False},
        )
    )
    check(
        "L12 brak BMS + brak eksportu → self_use(discharge_to_load)",
        r.state == "self_use"
        and r.detail == "discharge_to_load"
        and r.power_percent == 75.0,
    )


def test_m_slot_api():
    """decision_slot_from_api: klucze EMHASS i wybór bieżącego slotu."""
    from datetime import datetime, timezone

    now = datetime(2026, 11, 3, 19, 45, tzinfo=timezone.utc)
    slots = [
        {
            "timestamp": "2026-11-03T19:00:00Z",
            "P_batt": 1000.0,
            "P_grid": -500.0,
            "SOC_opt": 0.55,
        },
        {
            "timestamp": "2026-11-03T19:30:00Z",
            "P_batt": -2000.0,
            "P_grid": 700.0,
            "SOC_opt": 0.60,
        },
        {
            "timestamp": "2026-11-03T20:00:00Z",
            "P_batt": 3000.0,
            "P_grid": -900.0,
            "SOC_opt": 0.65,
        },
    ]
    d = plan.decision_slot_from_api(slots, now)
    check("M1 wybiera bieżący slot (19:30)", d is not None and d.p_batt_w == -2000.0)
    check("M2 p_grid z P_grid", d is not None and d.p_grid_w == 700.0)
    check("M3 sekwencja od bieżącego slotu", d is not None and len(d.p_batt_seq) == 2)
    check(
        "M4 SOC_opt jako procent",
        d is not None and d.soc_batt_seq[0]["soc_batt_forecast"] == 60.0,
    )
    legacy = [{"timestamp": "2026-11-03T19:30:00Z", "p_batt": 500.0}]
    d = plan.decision_slot_from_api(legacy, now)
    check("M5 fallback małych kluczy", d is not None and d.p_batt_w == 500.0)


def test_n_rozladowanie_bez_eksportu():
    """Sekcja N: rozładowanie bez eksportu → self_use (wariant A).

    Gdy plan przewiduje rozładowanie baterii, ale nie eksport (p_grid >= 0),
    most wybiera tryb 0 (`self_use`): falownik pokrywa dom z baterii i nie
    oddaje nadwyżki do sieci. `grid_discharge` (tryb 5) tylko przy realnym
    eksporcie (p_grid < 0), bo tryb 5 wypycha nadwyżkę do sieci.
    """
    base_kw = dict(
        system_power_kw=10.0,
        battery_voltage_v=51.2,
        max_charge_current_a=100.0,
        max_discharge_current_a=100.0,
        bms_data_fresh=True,
    )
    r = plan.compute_plan(inp(p_batt_raw="2000", p_grid_raw="0", **base_kw))
    check(
        "N1 p_grid=0 → self_use(discharge_to_load)",
        r.state == "self_use" and r.detail == "discharge_to_load",
    )
    r = plan.compute_plan(inp(p_batt_raw="2000", p_grid_raw="750", **base_kw))
    check(
        "N2 p_grid>0 → self_use(discharge_to_load)",
        r.state == "self_use" and r.detail == "discharge_to_load",
    )
    r = plan.compute_plan(inp(p_batt_raw="2000", p_grid_raw="-1", **base_kw))
    check(
        "N3 p_grid<0 → grid_discharge(discharge)",
        r.state == "grid_discharge" and r.detail == "discharge",
    )
    r = plan.compute_plan(inp(p_batt_raw="-2000", p_grid_raw="0", **base_kw))
    check(
        "N4 ładowanie bez zmian → grid_charge(charge)",
        r.state == "grid_charge" and r.detail == "charge",
    )
    r = plan.compute_plan(inp(p_batt_raw="0", p_grid_raw="0", **base_kw))
    check("N5 pb=0 nadal idle", r.state == "self_use" and r.detail == "idle")

    # Ścieżka API: P_grid z bieżącego slotu wyznacza decyzję.
    from datetime import datetime, timezone

    now = datetime(2026, 11, 5, 12, 0, tzinfo=timezone.utc)
    slots = [
        {
            "timestamp": "2026-11-05T12:00:00Z",
            "P_batt": 2000.0,
            "P_grid": 0.0,
            "SOC_opt": 0.60,
        },
        {
            "timestamp": "2026-11-05T12:30:00Z",
            "P_batt": 2000.0,
            "P_grid": -900.0,
            "SOC_opt": 0.55,
        },
    ]
    d = plan.decision_slot_from_api(slots, now)
    r = plan.compute_plan(inp(decision_slot=d, **base_kw))
    check(
        "N6 slot API z P_grid=0 → self_use",
        d is not None
        and r.state == "self_use"
        and r.detail == "discharge_to_load",
    )


def test_o_planowane_bloki_eeprom():
    """Sekcja O: symulacja bloków EEPROM (tryb + moc + próg SOC)."""
    # Próg stopu w blokach: koniec przebiegu ładowania (19:30 → 60).
    seq = [
        {"date": "2026-10-21T18:30:00+02:00", "p_batt_forecast": "-5000"},
        {"date": "2026-10-21T19:30:00+02:00", "p_batt_forecast": "-5000"},
        {"date": "2026-10-21T20:30:00+02:00", "p_batt_forecast": "0"},
        {"date": "2026-10-21T21:30:00+02:00", "p_batt_forecast": "5000"},
    ]
    soc = [
        {"date": "2026-10-21T18:30:00+02:00", "soc_batt_forecast": "40"},
        {"date": "2026-10-21T19:30:00+02:00", "soc_batt_forecast": "60"},
        {"date": "2026-10-21T20:30:00+02:00", "soc_batt_forecast": "60"},
        {"date": "2026-10-21T21:30:00+02:00", "soc_batt_forecast": "50"},
    ]
    blocks = plan.plan_timeline(inp(p_batt_seq=seq, soc_batt_seq=soc))
    check(
        "O1 próg ładowania = SOC końca przebiegu",
        blocks[0].get("stop_soc") == 60.0 and blocks[1].get("stop_soc") == 60.0,
    )
    check("O2 brak progu poza epizodem", "stop_soc" not in blocks[2])
    check(
        "O3 próg rozładowania z ostatniego slotu",
        blocks[3].get("stop_soc") == 50.0,
    )

    # Ten sam slot w publikacji (offset) i API (Z) — dopasowanie po czasie.
    api_soc = [
        {"date": "2026-10-21T16:30:00Z", "soc_batt_forecast": "41"},
    ]
    mixed = plan.plan_timeline(inp(p_batt_seq=seq[:1], soc_batt_seq=api_soc))
    check("O4 SOC dopasowany po czasie (offset vs Z)", mixed[0].get("soc") == 41.0)

    def count(**kw):
        return plan.planned_write_blocks(
            inp(p_batt_seq=seq, soc_batt_seq=soc, **kw.pop("inp_kw", {})),
            cadence_s=kw.pop("cadence_s", 600.0),
            power_deadband_pp=kw.pop("power_deadband_pp", 10.0),
            **kw,
        )

    # Readbacki już zgodne: wejście w ładowanie = sam tryb, wyjście też.
    # Ostatni blok rozładowania to `bridge_mode=self_use` (brak p_grid),
    # więc nie dochodzi zapis trybu rozładowania.
    check("O5 wejście/wyjście bez zapisu parametrów", count(
        charge_pp_rb=50.0,
        charge_stop_rb=60.0,
        discharge_pp_rb=50.0,
        discharge_stop_rb=50.0,
    ) == 2)
    # Inny próg w rejestrze: przy wejściu dochodzi zapis progu.
    check("O6 próg przy wejściu w epizod", count(
        charge_pp_rb=50.0,
        charge_stop_rb=70.0,
        discharge_pp_rb=50.0,
        discharge_stop_rb=50.0,
    ) == 3)
    # Dryf celu w trakcie przebiegu nie jest liczony per slot (zatrzask).
    check("O7 jeden zapis progu na epizod, nie na slot", count(
        charge_pp_rb=50.0,
        charge_stop_rb=70.0,
        discharge_pp_rb=50.0,
        discharge_stop_rb=50.0,
        cadence_s=600.0,
    ) == 3)
    # Zmiana mocy w środku przebiegu to osobny blok.
    seq_power = [
        {"date": "2026-10-21T18:30:00+02:00", "p_batt_forecast": "-5000"},
        {"date": "2026-10-21T19:30:00+02:00", "p_batt_forecast": "-8000"},
        {"date": "2026-10-21T20:30:00+02:00", "p_batt_forecast": "0"},
    ]
    blocks_power = plan.planned_write_blocks(
        inp(p_batt_seq=seq_power, soc_batt_seq=soc[:3]),
        cadence_s=600.0,
        power_deadband_pp=10.0,
        charge_pp_rb=50.0,
        charge_stop_rb=60.0,
    )
    check("O8 zmiana mocy w epizodzie = osobny blok", blocks_power == 3)
    # Kadencja 600 s blokuje wyjście z epizodu 4 min po wejściu.
    seq_fast = [
        {"date": "2026-10-21T18:30:00+02:00", "p_batt_forecast": "-5000"},
        {"date": "2026-10-21T18:32:00+02:00", "p_batt_forecast": "-5000"},
        {"date": "2026-10-21T18:34:00+02:00", "p_batt_forecast": "0"},
    ]
    fast_soc = [
        {"date": "2026-10-21T18:30:00+02:00", "soc_batt_forecast": "40"},
        {"date": "2026-10-21T18:32:00+02:00", "soc_batt_forecast": "60"},
        {"date": "2026-10-21T18:34:00+02:00", "soc_batt_forecast": "60"},
    ]
    fast = plan.planned_write_blocks(
        inp(p_batt_seq=seq_fast, soc_batt_seq=fast_soc),
        cadence_s=600.0,
        power_deadband_pp=10.0,
        charge_pp_rb=50.0,
        charge_stop_rb=60.0,
    )
    check("O9 bramka E scala transakcje w kadencji", fast == 1)
    fast_open = plan.planned_write_blocks(
        inp(p_batt_seq=seq_fast, soc_batt_seq=fast_soc),
        cadence_s=0.0,
        power_deadband_pp=10.0,
        charge_pp_rb=50.0,
        charge_stop_rb=60.0,
    )
    check("O9b bez kadencji widać obie transakcje", fast_open == 2)
    # Horyzont 1 h ucina wyjście z epizodu (20:30).
    check("O10 horyzont ogranicza symulację", count(
        charge_pp_rb=50.0, charge_stop_rb=60.0, horizon_h=1.0
    ) == 1)
    # Tryb sprzętowy zablokowany — most stoi.
    check("O11 off_grid → zero zapisów", count(
        inp_kw={"hw_mode": "off_grid"}
    ) == 0)
    # Epizod niewykonalny (SOC 50, próg 50) → self_use, brak zapisu.
    seq_flat = [
        {"date": "2026-10-21T21:30:00+02:00", "p_batt_forecast": "5000"},
    ]
    flat = plan.planned_write_blocks(
        inp(p_batt_seq=seq_flat, soc_batt_seq=soc[3:]),
        cadence_s=600.0,
        power_deadband_pp=10.0,
        discharge_pp_rb=50.0,
        discharge_stop_rb=50.0,
    )
    check("O12 próg mniej niż 5 pp od SOC → brak epizodu", flat == 0)


def test_p_wlasciciel_cyklu_balansowania():
    """Zatrzask własności: cykl b2 trwa także w holdzie, bez skryptu."""
    check("P1 aktywny skrypt → cykl trwa", plan.balancing_cycle_active(True, "IDLE"))
    check(
        "P2 HOLDING → cykl trwa mimo braku skryptu",
        plan.balancing_cycle_active(False, "HOLDING"),
    )
    check(
        "P3 RESTORE_FAILED → własność zatrzymana",
        plan.balancing_cycle_active(False, "RESTORE_FAILED"),
    )
    check(
        "P4 RECOVERY_REQUIRED → własność zatrzymana",
        plan.balancing_cycle_active(False, "RECOVERY_REQUIRED"),
    )
    check(
        "P5 TERMINAL → brak własności",
        not plan.balancing_cycle_active(False, "TERMINAL"),
    )
    check(
        "P6 IDLE → brak własności",
        not plan.balancing_cycle_active(False, "IDLE"),
    )
    check(
        "P7 brak danych → tylko active",
        not plan.balancing_cycle_active(False, None),
    )


def main() -> int:
    sections = [
        ("A stan planu", test_a_stan_planu),
        ("B atrybuty planu", test_b_atrybuty),
        ("C trajektoria horyzontu", test_c_trajektoria),
        ("D tryb sprzętowy", test_d_tryb_sprzetowy),
        ("E obciążenie", test_e_obciazenie),
        ("F właściciel/konflikt", test_f_wlasciciel_konflikt),
        ("G status", test_g_status),
        ("H zdarzenie weryfikatora", test_h_zdarzenie_weryfikatora),
        ("I auto-uzbrojenie", test_i_auto_uzbrojenie),
        ("J trajektoria planu (bloki)", test_j_trajektoria_planu),
        ("K system_power_kw (mianownik 100 %)", test_k_system_power_kw),
        ("L BMS cap (limit prądem BMS)", test_l_bms_cap),
        ("M slot API", test_m_slot_api),
        ("N rozładowanie bez eksportu", test_n_rozladowanie_bez_eksportu),
        ("O planowane bloki EEPROM", test_o_planowane_bloki_eeprom),
        ("P właściciel cyklu balansowania", test_p_wlasciciel_cyklu_balansowania),
    ]
    for name, fn in sections:
        fn()
        print(f"--- sekcja {name}: OK")
    print(f"WEKTORY OK: {PASSED} asercji")
    return 0


if __name__ == "__main__":
    sys.exit(main())
