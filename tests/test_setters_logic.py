#!/usr/bin/env python3
"""Wektory offline E3: czysta logika seterów (`write.py`).

Uruchomienie: `python3 tests/test_setters_logic.py` (bez pytest; stdlib).

Moduły integracji importowane są przez shim pakietu (`emhass_hoymiles_bridge`
z `__path__` wskazującym katalog integracji), dzięki czemu relative importy
`.const` / `.plan` działają bez instalacji i bez importów Home Assistant.
"""
from __future__ import annotations

import asyncio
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
logic = _load("write")

PASS = 0


def ok(condition: bool, label: str) -> None:
    global PASS
    assert condition, label
    PASS += 1


def ems_snapshot(**overrides):
    snap = {
        "supported": "1",
        "ems_generation": "1000",
        "topology_generation": "2000",
        "ems_age": 10.0,
        "topology_age": 10.0,
    }
    for role in const.EMS_TUPLE_READBACK_ROLES:
        snap[role] = "50"
    snap[const.RAW_EMS_MODE_READBACK_CODE] = "0"
    snap.update(overrides)
    return snap


def ems_expected(**overrides):
    expected = {role: 50.0 for role in const.EMS_TUPLE_READBACK_ROLES}
    expected[const.RAW_EMS_MODE_READBACK_CODE] = 0
    expected.update(overrides)
    return expected


# --------------------------------------------------------------- generacje
def test_generation_rollover() -> None:
    ok(logic.generation_after_not_older(100.0, 100.0), "after_not_older: równa")
    ok(logic.generation_after_not_older(100.0, 101.0), "after_not_older: większa")
    ok(not logic.generation_after_not_older(100.0, 99.0), "after_not_older: mniejsza")
    ok(
        logic.generation_after_not_older(16_000_000.0, 1.0),
        "after_not_older: rollover",
    )
    ok(
        not logic.generation_after_not_older(16_000_000.0, 0.0),
        "after_not_older: rollover do 0 odrzucony",
    )
    ok(
        not logic.generation_after_not_older(15_999_999.0, 1.0),
        "after_not_older: brak rolloveru poniżej progu",
    )

    ok(logic.generation_newer_than(100.0, 101.0), "newer_than: większa")
    ok(not logic.generation_newer_than(100.0, 100.0), "newer_than: równa")
    ok(not logic.generation_newer_than(100.0, 99.0), "newer_than: mniejsza")
    ok(logic.generation_newer_than(16_000_000.0, 1.0), "newer_than: rollover")
    ok(not logic.generation_newer_than(16_000_000.0, 0.0), "newer_than: 0 odrzucone")
    ok(
        not logic.generation_newer_than(15_999_999.0, 1.0),
        "newer_than: brak rolloveru poniżej progu",
    )

    ok(logic.mode_code_for("self_use") == 0, "kod: self_use -> 0")
    ok(logic.mode_code_for("off_grid") == 3, "kod: off_grid -> 3")
    ok(logic.mode_code_for("grid_charge") == 4, "kod: grid_charge -> 4")
    ok(logic.mode_code_for("grid_discharge") == 5, "kod: grid_discharge -> 5")
    ok(logic.mode_code_for("bogus") is None, "kod: nieznana opcja -> None")


# ------------------------------------------------------- bramka i ACK wait
def test_epoch_gate() -> None:
    gate = logic.EpochGate()
    first = gate.begin()
    ok(gate.is_current(first), "epoch: bieżąca po begin")
    second = gate.begin()
    ok(not gate.is_current(first), "epoch: starsza unieważniona")
    ok(gate.is_current(second), "epoch: nowsza bieżąca")


def test_ack_wait() -> None:
    async def scenario() -> None:
        gate = logic.EpochGate()
        epoch = gate.begin()
        wait = logic.AckWait(gate, epoch)

        outcome = await wait.wait(lambda: True, timeout_s=0.2, poll_s=0.01)
        ok(outcome == "acked", "ack: predykat gotowy od razu")

        outcome = await wait.wait(lambda: False, timeout_s=0.05, poll_s=0.01)
        ok(outcome == "timeout", "ack: brak predykatu -> timeout")

        flag = {"ready": False}

        async def flip() -> None:
            await asyncio.sleep(0.02)
            flag["ready"] = True

        task = asyncio.create_task(flip())
        outcome = await wait.wait(lambda: flag["ready"], timeout_s=0.5, poll_s=0.01)
        await task
        ok(outcome == "acked", "ack: predykat po zmianie")

        gate.begin()
        outcome = await wait.wait(lambda: False, timeout_s=0.3, poll_s=0.01)
        ok(outcome == "preempted", "ack: nowsza epoka przerywa oczekiwanie")

    asyncio.run(scenario())


