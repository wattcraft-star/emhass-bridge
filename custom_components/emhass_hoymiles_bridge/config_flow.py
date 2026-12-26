"""Config flow i options flow — sekcje Kontrakt i Sprzęt (E2)."""
from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.helpers import selector

from .const import (
    LEGACY_OPTION_KEYS,
    CONF_EMHASS_API_TOKEN,
    CONF_EMHASS_URL,
    CONF_EV_AUTO,
    CONF_EV_CHARGER_ENTITY,
    CONF_EV_CURRENT_ENTITY,
    CONF_EV_MAX_CURRENT_A,
    CONF_EV_MIN_CURRENT_A,
    CONF_EV_PHASES,
    CONF_EV_PLAN_ENTITY,
    CONF_EV_POWER_ENTITY,
    CONF_EV_POWER_SENSOR,
    CONF_EV_SEMI_CONTINUOUS,
    CONF_EV_VOLTAGE,
    CONF_LOAD_EXCLUDE_ENTITIES,
    CONF_EPS_SAFETY_MODE,
    CONF_OFFGRID_INVERT,
    CONF_OFFGRID_SENSOR,
    CONF_FIRMWARE_DEVICE,
    CONF_FIRMWARE_PREFIX,
    CONF_IMPORT_GUARD_COOLDOWN_S,
    CONF_IMPORT_GUARD_DURATION_S,
    CONF_IMPORT_GUARD_MAX_OVERRIDE_S,
    CONF_IMPORT_GUARD_PV_STABLE_S,
    CONF_IMPORT_GUARD_PV_SURPLUS_W,
    CONF_IMPORT_GUARD_RECOVERY_RATIO,
    CONF_IMPORT_GUARD_RECOVERY_S,
    CONF_IMPORT_GUARD_SENSOR_TIMEOUT_S,
    CONF_IMPORT_GUARD_THRESHOLD_W,
    CONF_INVERTER_RATED_POWER_KW,
    CONF_OPTIMIZE_ACTION,
    CONF_OPTIMIZE_HORIZON_H,
    CONF_OPTIMIZATION_STEP_MIN,
    CONF_OPTIM_STATUS,
    CONF_POWER_DEADBAND_PP,
    CONF_FUSE_CADENCE_S,
    CONF_SAFE_MODE_ON_DISARM,
    CONF_PRICE_GUARD_ENABLED,
    CONF_PRICE_GUARD_MIN_SELL,
    CONF_PRICE_GUARD_MAX_BUY,
    CONF_P_BATT_FORECAST,
    CONF_P_GRID_FORECAST,
    CONF_P_LOAD_FORECAST,
    CONF_PRICE_FALLBACK,
    CONF_PRICE_FORECAST_ENABLED,
    CONF_PRICE_TAIL_SOURCE,
    CONF_PRICE_FORECAST_USE_OWN_PV,
    CONF_PRICE_FORECAST_PV_EFFICIENCY,
    CONF_PRICE_FORECAST_PV_AZIMUTH,
    CONF_PRICE_FORECAST_PV_TILT,
    CONF_PRICE_FORECAST_PV_KWP,
    CONF_PRICE_FORECAST_PV_SOURCE,
    CONF_PRICE_FORECAST_PV_USE_OPENMETEO_FALLBACK,
    CONF_DYNAMIC_FLOOR_ALERT_SENSORS,
    CONF_DYNAMIC_FLOOR_ENABLED,
    CONF_DYNAMIC_FLOOR_FROST_SENSORS,
    CONF_DYNAMIC_FLOOR_LIGHTNING_SENSOR,
    CONF_DYNAMIC_FLOOR_PV_TODAY,
    CONF_DYNAMIC_FLOOR_PV_TOMORROW,
    CONF_DYNAMIC_FLOOR_TEMP_SENSORS,
    CONF_PRICE_FORECAST_LONGITUDE,
    CONF_PRICE_FORECAST_LATITUDE,
    CONF_PV_FORECAST_ENABLED,
    CONF_PV_FORECAST_SENSOR,
    CONF_SOC_BATT_FORECAST,
    CONF_SOC_NOW,
    CONF_PEP_BUY_SENSOR,
    CONF_PEP_SELL_SENSOR,
    CONF_PEP_RCEM_SENSOR,
    DEFAULT_PEP_BUY_SENSOR,
    DEFAULT_PEP_SELL_SENSOR,
    DEFAULT_PEP_RCEM_SENSOR,
    CONF_SELL_PRICE_MODE,
    SELL_PRICE_MODES,
    DEFAULT_SELL_PRICE_MODE,
    CONF_SELL_PRICE_FIXED,
    CONF_SELL_PRICE_BUY_FACTOR,
    DEFAULT_SELL_PRICE_FIXED,
    DEFAULT_SELL_PRICE_BUY_FACTOR,
    CONF_BUY_PRICE_MODE,
    BUY_PRICE_MODES,
    DEFAULT_BUY_PRICE_MODE,
    CONF_BUY_PRICE_MARGIN,
    DEFAULT_BUY_PRICE_MARGIN,
    CONF_BUY_PRICE_MULTIPLIER,
    DEFAULT_BUY_PRICE_MULTIPLIER,
    BUY_PRICE_MULTIPLIERS,
    DEFAULT_EMHASS_API_TOKEN,
    DEFAULT_EMHASS_URL,
    DEFAULT_FIRMWARE_PREFIX,
    DEFAULT_IMPORT_GUARD_COOLDOWN_S,
    DEFAULT_IMPORT_GUARD_DURATION_S,
    DEFAULT_IMPORT_GUARD_MAX_OVERRIDE_S,
    DEFAULT_IMPORT_GUARD_PV_STABLE_S,
    DEFAULT_IMPORT_GUARD_PV_SURPLUS_W,
    DEFAULT_IMPORT_GUARD_RECOVERY_RATIO,
    DEFAULT_IMPORT_GUARD_RECOVERY_S,
    DEFAULT_IMPORT_GUARD_SENSOR_TIMEOUT_S,
    DEFAULT_IMPORT_GUARD_THRESHOLD_W,
    DEFAULT_INVERTER_RATED_POWER_KW,
    DEFAULT_OPTIMIZE_ACTION,
    DEFAULT_POWER_DEADBAND_PP,
    DEFAULT_FUSE_CADENCE_S,
    DEFAULT_SAFE_MODE_ON_DISARM,
    DEFAULT_PRICE_GUARD_ENABLED,
    DEFAULT_PRICE_GUARD_MIN_SELL,
    DEFAULT_PRICE_GUARD_MAX_BUY,
    DEFAULT_OPTIMIZE_HORIZON_H,
    DEFAULT_OPTIMIZATION_STEP_MIN,
    DEFAULT_OPTIM_STATUS,
    OPTIMIZATION_STEPS_MIN,
    DEFAULT_P_BATT_FORECAST,
    DEFAULT_P_GRID_FORECAST,
    DEFAULT_P_LOAD_FORECAST,
    DEFAULT_PRICE_FALLBACK,
    DEFAULT_PRICE_FORECAST_ENABLED,
    DEFAULT_PRICE_TAIL_SOURCE,
    PRICE_TAIL_SOURCES,
    DEFAULT_PRICE_FORECAST_USE_OWN_PV,
    DEFAULT_PRICE_FORECAST_PV_EFFICIENCY,
    DEFAULT_PRICE_FORECAST_PV_KWP,
    DEFAULT_PRICE_FORECAST_PV_SOURCE,
    DEFAULT_PRICE_FORECAST_PV_USE_OPENMETEO_FALLBACK,
    DEFAULT_DYNAMIC_FLOOR_ALERT_SENSORS,
    DEFAULT_DYNAMIC_FLOOR_ENABLED,
    DEFAULT_DYNAMIC_FLOOR_FROST_SENSORS,
    DEFAULT_DYNAMIC_FLOOR_LIGHTNING_SENSOR,
    DEFAULT_DYNAMIC_FLOOR_PV_TODAY,
    DEFAULT_DYNAMIC_FLOOR_PV_TOMORROW,
    DEFAULT_DYNAMIC_FLOOR_TEMP_SENSORS,
    PV_FORECAST_SOURCE_SOLCAST,
    PV_FORECAST_SOURCE_SOLAR_FORECAST,
    PV_FORECAST_SOURCES,
    DEFAULT_PRICE_FORECAST_PV_AZIMUTH,
    DEFAULT_PRICE_FORECAST_PV_TILT,
    DEFAULT_EV_PLAN_ENTITY,
    DEFAULT_EV_MAX_CURRENT_A,
    DEFAULT_EV_MIN_CURRENT_A,
    DEFAULT_EV_PHASES,
    DEFAULT_EV_SEMI_CONTINUOUS,
    DEFAULT_EV_VOLTAGE,
    DEFAULT_LOAD_EXCLUDE_ENTITIES,
    DEFAULT_PV_FORECAST_ENABLED,
    DEFAULT_PV_FORECAST_SENSOR,
    DEFAULT_SOC_BATT_FORECAST,
    DEFAULT_SOC_NOW,
    DOMAIN,
    FUSE_CADENCE_MAX,
    FUSE_CADENCE_MIN,
    NAME,
    OPTIMIZE_ACTIONS,
    POWER_DEADBAND_MAX,
    POWER_DEADBAND_MIN,
    PRICE_GUARD_MIN_SELL_MIN,
    PRICE_GUARD_MIN_SELL_MAX,
    PRICE_GUARD_MAX_BUY_MIN,
    PRICE_GUARD_MAX_BUY_MAX,
    PRICE_GUARD_STEP,
)
from .pv_forecast import pv_forecast_blocker

