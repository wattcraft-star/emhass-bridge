"""Usługi seterów (E3) — 7 zapisów + weryfikator, 1:1 z plikiem 1.

Warstwa Home Assistant wokół czystej logiki `write.py`:

* każda usługa ma własną bramkę epok (`EpochGate`) — nowsze wywołanie
  przerywa starsze oczekiwanie (parytet `mode: restart`),
* preflight kompletnego snapshotu 430x i guard `off_grid` przed zapisem,
* zapis przez `select.select_option` / `number.set_value` (blocking),
* ACK ≤ 60 s: nowsza generacja + pełna krotka (EMS) albo odczyt ±0,05
  (RCEm/GCF),
* weryfikator odpowiedzi agregatowej: `mode: parallel` (max 4),
  zdarzenie `hoymiles_parallel_aggregate_physical_response` i sprzężenie
  zwrotne z sensorem odpowiedzi (≤ 5 s).

Wynik usługi setera: słownik `{result, reason, requested, readback,
generation_before, generation_after, ...}`; przy niepowodzeniu wyjątek
`HomeAssistantError` z kodem powodu (`result` + `reason`).
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

import voluptuous as vol

from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from . import write as logic
from .const import (
    ACK_POLL_S,
    ACK_TIMEOUT_S,
    DOMAIN,
    EMS_MODE_RAW_OPTIONS,
    EMS_READBACK_FRESH_TARGET_S,
    EMS_READBACK_WAIT_MAX_S,
    EMS_TUPLE_READBACK_ROLES,
    ENTITY_PHYSICAL_RESPONSE,
    EVENT_PHYSICAL_RESPONSE,
    NUMBER_BATTERY_MAX_CHARGE_POWER,
    NUMBER_FORCE_CHARGE_SOC,
    NUMBER_FORCE_DISCHARGE_SOC,
    NUMBER_MAXIMUM_CHARGE_POWER,
    NUMBER_MAXIMUM_DISCHARGE_POWER,
    NUMBER_MAXIMUM_EXPORT_POWER_LIMIT,
    RAW_BATTERY_CHARGE_POWER_READBACK_GENERATION,
    RAW_BATTERY_MAX_CHARGE_POWER_READBACK,
    RAW_DIRECT_REGISTER_VERIFIED_READBACK_SUPPORTED,
    RAW_EMS_CONTROL_READBACK_GENERATION,
    RAW_EMS_MAXIMUM_CHARGE_POWER_READBACK,
    RAW_EMS_MAXIMUM_DISCHARGE_POWER_READBACK,
    RAW_EMS_MODE_READBACK_CODE,
    RAW_EMS_FORCE_CHARGE_SOC_READBACK,
    RAW_EMS_FORCE_DISCHARGE_SOC_READBACK,
    RAW_EMS_VERIFIED_HARDWARE_READBACK_SUPPORTED,
    RAW_ESP_UPTIME,
    RAW_GCF_CONTROL_READBACK_GENERATION,
    RAW_GCF_MAXIMUM_EXPORT_POWER_READBACK,
    RAW_MACHINES_TYPE,
    RAW_NUMBER_OF_MACHINES_MASTER_AND_SLAVE,
    RAW_OVERVIEW_BATTERY_POWER,
    RAW_OVERVIEW_GRID_TOTAL_ACTIVE_POWER,
    RAW_PARALLEL_AGGREGATE_POWER_READBACK_GENERATION,
    RAW_PARALLEL_TOPOLOGY_READBACK_GENERATION,
    SELECT_TRYB_EMS,
    SERVICE_SET_BATTERY_MAX_CHARGE_POWER,
    SERVICE_SET_EMS_FORCE_CHARGE_SOC,
    SERVICE_SET_EMS_FORCE_DISCHARGE_SOC,
    SERVICE_SET_EMS_MAXIMUM_CHARGE_POWER,
    SERVICE_SET_EMS_MAXIMUM_DISCHARGE_POWER,
    SERVICE_SET_EMS_MODE,
    SERVICE_SET_GCF_EXPORT_LIMIT,
    SERVICE_VERIFY_PARALLEL_AGGREGATE_DISCHARGE_RESPONSE,
    SETTER_SERVICES,
    VERIFIER_GRACE_S,
    VERIFIER_HORIZON_S,
    VERIFIER_MAX_PARALLEL,
    VERIFIER_OWNERSHIP_WAIT_S,
    VERIFIER_SAMPLE_COUNT,
    VERIFIER_SAMPLE_TIMEOUT_S,
)
from .plan import is_number, to_float

_LOGGER = logging.getLogger(__name__)

VERIFIER_POLL_S = 0.5
EMS_MODE_OPTIONS = tuple(EMS_MODE_RAW_OPTIONS.keys())

_SCHEMA_SET_EMS_MODE = vol.Schema(
    {vol.Required("option"): vol.In(EMS_MODE_OPTIONS)}
)
_SCHEMA_NUMBER = vol.Schema({vol.Required("value"): vol.Coerce(float)})
_SCHEMA_VERIFY = vol.Schema(
    {
        vol.Required("transaction_id"): str,
        vol.Required("transaction_started_epoch"): vol.Coerce(float),
        vol.Required("baseline_generation"): vol.Coerce(float),
        vol.Required("latched_esp_uptime_seconds"): vol.Coerce(float),
        vol.Required("owner"): str,
        vol.Required("latched_machine_type"): vol.Coerce(int),
        vol.Required("latched_inverter_count"): vol.Coerce(int),
        vol.Required("topology_known"): vol.Coerce(bool),
        vol.Required("requires_parallel_proof"): vol.Coerce(bool),
        vol.Optional("expected_power_kw", default=0.0): vol.Coerce(float),
        vol.Optional("authoritative_expected_power", default=False): vol.Coerce(
            bool
        ),
    }
)


class SetterRunner:
    """Silnik seterów: rejestracja usług + glue preflight/guard/ACK."""

    def __init__(self, hub: Any) -> None:
        self.hub = hub
        self.hass: HomeAssistant = hub.hass
        self._gates: dict[str, logic.EpochGate] = {
            service: logic.EpochGate() for service in SETTER_SERVICES
        }
        self._verifier_inflight = 0
        self._registered = False

    # ------------------------------------------------------------ rejestracja
    def _locked(self, handler):
        """Owiń usługę w blokadę zapisu (reentrantnie w transakcji mostu)."""

        async def _run(call: ServiceCall):
            async with logic.write_slot(self.hub.write_lock) as acquired:
                if not acquired:
                    return {"result": "busy", "reason": "write_lock_timeout"}
                return await handler(call)

        return _run

    def async_register(self) -> None:
        """Zarejestruj 8 usług domeny (idempotentnie)."""
        if self._registered:
            return
        for attribute in (
            "_async_set_ems_mode",
            "_async_set_ems_maximum_charge_power",
            "_async_set_ems_force_charge_soc",
            "_async_set_ems_maximum_discharge_power",
            "_async_set_ems_force_discharge_soc",
            "_async_set_battery_max_charge_power",
            "_async_set_gcf_export_limit",
            "_async_verify_parallel_aggregate_discharge_response",
        ):
            setattr(self, attribute, self._locked(getattr(self, attribute)))
        hass = self.hass
        hass.services.async_register(
            DOMAIN,
            SERVICE_SET_EMS_MODE,
            self._async_set_ems_mode,
            schema=_SCHEMA_SET_EMS_MODE,
            supports_response=SupportsResponse.ONLY,
        )
        hass.services.async_register(
            DOMAIN,
            SERVICE_SET_EMS_MAXIMUM_CHARGE_POWER,
            self._async_set_ems_maximum_charge_power,
            schema=_SCHEMA_NUMBER,
            supports_response=SupportsResponse.ONLY,
        )
        hass.services.async_register(
            DOMAIN,
            SERVICE_SET_EMS_FORCE_CHARGE_SOC,
            self._async_set_ems_force_charge_soc,
            schema=_SCHEMA_NUMBER,
            supports_response=SupportsResponse.ONLY,
        )
        hass.services.async_register(
            DOMAIN,
            SERVICE_SET_EMS_MAXIMUM_DISCHARGE_POWER,
            self._async_set_ems_maximum_discharge_power,
            schema=_SCHEMA_NUMBER,
            supports_response=SupportsResponse.ONLY,
        )
        hass.services.async_register(
            DOMAIN,
            SERVICE_SET_EMS_FORCE_DISCHARGE_SOC,
            self._async_set_ems_force_discharge_soc,
            schema=_SCHEMA_NUMBER,
            supports_response=SupportsResponse.ONLY,
        )
        hass.services.async_register(
            DOMAIN,
            SERVICE_SET_BATTERY_MAX_CHARGE_POWER,
            self._async_set_battery_max_charge_power,
            schema=_SCHEMA_NUMBER,
            supports_response=SupportsResponse.ONLY,
        )
        hass.services.async_register(
            DOMAIN,
            SERVICE_SET_GCF_EXPORT_LIMIT,
            self._async_set_gcf_export_limit,
            schema=_SCHEMA_NUMBER,
            supports_response=SupportsResponse.ONLY,
        )
        hass.services.async_register(
            DOMAIN,
            SERVICE_VERIFY_PARALLEL_AGGREGATE_DISCHARGE_RESPONSE,
            self._async_verify_parallel_aggregate_discharge_response,
            schema=_SCHEMA_VERIFY,
            supports_response=SupportsResponse.ONLY,
        )
        self._registered = True

    def async_unregister(self) -> None:
        """Wyrejestruj usługi (idempotentnie)."""
        if not self._registered:
            return
        for service in SETTER_SERVICES:
            self.hass.services.async_remove(DOMAIN, service)
        self._registered = False

    # ------------------------------------------------------------- snapshoty
    def _ems_snapshot(self) -> dict[str, Any]:
        """Surowe stany + wieki generacji dla grupy EMS (7 odczytów)."""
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

    def _group_snapshot(self, generation_role: str) -> dict[str, Any]:
        """Surowe stany dla grupy RCEm/GCF (supported + generacja + topologia)."""
        hub = self.hub
        return {
            "supported": hub.get_state(
                hub.raw_entity(RAW_DIRECT_REGISTER_VERIFIED_READBACK_SUPPORTED)
            ),
            generation_role: hub.get_state(hub.raw_entity(generation_role)),
            RAW_PARALLEL_TOPOLOGY_READBACK_GENERATION: hub.get_state(
                hub.raw_entity(RAW_PARALLEL_TOPOLOGY_READBACK_GENERATION)
            ),
        }

    # -------------------------------------------------------------- wspólne
    @staticmethod
    def _error(service: str, result: str, reason: str) -> HomeAssistantError:
        return HomeAssistantError(f"{service}: {result} ({reason})")

    def _preflight_error(
        self, service: str, reasons: list[str]
    ) -> HomeAssistantError:
        if "readback_not_supported" in reasons:
            return self._error(
                service, logic.RESULT_UNSUPPORTED, logic.REASON_UNSUPPORTED
            )
        return self._error(
            service,
            logic.RESULT_GUARDED,
            f"{logic.REASON_PREFLIGHT}:{','.join(reasons)}",
        )

    async def _wait_fresh_ems_readback(self, service: str) -> float:
        """Wariant C: doczekaj świeżego odczytu bloku 4300–4306 przed zapisem.

        Firmware odrzuca zapis tego bloku, gdy ostatni kompletny odczyt FC03
        jest starszy niż 15 s (`esphome/hoymiles/settings.yaml`). Odświeżanie
        bloku jest nieregularne (8–43 s), więc zapis „w ciemno" bywał cicho
        odrzucany i dopiero po 60 s kończył się timeoutem ACK. Tutaj czekamy
        na świeżą generację odczytu — cel: wiek <= 5 s (zapas na opóźnienie
        publikacji HA → ESPHome).

        Czekanie jest ograniczone do `EMS_READBACK_WAIT_MAX_S`; po terminie
        zapis idzie mimo to, a wiek wraca do odpowiedzi usługi (diagnostyka).

        Zwraca wiek odczytu [s] w chwili zapisu.
        """
        hub = self.hub
        entity_id = hub.raw_entity(RAW_EMS_CONTROL_READBACK_GENERATION)
        if self.hass.states.get(entity_id) is None:
            # Brak encji generacji — preflight i tak odmówi zapisu,
            # nie ma na co czekać.
            return -1.0
        deadline = time.monotonic() + EMS_READBACK_WAIT_MAX_S
        age = hub.state_age_s(entity_id, dt_util.utcnow().timestamp())
        while age > EMS_READBACK_FRESH_TARGET_S:
            if time.monotonic() >= deadline:
                _LOGGER.warning(
                    "%s: odczyt bloku EMS nadal stary (%.1f s) po %.0f s "
                    "oczekiwania — zapis mimo to",
                    service,
                    age,
                    EMS_READBACK_WAIT_MAX_S,
                )
                break
            await asyncio.sleep(ACK_POLL_S)
            age = hub.state_age_s(entity_id, dt_util.utcnow().timestamp())
        return age

    async def _wait_ack(
        self, service: str, epoch: int, predicate: Any
    ) -> None:
        """Czekaj na ACK; przy niepowodzeniu podnieś HomeAssistantError."""
        wait = logic.AckWait(self._gates[service], epoch)
        outcome = await wait.wait(predicate, timeout_s=ACK_TIMEOUT_S)
        if outcome == "preempted":
            raise self._error(
                service, logic.RESULT_GUARDED, logic.REASON_PREEMPTED
            )
        if outcome == "timeout":
            raise self._error(
                service, logic.RESULT_TIMEOUT, logic.REASON_ACK_TIMEOUT
            )

    # ----------------------------------------------------------- tryb EMS
    async def _async_set_ems_mode(self, call: ServiceCall) -> dict[str, Any]:
        """Zapisz tryb EMS (select) + ACK kompletu 430x."""
        service = SERVICE_SET_EMS_MODE
        option = call.data["option"]
        gate = self._gates[service]
        epoch = gate.begin()

        # Bramki planu — w transakcji mostu pomijamy powody blokujące
        # samą transakcję (`a:write_active`, `e:cadence`); most sprawdził
        # je PRZED transakcją. Poza transakcją (wywołanie ręczne) pełny zestaw.
        gate_reasons = logic.filter_gate_reasons(
            await self.hub.async_check_plan_gates()
        )
        if gate_reasons:
            raise self._preflight_error(service, gate_reasons)

        readback_age_s = await self._wait_fresh_ems_readback(service)

        snapshot = self._ems_snapshot()
        reasons = logic.ems_preflight_reasons(snapshot)
        if reasons:
            raise self._preflight_error(service, reasons)

        guard_reasons = logic.off_grid_guard_reasons(
            option, snapshot, self.hub.hardware_mode_state(),
            self.hub.grid_loss_state(),
        )
        if guard_reasons:
            raise self._error(
                service,
                logic.RESULT_GUARDED,
                f"{logic.REASON_OFF_GRID_GUARD}:{','.join(guard_reasons)}",
            )

        generation_before = to_float(snapshot.get("ems_generation"), -1.0)
        expected: dict[str, Any] = {
            role: snapshot.get(role) for role in EMS_TUPLE_READBACK_ROLES
        }
        expected[RAW_EMS_MODE_READBACK_CODE] = logic.mode_code_for(option)

        await self.hass.services.async_call(
            "select",
            "select_option",
            {
                "entity_id": self.hub.prefixed("select", SELECT_TRYB_EMS),
                "option": EMS_MODE_RAW_OPTIONS[option],
            },
            blocking=True,
        )
        generation_after = to_float(
            self.hub.get_state(
                self.hub.raw_entity(RAW_EMS_CONTROL_READBACK_GENERATION)
            ),
            -1.0,
        )
        await self._wait_ack(
            service,
            epoch,
            lambda: not logic.ems_ack_reasons(
                self._ems_snapshot(),
                generation_before=generation_before,
                generation_after=generation_after,
                expected=expected,
            ),
        )
        return {
            "result": logic.RESULT_VERIFIED,
            "reason": "mode_readback_confirmed",
            "requested": {"option": option},
            "readback": to_float(
                self.hub.get_state(
                    self.hub.raw_entity(RAW_EMS_MODE_READBACK_CODE)
                ),
                -1.0,
            ),
            "generation_before": generation_before,
            "generation_after": generation_after,
            "readback_age_s": readback_age_s,
        }

    # ----------------------------------------------------- liczby grupy EMS
    async def _set_ems_number(
        self,
        service: str,
        value_raw: Any,
        write_role: str,
        member_role: str,
        digits: int,
    ) -> dict[str, Any]:
        value = to_float(value_raw, None)
        if value is None or not (0.0 <= value <= 100.0):
            raise self._error(
                service, logic.RESULT_GUARDED, f"invalid_value:{value_raw!r}"
            )
        gate = self._gates[service]
        epoch = gate.begin()

        # Bramki planu — w transakcji mostu pomijamy powody blokujące
        # samą transakcję (`a:write_active`, `e:cadence`); most sprawdził
        # je PRZED transakcją. Poza transakcją (wywołanie ręczne) pełny zestaw.
        gate_reasons = logic.filter_gate_reasons(
            await self.hub.async_check_plan_gates()
        )
        if gate_reasons:
            raise self._preflight_error(service, gate_reasons)

        readback_age_s = await self._wait_fresh_ems_readback(service)

        snapshot = self._ems_snapshot()
        reasons = logic.ems_preflight_reasons(snapshot)
        if reasons:
            raise self._preflight_error(service, reasons)

        generation_before = to_float(snapshot.get("ems_generation"), -1.0)
        rounded = round(value, digits)
        expected: dict[str, Any] = {
            role: snapshot.get(role) for role in EMS_TUPLE_READBACK_ROLES
        }
        expected[member_role] = rounded

        await self.hass.services.async_call(
            "number",
            "set_value",
            {
                "entity_id": self.hub.prefixed("number", write_role),
                "value": rounded,
            },
            blocking=True,
        )
        generation_after = to_float(
            self.hub.get_state(
                self.hub.raw_entity(RAW_EMS_CONTROL_READBACK_GENERATION)
            ),
            -1.0,
        )
        await self._wait_ack(
            service,
            epoch,
            lambda: not logic.ems_ack_reasons(
                self._ems_snapshot(),
                generation_before=generation_before,
                generation_after=generation_after,
                expected=expected,
            ),
        )
        return {
            "result": logic.RESULT_VERIFIED,
            "reason": "block_readback_confirmed",
            "requested": {"value": rounded},
            "readback": to_float(
                self.hub.get_state(self.hub.raw_entity(member_role)), -999.0
            ),
            "generation_before": generation_before,
            "generation_after": generation_after,
            "readback_age_s": readback_age_s,
        }

    async def _async_set_ems_maximum_charge_power(
        self, call: ServiceCall
    ) -> dict[str, Any]:
        return await self._set_ems_number(
            SERVICE_SET_EMS_MAXIMUM_CHARGE_POWER,
            call.data["value"],
            NUMBER_MAXIMUM_CHARGE_POWER,
            RAW_EMS_MAXIMUM_CHARGE_POWER_READBACK,
            1,
        )

    async def _async_set_ems_force_charge_soc(
        self, call: ServiceCall
    ) -> dict[str, Any]:
        return await self._set_ems_number(
            SERVICE_SET_EMS_FORCE_CHARGE_SOC,
            call.data["value"],
            NUMBER_FORCE_CHARGE_SOC,
            RAW_EMS_FORCE_CHARGE_SOC_READBACK,
            0,
        )

    async def _async_set_ems_maximum_discharge_power(
        self, call: ServiceCall
    ) -> dict[str, Any]:
        return await self._set_ems_number(
            SERVICE_SET_EMS_MAXIMUM_DISCHARGE_POWER,
            call.data["value"],
            NUMBER_MAXIMUM_DISCHARGE_POWER,
            RAW_EMS_MAXIMUM_DISCHARGE_POWER_READBACK,
            1,
        )

    async def _async_set_ems_force_discharge_soc(
        self, call: ServiceCall
    ) -> dict[str, Any]:
        return await self._set_ems_number(
            SERVICE_SET_EMS_FORCE_DISCHARGE_SOC,
            call.data["value"],
            NUMBER_FORCE_DISCHARGE_SOC,
            RAW_EMS_FORCE_DISCHARGE_SOC_READBACK,
            0,
        )

    # -------------------------------------------------------- grupy RCEm/GCF
    async def _set_readback_group(
        self,
        service: str,
        value_raw: Any,
        *,
        value_min: float,
        value_max: float,
        write_role: str,
        generation_role: str,
        readback_role: str,
    ) -> dict[str, Any]:
        value = to_float(value_raw, None)
        if value is None or not (value_min <= value <= value_max):
            raise self._error(
                service,
                logic.RESULT_GUARDED,
                f"invalid_value:{value_raw!r}",
            )
        gate = self._gates[service]
        epoch = gate.begin()

        snapshot = self._group_snapshot(generation_role)
        snapshot["value"] = value
        reasons = logic.readback_group_preflight_reasons(
            snapshot, generation_role
        )
        if reasons:
            raise self._preflight_error(service, reasons)

        rounded = round(value, 1)
        await self.hass.services.async_call(
            "number",
            "set_value",
            {
                "entity_id": self.hub.prefixed("number", write_role),
                "value": rounded,
            },
            blocking=True,
        )
        after_value = self.hub.get_state(self.hub.raw_entity(generation_role))
        await self._wait_ack(
            service,
            epoch,
            lambda: not logic.readback_group_ack_reasons(
                self._group_snapshot(generation_role),
                generation_role,
                after_value,
                readback_role,
                self.hub.get_state(self.hub.raw_entity(readback_role)),
                rounded,
            ),
        )
        return {
            "result": logic.RESULT_VERIFIED,
            "reason": "readback_confirmed",
            "requested": {"value": rounded},
            "readback": to_float(
                self.hub.get_state(self.hub.raw_entity(readback_role)), -999.0
            ),
            "generation_before": None,
            "generation_after": after_value,
        }

    async def _async_set_battery_max_charge_power(
        self, call: ServiceCall
    ) -> dict[str, Any]:
        return await self._set_readback_group(
            SERVICE_SET_BATTERY_MAX_CHARGE_POWER,
            call.data["value"],
            value_min=0.0,
            value_max=100.0,
            write_role=NUMBER_BATTERY_MAX_CHARGE_POWER,
            generation_role=RAW_BATTERY_CHARGE_POWER_READBACK_GENERATION,
            readback_role=RAW_BATTERY_MAX_CHARGE_POWER_READBACK,
        )

    async def _async_set_gcf_export_limit(
        self, call: ServiceCall
    ) -> dict[str, Any]:
        return await self._set_readback_group(
            SERVICE_SET_GCF_EXPORT_LIMIT,
            call.data["value"],
            value_min=-10.0,
            value_max=200.0,
            write_role=NUMBER_MAXIMUM_EXPORT_POWER_LIMIT,
            generation_role=RAW_GCF_CONTROL_READBACK_GENERATION,
            readback_role=RAW_GCF_MAXIMUM_EXPORT_POWER_READBACK,
        )

    # ---------------------------------------------------------- weryfikator
    async def _async_verify_parallel_aggregate_discharge_response(
        self, call: ServiceCall
    ) -> dict[str, Any]:
        service = SERVICE_VERIFY_PARALLEL_AGGREGATE_DISCHARGE_RESPONSE
        request = {
            "transaction_id": call.data["transaction_id"].strip(),
            "transaction_started_epoch": call.data["transaction_started_epoch"],
            "baseline_generation": call.data["baseline_generation"],
            "latched_esp_uptime_seconds": call.data[
                "latched_esp_uptime_seconds"
            ],
            "owner": call.data["owner"],
            "latched_machine_type": call.data["latched_machine_type"],
            "latched_inverter_count": call.data["latched_inverter_count"],
            "topology_known": call.data["topology_known"],
            "requires_parallel_proof": call.data["requires_parallel_proof"],
            "expected_power_kw": call.data["expected_power_kw"],
            "authoritative_expected_power": call.data[
                "authoritative_expected_power"
            ],
        }
        reasons = logic.verifier_request_reasons(
            transaction_id=request["transaction_id"],
            transaction_started_epoch=request["transaction_started_epoch"],
            latched_esp_uptime_seconds=request[
                "latched_esp_uptime_seconds"
            ],
            owner=request["owner"],
        )
        if reasons:
            raise self._error(
                service, "invalid_request", ",".join(reasons)
            )
        if self._verifier_inflight >= VERIFIER_MAX_PARALLEL:
            raise self._error(
                service,
                "max_parallel_exceeded",
                f"limit:{VERIFIER_MAX_PARALLEL}",
            )
        self._verifier_inflight += 1
        try:
            return await self._run_verifier(service, request)
        finally:
            self._verifier_inflight -= 1

    async def _run_verifier(
        self, service: str, request: dict[str, Any]
    ) -> dict[str, Any]:
        pending_at = dt_util.utcnow().isoformat()
        transition_entry_kw = self._battery_power_kw()
        await self._fire_phase(
            request, "pending", "collecting", "awaiting_fresh_complete_samples",
            pending_at=pending_at, sample_count=0, samples_kw=[],
            grid_samples_kw=[], final_generation=None, completed_at=None,
        )

        if not request["topology_known"]:
            return await self._finish_event(
                request,
                "not_confirmed",
                "precommand_topology_unknown",
                pending_at=pending_at,
                extra=None,
            )
        if not request["requires_parallel_proof"]:
            return await self._finish_event(
                request,
                "not_evaluable",
                "parallel_proof_not_required",
                pending_at=pending_at,
                extra=None,
            )
        aggregate_raw = self.hub.get_state(
            self.hub.raw_entity(RAW_PARALLEL_AGGREGATE_POWER_READBACK_GENERATION)
        )
        if (
            int(request["latched_machine_type"]) != 1
            or int(request["latched_inverter_count"]) < 2
            or to_float(request["baseline_generation"], -1.0) < 0
            or not is_number(aggregate_raw)
        ):
            return await self._finish_event(
                request,
                "not_evaluable",
                "aggregate_generation_unavailable",
                pending_at=pending_at,
                extra=None,
            )

        await self._wait_mode_left_grid_discharge()
        collection_baseline = to_float(
            self.hub.get_state(
                self.hub.raw_entity(
                    RAW_PARALLEL_AGGREGATE_POWER_READBACK_GENERATION
                )
            ),
            -1.0,
        )
        transition_grace_kw = self._battery_power_kw()
        esp_uptime_after_grace = self.hub.get_state(
            self.hub.raw_entity(RAW_ESP_UPTIME)
        )
        latched_uptime = to_float(
            request["latched_esp_uptime_seconds"], -1.0
        )

        if to_float(esp_uptime_after_grace, -1.0) < latched_uptime:
            return await self._finish_event(
                request,
                "not_confirmed",
                "esp_restart_during_response_verification",
                pending_at=pending_at,
                extra={"collection_baseline": collection_baseline},
            )
        if collection_baseline < to_float(request["baseline_generation"], -1.0):
            return await self._finish_event(
                request,
                "not_confirmed",
                "aggregate_generation_reset_during_transition",
                pending_at=pending_at,
                extra={"collection_baseline": collection_baseline},
            )

        samples: list[logic.ResponseSample] = []
        previous_generation = collection_baseline
        for _ in range(VERIFIER_SAMPLE_COUNT):
            sample = await self._collect_sample(
                collection_baseline,
                previous_generation,
                latched_uptime,
                to_float(request["transaction_started_epoch"], 0.0),
            )
            samples.append(sample)
            previous_generation = to_float(sample.generation, -1.0)

        verdict = logic.evaluate_response(
            samples,
            baseline_generation=to_float(
                request["baseline_generation"], -1.0
            ),
            collection_baseline_generation=collection_baseline,
            started_epoch=to_float(request["transaction_started_epoch"], 0.0),
            latched_uptime=latched_uptime,
            expected_kw=to_float(request["expected_power_kw"], 0.0),
            authoritative=bool(request["authoritative_expected_power"]),
            hardware_mode_now=self.hub.hardware_mode_state(),
            esp_uptime_after_grace=esp_uptime_after_grace,
            esp_uptime_now=self.hub.get_state(
                self.hub.raw_entity(RAW_ESP_UPTIME)
            ),
            transition_entry_kw=transition_entry_kw,
            transition_grace_kw=transition_grace_kw,
            machines_type_now=self.hub.get_state(
                self.hub.raw_entity(RAW_MACHINES_TYPE)
            ),
            machine_count_now=self.hub.get_state(
                self.hub.raw_entity(RAW_NUMBER_OF_MACHINES_MASTER_AND_SLAVE)
            ),
            latched_machine_type=int(request["latched_machine_type"]),
            latched_machine_count=int(request["latched_inverter_count"]),
        )
        return await self._finish_event(
            request,
            verdict["result"],
            verdict["reason"],
            pending_at=pending_at,
            extra={"collection_baseline": collection_baseline, "verdict": verdict},
        )

    # ------------------------------------------------------ części weryfikatora
    def _battery_power_kw(self) -> float:
        return (
            to_float(
                self.hub.get_state(
                    self.hub.raw_entity(RAW_OVERVIEW_BATTERY_POWER)
                ),
                -999000.0,
            )
            / 1000.0
        )

    def _reported_epoch(self, entity_id: str) -> float:
        state = self.hass.states.get(entity_id)
        if state is None:
            return 0.0
        stamp = state.last_reported or state.last_updated
        return 0.0 if stamp is None else stamp.timestamp()

    def _sample_ready(
        self,
        previous_generation: float,
        collection_baseline: float,
        latched_uptime: float,
        started_epoch: float,
    ) -> bool:
        if self.hub.hardware_mode_state() != "grid_discharge":
            return True
        uptime_raw = self.hub.get_state(self.hub.raw_entity(RAW_ESP_UPTIME))
        if not is_number(uptime_raw):
            return True
        if to_float(uptime_raw, -1.0) < latched_uptime:
            return True
        generation_raw = self.hub.get_state(
            self.hub.raw_entity(RAW_PARALLEL_AGGREGATE_POWER_READBACK_GENERATION)
        )
        if not is_number(generation_raw):
            return False
        generation = to_float(generation_raw, -1.0)
        if not (generation > previous_generation and generation > collection_baseline):
            return False
        battery_entity = self.hub.raw_entity(RAW_OVERVIEW_BATTERY_POWER)
        grid_entity = self.hub.raw_entity(RAW_OVERVIEW_GRID_TOTAL_ACTIVE_POWER)
        if not (
            is_number(self.hub.get_state(battery_entity))
            and is_number(self.hub.get_state(grid_entity))
        ):
            return False
        return (
            self._reported_epoch(battery_entity) >= started_epoch
            and self._reported_epoch(grid_entity) >= started_epoch
        )

    async def _collect_sample(
        self,
        collection_baseline: float,
        previous_generation: float,
        latched_uptime: float,
        started_epoch: float,
    ) -> logic.ResponseSample:
        deadline = time.monotonic() + VERIFIER_SAMPLE_TIMEOUT_S
        while not self._sample_ready(
            previous_generation,
            collection_baseline,
            latched_uptime,
            started_epoch,
        ):
            if time.monotonic() >= deadline:
                break
            await asyncio.sleep(VERIFIER_POLL_S)
        return logic.ResponseSample(
            generation=self.hub.get_state(
                self.hub.raw_entity(
                    RAW_PARALLEL_AGGREGATE_POWER_READBACK_GENERATION
                )
            ),
            esp_uptime=self.hub.get_state(self.hub.raw_entity(RAW_ESP_UPTIME)),
            battery_kw=self._battery_power_kw(),
            grid_kw=(
                to_float(
                    self.hub.get_state(
                        self.hub.raw_entity(
                            RAW_OVERVIEW_GRID_TOTAL_ACTIVE_POWER
                        )
                    ),
                    -999000.0,
                )
                / 1000.0
            ),
            battery_reported=self._reported_epoch(
                self.hub.raw_entity(RAW_OVERVIEW_BATTERY_POWER)
            ),
            grid_reported=self._reported_epoch(
                self.hub.raw_entity(RAW_OVERVIEW_GRID_TOTAL_ACTIVE_POWER)
            ),
        )

    async def _wait_mode_left_grid_discharge(self) -> None:
        deadline = time.monotonic() + VERIFIER_GRACE_S
        while self.hub.hardware_mode_state() == "grid_discharge":
            if time.monotonic() >= deadline:
                return
            await asyncio.sleep(VERIFIER_POLL_S)

    # ------------------------------------------------- zdarzenia i odpowiedzi
    def _event_common(
        self,
        request: dict[str, Any],
        *,
        result: str,
        reason: str,
        phase: str,
        pending_at: str,
    ) -> dict[str, Any]:
        return {
            "result": result,
            "phase": phase,
            "reason": reason,
            "transaction_id": request["transaction_id"],
            "owner": request["owner"],
            "transaction_started_epoch": request[
                "transaction_started_epoch"
            ],
            "latched_esp_uptime_seconds": request[
                "latched_esp_uptime_seconds"
            ],
            "pending_at": pending_at,
            "verification_horizon_seconds": VERIFIER_HORIZON_S,
            "detected_inverters": request["latched_inverter_count"],
            "latched_machine_type": request["latched_machine_type"],
            "topology_known": request["topology_known"],
            "requires_parallel_proof": request["requires_parallel_proof"],
            "authoritative_expected_power": request[
                "authoritative_expected_power"
            ],
            "expected_power_kw": request["expected_power_kw"],
        }

    async def _fire_phase(
        self,
        request: dict[str, Any],
        result: str,
        phase: str,
        reason: str,
        *,
        pending_at: str,
        sample_count: int,
        samples_kw: list[float],
        grid_samples_kw: list[float],
        final_generation: Any,
        completed_at: Any,
    ) -> None:
        data = self._event_common(
            request,
            result=result,
            reason=reason,
            phase=phase,
            pending_at=pending_at,
        )
        data.update(
            {
                "sample_count": sample_count,
                "samples_kw": samples_kw,
                "grid_samples_kw": grid_samples_kw,
                "baseline_generation": request["baseline_generation"],
                "final_generation": final_generation,
                "completed_at": completed_at,
            }
        )
        self.hass.bus.async_fire(EVENT_PHYSICAL_RESPONSE, data)

    async def _finish_event(
        self,
        request: dict[str, Any],
        result: str,
        reason: str,
        *,
        pending_at: str,
        extra: dict[str, Any] | None,
    ) -> dict[str, Any]:
        completed_at = dt_util.utcnow().isoformat()
        collection_baseline = (
            extra.get("collection_baseline") if extra else None
        )
        verdict = extra.get("verdict") if extra else None
        data = self._event_common(
            request,
            result=result,
            reason=reason,
            phase="complete",
            pending_at=pending_at,
        )
        data.update(
            {
                "sample_count": (
                    verdict["sample_count"] if verdict is not None else 0
                ),
                "samples_kw": (
                    verdict["samples_kw"] if verdict is not None else []
                ),
                "grid_samples_kw": (
                    verdict["grid_samples_kw"] if verdict is not None else []
                ),
                "baseline_generation": request["baseline_generation"],
                "final_generation": (
                    verdict.get("final_generation")
                    if verdict is not None
                    else None
                ),
                "completed_at": completed_at,
            }
        )
        if collection_baseline is not None:
            data["collection_baseline_generation"] = collection_baseline
        if verdict is not None:
            data.update(
                {
                    "observed_median_power_kw": verdict["median_kw"],
                    "observed_spread_kw": verdict["spread_kw"],
                    "sampled_transition_peak_kw": verdict[
                        "sampled_transition_peak_kw"
                    ],
                    "sampled_transition_observed": verdict[
                        "sampled_transition_observed"
                    ],
                    "stable_window_start": verdict["stable_window_start"],
                    "tolerance_kw": verdict["tolerance_kw"],
                }
            )
        self.hass.bus.async_fire(EVENT_PHYSICAL_RESPONSE, data)
        await self._await_response_ownership(request)
        return data

    async def _await_response_ownership(
        self, request: dict[str, Any]
    ) -> None:
        deadline = time.monotonic() + VERIFIER_OWNERSHIP_WAIT_S
        started_epoch = to_float(request["transaction_started_epoch"], 0.0)
        while time.monotonic() < deadline:
            state = self.hass.states.get(ENTITY_PHYSICAL_RESPONSE)
            if state is not None and state.state != "pending":
                attrs = state.attributes
                if (
                    attrs.get("transaction_id") == request["transaction_id"]
                    and attrs.get("owner") == request["owner"]
                ):
                    completed = attrs.get("completed_at")
                    if completed is not None:
                        parsed = dt_util.parse_datetime(str(completed))
                        if parsed is not None and parsed.timestamp() >= started_epoch:
                            return
            await asyncio.sleep(0.25)