# ---------------------------------------------------------------- preflight
def test_ems_preflight() -> None:
    ok(not logic.ems_preflight_reasons(ems_snapshot()), "preflight: pełny snapshot OK")

    reasons = logic.ems_preflight_reasons(ems_snapshot(supported="0"))
    ok("readback_not_supported" in reasons, "preflight: brak wsparcia odczytu")

    reasons = logic.ems_preflight_reasons(
        ems_snapshot(**{const.RAW_EMS_MODE_READBACK_CODE: "unknown"})
    )
    ok(
        f"readback_not_numeric:{const.RAW_EMS_MODE_READBACK_CODE}" in reasons,
        "preflight: odczyt nieliczbowy",
    )

    reasons = logic.ems_preflight_reasons(ems_snapshot(ems_generation="unknown"))
    ok("ems_generation_not_numeric" in reasons, "preflight: generacja EMS nieliczbowa")

    reasons = logic.ems_preflight_reasons(
        ems_snapshot(topology_generation="unknown")
    )
    ok(
        "topology_generation_not_numeric" in reasons,
        "preflight: generacja topologii nieliczbowa",
    )

    reasons = logic.ems_preflight_reasons(ems_snapshot(ems_age=200.0))
    ok("ems_generation_stale" in reasons, "preflight: generacja EMS za stara")

    reasons = logic.ems_preflight_reasons(ems_snapshot(ems_age=-6.0))
    ok("ems_generation_stale" in reasons, "preflight: generacja EMS z przyszłości")

    reasons = logic.ems_preflight_reasons(ems_snapshot(topology_age=500.0))
    ok("topology_generation_stale" in reasons, "preflight: topologia za stara")


def test_off_grid_guard() -> None:
    ok(
        logic.off_grid_guard_reasons(
            "off_grid", ems_snapshot(**{const.RAW_EMS_MODE_READBACK_CODE: "3"}), "off_grid"
        )
        == [],
        "guard: off_grid omija warunek",
    )
    reasons = logic.off_grid_guard_reasons(
        "self_use",
        ems_snapshot(**{const.RAW_EMS_MODE_READBACK_CODE: "3"}),
        "grid_discharge",
    )
    ok("mode_is_off_grid" in reasons, "guard: odczyt any=off_grid blokuje")

    reasons = logic.off_grid_guard_reasons(
        "self_use", ems_snapshot(), "off_grid"
    )
    ok("hardware_mode_off_grid" in reasons, "guard: hardware mode off_grid blokuje")

    ok(
        logic.off_grid_guard_reasons("self_use", ems_snapshot(), "self_use") == [],
        "guard: czysty stan przechodzi",
    )

    reasons = logic.off_grid_guard_reasons("self_use", ems_snapshot(), "self_use", "voltage")
    ok("grid_loss:voltage" in reasons, "guard: grid_loss blokuje zapis")

    ok(
        logic.off_grid_guard_reasons("self_use", ems_snapshot(), "self_use", None) == [],
        "guard: brak grid_loss -> czysty stan",
    )


def test_tuple_match() -> None:
    ok(
        not logic.ems_tuple_match_reasons(ems_expected(), ems_snapshot()),
        "tuple: zgodna krotka",
    )

    reasons = logic.ems_tuple_match_reasons(
        ems_expected(),
        ems_snapshot(**{const.RAW_EMS_MODE_READBACK_CODE: "3"}),
    )
    ok("mode" in reasons, "tuple: niezgodny tryb")

    actual = ems_snapshot(**{const.RAW_EMS_BACKUP_SOC_READBACK: "50.5"})
    reasons = logic.ems_tuple_match_reasons(ems_expected(), actual)
    ok(const.RAW_EMS_BACKUP_SOC_READBACK in reasons, "tuple: SOC poza ±0,5")

    actual = ems_snapshot(**{const.RAW_EMS_MAXIMUM_CHARGE_POWER_READBACK: "50.06"})
    reasons = logic.ems_tuple_match_reasons(ems_expected(), actual)
    ok(
        const.RAW_EMS_MAXIMUM_CHARGE_POWER_READBACK in reasons,
        "tuple: moc poza ±0,05",
    )

    actual = ems_snapshot(**{const.RAW_EMS_MAXIMUM_CHARGE_POWER_READBACK: "50.04"})
    ok(
        not logic.ems_tuple_match_reasons(ems_expected(), actual),
        "tuple: moc w tolerancji ±0,05",
    )


