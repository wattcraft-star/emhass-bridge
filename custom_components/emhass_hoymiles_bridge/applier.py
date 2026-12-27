"""Rdzeń transakcji EMS (E4) — warstwa Home Assistant wokół `engine.py`.

Parytet ze źródłem `reference/emhass_hm_bridge_emhass.yaml` (plik 3):

* wyzwalacze oceny jak automatyzacja `evaluate`: kadencja 60 s + zmiany
  czterech encji kontraktu + zmiany uzbrojenia i balansowania,
* bramki A–E przed każdą transakcją (ocena w `engine.py`); bezpiecznik G
  (< 20 bloków EEPROM/dobę) z powiadomieniem `hoymiles_rcm_emergency_fuse`,
* transakcja `mode: single` — równoległe wywołanie kończy się `busy`,
* znacznik `write_active` tylko na czas transakcji (zawsze OFF w `finally`),
  watchdog znacznika na wzór `write_flag_cleanup`,
* transakcja: parametry (params-first) → świeże potwierdzenie → tryb
  (mode-last); błąd setera = `continue_on_error` (bez potwierdzenia trybu),
  sprzątanie znacznika zawsze,
* licznik G (`writes_today`/`writes_total`) rośnie TYLKO po zapisie
  potwierdzonym odczytem zwrotnym — próba bez zapisu nie zużywa budżetu
  dobowego; znacznik `last_write` to kotwica kadencji (czas transakcji),
* po nieudanej próbie (zero potwierdzonych bloków) bramka E przechodzi na
  krótki backoff `WRITE_RETRY_BACKOFF_S` liczony od wykrycia niepowodzenia
  (`next_attempt_after`); `last_write` pozostaje czasem próby i nie jest
  przesuwany wstecz,
* setery wywoływane wewnątrz transakcji omijają wyłącznie bramki
  blokujące samą transakcję (`a:write_active`, `e:cadence`) — kontekst
  `internal_write`; wywołanie ręczne sprawdza pełny zestaw bramek,
* cron 00:05: reset licznika G + zdjęcie powiadomienia,
* usługa `apply_plan`: ręczne wywołanie tej samej transakcji — bramki bez
  zmian (wywołanie ręczne niczego nie omija).
"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta
from typing import Any

import voluptuous as vol

from homeassistant.core import (
    CALLBACK_TYPE,
    HomeAssistant,
    ServiceCall,
    SupportsResponse,
    callback,
)
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import (
    async_call_later,
    async_track_state_change_event,
    async_track_time_change,
    async_track_time_interval,
)
from homeassistant.util import dt as dt_util

from . import engine
from . import settle as settle_logic
from . import write as logic_write
from .const import (
    BALANCING_ACTIVE_ENTITY,
    DOMAIN,
    EMS_TUPLE_READBACK_ROLES,
    ENTITY_ARMED,
    CONF_OPTIMIZATION_STEP_MIN,
    DEFAULT_OPTIMIZATION_STEP_MIN,
    FUSE_NOTIFICATION_ID,
    PLAN_QUIET_WINDOW_S,
    PLAN_SETTLE_DELAY_S,
    PLAN_SETTLE_MAX_WAIT_S,
    FUSE_RESET_HOUR,
    FUSE_RESET_MINUTE,
    RAW_EMS_CONTROL_READBACK_GENERATION,
    RAW_EMS_FORCE_CHARGE_SOC_READBACK,
    RAW_EMS_FORCE_DISCHARGE_SOC_READBACK,
    RAW_EMS_MAXIMUM_CHARGE_POWER_READBACK,
    RAW_EMS_MAXIMUM_DISCHARGE_POWER_READBACK,
    RAW_EMS_VERIFIED_HARDWARE_READBACK_SUPPORTED,
    RAW_PARALLEL_TOPOLOGY_READBACK_GENERATION,
    SERVICE_APPLY_PLAN,
    SERVICE_SET_EMS_MODE,
    TICK_SECONDS,
    WRITE_RETRY_BACKOFF_S,
)
from .plan import to_float

_LOGGER = logging.getLogger(__name__)

_SCHEMA_APPLY = vol.Schema({})


def _write_reason(item: dict[str, Any]) -> str | None:
    """Powód niepowodzenia zapisu (None gdy zapis się powiódł)."""
    outcome = str(item.get("outcome") or "")
    if outcome == "ok":
        return None
    if outcome.startswith("error:"):
        return outcome[len("error:") :]
    return outcome or None


def _readback_age_s(item: dict[str, Any]) -> float | None:
    """Wiek odczytu FC03 przed zapisem (z odpowiedzi setera), jeśli był."""
    # Setery EMS zwracają `readback_age_s` w odpowiedzi. Bierzemy go
    # zarówno z pola wprost w itemie (gdy _call_setter go wyłuskał), jak i
    # z odpowiedzi surowej (na wypadek innej struktury wrappera HA).
    if "readback_age_s" in item and item.get("readback_age_s") is not None:
        return item.get("readback_age_s")
    response = item.get("response")
    if not isinstance(response, dict):
        return None
    if "readback_age_s" in response:
        return response.get("readback_age_s")
    for value in response.values():
        if isinstance(value, dict) and "readback_age_s" in value:
            return value.get("readback_age_s")
    return None


class TransactionApplier:
    """Transakcje zapisu planu EMHASS — jedyne miejsce decyzji o zapisie."""

    def __init__(self, hub: Any) -> None:
        self.hub = hub
        self.hass: HomeAssistant = hub.hass
        self._unsubs: list[CALLBACK_TYPE] = []
        self._running = False
        self._registered = False
        self._settle_unsub: CALLBACK_TYPE | None = None
        self._settle_first_at: float | None = None

    # ------------------------------------------------------------ rejestracja
    def async_register(self) -> None:
        """Zarejestruj usługę `apply_plan` (idempotentnie)."""
        if self._registered:
            return
        self.hass.services.async_register(
            DOMAIN,
            SERVICE_APPLY_PLAN,
            self._async_apply_plan,
            schema=_SCHEMA_APPLY,
            supports_response=SupportsResponse.ONLY,
        )
        self._registered = True

    def async_unregister(self) -> None:
        """Wyrejestruj usługę (idempotentnie)."""
        if not self._registered:
            return
        self.hass.services.async_remove(DOMAIN, SERVICE_APPLY_PLAN)
        self._registered = False

    # ------------------------------------------------------------- wyzwalacze
    def async_start(self) -> None:
        """Wyzwalacze oceny (parytet automatyzacji `evaluate`)."""
        watch = [
            *self.hub.contract_entities,
            ENTITY_ARMED,
            BALANCING_ACTIVE_ENTITY,
        ]
        self._unsubs.append(
            async_track_state_change_event(
                self.hass, watch, self._handle_trigger
            )
        )
        self._unsubs.append(
            async_track_time_interval(
                self.hass, self._handle_trigger, timedelta(seconds=TICK_SECONDS)
            )
        )
        self._unsubs.append(
            async_track_time_change(
                self.hass,
                self._handle_fuse_reset,
                hour=FUSE_RESET_HOUR,
                minute=FUSE_RESET_MINUTE,
                second=0,
            )
        )

    @callback
    def async_stop(self) -> None:
        """Zatrzymaj wyzwalacze i wyrejestruj usługę."""
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        if self._settle_unsub is not None:
            self._settle_unsub()
            self._settle_unsub = None
        self._settle_first_at = None
        self.async_unregister()

    @callback
    def _handle_trigger(self, *args: Any) -> None:
        """Wyzwalacz z zewnątrz — odłóż ocenę o kilka sekund.

        EMHASS potrafi opublikować dwie wersje planu w odstępie 3 s. Każda
        zmiana encji kontraktu resetuje timer, więc ocena czyta już tablicę
        z finalnego planu. Wywołanie ręczne `apply_plan` omija to opóźnienie.
        """
        self._schedule_evaluation()

    @callback
    def _schedule_evaluation(self) -> None:
        run_now, delay, first_at = settle_logic.settle_decision(
            self._settle_first_at,
            time.monotonic(),
            PLAN_SETTLE_DELAY_S,
            PLAN_SETTLE_MAX_WAIT_S,
        )
        self._settle_first_at = first_at
        if self._settle_unsub is not None:
            self._settle_unsub()
            self._settle_unsub = None
        if run_now:
            self._settle_first_at = None
            self._evaluate_now()
            return
        self._settle_unsub = async_call_later(
            self.hass, delay, self._async_settled_trigger
        )

    @callback
    def _async_settled_trigger(self, _now: Any) -> None:
        self._settle_unsub = None
        self._settle_first_at = None
        self._evaluate_now()

    @callback
    def _evaluate_now(self) -> None:
        """Cykl oceny: watchdog znacznika + transakcja gdy uzbrojony."""
        self._watchdog_write_active()
        if not self.hub.armed_on:
            # Most rozbrojony — zapis niemożliwy (bramka A).
            self.hub.set_write_status(
                {
                    "result": "disarmed",
                    "blocked": True,
                    "reasons": ["a:not_armed"],
                    "desired_mode": None,
                    "needs_write": False,
                    "checked_at": dt_util.utcnow().isoformat(),
                    "writes": [],
                }
            )
            return
        if self._running:
            return
        self.hass.async_create_task(self._async_run_transaction())

    @callback
    def _watchdog_write_active(self) -> None:
        """Parytet `write_flag_cleanup`: zwolnij osierocony znacznik zapisu."""
        if not self._running and self.hub.write_active:
            _LOGGER.warning(
                "Watchdog: osierocony write_active (transakcja nie trwa) — "
                "zwalniam znacznik"
            )
            self.hub.set_write_active(False)

    @callback
    def _handle_fuse_reset(self, now: datetime) -> None:
        """Parytet `g_fuse_reset`: archiwum dnia, licznik = 0, zdjęcie powiadomienia."""
        # Zarchiwizuj zamknięty dzień zanim wyzerujemy licznik G —
        # wartości trzeba uchwycić synchronicznie (task uruchomi się później).
        archived_day, archived_count = self.hub.writes_day, self.hub.writes_today
        if archived_day and archived_count > 0:
            self.hass.async_create_task(
                self.hub.async_archive_writes_day(archived_day, archived_count)
            )
        self.hub.writes_today = 0
        self.hub.writes_day = dt_util.now().date().isoformat()
        self.hub.notify()
        self.hass.async_create_task(
            self.hass.services.async_call(
                "persistent_notification",
                "dismiss",
                {"notification_id": FUSE_NOTIFICATION_ID},
                blocking=False,
            )
        )

    # -------------------------------------------------------------- transakcja
    async def _async_apply_plan(self, call: ServiceCall) -> dict[str, Any]:
        """Usługa `apply_plan` — ręczne wywołanie pełnej transakcji."""
        return await self._async_run_transaction()

    async def _async_run_transaction(self) -> dict[str, Any]:
        """Jedna transakcja (serializacja `mode: single`; busy przy zbiegu)."""
        if self._running:
            return {"result": "busy", "reason": "already_running"}
        self._running = True
        try:
            async with logic_write.write_slot(self.hub.write_lock) as acquired:
                if not acquired:
                    return {"result": "busy", "reason": "write_lock_timeout"}
                return await self._transaction()
        finally:
            self._running = False

    def _view(self) -> engine.TransactionView:
        """Świeży widok transakcji (plan + sprzęt + znacznik + readbacki)."""
        hub = self.hub
        result = hub.plan()
        soc_guard_active = hub.update_soc_guard()
        guard = hub.price_guard_state() if hub.price_guard_enabled else {}
        return engine.TransactionView(
            plan_state=result.state,
            plan_fresh=result.emhass_fresh,
            plan_power_pp=result.power_percent,
            plan_charge_stop=(
                result.charge_stop_soc
                if result.charge_stop_soc is not None
                else -1.0
            ),
            plan_discharge_stop=(
                result.discharge_stop_soc
                if result.discharge_stop_soc is not None
                else -1.0
            ),
            plan_soc_now=result.soc_now,
            plan_p_batt_w=result.p_batt_w,
            hw_mode=hub.hardware_mode_state(),
            armed=hub.armed_on,
            balancing=hub.balancing_active,
            offgrid_emergency=hub.offgrid_emergency,
            import_guard_active=hub.import_guard_active,
            write_active=hub.write_active,
            charge_pp_rb=to_float(
                hub.get_state(
                    hub.raw_entity(RAW_EMS_MAXIMUM_CHARGE_POWER_READBACK)
                ),
                -1.0,
            ),
            discharge_pp_rb=to_float(
                hub.get_state(
                    hub.raw_entity(RAW_EMS_MAXIMUM_DISCHARGE_POWER_READBACK)
                ),
                -1.0,
            ),
            charge_stop_rb=to_float(
                hub.get_state(
                    hub.raw_entity(RAW_EMS_FORCE_CHARGE_SOC_READBACK)
                ),
                -1.0,
            ),
            discharge_stop_rb=to_float(
                hub.get_state(
                    hub.raw_entity(RAW_EMS_FORCE_DISCHARGE_SOC_READBACK)
                ),
                -1.0,
            ),
            power_deadband_pp=hub.power_deadband_pp,
            fuse_cadence_s=hub.fuse_cadence_s,
            bms_data_fresh=hub.bms_data_fresh,
            floor_soc=hub.floor_soc(),
            soc_guard_active=soc_guard_active,
            slot_remaining_s=hub.slot_remaining_s(),
            price_guard_block=guard.get("block"),
            price_guard_reason=guard.get("reason"),
        )

    def _ems_snapshot(self) -> dict[str, Any]:
        """Snapshot preflight 430x (bramka D) — kotwica jak w seterach."""
        hub = self.hub
        now_ts = dt_util.utcnow().timestamp()
        ems_generation = hub.raw_entity(RAW_EMS_CONTROL_READBACK_GENERATION)
        topology_generation = hub.raw_entity(
            RAW_PARALLEL_TOPOLOGY_READBACK_GENERATION
        )
        snapshot: dict[str, Any] = {
            "supported": hub.get_state(
                hub.raw_entity(RAW_EMS_VERIFIED_HARDWARE_READBACK_SUPPORTED)
            ),
            "ems_generation": hub.get_state(ems_generation),
            "topology_generation": hub.get_state(topology_generation),
            "ems_age": hub.state_age_s(ems_generation, now_ts),
            "topology_age": hub.state_age_s(topology_generation, now_ts),
        }
        for role in EMS_TUPLE_READBACK_ROLES:
            snapshot[role] = hub.get_state(hub.raw_entity(role))
        return snapshot

    def _publish_status(
        self,
        result: str,
        reasons: list[str],
        *,
        plan: engine.TransactionPlan | None = None,
        writes: list[dict[str, Any]] | None = None,
    ) -> None:
        """Publikuj wynik oceny zapisu (dla encji diagnostycznej mostu).

        `c:no_change` to nie blokada — most po prostu nie ma czego zapisać.
        Dlatego nie podnosi flagi `blocked`, ale zostaje na liście powodów.
        """
        blockers = [reason for reason in reasons if reason != "c:no_change"]
        # `c:no_change` = nic do zapisania → most nie jest zablokowany,
        # tylko bezczynny. Pozostałe powody (np. `e:cadence`) blokują.
        no_change = "c:no_change" in reasons
        self.hub.set_write_status(
            {
                "result": result,
                "blocked": bool(blockers) and not no_change,
                "reasons": list(reasons),
                "desired_mode": plan.desired_mode if plan is not None else None,
                "needs_write": bool(plan.needs_write) if plan is not None else False,
                "checked_at": dt_util.utcnow().isoformat(),
                "writes": [
                    {
                        "usluga": item.get("service"),
                        "wynik": item.get("outcome"),
                        "powod": _write_reason(item),
                        "readback_age_s": _readback_age_s(item),
                    }
                    for item in (writes or [])
                ],
            }
        )
        self.hub.record_decision(
            "transaction",
            result,
            ", ".join(reasons),
            {
                "tryb_docelowy": plan.desired_mode if plan is not None else None,
                "needs_write": bool(plan.needs_write) if plan is not None else False,
                "zapisow": len(writes or []),
            },
        )

    def _quiet_window_reason(self) -> str | None:
        """Czy czekać na świeży plan z MPC po granicy slotu.

        Przez pierwsze PLAN_QUIET_WINDOW_S po :00/:30 applier nie zapisuje
        planu przewiniętego na nowy slot: MPC startuje :00:05 i jego plan
        jest gotowy w kilka sekund. Gdy MPC zakończył się sukcesem po
        granicy (znacznik huba), zapis rusza od razu.
        """
        now = dt_util.now()
        step = int(
            self.hub.conf(CONF_OPTIMIZATION_STEP_MIN, DEFAULT_OPTIMIZATION_STEP_MIN)
            or DEFAULT_OPTIMIZATION_STEP_MIN
        )
        boundary_minute = now.minute - now.minute % max(step, 1)
        boundary = now.replace(minute=boundary_minute, second=0, microsecond=0)
        if (now - boundary).total_seconds() >= PLAN_QUIET_WINDOW_S:
            return None
        success = getattr(self.hub, "last_optim_success_at", None)
        if success is not None and success >= boundary:
            return None
        return "m:fresh_plan_pending"

    async def _transaction(self) -> dict[str, Any]:
        """Ocena bramek A–E + bezpiecznik G + jedna transakcja zapisu."""
        hub = self.hub
        view = self._view()
        plan = engine.evaluate(view, self.hub.mode_latch)
        # Zatrzask epizodu aktualizowany przy każdej ocenie (nawet gdy
        # transakcja jest wstrzymana) — decyzja trybu zawsze odzwierciedla
        # bieżący plan.
        self.hub.mode_latch = plan.latch

        # Bramka M (okno ciszy): po granicy slotu czekamy na świeży plan MPC,
        # żeby nie zapisać przewiniętego planu i nie zająć kadencji.
        quiet = self._quiet_window_reason()
        if quiet is not None:
            self._publish_status("blocked", [quiet], plan=plan)
            return {
                "result": "blocked",
                "reason": quiet,
                "desired_mode": plan.desired_mode,
                "needs_write": plan.needs_write,
            }

        # Bramka H: semantyczna walidacja kontraktu. Błąd krytyczny w którejś
        # z encji kontraktu wstrzymuje zapisy (Safety Halt) — dotyczy też
        # wywołania ręcznego `apply_plan`.
        validation = self.hub.contract_validation()
        if validation["critical"]:
            reasons = [
                f"h:contract_invalid:{item['label']}:{item['issue']}"
                for item in validation["critical"]
            ]
            self._publish_status("blocked", reasons, plan=plan)
            return {
                "result": "blocked",
                "reason": "; ".join(reasons),
                "desired_mode": plan.desired_mode,
                "needs_write": plan.needs_write,
                "contract_validation": validation,
            }

        reasons = engine.gate_reasons(
            view,
            plan,
            preflight=logic_write.ems_preflight_reasons(self._ems_snapshot()),
            last_write_epoch=(
                hub.last_write.timestamp() if hub.last_write else 0.0
            ),
            now_epoch=dt_util.utcnow().timestamp(),
            retry_after_epoch=(
                hub.next_attempt_after.timestamp()
                if hub.next_attempt_after
                else 0.0
            ),
        )
        if reasons:
            _LOGGER.debug("Transakcja wstrzymana: %s", ", ".join(reasons))
            self._publish_status(
                "no_change" if reasons == ["c:no_change"] else "blocked",
                list(reasons),
                plan=plan,
            )
            return {
                "result": "blocked",
                "reason": ", ".join(reasons),
                "desired_mode": plan.desired_mode,
                "needs_write": plan.needs_write,
            }
        # Ile bloków EEPROM zapisze ta transakcja? Parametry (moc, próg SOC)
        # to osobne setery, a każdy z nich zapisuje cały blok 4300–4306.
        planned_params = engine.param_writes(view, plan)
        planned_blocks = len(planned_params) + (1 if plan.mode_change else 0)
        fuse = engine.fuse_reasons(
            hub.writes_today, hub.daily_budget, planned=planned_blocks
        )
        if fuse:
            await self._notify_fuse(plan, view.plan_power_pp)
            self._publish_status("fuse", list(fuse), plan=plan)
            return {
                "result": "fuse",
                "reason": ", ".join(fuse),
                "desired_mode": plan.desired_mode,
            }

        _LOGGER.info(
            "Transakcja EMS: tryb %s (zmiana trybu=%s, moc %.1f%%, próg %.1f, "
            "bloków=%d)",
            plan.desired_mode,
            plan.mode_change,
            view.plan_power_pp,
            plan.stop_target,
            planned_blocks,
        )
        hub.set_write_active(True)
        try:
            # Kotwica kadencji (`e:cadence`) — czas rozpoczęcia transakcji.
            # Parytet E0: znacznik czasu zapisu ustawiany przed zapisem.
            hub.last_write = dt_util.utcnow()
            writes: list[dict[str, Any]] = []
            # Kontekst `internal_write` (wariant C): setery wywoływane wewnątrz
            # transakcji nie blokują się nawzajem — most sprawdził bramki A–F
            # PRZED transakcją (w `engine.gate_reasons`), czyli zanim ustawił
            # własne znaczniki. Wywołanie ręczne (dashboard) poza transakcją
            # sprawdza pełny zestaw bramek.
            with logic_write.internal_write():
                for item in planned_params:
                    writes.append(
                        await self._call_setter(
                            item.service, {"value": item.value}
                        )
                    )
                power_now, stop_now = self._fresh_params(plan.desired_mode)
                params_reasons = engine.params_ok_reasons(
                    plan.desired_mode,
                    view.plan_power_pp,
                    plan.stop_target,
                    power_now,
                    stop_now,
                    check_stop=plan.mode_change or plan.stop_change,
                )
                mode_outcome: dict[str, Any] | None = None
                if plan.mode_change and not params_reasons:
                    mode_outcome = await self._call_setter(
                        SERVICE_SET_EMS_MODE, {"option": plan.desired_mode}
                    )
            # Licznik G — rośnie TYLKO po zapisie potwierdzonym odczytem
            # zwrotnym (wariant B). Każdy potwierdzony seter to jeden pełny
            # blok 4300–4306, więc liczymy bloki, nie transakcje. Próba bez
            # zapisu nie zużywa budżetu dobowego.
            confirmed = engine.confirmed_writes(writes, mode_outcome)
            write_ok = confirmed > 0
            if confirmed:
                today_iso = dt_util.now().date().isoformat()
                # Gdy reset 00:05 nie odpalił, zamknij poprzedni dzień
                # zanim pierwszy zapis nowego dnia podbije licznik G.
                if hub.writes_day and hub.writes_day != today_iso and hub.writes_today > 0:
                    await hub.async_archive_writes_day(hub.writes_day, hub.writes_today)
                    hub.writes_today = 0
                hub.writes_today += confirmed
                hub.writes_day = today_iso
                hub.writes_total += confirmed
                self.hass.async_create_task(hub.async_check_eeprom_warning())
                # Ostatni POTWIERDZONY zapis (po odczycie zwrotnym) — odrębny
                # od kotwicy kadencji `last_write`, która startuje transakcję.
                hub.last_write_confirmed = hub.last_write
                # Zapis potwierdzony → kadencja 600 s wraca do gry.
                hub.next_attempt_after = None
            else:
                # Wariant A: próba bez zapisu nie zużywa EEPROM, więc zamiast
                # pełnej kadencji ponawiamy po krótkim backoffie. `last_write`
                # zostaje czasem próby (wyświetlany), a bramkę E liczy
                # `next_attempt_after`.
                hub.next_attempt_after = dt_util.utcnow() + timedelta(
                    seconds=WRITE_RETRY_BACKOFF_S
                )
            status_reasons: list[str] = []
            if not write_ok:
                # Zapis nieudany — zbierz powody (setery + potwierdzenie).
                for item in [*writes, *([mode_outcome] if mode_outcome else [])]:
                    reason = _write_reason(item)
                    if reason:
                        status_reasons.append(f"{item.get('service')}:{reason}")
                status_reasons.extend(params_reasons)
            self._publish_status(
                "written" if write_ok else "no_write",
                status_reasons,
                plan=plan,
                writes=[*writes, *([mode_outcome] if mode_outcome else [])],
            )
            hub.notify()
            return {
                "result": "written" if write_ok else "no_write",
                "reason": "transaction_executed",
                "desired_mode": plan.desired_mode,
                "mode_change": plan.mode_change,
                "write_confirmed": write_ok,
                "writes_confirmed": confirmed,
                "mode_written": bool(
                    mode_outcome is not None
                    and mode_outcome.get("outcome") == "ok"
                ),
                "mode_outcome": mode_outcome,
                "params_ok": not params_reasons,
                "params_reasons": params_reasons,
                "writes": writes,
                "writes_today": hub.writes_today,
            }
        finally:
            hub.set_write_active(False)

    def _fresh_params(self, desired: str) -> tuple[float | None, float | None]:
        """Świeże odczyty parametrów po zapisach (parytet `params_ok`)."""
        if desired == "grid_charge":
            power_role = RAW_EMS_MAXIMUM_CHARGE_POWER_READBACK
            stop_role = RAW_EMS_FORCE_CHARGE_SOC_READBACK
        elif desired == "grid_discharge":
            power_role = RAW_EMS_MAXIMUM_DISCHARGE_POWER_READBACK
            stop_role = RAW_EMS_FORCE_DISCHARGE_SOC_READBACK
        else:
            return None, None
        return (
            to_float(
                self.hub.get_state(self.hub.raw_entity(power_role)), -999.0
            ),
            to_float(
                self.hub.get_state(self.hub.raw_entity(stop_role)), -999.0
            ),
        )

    async def _call_setter(
        self, service: str, data: dict[str, Any]
    ) -> dict[str, Any]:
        """Wywołaj seter z odpowiedzią; błąd ⇒ brak potwierdzenia (continue)."""
        try:
            response = await self.hass.services.async_call(
                DOMAIN, service, data, blocking=True, return_response=True
            )
        except HomeAssistantError as err:
            _LOGGER.warning("Seter %s bez potwierdzenia: %s", service, err)
            return {
                "service": service,
                "data": data,
                "outcome": f"error:{err}",
                "response": None,
                "readback_age_s": None,
            }
        return {
            "service": service,
            "data": data,
            "outcome": "ok",
            "response": response,
            "readback_age_s": _readback_age_s({"response": response}),
        }

    async def _notify_fuse(
        self, plan: engine.TransactionPlan, power_pp: float
    ) -> None:
        """Powiadomienie bezpiecznika G (treść parytetowa ze skryptu)."""
        message = (
            f"Dobowy budżet {self.hub.daily_budget} bloków zapisu EEPROM "
            "(bramka anty-zużyciowa G) został wyczerpany. Most wstrzymał "
            "zapisy; wznowienie po resecie o 00:05. Oczekująca zmiana: tryb "
            f"{plan.desired_mode}, moc {round(power_pp, 1)} %."
        )
        await self.hass.services.async_call(
            "persistent_notification",
            "create",
            {
                "title": "EMHASS HM Bridge — bezpiecznik G",
                "notification_id": FUSE_NOTIFICATION_ID,
                "message": message,
            },
            blocking=False,
        )