_LOGGER = logging.getLogger(__name__)

_SENSOR_SELECTOR = selector.EntitySelector(
    selector.EntitySelectorConfig(domain="sensor")
)

def _default_contract() -> dict[str, Any]:
    """Domyślne encje kontraktu (most referencyjny)."""
    return {
        CONF_P_BATT_FORECAST: DEFAULT_P_BATT_FORECAST,
        CONF_SOC_BATT_FORECAST: DEFAULT_SOC_BATT_FORECAST,
        CONF_P_GRID_FORECAST: DEFAULT_P_GRID_FORECAST,
        CONF_P_LOAD_FORECAST: DEFAULT_P_LOAD_FORECAST,
        CONF_OPTIM_STATUS: DEFAULT_OPTIM_STATUS,
        CONF_SOC_NOW: DEFAULT_SOC_NOW,
    }

def _opt_entity(key: str, default: Any) -> Any:
    """Klucz opcjonalnej encji.

    Pusty default pomijamy: EntitySelector odrzuca "" komunikatem
    „Entity is neither a valid entity ID nor a valid UUID".
    """
    value = str(default or "").strip()
    return vol.Optional(key, default=value) if value else vol.Optional(key)


def _contract_schema(current: dict[str, Any]) -> vol.Schema:
    """Schemat formularza sekcji Kontrakt."""
    return vol.Schema(
        {
            vol.Required(
                CONF_P_BATT_FORECAST, default=current[CONF_P_BATT_FORECAST]
            ): _SENSOR_SELECTOR,
            vol.Required(
                CONF_SOC_BATT_FORECAST, default=current[CONF_SOC_BATT_FORECAST]
            ): _SENSOR_SELECTOR,
            vol.Required(
                CONF_P_GRID_FORECAST, default=current[CONF_P_GRID_FORECAST]
            ): _SENSOR_SELECTOR,
            vol.Required(
                CONF_P_LOAD_FORECAST, default=current[CONF_P_LOAD_FORECAST]
            ): _SENSOR_SELECTOR,
            vol.Required(
                CONF_OPTIM_STATUS, default=current[CONF_OPTIM_STATUS]
            ): _SENSOR_SELECTOR,
            vol.Required(
                CONF_SOC_NOW, default=current[CONF_SOC_NOW]
            ): _SENSOR_SELECTOR,
        }
    )

def _ev_schema(current: dict[str, Any]) -> vol.Schema:
    """Schemat formularza sekcji EV (obciążenie oddeferrable EMHASS-a)."""
    return vol.Schema(
        {
            vol.Required(
                CONF_EV_PLAN_ENTITY, default=current[CONF_EV_PLAN_ENTITY]
            ): _SENSOR_SELECTOR,
            _opt_entity(
                CONF_EV_CHARGER_ENTITY,
                current.get(CONF_EV_CHARGER_ENTITY, ""),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(
                    domain=["switch", "input_boolean", "select"]
                )
            ),
            _opt_entity(
                CONF_EV_POWER_ENTITY, current.get(CONF_EV_POWER_ENTITY, "")
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain=["number", "select", "input_number"])
            ),
            _opt_entity(
                CONF_EV_CURRENT_ENTITY,
                current.get(CONF_EV_CURRENT_ENTITY, ""),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain=["number", "input_number"])
            ),
            _opt_entity(
                CONF_EV_POWER_SENSOR,
                current.get(CONF_EV_POWER_SENSOR, ""),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor")
            ),
            vol.Optional(
                CONF_EV_PHASES,
                default=str(current.get(CONF_EV_PHASES, DEFAULT_EV_PHASES)),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[
                        {"value": "1", "label": "1"},
                        {"value": "3", "label": "3"},
                    ],
                    mode="dropdown",
                )
            ),
            vol.Optional(
                CONF_EV_VOLTAGE,
                default=float(current.get(CONF_EV_VOLTAGE, DEFAULT_EV_VOLTAGE)),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=100, max=500, step=1, mode="box", unit_of_measurement="V"
                )
            ),
            vol.Optional(
                CONF_EV_MIN_CURRENT_A,
                default=float(
                    current.get(CONF_EV_MIN_CURRENT_A, DEFAULT_EV_MIN_CURRENT_A)
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0, max=64, step=1, mode="box", unit_of_measurement="A"
                )
            ),
            vol.Optional(
                CONF_EV_MAX_CURRENT_A,
                default=float(
                    current.get(CONF_EV_MAX_CURRENT_A, DEFAULT_EV_MAX_CURRENT_A)
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0, max=64, step=1, mode="box", unit_of_measurement="A"
                )
            ),
            vol.Optional(
                CONF_EV_SEMI_CONTINUOUS,
                default=bool(current.get(CONF_EV_SEMI_CONTINUOUS, DEFAULT_EV_SEMI_CONTINUOUS)),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_EV_AUTO, default=bool(current.get(CONF_EV_AUTO, False))
            ): selector.BooleanSelector(),
        }
    )