def test_ems_ack() -> None:
    expected = ems_expected()

    ok(
        not logic.ems_ack_reasons(
            ems_snapshot(ems_generation="101"),
            generation_before=100.0,
            generation_after=100.0,
            expected=expected,
        ),
        "ack EMS: nowsza generacja + krotka",
    )

    reasons = logic.ems_ack_reasons(
        ems_snapshot(ems_generation="100"),
        generation_before=99.0,
        generation_after=100.0,
        expected=expected,
    )
    ok("generation_not_newer" in reasons, "ack EMS: generacja nie nowsza")

    reasons = logic.ems_ack_reasons(
        ems_snapshot(ems_generation="101"),
        generation_before=100.0,
        generation_after=99.0,
        expected=expected,
    )
    ok(
        "generation_after_older_than_before" in reasons,
        "ack EMS: generacja po zapisie starsza niż przed",
    )

    reasons = logic.ems_ack_reasons(
        ems_snapshot(
            ems_generation="101", **{const.RAW_EMS_MODE_READBACK_CODE: "5"}
        ),
        generation_before=100.0,
        generation_after=100.0,
        expected=expected,
    )
    ok("mode" in reasons, "ack EMS: krotka niezgodna (tryb)")

    ok(
        not logic.ems_ack_reasons(
            ems_snapshot(ems_generation="1"),
            generation_before=16_000_000.0,
            generation_after=16_000_001.0,
            expected=expected,
        ),
        "ack EMS: rollover 16 M akceptowany",
    )


# ------------------------------------------------------------ grupy RCEm/GCF
def test_readback_group_preflight() -> None:
    gen_role = const.RAW_BATTERY_CHARGE_POWER_READBACK_GENERATION
    snapshot = {
        "supported": "1",
        gen_role: "7",
        const.RAW_PARALLEL_TOPOLOGY_READBACK_GENERATION: "5",
        "value": 50.0,
    }
    ok(
        not logic.readback_group_preflight_reasons(snapshot, gen_role),
        "preflight grupy: komplet OK",
    )

    reasons = logic.readback_group_preflight_reasons(
        {**snapshot, "supported": "0"}, gen_role
    )
    ok("readback_not_supported" in reasons, "preflight grupy: brak wsparcia")

    reasons = logic.readback_group_preflight_reasons(
        {**snapshot, gen_role: "unknown"}, gen_role
    )
    ok(
        f"generation_not_numeric:{gen_role}" in reasons,
        "preflight grupy: generacja nieliczbowa",
    )


def test_readback_group_ack() -> None:
    gen_role = const.RAW_BATTERY_CHARGE_POWER_READBACK_GENERATION
    readback_role = const.RAW_BATTERY_MAX_CHARGE_POWER_READBACK

    ok(
        not logic.readback_group_ack_reasons(
            {"supported": "1", gen_role: "8"},
            gen_role,
            "7",
            readback_role,
            "50.0",
            50.0,
        ),
        "ack grupy: nowsza generacja + odczyt",
    )

    reasons = logic.readback_group_ack_reasons(
        {"supported": "1", gen_role: "7"},
        gen_role,
        "7",
        readback_role,
        "50.0",
        50.0,
    )
    ok("generation_not_newer" in reasons, "ack grupy: generacja równa po zapisie")

    reasons = logic.readback_group_ack_reasons(
        {"supported": "1", gen_role: "unknown"},
        gen_role,
        "7",
        readback_role,
        "50.0",
        50.0,
    )
    ok("generation_missing" in reasons, "ack grupy: generacja nieznana")

    reasons = logic.readback_group_ack_reasons(
        {"supported": "1", gen_role: "8"},
        gen_role,
        "7",
        readback_role,
        "50.2",
        50.0,
    )
    ok(
        f"readback_mismatch:{readback_role}" in reasons,
        "ack grupy: odczyt poza ±0,05",
    )


# ---------------------------------------------------------------- weryfikator
def test_verifier_request() -> None:
    ok(
        not logic.verifier_request_reasons(
            transaction_id="abcdefgh",
            transaction_started_epoch=1.0,
            latched_esp_uptime_seconds=200.0,
            owner="manual",
        ),
        "weryfikator: poprawne zlecenie",
    )

    reasons = logic.verifier_request_reasons(
        transaction_id="abc",
        transaction_started_epoch=1.0,
        latched_esp_uptime_seconds=200.0,
        owner="manual",
    )
    ok("transaction_id_too_short" in reasons, "weryfikator: za krótki tid")

    reasons = logic.verifier_request_reasons(
        transaction_id="abcdefgh",
        transaction_started_epoch=0.0,
        latched_esp_uptime_seconds=200.0,
        owner="manual",
    )
    ok("transaction_started_invalid" in reasons, "weryfikator: zły start")

    reasons = logic.verifier_request_reasons(
        transaction_id="abcdefgh",
        transaction_started_epoch=1.0,
        latched_esp_uptime_seconds=100.0,
        owner="manual",
    )
    ok("latched_uptime_too_low" in reasons, "weryfikator: uptime < 180 s")

    reasons = logic.verifier_request_reasons(
        transaction_id="abcdefgh",
        transaction_started_epoch=1.0,
        latched_esp_uptime_seconds=200.0,
        owner="emhass",
    )
    ok("owner_not_allowed:emhass" in reasons, "weryfikator: nieznany właściciel")


def sample(
    generation,
    battery_kw,
    grid_kw=1.0,
    uptime=1000.0,
    battery_reported=2000.0,
    grid_reported=2000.0,
):
    return logic.ResponseSample(
        generation=generation,
        esp_uptime=uptime,
        battery_kw=battery_kw,
        grid_kw=grid_kw,
        battery_reported=battery_reported,
        grid_reported=grid_reported,
    )


def verdict(samples, **overrides):
    kwargs = dict(
        baseline_generation=10.0,
        collection_baseline_generation=12.0,
        started_epoch=1000.0,
        latched_uptime=500.0,
        expected_kw=0.0,
        authoritative=False,
        hardware_mode_now="grid_discharge",
        esp_uptime_after_grace=1000.0,
        esp_uptime_now=1100.0,
        transition_entry_kw=0.0,
        transition_grace_kw=0.0,
        machines_type_now=1,
        machine_count_now=2,
        latched_machine_type=1,
        latched_machine_count=2,
    )
    kwargs.update(overrides)
    return logic.evaluate_response(samples, **kwargs)


def test_verifier_confirmed() -> None:
    samples = [
        sample(13, 2.0),
        sample(14, 2.1),
        sample(15, 2.0),
        sample(16, 2.0),
        sample(17, 2.1),
    ]
    v = verdict(samples)
    ok(v["result"] == "confirmed", "weryfikator: stabilne -> confirmed")
    ok(v["reason"] == "fresh_direction_confirmed", "weryfikator: powód bez celu")
    ok(v["stable_window_start"] == 1, "weryfikator: okno 1")
    ok(v["sample_count"] == 3, "weryfikator: 3 próbki w oknie")
    ok(len(v["samples_kw"]) == 3, "weryfikator: samples_kw długość 3")
    ok(len(v["grid_samples_kw"]) == 3, "weryfikator: grid_samples_kw długość 3")
    ok(v["median_kw"] == 2.0, "weryfikator: mediana 2.0")
    ok(v["candidate_sample_count"] == 5, "weryfikator: 5 kandydatów")
    ok(v["final_generation"] == 17, "weryfikator: finalna generacja")