class EmhassHoymilesBridgeConfigFlow(ConfigFlow, domain=DOMAIN):
    """Flow konfiguracji — jeden wpis mostu."""

    VERSION = 1
    MINOR_VERSION = 2  # 2 = usunięte klucze starej warstwy Energy Wallet

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Formularz instalacji — sekcja Sprzęt (prefiks encji + urządzenie + moc).

        Sprzęt jest pierwszy, aby instalator pakietów (assets.py) znał prefiks
        firmware w chwili tworzenia encji i podmienił nazwy encji w plikach YAML.
        Kontrakt, Ceny, ImportGuard i EV uzupełnia się później w Opcjach.
        """
        if self._async_current_entries():
            return self.async_abort(reason="single_instance_allowed")
        if user_input is not None:
            device_id = str(user_input.get(CONF_FIRMWARE_DEVICE, "") or "").strip()
            prefix = str(user_input.get(CONF_FIRMWARE_PREFIX, "") or "").strip()
            if device_id and not prefix:
                prefix = self._device_prefix(device_id)
            try:
                rated_kw = int(
                    user_input.get(CONF_INVERTER_RATED_POWER_KW)
                    or DEFAULT_INVERTER_RATED_POWER_KW
                )
            except (TypeError, ValueError):
                rated_kw = DEFAULT_INVERTER_RATED_POWER_KW
            return self.async_create_entry(
                title=NAME,
                data={
                    CONF_FIRMWARE_DEVICE: device_id,
                    CONF_FIRMWARE_PREFIX: prefix or DEFAULT_FIRMWARE_PREFIX,
                    CONF_INVERTER_RATED_POWER_KW: rated_kw,
                },
            )
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Optional(
                        CONF_FIRMWARE_DEVICE, default=""
                    ): selector.DeviceSelector(
                        selector.DeviceSelectorConfig(
                            filter=[{"integration": "esphome"}]
                        )
                    ),
                    vol.Optional(
                        CONF_FIRMWARE_PREFIX, default=DEFAULT_FIRMWARE_PREFIX
                    ): selector.TextSelector(),
                    vol.Required(
                        CONF_INVERTER_RATED_POWER_KW,
                        default=DEFAULT_INVERTER_RATED_POWER_KW,
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=5, max=20, step=1, mode="box",
                            unit_of_measurement="kW",
                        )
                    ),
                }
            ),
        )

    @callback
    def _device_prefix(self, device_id: str) -> str:
        """Slug nazwy urządzenia ESPHome — kandydat na prefiks encji."""
        from homeassistant.helpers import device_registry as dr
        from homeassistant.util import slugify

        try:
            device = dr.async_get(self.hass).async_get(device_id)
        except Exception:  # noqa: BLE001
            return ""
        return slugify(device.name) if device is not None else ""

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: ConfigEntry,
    ) -> EmhassHoymilesBridgeOptionsFlow:
        """Uchwyt options flow."""
        return EmhassHoymilesBridgeOptionsFlow()

class EmhassHoymilesBridgeOptionsFlow(OptionsFlow):
    """Flow opcji: menu sekcji (Kontrakt, Sprzęt, Ceny i EMHASS)."""

    def async_create_entry(
        self,
        *,
        title: str | None = None,
        data: dict[str, Any] | None = None,
        description: str | None = None,
        description_placeholders: dict[str, str] | None = None,
    ) -> ConfigFlowResult:
        """Zapis opcji bez kluczy usuniętej warstwy Energy Wallet."""
        cleaned = {
            key: value
            for key, value in (data or {}).items()
            if key not in LEGACY_OPTION_KEYS
        }
        return super().async_create_entry(
            title=title,
            data=cleaned,
            description=description,
            description_placeholders=description_placeholders,
        )

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Menu sekcji opcji."""
        return self.async_show_menu(
            step_id="init",
            menu_options=["hardware", "contract", "import_guard", "pricing", "ev"],
        )

    async def async_step_contract(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Sekcja Kontrakt (scalana z pozostałymi opcjami)."""
        if user_input is not None:
            return self.async_create_entry(
                data={**self.config_entry.options, **user_input}
            )
        current = {
            **_default_contract(),
            **self.config_entry.data,
            **self.config_entry.options,
        }
        return self.async_show_form(
            step_id="contract", data_schema=_contract_schema(current)
        )

    async def async_step_ev(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Sekcja EV: plan ładowania (obciążenie oddeferrable EMHASS-a)."""
        if user_input is not None:
            return self.async_create_entry(
                data={
                    **self.config_entry.options,
                    CONF_EV_PLAN_ENTITY: str(
                        user_input.get(CONF_EV_PLAN_ENTITY) or DEFAULT_EV_PLAN_ENTITY
                    ),
                    CONF_EV_CHARGER_ENTITY: str(
                        user_input.get(CONF_EV_CHARGER_ENTITY) or ""
                    ),
                    CONF_EV_POWER_ENTITY: str(
                        user_input.get(CONF_EV_POWER_ENTITY) or ""
                    ),
                    CONF_EV_CURRENT_ENTITY: str(
                        user_input.get(CONF_EV_CURRENT_ENTITY) or ""
                    ),
                    CONF_EV_POWER_SENSOR: str(
                        user_input.get(CONF_EV_POWER_SENSOR) or ""
                    ),
                    CONF_EV_PHASES: (
                        3
                        if str(user_input.get(CONF_EV_PHASES) or DEFAULT_EV_PHASES)
                        == "3"
                        else 1
                    ),
                    CONF_EV_VOLTAGE: float(
                        user_input.get(CONF_EV_VOLTAGE) or DEFAULT_EV_VOLTAGE
                    ),
                    CONF_EV_MIN_CURRENT_A: float(
                        user_input.get(CONF_EV_MIN_CURRENT_A)
                        or DEFAULT_EV_MIN_CURRENT_A
                    ),
                    CONF_EV_MAX_CURRENT_A: float(
                        user_input.get(CONF_EV_MAX_CURRENT_A)
                        or DEFAULT_EV_MAX_CURRENT_A
                    ),
                    CONF_EV_AUTO: bool(user_input.get(CONF_EV_AUTO, False)),
                }
            )
        current = {
            CONF_EV_PLAN_ENTITY: DEFAULT_EV_PLAN_ENTITY,
            **self.config_entry.data,
            **self.config_entry.options,
        }
        return self.async_show_form(step_id="ev", data_schema=_ev_schema(current))

    async def async_step_hardware(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Sekcja Sprzęt: urządzenie ESPHome z firmware'em + prefiks encji + moc znamionowa."""
        if user_input is not None:
            device_id = str(user_input.get(CONF_FIRMWARE_DEVICE, "") or "").strip()
            prefix = str(user_input.get(CONF_FIRMWARE_PREFIX, "")).strip()
            if device_id and not prefix:
                prefix = await self._async_device_prefix(device_id)
            rated_kw = user_input.get(CONF_INVERTER_RATED_POWER_KW)
            if rated_kw is None:
                rated_kw = DEFAULT_INVERTER_RATED_POWER_KW
            else:
                try:
                    rated_kw = int(rated_kw)
                except (TypeError, ValueError):
                    rated_kw = DEFAULT_INVERTER_RATED_POWER_KW
            return self.async_create_entry(
                data={
                    **self.config_entry.options,
                    CONF_FIRMWARE_DEVICE: device_id,
                    CONF_FIRMWARE_PREFIX: prefix or DEFAULT_FIRMWARE_PREFIX,
                    CONF_INVERTER_RATED_POWER_KW: rated_kw,
                    CONF_POWER_DEADBAND_PP: _clamp(
                        user_input,
                        CONF_POWER_DEADBAND_PP,
                        DEFAULT_POWER_DEADBAND_PP,
                        POWER_DEADBAND_MIN,
                        POWER_DEADBAND_MAX,
                    ),
                    CONF_FUSE_CADENCE_S: _clamp(
                        user_input,
                        CONF_FUSE_CADENCE_S,
                        DEFAULT_FUSE_CADENCE_S,
                        FUSE_CADENCE_MIN,
                        FUSE_CADENCE_MAX,
                    ),
                    CONF_SAFE_MODE_ON_DISARM: bool(
                        user_input.get(
                            CONF_SAFE_MODE_ON_DISARM,
                            DEFAULT_SAFE_MODE_ON_DISARM,
                        )
                    ),
                    CONF_OFFGRID_SENSOR: str(
                        user_input.get(CONF_OFFGRID_SENSOR) or ""
                    ),
                    CONF_OFFGRID_INVERT: bool(
                        user_input.get(CONF_OFFGRID_INVERT, False)
                    ),
                    CONF_EPS_SAFETY_MODE: str(
                        user_input.get(CONF_EPS_SAFETY_MODE) or "none"
                    ),
                }
            )
        current = {
            **self.config_entry.data,
            **self.config_entry.options,
        }
        current_device = (
            self.config_entry.options.get(CONF_FIRMWARE_DEVICE)
            or self.config_entry.data.get(CONF_FIRMWARE_DEVICE)
            or ""
        )
        current_prefix = (
            self.config_entry.options.get(CONF_FIRMWARE_PREFIX)
            or DEFAULT_FIRMWARE_PREFIX
        )
        current_rated_kw = (
            self.config_entry.options.get(CONF_INVERTER_RATED_POWER_KW)
            or self.config_entry.data.get(CONF_INVERTER_RATED_POWER_KW)
            or DEFAULT_INVERTER_RATED_POWER_KW
        )
        return self.async_show_form(
            step_id="hardware",
            data_schema=vol.Schema(
                {
                    vol.Optional(
                        CONF_FIRMWARE_DEVICE, default=current_device
                    ): selector.DeviceSelector(
                        selector.DeviceSelectorConfig(
                            filter=[{"integration": "esphome"}]
                        )
                    ),
                    vol.Optional(
                        CONF_FIRMWARE_PREFIX, default=current_prefix
                    ): selector.TextSelector(),
                    vol.Required(
                        CONF_INVERTER_RATED_POWER_KW,
                        default=current_rated_kw,
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=5, max=20, step=1, mode="box", unit_of_measurement="kW"
                        )
                    ),
                    vol.Optional(
                        CONF_POWER_DEADBAND_PP,
                        default=_clamp(
                            current,
                            CONF_POWER_DEADBAND_PP,
                            DEFAULT_POWER_DEADBAND_PP,
                            POWER_DEADBAND_MIN,
                            POWER_DEADBAND_MAX,
                        ),
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=0.0, max=100.0, step=0.5, mode="box", unit_of_measurement="%"
                        )
                    ),
                    vol.Optional(
                        CONF_FUSE_CADENCE_S,
                        default=_clamp(
                            current,
                            CONF_FUSE_CADENCE_S,
                            DEFAULT_FUSE_CADENCE_S,
                            FUSE_CADENCE_MIN,
                            FUSE_CADENCE_MAX,
                        ),
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=30.0,
                            max=3600.0,
                            step=10.0,
                            mode="box",
                            unit_of_measurement="s",
                        )
                    ),
                    vol.Optional(
                        CONF_SAFE_MODE_ON_DISARM,
                        default=bool(
                            current.get(
                                CONF_SAFE_MODE_ON_DISARM,
                                DEFAULT_SAFE_MODE_ON_DISARM,
                            )
                        ),
                    ): selector.BooleanSelector(),
                    _opt_entity(
                        CONF_OFFGRID_SENSOR,
                        current.get(CONF_OFFGRID_SENSOR, ""),
                    ): selector.EntitySelector(
                        selector.EntitySelectorConfig(domain="binary_sensor")
                    ),
                    vol.Optional(
                        CONF_OFFGRID_INVERT,
                        default=bool(current.get(CONF_OFFGRID_INVERT, False)),
                    ): selector.BooleanSelector(),
                    vol.Optional(
                        CONF_EPS_SAFETY_MODE,
                        default=str(current.get(CONF_EPS_SAFETY_MODE, "none")),
                    ): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=[
                                {
                                    "value": "none",
                                    "label": "Wyłączona (tylko diagnostyka)",
                                },
                                {
                                    "value": "limit",
                                    "label": "Tylko limit rozładowania",
                                },
                                {
                                    "value": "full",
                                    "label": "Limit + tryb self-use",
                                },
                            ],
                            mode="dropdown",
                        )
                    ),
                }
            ),
        )

    async def async_step_import_guard(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Sekcja ImportGuard: próg poboru z sieci i parametry reakcji."""
        if user_input is not None:
            return self.async_create_entry(
                data={
                    **self.config_entry.options,
                    CONF_IMPORT_GUARD_THRESHOLD_W: float(
                        user_input.get(CONF_IMPORT_GUARD_THRESHOLD_W)
                        or DEFAULT_IMPORT_GUARD_THRESHOLD_W
                    ),
                    CONF_IMPORT_GUARD_DURATION_S: float(
                        user_input.get(CONF_IMPORT_GUARD_DURATION_S)
                        or DEFAULT_IMPORT_GUARD_DURATION_S
                    ),
                    CONF_IMPORT_GUARD_COOLDOWN_S: float(
                        user_input.get(CONF_IMPORT_GUARD_COOLDOWN_S)
                        or DEFAULT_IMPORT_GUARD_COOLDOWN_S
                    ),
                    CONF_IMPORT_GUARD_MAX_OVERRIDE_S: float(
                        user_input.get(CONF_IMPORT_GUARD_MAX_OVERRIDE_S)
                        or DEFAULT_IMPORT_GUARD_MAX_OVERRIDE_S
                    ),
                    CONF_IMPORT_GUARD_RECOVERY_RATIO: float(
                        user_input.get(CONF_IMPORT_GUARD_RECOVERY_RATIO)
                        or DEFAULT_IMPORT_GUARD_RECOVERY_RATIO
                    ),
                    CONF_IMPORT_GUARD_RECOVERY_S: float(
                        user_input.get(CONF_IMPORT_GUARD_RECOVERY_S)
                        or DEFAULT_IMPORT_GUARD_RECOVERY_S
                    ),
                    CONF_IMPORT_GUARD_PV_SURPLUS_W: float(
                        user_input.get(CONF_IMPORT_GUARD_PV_SURPLUS_W)
                        or DEFAULT_IMPORT_GUARD_PV_SURPLUS_W
                    ),
                    CONF_IMPORT_GUARD_PV_STABLE_S: float(
                        user_input.get(CONF_IMPORT_GUARD_PV_STABLE_S)
                        or DEFAULT_IMPORT_GUARD_PV_STABLE_S
                    ),
                    CONF_IMPORT_GUARD_SENSOR_TIMEOUT_S: float(
                        user_input.get(CONF_IMPORT_GUARD_SENSOR_TIMEOUT_S)
                        or DEFAULT_IMPORT_GUARD_SENSOR_TIMEOUT_S
                    ),
                }
            )
        current = {
            **self.config_entry.data,
            **self.config_entry.options,
        }
        return self.async_show_form(
            step_id="import_guard",
            data_schema=vol.Schema(
                {
                    vol.Optional(
                        CONF_IMPORT_GUARD_THRESHOLD_W,
                        default=float(
                            current.get(CONF_IMPORT_GUARD_THRESHOLD_W)
                            or DEFAULT_IMPORT_GUARD_THRESHOLD_W
                        ),
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=0,
                            max=100000,
                            step=100,
                            mode="box",
                            unit_of_measurement="W",
                        )
                    ),
                    vol.Optional(
                        CONF_IMPORT_GUARD_DURATION_S,
                        default=float(
                            current.get(CONF_IMPORT_GUARD_DURATION_S)
                            or DEFAULT_IMPORT_GUARD_DURATION_S
                        ),
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=0,
                            max=600,
                            step=1,
                            mode="box",
                            unit_of_measurement="s",
                        )
                    ),
                    vol.Optional(
                        CONF_IMPORT_GUARD_COOLDOWN_S,
                        default=float(
                            current.get(CONF_IMPORT_GUARD_COOLDOWN_S)
                            or DEFAULT_IMPORT_GUARD_COOLDOWN_S
                        ),
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=0,
                            max=3600,
                            step=30,
                            mode="box",
                            unit_of_measurement="s",
                        )
                    ),
                    vol.Optional(
                        CONF_IMPORT_GUARD_MAX_OVERRIDE_S,
                        default=float(
                            current.get(CONF_IMPORT_GUARD_MAX_OVERRIDE_S)
                            or DEFAULT_IMPORT_GUARD_MAX_OVERRIDE_S
                        ),
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=60,
                            max=86400,
                            step=60,
                            mode="box",
                            unit_of_measurement="s",
                        )
                    ),
                    vol.Optional(
                        CONF_IMPORT_GUARD_RECOVERY_RATIO,
                        default=float(
                            current.get(CONF_IMPORT_GUARD_RECOVERY_RATIO)
                            or DEFAULT_IMPORT_GUARD_RECOVERY_RATIO
                        ),
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=0.1,
                            max=1.0,
                            step=0.05,
                            mode="box",
                        )
                    ),
                    vol.Optional(
                        CONF_IMPORT_GUARD_RECOVERY_S,
                        default=float(
                            current.get(CONF_IMPORT_GUARD_RECOVERY_S)
                            or DEFAULT_IMPORT_GUARD_RECOVERY_S
                        ),
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=0,
                            max=3600,
                            step=10,
                            mode="box",
                            unit_of_measurement="s",
                        )
                    ),
                    vol.Optional(
                        CONF_IMPORT_GUARD_PV_SURPLUS_W,
                        default=float(
                            current.get(CONF_IMPORT_GUARD_PV_SURPLUS_W)
                            or DEFAULT_IMPORT_GUARD_PV_SURPLUS_W
                        ),
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=0,
                            max=50000,
                            step=50,
                            mode="box",
                            unit_of_measurement="W",
                        )
                    ),
                    vol.Optional(
                        CONF_IMPORT_GUARD_PV_STABLE_S,
                        default=float(
                            current.get(CONF_IMPORT_GUARD_PV_STABLE_S)
                            or DEFAULT_IMPORT_GUARD_PV_STABLE_S
                        ),
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=0,
                            max=3600,
                            step=10,
                            mode="box",
                            unit_of_measurement="s",
                        )
                    ),
                    vol.Optional(
                        CONF_IMPORT_GUARD_SENSOR_TIMEOUT_S,
                        default=float(
                            current.get(CONF_IMPORT_GUARD_SENSOR_TIMEOUT_S)
                            or DEFAULT_IMPORT_GUARD_SENSOR_TIMEOUT_S
                        ),
                    ): selector.NumberSelector(
                        selector.NumberSelectorConfig(
                            min=60,
                            max=3600,
                            step=10,
                            mode="box",
                            unit_of_measurement="s",
                        )
                    ),
                }
            ),
        )

    async def _async_device_prefix(self, device_id: str) -> str:
        """Prefiks encji z nazwy wybranego urządzenia (slug nazwy)."""
        from homeassistant.helpers import device_registry as dr
        from homeassistant.util import slugify

        try:
            device = dr.async_get(self.hass).async_get(device_id)
        except Exception:  # noqa: BLE001
            return ""
        return slugify(device.name) if device is not None else ""

    async def async_step_pricing(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Sekcja Ceny i EMHASS: warstwa cen + wyzwalanie optymalizacji."""
        try:
            return await self._async_step_pricing_impl(user_input)
        except Exception:
            _LOGGER.exception("Błąd kroku 'pricing' w opcjach integracji")
            raise

    async def _async_step_pricing_impl(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Sekcja Ceny i EMHASS: warstwa cen + wyzwalanie optymalizacji."""
        if user_input is not None:
            # SelectSelector zwraca string; trzymamy liczbę w opcjach, żeby
            # hub i adapter czytały mnożnik jako float.
            if CONF_BUY_PRICE_MULTIPLIER in user_input:
                try:
                    user_input[CONF_BUY_PRICE_MULTIPLIER] = float(
                        user_input[CONF_BUY_PRICE_MULTIPLIER]
                    )
                except (TypeError, ValueError):
                    user_input[CONF_BUY_PRICE_MULTIPLIER] = (
                        DEFAULT_BUY_PRICE_MULTIPLIER
                    )
            pep_buy = str(user_input.get(CONF_PEP_BUY_SENSOR) or "").strip()
            pep_sell = str(user_input.get(CONF_PEP_SELL_SENSOR) or "").strip()
            sell_mode = str(
                user_input.get(CONF_SELL_PRICE_MODE, DEFAULT_SELL_PRICE_MODE)
                or ""
            ).strip()
            if not pep_buy:
                return self.async_show_form(
                    step_id="pricing",
                    data_schema=_pricing_schema(
                        {**current_pricing_defaults(self), **user_input}
                    ),
                    errors={"base": "pep_buy_missing"},
                )
            if sell_mode != "none" and not pep_sell:
                return self.async_show_form(
                    step_id="pricing",
                    data_schema=_pricing_schema(
                        {**current_pricing_defaults(self), **user_input}
                    ),
                    errors={"base": "pep_sell_missing"},
                )
            sensors = [
                str(value).strip()
                for value in (user_input.get(CONF_PV_FORECAST_SENSOR) or [])
                if str(value).strip()
            ]
            disable, blocked_by = pv_forecast_blocker(
                sensors, self.hass.states.get
            )
            source = str(
                user_input.get(
                    CONF_PRICE_FORECAST_PV_SOURCE,
                    DEFAULT_PRICE_FORECAST_PV_SOURCE,
                )
            ).strip()
            if source == PV_FORECAST_SOURCE_SOLAR_FORECAST:
                try:
                    kwp = float(user_input.get(CONF_PRICE_FORECAST_PV_KWP) or 0.0)
                except (TypeError, ValueError):
                    kwp = 0.0
                if kwp <= 0:
                    return self.async_show_form(
                        step_id="pricing",
                        data_schema=_pricing_schema(
                            {
                                **current_pricing_defaults(self),
                                **user_input,
                            }
                        ),
                        errors={"base": "pv_kwp_missing"},
                    )
            elif sensors and disable:
                problem = (
                    "nie wskazano encji prognozy PV"
                    if not sensors
                    else "encje bez atrybutu detailedForecast: "
                    + ", ".join(blocked_by)
                )
                return self.async_show_form(
                    step_id="pricing",
                    data_schema=_pricing_schema(
                        {
                            **current_pricing_defaults(self),
                            **user_input,
                        }
                    ),
                    errors={"base": "pv_source_invalid"},
                    description_placeholders={"problem": problem},
                )
            load_exclude = [
                str(value).strip()
                for value in (user_input.get(CONF_LOAD_EXCLUDE_ENTITIES) or [])
                if str(value).strip()
            ]
            return self.async_create_entry(
                data={
                    **self.config_entry.options,
                    **user_input,
                    CONF_PV_FORECAST_SENSOR: sensors,
                    CONF_LOAD_EXCLUDE_ENTITIES: load_exclude,
                    CONF_PV_FORECAST_ENABLED: (
                        bool(sensors)
                        or source == PV_FORECAST_SOURCE_SOLAR_FORECAST
                    ),
                }
            )
        current = current_pricing_defaults(self)
        return self.async_show_form(
            step_id="pricing", data_schema=_pricing_schema(current)
        )

def current_pricing_defaults(flow: Any) -> dict[str, Any]:
    """Bieżące wartości sekcji Ceny i EMHASS (opcje > dane > domyślne)."""
    current = {
        CONF_EMHASS_URL: DEFAULT_EMHASS_URL,
        CONF_EMHASS_API_TOKEN: DEFAULT_EMHASS_API_TOKEN,
        CONF_PEP_BUY_SENSOR: DEFAULT_PEP_BUY_SENSOR,
        CONF_PEP_SELL_SENSOR: DEFAULT_PEP_SELL_SENSOR,
        CONF_PEP_RCEM_SENSOR: DEFAULT_PEP_RCEM_SENSOR,
        CONF_SELL_PRICE_MODE: DEFAULT_SELL_PRICE_MODE,
        CONF_SELL_PRICE_FIXED: DEFAULT_SELL_PRICE_FIXED,
        CONF_SELL_PRICE_BUY_FACTOR: DEFAULT_SELL_PRICE_BUY_FACTOR,
        CONF_BUY_PRICE_MODE: DEFAULT_BUY_PRICE_MODE,
        CONF_BUY_PRICE_MARGIN: DEFAULT_BUY_PRICE_MARGIN,
        CONF_BUY_PRICE_MULTIPLIER: DEFAULT_BUY_PRICE_MULTIPLIER,
        CONF_PRICE_TAIL_SOURCE: DEFAULT_PRICE_TAIL_SOURCE,
        CONF_OPTIMIZE_ACTION: DEFAULT_OPTIMIZE_ACTION,
        CONF_OPTIMIZE_HORIZON_H: DEFAULT_OPTIMIZE_HORIZON_H,
        CONF_OPTIMIZATION_STEP_MIN: DEFAULT_OPTIMIZATION_STEP_MIN,
        CONF_PRICE_FALLBACK: DEFAULT_PRICE_FALLBACK,
        CONF_PRICE_GUARD_ENABLED: DEFAULT_PRICE_GUARD_ENABLED,
        CONF_PRICE_GUARD_MIN_SELL: DEFAULT_PRICE_GUARD_MIN_SELL,
        CONF_PRICE_GUARD_MAX_BUY: DEFAULT_PRICE_GUARD_MAX_BUY,
        CONF_PV_FORECAST_SENSOR: DEFAULT_PV_FORECAST_SENSOR,
        CONF_LOAD_EXCLUDE_ENTITIES: list(DEFAULT_LOAD_EXCLUDE_ENTITIES),
        CONF_PRICE_FORECAST_ENABLED: DEFAULT_PRICE_FORECAST_ENABLED,
        CONF_PRICE_FORECAST_USE_OWN_PV: DEFAULT_PRICE_FORECAST_USE_OWN_PV,
        CONF_PRICE_FORECAST_LATITUDE: 0.0,
        CONF_PRICE_FORECAST_LONGITUDE: 0.0,
        CONF_PRICE_FORECAST_PV_KWP: 0.0,
        CONF_PRICE_FORECAST_PV_TILT: DEFAULT_PRICE_FORECAST_PV_TILT,
        CONF_PRICE_FORECAST_PV_AZIMUTH: DEFAULT_PRICE_FORECAST_PV_AZIMUTH,
        CONF_PRICE_FORECAST_PV_EFFICIENCY: DEFAULT_PRICE_FORECAST_PV_EFFICIENCY,
        CONF_PRICE_FORECAST_PV_SOURCE: DEFAULT_PRICE_FORECAST_PV_SOURCE,
        CONF_PRICE_FORECAST_PV_USE_OPENMETEO_FALLBACK:
            DEFAULT_PRICE_FORECAST_PV_USE_OPENMETEO_FALLBACK,
        CONF_DYNAMIC_FLOOR_ENABLED: DEFAULT_DYNAMIC_FLOOR_ENABLED,
        CONF_DYNAMIC_FLOOR_TEMP_SENSORS: DEFAULT_DYNAMIC_FLOOR_TEMP_SENSORS,
        CONF_DYNAMIC_FLOOR_ALERT_SENSORS: DEFAULT_DYNAMIC_FLOOR_ALERT_SENSORS,
        CONF_DYNAMIC_FLOOR_FROST_SENSORS: DEFAULT_DYNAMIC_FLOOR_FROST_SENSORS,
        CONF_DYNAMIC_FLOOR_LIGHTNING_SENSOR: DEFAULT_DYNAMIC_FLOOR_LIGHTNING_SENSOR,
        CONF_DYNAMIC_FLOOR_PV_TODAY: DEFAULT_DYNAMIC_FLOOR_PV_TODAY,
        CONF_DYNAMIC_FLOOR_PV_TOMORROW: DEFAULT_DYNAMIC_FLOOR_PV_TOMORROW,
        **flow.config_entry.data,
        **flow.config_entry.options,
    }
    return current

def _clamp(
    current: dict[str, Any],
    key: str,
    default: float,
    low: float,
    high: float,
) -> float:
    """Wartość liczbowa przycięta do zakresu selektora."""
    try:
        value = float(current.get(key, default))
    except (TypeError, ValueError):
        value = float(default)
    return min(max(value, low), high)

def _sensor_list(value: Any) -> list[str]:
    """Encje PV jako lista (obsługa starego zapisu tekstowego)."""
    if isinstance(value, (list, tuple)):
        return [str(item) for item in value if str(item).strip()]
    text = str(value or "").strip()
    if not text:
        return []
    return [part.strip() for part in text.split(",") if part.strip()]

def _pricing_schema(current: dict[str, Any]) -> vol.Schema:
    """Schemat formularza sekcji Ceny i EMHASS."""
    return vol.Schema(
        {
            vol.Optional(
                CONF_EMHASS_URL,
                default=str(current.get(CONF_EMHASS_URL) or DEFAULT_EMHASS_URL),
            ): selector.TextSelector(),
            vol.Optional(
                CONF_EMHASS_API_TOKEN,
                default=str(current.get(CONF_EMHASS_API_TOKEN) or DEFAULT_EMHASS_API_TOKEN),
            ): selector.TextSelector(),
            vol.Optional(
                CONF_PEP_BUY_SENSOR,
                default=str(
                    current.get(CONF_PEP_BUY_SENSOR) or DEFAULT_PEP_BUY_SENSOR
                ),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor")
            ),
            vol.Optional(
                CONF_PEP_SELL_SENSOR,
                default=str(
                    current.get(CONF_PEP_SELL_SENSOR) or DEFAULT_PEP_SELL_SENSOR
                ),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor")
            ),
            _opt_entity(
                CONF_PEP_RCEM_SENSOR,
                current.get(CONF_PEP_RCEM_SENSOR) or DEFAULT_PEP_RCEM_SENSOR,
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor")
            ),
            vol.Optional(
                CONF_SELL_PRICE_MODE,
                default=str(
                    current.get(CONF_SELL_PRICE_MODE) or DEFAULT_SELL_PRICE_MODE
                ),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=list(SELL_PRICE_MODES), mode="dropdown"
                )
            ),
            vol.Optional(
                CONF_SELL_PRICE_FIXED,
                default=float(
                    current.get(CONF_SELL_PRICE_FIXED, DEFAULT_SELL_PRICE_FIXED)
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0.0, max=10.0, step=0.01, mode="box",
                    unit_of_measurement="PLN/kWh",
                )
            ),
            vol.Optional(
                CONF_SELL_PRICE_BUY_FACTOR,
                default=float(
                    current.get(
                        CONF_SELL_PRICE_BUY_FACTOR,
                        DEFAULT_SELL_PRICE_BUY_FACTOR,
                    )
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0.0, max=2.0, step=0.01, mode="box",
                )
            ),
            vol.Optional(
                CONF_BUY_PRICE_MODE,
                default=str(
                    current.get(CONF_BUY_PRICE_MODE) or DEFAULT_BUY_PRICE_MODE
                ),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=list(BUY_PRICE_MODES), mode="dropdown"
                )
            ),
            vol.Optional(
                CONF_BUY_PRICE_MARGIN,
                default=float(
                    current.get(CONF_BUY_PRICE_MARGIN, DEFAULT_BUY_PRICE_MARGIN)
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=-1.0, max=2.0, step=0.01, mode="box",
                    unit_of_measurement="PLN/kWh",
                )
            ),
            vol.Optional(
                CONF_BUY_PRICE_MULTIPLIER,
                default=str(
                    current.get(
                        CONF_BUY_PRICE_MULTIPLIER, DEFAULT_BUY_PRICE_MULTIPLIER
                    )
                ),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[
                        {"value": str(value), "label": f"×{value}"}
                        for value in BUY_PRICE_MULTIPLIERS
                    ],
                    mode="dropdown",
                )
            ),
            vol.Optional(
                CONF_OPTIMIZE_ACTION,
                default=str(current.get(CONF_OPTIMIZE_ACTION) or DEFAULT_OPTIMIZE_ACTION),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=list(OPTIMIZE_ACTIONS),
                    mode="dropdown",
                )
            ),
            vol.Optional(
                CONF_OPTIMIZE_HORIZON_H,
                default=str(int(current.get(CONF_OPTIMIZE_HORIZON_H) or DEFAULT_OPTIMIZE_HORIZON_H)),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[
                        {"value": "27", "label": "24h+3"},
                        {"value": "51", "label": "48h+3"},
                        {"value": "75", "label": "72h+3"},
                    ],
                    mode="dropdown",
                )
            ),
            vol.Optional(
                CONF_OPTIMIZATION_STEP_MIN,
                default=str(int(current.get(CONF_OPTIMIZATION_STEP_MIN) or DEFAULT_OPTIMIZATION_STEP_MIN)),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[
                        {"value": str(step), "label": f"{step} min ({60 // step}×/h)"}
                        for step in OPTIMIZATION_STEPS_MIN
                    ],
                    mode="dropdown",
                )
            ),
            vol.Optional(
                CONF_PRICE_TAIL_SOURCE,
                default=str(current.get(CONF_PRICE_TAIL_SOURCE) or DEFAULT_PRICE_TAIL_SOURCE),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=list(PRICE_TAIL_SOURCES),
                    mode="dropdown",
                )
            ),
            vol.Optional(
                CONF_PRICE_FALLBACK,
                default=bool(current.get(CONF_PRICE_FALLBACK, DEFAULT_PRICE_FALLBACK)),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_PRICE_GUARD_ENABLED,
                default=bool(
                    current.get(CONF_PRICE_GUARD_ENABLED, DEFAULT_PRICE_GUARD_ENABLED)
                ),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_PRICE_GUARD_MIN_SELL,
                default=_clamp(
                    current,
                    CONF_PRICE_GUARD_MIN_SELL,
                    DEFAULT_PRICE_GUARD_MIN_SELL,
                    PRICE_GUARD_MIN_SELL_MIN,
                    PRICE_GUARD_MIN_SELL_MAX,
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=PRICE_GUARD_MIN_SELL_MIN,
                    max=PRICE_GUARD_MIN_SELL_MAX,
                    step=PRICE_GUARD_STEP,
                    mode="box",
                    unit_of_measurement="PLN/kWh",
                )
            ),
            vol.Optional(
                CONF_PRICE_GUARD_MAX_BUY,
                default=_clamp(
                    current,
                    CONF_PRICE_GUARD_MAX_BUY,
                    DEFAULT_PRICE_GUARD_MAX_BUY,
                    PRICE_GUARD_MAX_BUY_MIN,
                    PRICE_GUARD_MAX_BUY_MAX,
                ),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=PRICE_GUARD_MAX_BUY_MIN,
                    max=PRICE_GUARD_MAX_BUY_MAX,
                    step=PRICE_GUARD_STEP,
                    mode="box",
                    unit_of_measurement="PLN/kWh",
                )
            ),
            vol.Optional(
                CONF_PV_FORECAST_SENSOR,
                default=_sensor_list(current.get(CONF_PV_FORECAST_SENSOR, DEFAULT_PV_FORECAST_SENSOR)),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor", multiple=True)
            ),
            vol.Optional(
                CONF_LOAD_EXCLUDE_ENTITIES,
                default=_sensor_list(
                    current.get(
                        CONF_LOAD_EXCLUDE_ENTITIES, DEFAULT_LOAD_EXCLUDE_ENTITIES
                    )
                ),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(
                    domain=["sensor", "number", "input_number"], multiple=True
                )
            ),
            vol.Optional(
                CONF_PRICE_FORECAST_ENABLED,
                default=bool(current.get(CONF_PRICE_FORECAST_ENABLED, DEFAULT_PRICE_FORECAST_ENABLED)),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_PRICE_FORECAST_USE_OWN_PV,
                default=bool(current.get(CONF_PRICE_FORECAST_USE_OWN_PV, DEFAULT_PRICE_FORECAST_USE_OWN_PV)),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_PRICE_FORECAST_LATITUDE,
                default=_clamp(current, CONF_PRICE_FORECAST_LATITUDE, 0.0, -90.0, 90.0),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=-90.0, max=90.0, step=0.001, mode="box"
                )
            ),
            vol.Optional(
                CONF_PRICE_FORECAST_LONGITUDE,
                default=_clamp(current, CONF_PRICE_FORECAST_LONGITUDE, 0.0, -180.0, 180.0),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=-180.0, max=180.0, step=0.001, mode="box"
                )
            ),
            vol.Optional(
                CONF_PRICE_FORECAST_PV_KWP,
                default=_clamp(current, CONF_PRICE_FORECAST_PV_KWP, 0.0, 0.0, 1000.0),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0.0, max=1000.0, step=0.01, mode="box"
                )
            ),
            vol.Optional(
                CONF_PRICE_FORECAST_PV_SOURCE,
                default=str(current.get(CONF_PRICE_FORECAST_PV_SOURCE, DEFAULT_PRICE_FORECAST_PV_SOURCE)),
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=list(PV_FORECAST_SOURCES), mode="dropdown"
                )
            ),
            vol.Optional(
                CONF_PRICE_FORECAST_PV_USE_OPENMETEO_FALLBACK,
                default=bool(
                    current.get(
                        CONF_PRICE_FORECAST_PV_USE_OPENMETEO_FALLBACK,
                        DEFAULT_PRICE_FORECAST_PV_USE_OPENMETEO_FALLBACK,
                    )
                ),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_DYNAMIC_FLOOR_ENABLED,
                default=bool(
                    current.get(
                        CONF_DYNAMIC_FLOOR_ENABLED, DEFAULT_DYNAMIC_FLOOR_ENABLED
                    )
                ),
            ): selector.BooleanSelector(),
            vol.Optional(
                CONF_DYNAMIC_FLOOR_TEMP_SENSORS,
                default=_sensor_list(
                    current.get(
                        CONF_DYNAMIC_FLOOR_TEMP_SENSORS,
                        DEFAULT_DYNAMIC_FLOOR_TEMP_SENSORS,
                    )
                ),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain=["sensor", "weather"], multiple=True)
            ),
            vol.Optional(
                CONF_DYNAMIC_FLOOR_ALERT_SENSORS,
                default=_sensor_list(
                    current.get(
                        CONF_DYNAMIC_FLOOR_ALERT_SENSORS,
                        DEFAULT_DYNAMIC_FLOOR_ALERT_SENSORS,
                    )
                ),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="binary_sensor", multiple=True)
            ),
            vol.Optional(
                CONF_DYNAMIC_FLOOR_FROST_SENSORS,
                default=_sensor_list(
                    current.get(
                        CONF_DYNAMIC_FLOOR_FROST_SENSORS,
                        DEFAULT_DYNAMIC_FLOOR_FROST_SENSORS,
                    )
                ),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="binary_sensor", multiple=True)
            ),
            vol.Optional(
                CONF_DYNAMIC_FLOOR_LIGHTNING_SENSOR,
                default=str(
                    current.get(
                        CONF_DYNAMIC_FLOOR_LIGHTNING_SENSOR,
                        DEFAULT_DYNAMIC_FLOOR_LIGHTNING_SENSOR,
                    )
                    or ""
                ),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain=["binary_sensor", "sensor"])
            ),
            vol.Optional(
                CONF_DYNAMIC_FLOOR_PV_TODAY,
                default=str(
                    current.get(
                        CONF_DYNAMIC_FLOOR_PV_TODAY, DEFAULT_DYNAMIC_FLOOR_PV_TODAY
                    )
                    or ""
                ),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor")
            ),
            vol.Optional(
                CONF_DYNAMIC_FLOOR_PV_TOMORROW,
                default=str(
                    current.get(
                        CONF_DYNAMIC_FLOOR_PV_TOMORROW,
                        DEFAULT_DYNAMIC_FLOOR_PV_TOMORROW,
                    )
                    or ""
                ),
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor")
            ),
            vol.Optional(
                CONF_PRICE_FORECAST_PV_TILT,
                default=_clamp(current, CONF_PRICE_FORECAST_PV_TILT, DEFAULT_PRICE_FORECAST_PV_TILT, 0.0, 90.0),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0.0, max=90.0, step=1.0, mode="box"
                )
            ),
            vol.Optional(
                CONF_PRICE_FORECAST_PV_AZIMUTH,
                default=_clamp(current, CONF_PRICE_FORECAST_PV_AZIMUTH, DEFAULT_PRICE_FORECAST_PV_AZIMUTH, 0.0, 360.0),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0.0, max=360.0, step=1.0, mode="box"
                )
            ),
            vol.Optional(
                CONF_PRICE_FORECAST_PV_EFFICIENCY,
                default=_clamp(current, CONF_PRICE_FORECAST_PV_EFFICIENCY, DEFAULT_PRICE_FORECAST_PV_EFFICIENCY, 0.01, 1.0),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0.01, max=1.0, step=0.01, mode="box"
                )
            ),
        }
    )