def test_verifier_transition_peak() -> None:
    samples = [
        sample(13, 8.0),
        sample(14, 2.1),
        sample(15, 2.0),
        sample(16, 2.0),
        sample(17, 2.1),
    ]
    v = verdict(samples)
    ok(v["stable_window_start"] == 2, "pik: okno 2 stabilne")
    ok(v["sampled_transition_observed"] is True, "pik: zaobserwowany")
    ok(v["sampled_transition_peak_kw"] == 8.0, "pik: wartość szczytowa")
    ok(v["result"] == "confirmed", "pik: wynik confirmed")


def test_verifier_direction_missing() -> None:
    samples = [sample(g, 0.3) for g in (13, 14, 15, 16, 17)]
    v = verdict(samples)
    ok(v["result"] == "not_confirmed", "kierunek: wynik not_confirmed")
    ok(
        v["reason"] == "missing_required_direction_after_transition_grace",
        "kierunek: powód braku kierunku",
    )
    ok(v["stable_window_start"] == 0, "kierunek: brak okna")


def test_verifier_authoritative() -> None:
    samples = [sample(g, 2.0) for g in (13, 14, 15, 16, 17)]

    v = verdict(samples, expected_kw=2.0, authoritative=True)
    ok(v["result"] == "confirmed", "cel: zgodny -> confirmed")
    ok(
        v["reason"] == "fresh_direction_and_target_confirmed",
        "cel: powód z celem",
    )
    ok(v["tolerance_kw"] == 1.0, "cel: tolerancja max(1.0, 15%)")

    v = verdict(samples, expected_kw=10.0, authoritative=True)
    ok(v["result"] == "not_confirmed", "cel: niezgodny -> not_confirmed")
    ok(
        v["reason"] == "authoritative_target_mismatch_after_transition_grace",
        "cel: powód niezgodności",
    )
    ok(v["stable_window_start"] == 0, "cel: brak okna zgodnego")
    ok(v["tolerance_kw"] == 1.5, "cel: tolerancja dla 10 kW")

    v = verdict(samples, expected_kw=0.0, authoritative=True)
    ok(v["result"] == "not_evaluable", "cel: 0 kW autorytatywnie -> not_evaluable")
    ok(
        v["reason"] == "authoritative_target_invalid",
        "cel: powód nieprawidłowego celu",
    )


def test_verifier_grid_direction_authoritative() -> None:
    samples = [sample(g, 2.0, grid_kw=0.1) for g in (13, 14, 15, 16, 17)]
    v = verdict(samples, expected_kw=2.0, authoritative=True)
    ok(
        v["reason"] == "missing_required_direction_after_transition_grace",
        "kierunek sieci: autorytatywny wymaga ≥ 0,25 kW",
    )


def test_verifier_fresh_timeout() -> None:
    samples = [sample(11, 2.0) for _ in range(5)]
    v = verdict(samples)
    ok(v["result"] == "not_confirmed", "świeżość: wynik not_confirmed")
    ok(v["reason"] == "fresh_sample_timeout", "świeżość: powód timeout")
    ok(v["candidate_sample_count"] == 0, "świeżość: brak kandydatów")


def test_verifier_abort_branches() -> None:
    samples = [sample(g, 2.0) for g in (13, 14, 15, 16, 17)]

    v = verdict(samples, esp_uptime_now=100.0)
    ok(v["result"] == "not_confirmed", "restart: wynik")
    ok(
        v["reason"] == "esp_restart_during_response_verification",
        "restart: powód",
    )

    v = verdict(samples, machines_type_now=0)
    ok(v["reason"] == "topology_changed_during_response", "topologia: powód")

    v = verdict(samples, hardware_mode_now="self_use")
    ok(v["reason"] == "mode_changed_before_evidence", "tryb: powód")


def test_verifier_median_window() -> None:
    samples = [
        sample(13, 2.0),
        sample(14, 2.5),
        sample(15, 2.2),
        sample(16, 2.2),
        sample(17, 2.2),
    ]
    v = verdict(samples)
    ok(v["stable_window_start"] == 1, "mediana: okno 1")
    ok(v["median_kw"] == 2.2, "mediana: środkowa wartość okna")
    ok(v["spread_kw"] == 0.5, "mediana: rozstęp okna")


def test_internal_write_gates() -> None:
    """Wariant C — kontekst transakcji omija tylko bramki blokujące samą siebie."""
    all_reasons = [
        "a:not_armed",
        "a:write_active",
        "a:balancing_active",
        "a:control_conflict",
        "a:hw_mode:off_grid",
        "b:contract_stale",
        "e:cadence",
        "g:daily_budget:24/24",
    ]

    # Poza transakcją — pełny zestaw bramek (wywołanie ręczne).
    ok(
        logic.filter_gate_reasons(all_reasons) == all_reasons,
        "poza transakcją: żadna bramka nie jest pomijana",
    )
    ok(not logic.is_internal_write(), "poza transakcją: brak kontekstu wewnętrznego")

    # Wewnątrz transakcji — pomijamy wyłącznie `a:write_active` i `e:cadence`.
    with logic.internal_write():
        ok(logic.is_internal_write(), "w transakcji: kontekst wewnętrzny aktywny")
        filtered = logic.filter_gate_reasons(all_reasons)
        ok("a:write_active" not in filtered, "w transakcji: `a:write_active` pominięta")
        ok("e:cadence" not in filtered, "w transakcji: `e:cadence` pominięta")
        for reason in (
            "a:not_armed",
            "a:balancing_active",
            "a:control_conflict",
            "a:hw_mode:off_grid",
            "b:contract_stale",
            "g:daily_budget:24/24",
        ):
            ok(reason in filtered, f"w transakcji: `{reason}` aktywna")

    ok(
        not logic.is_internal_write(),
        "po wyjściu z transakcji: kontekst wewnętrzny wyczyszczony",
    )
    ok(
        logic.filter_gate_reasons(all_reasons) == all_reasons,
        "po wyjściu z transakcji: pełny zestaw bramek",
    )

    # Zagnieżdżenie — kontekst przywraca stan wyjścia.
    with logic.internal_write():
        with logic.internal_write():
            ok(logic.is_internal_write(), "zagnieżdżenie: kontekst aktywny")
        ok(logic.is_internal_write(), "zagnieżdżenie: kontekst po wyjściu z wewnętrznej")
    ok(not logic.is_internal_write(), "zagnieżdżenie: kontekst wyczyszczony")

    # Wyjątek w bloku nie zostawia kontekstu aktywnego.
    try:
        with logic.internal_write():
            raise RuntimeError("test")
    except RuntimeError:
        pass
    ok(not logic.is_internal_write(), "wyjątek: kontekst wyczyszczony")


def test_write_slot() -> None:
    """Blokada zapisu: serializacja, reentrancja w transakcji, timeout."""

    async def _serialized() -> list[str]:
        lock = asyncio.Lock()
        order: list[str] = []

        async def worker(tag: str) -> None:
            async with logic.write_slot(lock) as acquired:
                ok(acquired, f"lock {tag} acquired")
                order.append(tag)
                await asyncio.sleep(0.01)

        await asyncio.gather(worker("a"), worker("b"))
        return order

    order = asyncio.run(_serialized())
    ok(sorted(order) == ["a", "b"], "write_slot serializuje pisarzy")

    async def _reentrant() -> tuple[bool, bool]:
        lock = asyncio.Lock()
        async with logic.write_slot(lock) as first:
            with logic.internal_write():
                async with logic.write_slot(lock) as second:
                    return first, second

    ok(
        asyncio.run(_reentrant()) == (True, True),
        "write_slot reentrantny w transakcji mostu",
    )

    async def _timeout() -> bool:
        lock = asyncio.Lock()
        await lock.acquire()
        try:
            async with logic.write_slot(lock, timeout=0.01) as acquired:
                return acquired
        finally:
            lock.release()

    ok(asyncio.run(_timeout()) is False, "write_slot timeout → False")


def main() -> None:
    test_generation_rollover()
    test_epoch_gate()
    test_ack_wait()
    test_ems_preflight()
    test_off_grid_guard()
    test_tuple_match()
    test_ems_ack()
    test_readback_group_preflight()
    test_readback_group_ack()
    test_verifier_request()
    test_verifier_confirmed()
    test_verifier_transition_peak()
    test_verifier_direction_missing()
    test_verifier_authoritative()
    test_verifier_grid_direction_authoritative()
    test_verifier_fresh_timeout()
    test_verifier_abort_branches()
    test_verifier_median_window()
    test_internal_write_gates()
    test_write_slot()
    print(f"WEKTORY E3 OK — {PASS} asercji")


if __name__ == "__main__":
    main()
