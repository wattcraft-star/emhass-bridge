"""Stałe integracji emhass_hoymiles_bridge."""
from __future__ import annotations

DOMAIN = "emhass_hoymiles_bridge"
NAME = "EMHASS Hoymiles Bridge"

# Sekcja "Kontrakt" — encje publikowane przez EMHASS + źródło bieżącego SOC.
CONF_P_BATT_FORECAST = "p_batt_forecast"
CONF_SOC_BATT_FORECAST = "soc_batt_forecast"
CONF_P_GRID_FORECAST = "p_grid_forecast"
# Prognoza zużycia domu (p_load_forecast) — źródło sensorów prognozy LOAD.
CONF_P_LOAD_FORECAST = "p_load_forecast"
CONF_OPTIM_STATUS = "optim_status"
CONF_SOC_NOW = "soc_now"

# Domyślne encje = most referencyjny (docs/E0_DESIGN.md, sekcja 4).
DEFAULT_P_BATT_FORECAST = "sensor.p_batt_forecast"
DEFAULT_SOC_BATT_FORECAST = "sensor.soc_batt_forecast"
DEFAULT_P_GRID_FORECAST = "sensor.p_grid_forecast"
DEFAULT_P_LOAD_FORECAST = "sensor.p_load_forecast"
DEFAULT_OPTIM_STATUS = "sensor.optim_status"
DEFAULT_SOC_NOW = "sensor.hoymiles_inverter_battery_soc_bms"

# Sekcja "Sprzęt" — katalog ról raw; encja = f"sensor.{prefix}_{rola}".
CONF_FIRMWARE_PREFIX = "firmware_prefix"
DEFAULT_FIRMWARE_PREFIX = "hoymiles_inverter"

# Urządzenie ESPHome z firmware'em falownika. Gdy jest ustawione, most
# rozwiązuje nazwy encji raw z rejestru encji tego urządzenia — użytkownik
# nie musi wpisywać prefiksu ręcznie, a nazwa encji w HA może być dowolna.
CONF_FIRMWARE_DEVICE = "firmware_device_id"

RAW_EMS_MODE_READBACK_CODE = "ems_mode_readback_code"
RAW_EMS_CONTROL_READBACK_GENERATION = "ems_control_readback_generation"
RAW_EMS_VERIFIED_HARDWARE_READBACK_SUPPORTED = (
    "ems_verified_hardware_readback_supported"
)
RAW_LOAD_POWER_L1N = "load_power_l1n"
RAW_LOAD_POWER_L2N = "load_power_l2n"
RAW_LOAD_POWER_L3N = "load_power_l3n"

# ---------------------------------------------------------------------------
# E3 — setery (reference/emhass_hm_bridge_setters.yaml): encje zapisu i role
# odczytu zwrotnego. Adresowanie po entity_id: "<domena>.<prefix>_<rola>".
# ---------------------------------------------------------------------------
# Cele zapisu (select/number).
SELECT_TRYB_EMS = "tryb_ems"
NUMBER_MAXIMUM_CHARGE_POWER = "maximum_charge_power"
NUMBER_FORCE_CHARGE_SOC = "force_charge_soc"
NUMBER_MAXIMUM_DISCHARGE_POWER = "maximum_discharge_power"
NUMBER_FORCE_DISCHARGE_SOC = "force_discharge_soc"
NUMBER_BATTERY_MAX_CHARGE_POWER = "battery_max_charge_power"
NUMBER_MAXIMUM_EXPORT_POWER_LIMIT = "maximum_export_power_limit"

# Role odczytu zwrotnego (readback) — katalog pliku 1.
RAW_EMS_SELF_USE_SOC_READBACK = "ems_self_use_soc_readback"
RAW_EMS_BACKUP_SOC_READBACK = "ems_backup_soc_readback"
RAW_EMS_FORCE_CHARGE_SOC_READBACK = "ems_force_charge_soc_readback"
RAW_EMS_MAXIMUM_CHARGE_POWER_READBACK = "ems_maximum_charge_power_readback"
RAW_EMS_FORCE_DISCHARGE_SOC_READBACK = "ems_force_discharge_soc_readback"
RAW_EMS_MAXIMUM_DISCHARGE_POWER_READBACK = "ems_maximum_discharge_power_readback"
# Ustawienia EPS (rejestry 323/324) — tylko diagnostyka w awarii, bez zapisów.
RAW_EPS_MODE_READBACK = "eps_mode_readback"
RAW_PV_ISLAND_MODE_READBACK = "pv_island_mode_readback"
RAW_DIRECT_REGISTER_VERIFIED_READBACK_SUPPORTED = (
    "direct_register_verified_readback_supported"
)
RAW_PARALLEL_TOPOLOGY_READBACK_GENERATION = "parallel_topology_readback_generation"
RAW_BATTERY_CHARGE_POWER_READBACK_GENERATION = (
    "battery_charge_power_readback_generation"
)
RAW_BATTERY_MAX_CHARGE_POWER_READBACK = "battery_max_charge_power_readback"
RAW_GCF_CONTROL_READBACK_GENERATION = "gcf_control_readback_generation"
RAW_GCF_MAXIMUM_EXPORT_POWER_READBACK = "gcf_maximum_export_power_readback"
RAW_ESP_UPTIME = "esp_uptime"
# Licznik zapisów ESP (ems_guard.h) — wszystkie dispatchy (EMS + balansowanie + ręczne).
RAW_EMS_DISPATCHED_WRITES = "ems_counter_dispatched_writes"
RAW_OVERVIEW_BATTERY_POWER = "overview_battery_power"
RAW_OVERVIEW_GRID_TOTAL_ACTIVE_POWER = "overview_grid_total_active_power"
# Moc AC oddawana do domu — liczona przez sam falownik (rejestr 2169,
# na Masterze systemowo dla całej równoległej instalacji). Używana jako
# główne źródło; suma dodatnich faz 2170–2172 jest tylko zapasem.
RAW_OVERVIEW_LOAD_ACTIVE_POWER = "overview_load_active_power"
RAW_PARALLEL_AGGREGATE_POWER_READBACK_GENERATION = (
    "parallel_aggregate_power_readback_generation"
)
RAW_MACHINES_TYPE = "machines_type"
RAW_NUMBER_OF_MACHINES_MASTER_AND_SLAVE = "number_of_machines_master_and_slave"

# BMS limits (rejestry 1916/1917/1911) — do capa mocy (parytet oryginału RCM).
RAW_MAXIMUM_CHARGE_CURRENT = "maximum_charge_current"
RAW_MAXIMUM_DISCHARGE_CURRENT = "maximum_discharge_current"
RAW_BATTERY_VOLTAGE_BMS = "battery_voltage_bms"

# Krotka fizyczna 430x (kolejność jak w pliku 1: tryb + 6 nastaw).
EMS_TUPLE_READBACK_ROLES: tuple[str, ...] = (
    RAW_EMS_MODE_READBACK_CODE,
    RAW_EMS_SELF_USE_SOC_READBACK,
    RAW_EMS_BACKUP_SOC_READBACK,
    RAW_EMS_FORCE_CHARGE_SOC_READBACK,
    RAW_EMS_MAXIMUM_CHARGE_POWER_READBACK,
    RAW_EMS_FORCE_DISCHARGE_SOC_READBACK,
    RAW_EMS_MAXIMUM_DISCHARGE_POWER_READBACK,
)

# Mapowanie opcji kanonicznych na surowe opcje firmware (PL) i kody trybu.
EMS_MODE_RAW_OPTIONS = {
    "self_use": "Autokonsumpcja (Self-Use)",
    "off_grid": "Off-Grid",
    "grid_charge": "Ładowanie z sieci",
    "grid_discharge": "Rozładowanie do sieci",
}
EMS_MODE_CODES = {
    "self_use": 0,
    "off_grid": 3,
    "grid_charge": 4,
    "grid_discharge": 5,
}

# Sygnały realnego zaniku sieci (strona odczytu). Role rozwiązywane przez
# raw_entity() — działają także z niestandardową nazwą urządzenia ESPHome.
RAW_GRID_VOLTAGE_L1 = "grid_voltage_l1"
RAW_GRID_VOLTAGE_L2 = "grid_voltage_l2"
RAW_GRID_VOLTAGE_L3 = "grid_voltage_l3"
RAW_INVERTER_WORK_STATUS = "inverter_work_status"
RAW_DSP_SAFETY_FAULTS = "dsp_safety_faults"

# Detekcja zaniku sieci po napięciach fazowych: wszystkie trzy fazy poniżej
# progu → brak napięcia sieciowego (wyspa). Progi dobrane z marginesem:
# normalnie ~230 V, podczas wyspy ~0 V.
GRID_LOSS_VOLTAGE_THRESHOLD_V = 50.0
GRID_LOSS_VOLTAGE_RECOVERY_V = 150.0
GRID_LOSS_WORK_STATUS_ISLAND = "Praca wyspowa"
GRID_LOSS_DSP_FAULT_MARKER = "Zanik sieci"

# Limity seterów (plik 1).
ACK_TIMEOUT_S = 60.0
ACK_POLL_S = 0.5
PREFLIGHT_MIN_AGE_S = -5.0
PREFLIGHT_MAX_AGE_S = 180.0
GENERATION_ROLLOVER_BASE = 16_000_000
SOC_MATCH_TOLERANCE = 0.5
POWER_MATCH_TOLERANCE = 0.05

# Weryfikator odpowiedzi fizycznej (plik 1).
VERIFIER_MAX_PARALLEL = 4
VERIFIER_OWNERS = ("manual", "manual_recovery", "rce", "rcm_pre_discharge")
VERIFIER_MIN_TID_LENGTH = 8
VERIFIER_MIN_UPTIME_S = 180
VERIFIER_GRACE_S = 20.0
VERIFIER_SAMPLE_TIMEOUT_S = 20.0
VERIFIER_SAMPLE_COUNT = 5
VERIFIER_STABLE_SAMPLES = 3
VERIFIER_OWNERSHIP_WAIT_S = 5.0
VERIFIER_HORIZON_S = 135
VERIFIER_MIN_BATTERY_KW = 0.5
VERIFIER_MIN_GRID_KW = 0.25
VERIFIER_TOLERANCE_FLOOR_KW = 1.0
VERIFIER_TOLERANCE_FRACTION = 0.15
VERIFIER_SPREAD_FLOOR_KW = 1.0
VERIFIER_SPREAD_FRACTION = 0.10
VERIFIER_MIN_EXPECTED_KW = 1.0

# ---------------------------------------------------------------------------
# E10 — warstwa cen i wyzwalanie optymalizacji EMHASS (uniwersalne, pod HACS).
# ---------------------------------------------------------------------------
# Adres API EMHASS. Pusty = wykrywany automatycznie przez API Supervisor
# (add-on o nazwie zawierającej "emhass"); brak wykrycia = warstwa cen
# wyłączona i bramka B mostu zgłasza brak kontraktu.
CONF_EMHASS_URL = "emhass_url"
DEFAULT_EMHASS_URL = ""
# Token API EMHASS (v0.18.11+ wymaga nagłówka Authorization: Bearer <token>).
# Pusty = brak uwierzytelnienia (starsze wersje EMHASS).
CONF_EMHASS_API_TOKEN = "emhass_api_token"
DEFAULT_EMHASS_API_TOKEN = ""

# Warstwa cen korzysta wyłącznie z wbudowanego adaptera Polish Energy Prices.
# Syntetyczny sensor `ENTITY_PEP_PRICE_FORECAST` jest jedynym źródłem planu
# i price guardu — nie ma już wyboru sensora zewnętrznego.

CONF_PEP_BUY_SENSOR = "pep_buy_sensor"
CONF_PEP_SELL_SENSOR = "pep_sell_sensor"
CONF_PEP_RCEM_SENSOR = "pep_rcem_sensor"
DEFAULT_PEP_BUY_SENSOR = "sensor.enea_operator_sp_z_o_o_g12_cena_energii_brutto"
DEFAULT_PEP_SELL_SENSOR = (
    "sensor.enea_operator_sp_z_o_o_g12_cena_energii_wprowadzonej_do_sieci"
)
DEFAULT_PEP_RCEM_SENSOR = ""

# Tryb ceny sprzedaży w adapterze PEP. `none` = nie wysyłamy prod_price_forecast.
CONF_SELL_PRICE_MODE = "sell_price_mode"
SELL_MODE_NONE = "none"
SELL_MODE_RCE = "rce"
SELL_MODE_RCE_X1_23 = "rce_x1_23"
SELL_MODE_RCEM = "rcem"
SELL_MODE_FIXED = "fixed"
SELL_MODE_BUY = "buy"
SELL_PRICE_MODES = (
    SELL_MODE_NONE,
    SELL_MODE_RCE,
    SELL_MODE_RCE_X1_23,
    SELL_MODE_RCEM,
    SELL_MODE_FIXED,
    SELL_MODE_BUY,
)
DEFAULT_SELL_PRICE_MODE = SELL_MODE_RCE
CONF_SELL_PRICE_FIXED = "sell_price_fixed"
# Współczynnik trybu `buy`: cena sprzedaży = cena zakupu × współczynnik.
# 1,0 = dokładne odwzorowanie; przy net meteringu współczynnik opustu
# (0,8 dla <10 kWp, 0,7 powyżej) wyraża, że 1 kWh oddana daje mniej kWh.
CONF_SELL_PRICE_BUY_FACTOR = "sell_price_buy_factor"
DEFAULT_SELL_PRICE_BUY_FACTOR = 1.0
DEFAULT_SELL_PRICE_FIXED = 0.0

# Tryb ceny zakupu w adapterze PEP. `auto` zachowuje dotychczasową
# heurystykę (przy G12 brak load_cost_forecast), `tariff` wymusza
# wysyłkę price_gross, `rce` wysyła rce_netto + marża + mnożnik.
CONF_BUY_PRICE_MODE = "buy_price_mode"
BUY_MODE_AUTO = "auto"
BUY_MODE_TARIFF = "tariff"
BUY_MODE_RCE = "rce"
BUY_PRICE_MODES = (BUY_MODE_AUTO, BUY_MODE_TARIFF, BUY_MODE_RCE)
DEFAULT_BUY_PRICE_MODE = BUY_MODE_AUTO
CONF_BUY_PRICE_MARGIN = "buy_price_margin"
DEFAULT_BUY_PRICE_MARGIN = 0.0
CONF_BUY_PRICE_MULTIPLIER = "buy_price_multiplier"
DEFAULT_BUY_PRICE_MULTIPLIER = 1.23
BUY_PRICE_MULTIPLIERS = (1.0, 1.23)

# Tryb ceny sprzedaży (`CONF_SELL_PRICE_MODE`) jest jedynym sterowaniem
# stroną sprzedaży — most czyta ceny z adaptera PEP i nie przyjmuje już
# zewnętrznego sensora `sale_mode`.

# Encje Hoymiles z skumulowaną energią z baterii i jej pojemnością —
# używane do obliczenia liczby cykli baterii (energia ÷ pojemność).
# Nazwy domyślne odpowiadają standardowym encjom integracji Hoymiles.
CONF_BATTERY_ENERGY_SENSOR = "battery_energy_sensor"
DEFAULT_BATTERY_ENERGY_SENSOR = "sensor.hoymiles_inverter_energy_from_battery_total"
CONF_BATTERY_CAPACITY_SENSOR = "battery_capacity_sensor"
DEFAULT_BATTERY_CAPACITY_SENSOR = "sensor.hoymiles_inverter_battery_capacity"

# Cykle baterii: licznik BMS liczy względem pojemności użytecznej (DoD),
# a nie nominalnej. 0.8 = typowe DoD z karty katalogowej ogniw LiFePO4.
BATTERY_CYCLE_DOD = 0.8
# Cykle sprzed instalacji (naładowanie magazynu do 50% + testy fabryczne).
# Falownik widzi licznik energii od zera, więc bez tego offsetu wynik jest
# zaniżony względem licznika BMS.
BATTERY_CYCLE_OFFSET = 0.7

# Prognoza cen na kolejny dzień, gdy dostawca ich jeszcze nie opublikował.
#
# UWAGA: opcja jest **rynkowo-specyficzna** — działa dla polskiego rynku RCE
# (API PSE) i korzysta z nasłonecznienia z Open-Meteo. Domyślnie wyłączona,
# bo most pozostaje uniwersalny. Wymaga wytrenowanego modelu (job w tle
# raz na tydzień) — bez niego ogon wypełnia profil typowego dnia.
CONF_PRICE_FORECAST_ENABLED = "price_forecast_enabled"
DEFAULT_PRICE_FORECAST_ENABLED = False

# Współrzędne, w których mierzymy Słońce dla modelu cen. Puste = lokalizacja
# Home Assistanta. Model cen reaguje na *systemową* generację PV, więc
# najlepszym punktem bywa środek rynku, nie miejsce instalacji.
CONF_PRICE_FORECAST_LATITUDE = "price_forecast_latitude"
CONF_PRICE_FORECAST_LONGITUDE = "price_forecast_longitude"

# Dane własnej instalacji PV — potrzebne, żeby z mocy PV odtworzyć
# natężenie (GHI), na którym uczył się model. Użytkownik podaje je,
# bo most ich nie zna.
CONF_PRICE_FORECAST_PV_KWP = "price_forecast_pv_kwp"
CONF_PRICE_FORECAST_PV_TILT = "price_forecast_pv_tilt"
CONF_PRICE_FORECAST_PV_AZIMUTH = "price_forecast_pv_azimuth"
CONF_PRICE_FORECAST_PV_EFFICIENCY = "price_forecast_pv_efficiency"
DEFAULT_PRICE_FORECAST_PV_TILT = 30.0
DEFAULT_PRICE_FORECAST_PV_AZIMUTH = 180.0
DEFAULT_PRICE_FORECAST_PV_EFFICIENCY = 0.13
DEFAULT_PRICE_FORECAST_PV_KWP = 6.0
# Źródło prognozy PV: solcast lub forecast_solar
CONF_PRICE_FORECAST_PV_SOURCE = "price_forecast_pv_source"
DEFAULT_PRICE_FORECAST_PV_SOURCE = "solcast"
PV_FORECAST_SOURCE_SOLCAST = "solcast"
PV_FORECAST_SOURCE_SOLAR_FORECAST = "forecast_solar"
PV_FORECAST_SOURCES = (PV_FORECAST_SOURCE_SOLCAST, PV_FORECAST_SOURCE_SOLAR_FORECAST)
# Użyć open-meteo jako uzupełnienia brakujących godzin PV
CONF_PRICE_FORECAST_PV_USE_OPENMETEO_FALLBACK = "price_forecast_pv_use_openmeteo_fallback"
DEFAULT_PRICE_FORECAST_PV_USE_OPENMETEO_FALLBACK = True

# Dynamiczna podłoga SOC — wejścia i przełącznik wysyłki do EMHASS.
CONF_DYNAMIC_FLOOR_ENABLED = "dynamic_floor_enabled"
CONF_DYNAMIC_FLOOR_TEMP_SENSORS = "dynamic_floor_temp_sensors"
CONF_DYNAMIC_FLOOR_ALERT_SENSORS = "dynamic_floor_alert_sensors"
CONF_DYNAMIC_FLOOR_FROST_SENSORS = "dynamic_floor_frost_sensors"
CONF_DYNAMIC_FLOOR_LIGHTNING_SENSOR = "dynamic_floor_lightning_sensor"
CONF_DYNAMIC_FLOOR_PV_TODAY = "dynamic_floor_pv_today"
CONF_DYNAMIC_FLOOR_PV_TOMORROW = "dynamic_floor_pv_tomorrow"
DEFAULT_DYNAMIC_FLOOR_ENABLED = False
DEFAULT_DYNAMIC_FLOOR_TEMP_SENSORS: list[str] = [
    "sensor.sprsun_temperatura_zewnetrzna",
    "sensor.airly_koronowo_temperatura",
    "weather.forecast_dom",
]
DEFAULT_DYNAMIC_FLOOR_ALERT_SENSORS: list[str] = [
    "binary_sensor.burze_dzis_net_ostrzezenie_aktywne_burza",
    "binary_sensor.burze_dzis_net_ostrzezenie_aktywne_traba",
    "binary_sensor.burze_dzis_net_ostrzezenie_aktywne_wiatr",
    "binary_sensor.burze_dzis_net_ostrzezenie_aktywne_opad",
    "binary_sensor.burze_dzis_net_ostrzezenie_burza",
    "binary_sensor.burze_dzis_net_ostrzezenie_traba",
    "binary_sensor.burze_dzis_net_ostrzezenie_wiatr",
    "binary_sensor.burze_dzis_net_ostrzezenie_opad",
]
DEFAULT_DYNAMIC_FLOOR_FROST_SENSORS: list[str] = [
    "binary_sensor.burze_dzis_net_ostrzezenie_aktywne_mroz",
]
DEFAULT_DYNAMIC_FLOOR_LIGHTNING_SENSOR = (
    "binary_sensor.burze_dzis_net_wyladowania_w_poblizu"
)
DEFAULT_DYNAMIC_FLOOR_PV_TODAY = "sensor.p_pv_forecast"
DEFAULT_DYNAMIC_FLOOR_PV_TOMORROW = "sensor.p_pv_forecast"
# Jak często hub przelicza podłogę z temperatury, alertów i prognozy PV.
DYNAMIC_FLOOR_CACHE_S = 300.0

# Użyć własnej prognozy PV jako źródła nasłonecznienia dla modelu cen
# (zamiast zewnętrznego API pogodowego). Wymaga danych instalacji
# powyżej; gdy ich brak, model używa API pogodowego.
CONF_PRICE_FORECAST_USE_OWN_PV = "price_forecast_use_own_pv"
DEFAULT_PRICE_FORECAST_USE_OWN_PV = False

# Cache wytrenowanego modelu prognozy cen (Store HA).
PRICE_FORECAST_STORE_KEY = "emhass_hoymiles_bridge.price_forecast"
PRICE_FORECAST_STORE_VERSION = 1

# Akcja EMHASS wywoływana przy optymalizacji.
CONF_OPTIMIZE_ACTION = "optimize_action"
OPTIMIZE_ACTION_DAYAHEAD = "dayahead-optim"
OPTIMIZE_ACTION_MPC = "naive-mpc-optim"
DEFAULT_OPTIMIZE_ACTION = OPTIMIZE_ACTION_MPC
OPTIMIZE_ACTIONS = (OPTIMIZE_ACTION_DAYAHEAD, OPTIMIZE_ACTION_MPC)

# Horyzont optymalizacji [h] — tyle godzin prognozy cen musi pokrywać,
# żeby plan nie został wyceniony na uzupełnionych danych.
CONF_OPTIMIZE_HORIZON_H = "optimize_horizon_h"
DEFAULT_OPTIMIZE_HORIZON_H = 27.0  # 24h + 3h bufor

# Harmonogram MPC-mostu (zamiast automatyzacji w YAML).
CONF_OPTIMIZATION_STEP_MIN = "optimization_step_min"
DEFAULT_OPTIMIZATION_STEP_MIN = 30
OPTIMIZATION_STEPS_MIN = (15, 30)
# MPC startuje tuż PO granicy slotu: plan dotyczy wtedy pełnego slotu
# (przed granicą zostaje z niego tylko kilka minut i EMHASS planuje niższą moc).
MPC_LEAD_MIN = 0
# Sekunda w minucie granicy, w której startuje MPC (:00:05 / :30:05).
MPC_START_SECOND = 5
# Po granicy slotu applier nie zapisuje przewiniętego planu przez tyle sekund
# (krócej, gdy MPC opublikuje świeży plan) — inaczej stary zapis zajmuje
# kadencję i nowy plan czeka do 5 minut.
PLAN_QUIET_WINDOW_S = 60
MPC_RESTORE_DELAY_S = 180
MPC_WATCHDOG_MIN = {15: 20, 30: 35}


def mpc_rerun_decision(
    running: bool, pending: bool, *, queue: bool = True
) -> tuple[bool, bool]:
    """(uruchom teraz, nowa wartość pending) dla wywołania MPC.

    Gdy przebieg trwa, kolejkujemy dokładnie jeden rerun po jego zakończeniu.
    `queue=False` (np. watchdog) nie dokłada kolejnego żądania.
    """
    if not running:
        return True, False
    return False, pending or queue


def mpc_minutes(step_min: int) -> tuple[int, ...]:
    """Minuty zegara, w których most wywołuje MPC dla danego kroku.

    Wywołanie następuje MPC_LEAD_MIN przed granicą slotu, więc zwracamy
    minuty poprzedzające :00/:30 (lub :00/:15/:30/:45).
    """
    boundaries = (0, 30) if step_min == 30 else (0, 15, 30, 45)
    return tuple(sorted((b - MPC_LEAD_MIN) % 60 for b in boundaries))


def mpc_watchdog_min(step_min: int) -> int:
    """Próg watchdogu dla danego kroku (minuty)."""
    return MPC_WATCHDOG_MIN.get(step_min, MPC_WATCHDOG_MIN[DEFAULT_OPTIMIZATION_STEP_MIN])


def prediction_steps(horizon_h: float, step_min: int) -> int:
    """Liczba kroków przekazywana EMHASS jako `prediction_horizon`."""
    return max(1, int(round(float(horizon_h) * 60.0 / max(1, int(step_min)))))

# Krok optymalizacji EMHASS [min] — czytany z EMHASS (get-config).
# Fallback, gdy endpoint nie odpowie.
DEFAULT_OPTIMIZATION_TIME_STEP = 15

# Źródło ogona cen (tail filling) — gdy prognoza nie pokrywa pełnego
# horyzontu. "rdn_jest_pro" = prognoza RDN z rdn.jest.pro (proxy RCE),
# "same_weekday" = ceny z tego samego dnia tygodnia sprzed tygodnia,
# "typical_day" = mediana z 3 dni, "hold_last" = ostatnia znana cena.
CONF_PRICE_TAIL_SOURCE = "price_tail_source"
DEFAULT_PRICE_TAIL_SOURCE = "rdn_jest_pro"
# Ogon ceny sprzedaży publikowany dla dashboardu. RDN ogłasza ceny raz na
# dobę, więc cache 1 h i odświeżanie o :05 każdej godziny w zupełności
# wystarczają (a :05 mija się z MPC o :00:05 / :30:05).
PRICE_TAIL_ATTR = "sell_tail_by_start"
RDN_CACHE_TTL_S = 3600
RDN_REFRESH_MINUTE = 5
# Profile recordera (ten sam dzień tygodnia / typowy dzień) zmieniają się
# wolno — 6 h cache wystarcza.
TAIL_PROFILE_TTL_S = 6 * 3600
PRICE_TAIL_SOURCES = (
    "rdn_jest_pro",
    "same_weekday",
    "typical_day",
    "hold_last",
    "lear",
)

# Fallback cen: gdy warstwa cen zawiedzie (brak danych, zbyt krótka
# prognoza, luka w horyzoncie), optymalizacja nadal się zachodzi — ale BEZ
# runtime parametrów cen, więc EMHASS używa własnej konfiguracji taryfy
# (`load_cost_forecast_method`). Dzięki temu awaria dostawcy cen nie
# wyłącza planu, a most zachowuje kontrakt i może dalej pracować.
# Wyłączenie fallbacku = twarde wejście (plan nie powstaje).
CONF_PRICE_FALLBACK = "price_fallback"
DEFAULT_PRICE_FALLBACK = True

# Przełącznik użytkownika: czy most wysyła do EMHASS prognozę PV.
# Gdy wyłączony, EMHASS pobiera prognozę sam (weather_forecast_method).
CONF_PV_FORECAST_ENABLED = "pv_forecast_enabled"
DEFAULT_PV_FORECAST_ENABLED = False

# Sensor z horyzontem prognozy PV (atrybut `detailedForecast`).
#
# Domyślnie pusto — most nie zna encji żadnej konkretnej integracji
# (Solcast, open-meteo, własna). Użytkownik wskazuje własne źródło
# w opcjach integracji. Bez wskazanego źródła przełącznik wysyłki PV
# jest wyłączany, a prognozę PV liczy sam EMHASS
# (`weather_forecast_method` w konfiguracji add-onu).
CONF_PV_FORECAST_SENSOR = "pv_forecast_sensor"
DEFAULT_PV_FORECAST_SENSOR: list[str] = []

# Helper użytkownika decydujący, czy most wysyła prognozę PV do EMHASS.
PV_FORECAST_SWITCH = "input_boolean.emhass_pv_forecast_enabled"

# Nazwy usług.
SERVICE_RUN_OPTIMIZATION = "run_optimization"
SERVICE_PUBLISH_DATA = "publish_data"
SERVICE_INSTALL_ASSETS = "install_assets"
SERVICE_BACKFILL_LEDGER = "backfill_energy_ledger"

# Nazwy encji diagnostycznych warstwy cen.
ENTITY_PRICE_STATUS = "sensor.emhass_hm_bridge_price_status"

# Encja EMHASS używana jako wskaźnik żywego kontraktu. Encje planu EMHASS
# są publikowane przez WebSocket bez wpisu w rejestrze encji HA, więc
# znikają przy restarcie Core — ten fallback wykrywa ich brak i wzywa
# ponowną publikację.
CONTRACT_PROBE_ENTITY = "sensor.optim_status"

# Nazwy usług.
SERVICE_SET_EMS_MODE = "set_ems_mode"
SERVICE_SET_EMS_MAXIMUM_CHARGE_POWER = "set_ems_maximum_charge_power"
SERVICE_SET_EMS_FORCE_CHARGE_SOC = "set_ems_force_charge_soc"
SERVICE_SET_EMS_MAXIMUM_DISCHARGE_POWER = "set_ems_maximum_discharge_power"
SERVICE_SET_EMS_FORCE_DISCHARGE_SOC = "set_ems_force_discharge_soc"
SERVICE_SET_BATTERY_MAX_CHARGE_POWER = "set_battery_max_charge_power"
SERVICE_SET_GCF_EXPORT_LIMIT = "set_gcf_export_limit"
SERVICE_VERIFY_PARALLEL_AGGREGATE_DISCHARGE_RESPONSE = (
    "verify_parallel_aggregate_discharge_response"
)

SETTER_SERVICES: tuple[str, ...] = (
    SERVICE_SET_EMS_MODE,
    SERVICE_SET_EMS_MAXIMUM_CHARGE_POWER,
    SERVICE_SET_EMS_FORCE_CHARGE_SOC,
    SERVICE_SET_EMS_MAXIMUM_DISCHARGE_POWER,
    SERVICE_SET_EMS_FORCE_DISCHARGE_SOC,
    SERVICE_SET_BATTERY_MAX_CHARGE_POWER,
    SERVICE_SET_GCF_EXPORT_LIMIT,
    SERVICE_VERIFY_PARALLEL_AGGREGATE_DISCHARGE_RESPONSE,
)

# Identyfikatory encji mostu (docs/E0_DESIGN.md §3a/§5; sensory z id bez zmian).
ENTITY_PLAN = "sensor.emhass_hm_bridge_plan"
ENTITY_PLAN_TIMELINE = "sensor.emhass_hm_bridge_plan_timeline"

# Syntetyczne sensory adaptera Polish Energy Prices (Faza 1).
ENTITY_PEP_PRICE_FORECAST = "sensor.emhass_hm_bridge_price_forecast"
ENTITY_PEP_SELL_PRICE = "sensor.emhass_hm_bridge_sell_price"

ENTITY_STATUS = "sensor.emhass_hm_bridge_status"
ENTITY_LAST_WRITE = "sensor.emhass_hm_bridge_last_write"
ENTITY_LAST_WRITE_CONFIRMED = "sensor.emhass_hm_bridge_last_write_confirmed"
ENTITY_WRITES_TODAY = "sensor.emhass_hm_bridge_writes_today"
ENTITY_WRITES_TOTAL = "sensor.emhass_hm_bridge_writes_total"
ENTITY_ESP_WRITES_TOTAL = "sensor.emhass_hm_bridge_esp_writes_total"
ENTITY_EEPROM_STATS = "sensor.emhass_hm_bridge_eeprom_stats"
ENTITY_PLANNED_WRITES = "sensor.emhass_hm_bridge_planned_writes"
ENTITY_PLANNED_BATTERY_ENERGY = "sensor.emhass_hm_bridge_planned_battery_energy"
ENTITY_PLANNED_BATTERY_CYCLES = "sensor.emhass_hm_bridge_planned_battery_cycles"
ENTITY_BATTERY_CYCLES = "sensor.emhass_hm_bridge_battery_cycles"
# Pełnodobowa prognoza zużycia domu (wyłącznie z prognozy EMHASS).
ENTITY_FORECAST_LOAD_TODAY = "sensor.emhass_hm_bridge_forecast_load_today"
ENTITY_FORECAST_LOAD_TOMORROW = "sensor.emhass_hm_bridge_forecast_load_tomorrow"
ENTITY_PLAN_CURRENT_SLOT_PROFIT = "sensor.emhass_hm_bridge_planned_profit_current_slot"
ENTITY_PLAN_HORIZON_PROFIT = "sensor.emhass_hm_bridge_planned_profit_horizon"
ENTITY_PLAN_24H_PROFIT = "sensor.emhass_hm_bridge_planned_profit_24h"
# Ręczne przeliczenie planu MPC (jedna optymalizacja EMHASS).
ENTITY_RECALCULATE_MPC = "button.emhass_hm_bridge_recalculate_mpc"
# Funkcja celu EMHASS wybierana w locie (costfun w runtime payload).
ENTITY_COST_FUNCTION = "select.emhass_hm_bridge_cost_function"
# Wynik semantycznej walidacji encji kontraktu (Safety Halt).
ENTITY_CONTRACT_VALIDATION = "sensor.emhass_hm_bridge_contract_validation"
# Historia decyzji EMS i podsumowanie ostatniego payloadu EMHASS.
ENTITY_DECISIONS = "sensor.emhass_hm_bridge_decisions"
ENTITY_PLAN_LIMIT = "binary_sensor.emhass_hm_bridge_plan_limit"
ENTITY_WRITE_ACTIVE = "binary_sensor.emhass_hm_bridge_write_active"
ENTITY_WRITE_BLOCKED = "binary_sensor.emhass_hm_bridge_write_blocked"
ENTITY_ARMED = "switch.emhass_hm_bridge_armed"
ENTITY_AUTO_ARM = "switch.emhass_hm_bridge_auto_arm"
ENTITY_SOC_FLOOR = "number.emhass_hm_bridge_soc_floor_percent"
ENTITY_DYNAMIC_FLOOR = "sensor.emhass_hm_bridge_soc_floor_dynamic"
ENTITY_DYNAMIC_FLOOR_SEND = "switch.emhass_hm_bridge_dynamic_soc_floor_send"
ENTITY_POWER_DEADBAND = "number.emhass_hm_bridge_power_deadband"
ENTITY_FUSE_CADENCE = "number.emhass_hm_bridge_fuse_cadence"
ENTITY_DAILY_BUDGET = "number.emhass_hm_bridge_daily_budget"
ENTITY_EMS_HARDWARE_MODE = "sensor.hoymiles_ems_hardware_mode"
ENTITY_ACTUAL_LOAD_POWER = "sensor.hoymiles_actual_load_power"
ENTITY_CONTROL_OWNER = "sensor.hoymiles_ems_control_owner"
ENTITY_CONTROL_CONFLICT = "binary_sensor.hoymiles_ems_control_conflict"
ENTITY_PHYSICAL_RESPONSE = "sensor.hoymiles_parallel_aggregate_physical_response"

# Konsumenci zewnętrzni (E5: balansowanie; przed E5 encja nie istnieje = "off").
BALANCING_ACTIVE_ENTITY = "binary_sensor.hoymiles_battery_balancing_active"
# Opcjonalny zewnętrzny sensor zaniku sieci (np. przekaźnik OSD) + inwersja.
CONF_OFFGRID_SENSOR = "offgrid_sensor"
DEFAULT_OFFGRID_SENSOR = ""
CONF_OFFGRID_INVERT = "offgrid_invert"
DEFAULT_OFFGRID_INVERT = False
# Polityka akcji EPS w awarii: none / limit / full (3a: tylko diagnostyka).
CONF_EPS_SAFETY_MODE = "eps_safety_mode"
DEFAULT_EPS_SAFETY_MODE = "none"
ENTITY_OFFGRID = "binary_sensor.emhass_hm_bridge_offgrid"
# ImportGuard: próg poboru z sieci [W] (0 = wyłączony) i encje diagnostyczne.
CONF_IMPORT_GUARD_ENABLED = "import_guard_enabled"
DEFAULT_IMPORT_GUARD_ENABLED = True
CONF_IMPORT_GUARD_THRESHOLD_W = "import_guard_threshold_w"
DEFAULT_IMPORT_GUARD_THRESHOLD_W = 0.0
CONF_IMPORT_GUARD_DURATION_S = "import_guard_duration_s"
DEFAULT_IMPORT_GUARD_DURATION_S = 15.0
CONF_IMPORT_GUARD_COOLDOWN_S = "import_guard_cooldown_s"
DEFAULT_IMPORT_GUARD_COOLDOWN_S = 300.0
CONF_IMPORT_GUARD_MAX_OVERRIDE_S = "import_guard_max_override_s"
DEFAULT_IMPORT_GUARD_MAX_OVERRIDE_S = 1800.0
CONF_IMPORT_GUARD_RECOVERY_RATIO = "import_guard_recovery_ratio"
DEFAULT_IMPORT_GUARD_RECOVERY_RATIO = 0.7
CONF_IMPORT_GUARD_RECOVERY_S = "import_guard_recovery_s"
DEFAULT_IMPORT_GUARD_RECOVERY_S = 60.0
CONF_IMPORT_GUARD_PV_SURPLUS_W = "import_guard_pv_surplus_w"
DEFAULT_IMPORT_GUARD_PV_SURPLUS_W = 500.0
CONF_IMPORT_GUARD_PV_STABLE_S = "import_guard_pv_stable_s"
DEFAULT_IMPORT_GUARD_PV_STABLE_S = 180.0
CONF_IMPORT_GUARD_SENSOR_TIMEOUT_S = "import_guard_sensor_timeout_s"
DEFAULT_IMPORT_GUARD_SENSOR_TIMEOUT_S = 300.0
ENTITY_IMPORT_GUARD_SWITCH = "switch.emhass_hm_bridge_import_guard"
ENTITY_IMPORT_GUARD = "binary_sensor.emhass_hm_bridge_import_guard"
# Moc sieci i PV czytane przez guard (encje firmware'u).
ENTITY_GRID_TOTAL_POWER = "sensor.hoymiles_inverter_overview_grid_total_active_power"
# Rekord b2 transakcji balansowania: przedłuża własność EMS poza czas
# działania skryptów (hold nie jest skryptem).
BALANCING_TX_ENTITY = "sensor.hoymiles_battery_balancing_transaction"

# Umowa zdarzeń weryfikatora (plik 1 → plik 2; nazwa i schemat bez zmian).
EVENT_PHYSICAL_RESPONSE = "hoymiles_parallel_aggregate_physical_response"

# Kadencje runtime (parytet: tick oceny 60 s, auto-arm +30 s po starcie HA).
TICK_SECONDS = 60

# Minimalny odstęp odświeżeń mostu wywołanych zmianą surowców. Moc
# obciążenia zmienia się kilka razy na sekundę, a plan — nie; bez tego
# każde wahnięcie mocy zapisywało stan wszystkich encji mostu.
NOTIFY_MIN_INTERVAL_S = 5.0
AUTO_ARM_DELAY_SECONDS = 30

# Rozbicie odświeżania encji mostu na paczki w osobnych turach event loopu
# (jeden sygnał nie blokuje pętli zapisem ~80 stanów naraz).
DISPATCH_COALESCE_S = 0.2
DISPATCH_BATCH_SIZE = 12
DISPATCH_BATCH_GAP_S = 0.0

# Pola edytowalne mostu (plik 2) — zakresy 1:1.
# Pojemność magazynu została usunięta (2026-10-21): żaden moduł jej nie
# czytał — podłoga SOC operuje na procentach, nie na kWh.
SOC_FLOOR_MIN = 5.0
SOC_FLOOR_MAX = 50.0
SOC_FLOOR_STEP = 1.0
SOC_FLOOR_DEFAULT = 20.0

# Pola edytowalne mostu — bezpieczeństwo zapisu EEPROM (te same zakresy co
# w config flow, sekcja „hardware").
POWER_DEADBAND_MIN = 0.0
POWER_DEADBAND_MAX = 100.0
POWER_DEADBAND_STEP = 0.5

FUSE_CADENCE_MIN = 30.0
FUSE_CADENCE_MAX = 3600.0
FUSE_CADENCE_STEP = 10.0

# Bezpiecznik G — dobowy budżet zapisów EEPROM, edytowalny encją number.
DAILY_BUDGET_MIN = 1.0
DAILY_BUDGET_MAX = 200.0
DAILY_BUDGET_STEP = 1.0

# ---------------------------------------------------------------------------
# E4 — rdzeń EMS (reference/emhass_hm_bridge_emhass.yaml): bramki A–E,
# epizody, deadbandy, transakcja params-first/mode-last, bezpiecznik G.
# ---------------------------------------------------------------------------
SERVICE_APPLY_PLAN = "apply_plan"

# Tryby i epizody (parytet skryptu apply_plan).
BLOCKED_HW_MODES: tuple[str, ...] = ("unknown", "unavailable", "none", "")
EPISODE_MODES: tuple[str, ...] = ("grid_charge", "grid_discharge")
EPISODE_MIN_GAP_PP = 5.0  # próg stopu >= 5,0 pp od bieżącego SOC

# Deadbandy oceny: zmiana trybu — dowolna; moc >= 5,0 pp.
# Próg SOC jest zatrzaskiwany przy wejściu w epizod (wariant B): dryf progu
# w trakcie epizodu nie wywołuje transakcji. Ponowny zapis tylko wtedy, gdy
# bateria dojdzie do zatrzasku, a plan chce więcej o >= 3,0 pp (STOP_REARM_PP).
CONF_POWER_DEADBAND_PP = "power_deadband_pp"
DEFAULT_POWER_DEADBAND_PP = 5.0
# Nie zmieniaj mocy w ostatnich minutach slotu — taki zapis jest bezcelowy
# i przesuwa kotwicę kadencji tuż przed zmianą trybu.
SLOT_END_NO_POWER_WRITE_S = 300.0
# 3,0 pp zamiast 1,0 pp: odfiltrowuje 1–2 pp dryfu celu między kolejnymi
# optymalizacjami EMHASS (co 15 min) bez zmiany zatrzasku trybu/epizodu.
STOP_REARM_PP = 3.0
STOP_REARM_TOL_PP = 1.0

# Epsilony zapisu parametrów (params-first) i tolerancje potwierdzenia.
PARAM_POWER_EPSILON_PP = 0.1
PARAM_STOP_EPSILON_PP = 0.5
PARAMS_OK_POWER_TOL_PP = 0.5
PARAMS_OK_STOP_TOL_PP = 1.0

# Bezpiecznik G (anty-zużycie) i bramka E.
CONF_FUSE_CADENCE_S = "fuse_cadence_s"
CONF_SAFE_MODE_ON_DISARM = "safe_mode_on_disarm"
DEFAULT_SAFE_MODE_ON_DISARM = True
DEFAULT_FUSE_CADENCE_S = 300.0  # bramka E: >= 300 s od ostatniego zapisu
FUSE_CADENCE_S = DEFAULT_FUSE_CADENCE_S  # kompatybilność z engine.py i applier.py
FUSE_DAILY_BUDGET = 20  # bramka G: < 20 bloków EEPROM na dobę
CONF_DAILY_BUDGET = "daily_budget"
DEFAULT_DAILY_BUDGET = FUSE_DAILY_BUDGET

# Price guard — blokada epizodów po cenie (włączana przełącznikiem).
CONF_PRICE_GUARD_ENABLED = "price_guard_enabled"
CONF_PRICE_GUARD_MIN_SELL = "price_guard_min_sell"
CONF_PRICE_GUARD_MAX_BUY = "price_guard_max_buy"
DEFAULT_PRICE_GUARD_ENABLED = False
DEFAULT_PRICE_GUARD_MIN_SELL = 0.0      # PLN/kWh
DEFAULT_PRICE_GUARD_MAX_BUY = 2.0       # PLN/kWh — tylko siatka błędu danych
PRICE_GUARD_HYST_PLN = 0.01
PRICE_GUARD_MAX_AGE_S = 1800.0
PRICE_GUARD_MIN_SELL_MIN = -1.0
PRICE_GUARD_MIN_SELL_MAX = 5.0
PRICE_GUARD_MAX_BUY_MIN = 0.0
PRICE_GUARD_MAX_BUY_MAX = 10.0
PRICE_GUARD_STEP = 0.01

FUSE_RESET_HOUR = 0
FUSE_RESET_MINUTE = 5
FUSE_NOTIFICATION_ID = "hoymiles_rcm_emergency_fuse"

# Trwałe statystyki EEPROM (Store + ostrzeżenie od realnego tempa dobowego).
EEPROM_STORE_KEY = f"{DOMAIN}.eeprom_stats"
EEPROM_NOTIFICATION_ID = f"{DOMAIN}_eeprom_rate_warning"
EEPROM_KEEP_DAYS = 400          # ~13 miesięcy dla porównania YoY
EEPROM_RATE_WINDOW_DAYS = 30    # okno średniej dobowej
EEPROM_WARN_RATIO = 0.7         # ostrzeżenie powyżej 70% budżetu dobowego
EEPROM_MIN_SAMPLES = 3          # min. dni kalendarzowych przed ostrzeżeniem

# Wariant A — krótki backoff po nieudanej próbie zapisu.
#
# Próba, która nie dotarła do falownika, nie zużywa EEPROM (licznik
# `dispatched` firmware'u pozostaje bez zmian), więc pełna kadencja nie ma
# czego chronić — a kosztuje 10 minut opóźnienia na każdą nieudaną próbę.
# Backoff liczy się od wykrycia niepowodzenia, czyli po timeoucie ACK, i nie
# przesuwa `last_write` (kotwica wyświetlana na dashboardzie).
WRITE_RETRY_BACKOFF_S = 60.0

# Wariant C — świeży odczyt bloku EMS przed zapisem.
#
# Firmware odrzuca zapis bloku 4300–4306, gdy ostatni kompletny odczyt FC03
# jest starszy niż 15 s (`esphome/hoymiles/settings.yaml`). Odświeżanie tego
# bloku jest nieregularne (8–43 s), więc zapis „w ciemno" bywał cicho
# odrzucany i dopiero po 60 s kończył się timeoutem ACK. Przed zapisem
# czekamy na świeżą generację odczytu (cel: wiek <= 5 s — zapas na opóźnienie
# publikacji HA → ESPHome), maksymalnie `EMS_READBACK_WAIT_MAX_S`.
EMS_READBACK_FRESH_TARGET_S = 5.0
EMS_READBACK_WAIT_MAX_S = 20.0
# Powiadomienie o przekroczeniu dobowego budżetu planowanych zapisów.
PLAN_LIMIT_NOTIFICATION_ID = "emhass_hm_bridge_plan_limit"

# Throttling logu nieudanego pobrania planu z API EMHASS.
# `notify()` odpala odświeżenie przy każdym ticku (60 s) i każdej zmianie
# stanu, więc awaria EMHASS generowała serię identycznych ostrzeżeń.
# W tym oknie powtarzające się błędy idą do DEBUG; po powrocie planu —
# jedno INFO. 300 s to kompromis między widocznością a spamem.
PLAN_PROFIT_LOG_INTERVAL_S = 300.0
# Minimalny odstęp pobrań /api/v1/plan wywołanych przez notify() (zmiany
# surowców + tick 60 s). Plan EMHASS zmienia się co 15 min, a tick i tak
# odświeża go co 60 s — 55 s sprawia, że tick zawsze przechodzi, a zmiany
# surowców nie mnożą requestów. Wymuszone odświeżenia (po optymalizacji,
# z usługi) pomijają ten limit.
PLAN_PROFIT_MIN_INTERVAL_S = 55.0
# BMS data freshness gate (parytet RCM Optimizer).
# Dane BMS (prąd max, napięcie) odpytywane rzadko (ok. 150 s),
# więc ustawiamy 180 s — analogicznie do FRESH_MAX_AGE_S.
BMS_DATA_MAX_AGE_S = 180.0

# Współczynnik efektywności rozładowania (parytet RCM: 0.95).
# Używany do capa BMS dla grid_discharge: P_bms_dis = V * I_max * 0.95.
DISCHARGE_EFFICIENCY_FACTOR = 0.95

# ---------------------------------------------------------------------------
# EV — obciazenie oddeferrable w EMHASS-ie (ładowarka).
#
# EMHASS publikuje plan ładowania jako obciazenie oddeferrable:
#   sensor.p_deferrable0       — moc ładowania w bieżącym kroku planu
#   sensor.p_deferrable0_state — stan włączenia polecenia ładowania
# Most steruje ładowarką: włącza encję wskazaną przez użytkownika, gdy plan
# przewiduje ładowanie, i wyłącza ją przy postoju. Ustawienia są encjami
# mostu (tekst + przelacznik), więc trafiają razem z integracją (HACS) —
# bez zaglądania do configuration.yaml.
# ---------------------------------------------------------------------------
CONF_EV_PLAN_ENTITY = "ev_plan_entity"
DEFAULT_EV_PLAN_ENTITY = "sensor.p_deferrable0"
CONF_EV_CHARGER_ENTITY = "ev_charger_entity"
DEFAULT_EV_CHARGER_ENTITY = ""
CONF_EV_POWER_ENTITY = "ev_power_entity"
DEFAULT_EV_POWER_ENTITY = ""
# Osobne źródło POMIARU mocy ładowarki (sensor). Puste = stare zachowanie
# (odczyt z encji zapisu ev_power_entity).
CONF_EV_POWER_SENSOR = "ev_power_sensor"
DEFAULT_EV_POWER_SENSOR = ""
CONF_EV_SEMI_CONTINUOUS = "ev_charger_semi_continuous"
DEFAULT_EV_SEMI_CONTINUOUS = False
CONF_EV_AUTO = "ev_auto"
DEFAULT_EV_AUTO = False
# Regulacja prądem: encja number w amperach + parametry mocy ładowarki.
CONF_EV_CURRENT_ENTITY = "ev_current_entity"
DEFAULT_EV_CURRENT_ENTITY = ""
CONF_EV_PHASES = "ev_phases"
DEFAULT_EV_PHASES = 1
CONF_EV_VOLTAGE = "ev_voltage"
DEFAULT_EV_VOLTAGE = 230.0
CONF_EV_MIN_CURRENT_A = "ev_min_current_a"
DEFAULT_EV_MIN_CURRENT_A = 6.0
CONF_EV_MAX_CURRENT_A = "ev_max_current_a"
DEFAULT_EV_MAX_CURRENT_A = 16.0

# Encje ustawień EV (w grupie konfiguracji mostu).
ENTITY_EV_AUTO = "switch.emhass_hm_bridge_ev_auto"
ENTITY_EV_POWER = "sensor.emhass_hm_bridge_ev_power"
ENTITY_PV_FORECAST_ENABLED = "switch.emhass_hm_bridge_pv_forecast_enabled"

# Obciążenie bez zmiennych odbiorów (wejście EMHASS
# `sensor_power_load_no_var_loads`): od hoymiles_actual_load_power odejmujemy
# moc wybranych encji (np. ładowarka EV). Jednostki źródłowe: W, kW, MW.
# Klucze opcji z usuniętej warstwy Energy Wallet (nie są już czytane).
# Migracja wpisu i zapis opcji usuwają je, żeby nie wskazywały na usunięte encje.
LEGACY_OPTION_KEYS = frozenset(
    {"price_source", "price_sensor", "price_sell_sensor", "price_sell_enabled"}
)
CONF_LOAD_EXCLUDE_ENTITIES = "load_exclude_entities"
DEFAULT_LOAD_EXCLUDE_ENTITIES: tuple[str, ...] = ()
ENTITY_POWER_LOAD_NO_VAR_LOADS = (
    "sensor.emhass_hm_bridge_power_load_no_var_loads"
)

# Encje price guard.
ENTITY_PRICE_GUARD_ENABLED = "switch.emhass_hm_bridge_price_guard"
ENTITY_PRICE_GUARD_MIN_SELL = "number.emhass_hm_bridge_price_guard_min_sell"
ENTITY_PRICE_GUARD_MAX_BUY = "number.emhass_hm_bridge_price_guard_max_buy"
ENTITY_PRICE_GUARD = "binary_sensor.emhass_hm_bridge_price_guard"

# Klucze opcji EV — zmiana ktoregos z nich nie wymaga przeladowania mostu.
EV_OPTION_KEYS = (
    CONF_EV_PLAN_ENTITY,
    CONF_EV_CHARGER_ENTITY,
    CONF_EV_POWER_ENTITY,
    CONF_EV_POWER_SENSOR,
    CONF_EV_SEMI_CONTINUOUS,
    CONF_EV_AUTO,
    CONF_EV_CURRENT_ENTITY,
    CONF_EV_PHASES,
    CONF_EV_VOLTAGE,
    CONF_EV_MIN_CURRENT_A,
    CONF_EV_MAX_CURRENT_A,
)

# Klucze opcji czytane na żywo z huba — zmiana nie wymaga przeladowania
# mostu (ustawienia EV + parametry zapisu EEPROM z encji number).
LIVE_OPTION_KEYS = (
    *EV_OPTION_KEYS,
    CONF_POWER_DEADBAND_PP,
    CONF_FUSE_CADENCE_S,
    CONF_DAILY_BUDGET,
    CONF_SAFE_MODE_ON_DISARM,
    CONF_PRICE_GUARD_ENABLED,
    CONF_PRICE_GUARD_MIN_SELL,
    CONF_PRICE_GUARD_MAX_BUY,
    CONF_LOAD_EXCLUDE_ENTITIES,
    CONF_IMPORT_GUARD_THRESHOLD_W,
    CONF_IMPORT_GUARD_ENABLED,
)

# Uspokojenie oceny transakcji po publikacji nowego planu EMHASS (sekundy).
# EMHASS potrafi opublikować dwie wersje planu w odstępie kilku sekund.
PLAN_SETTLE_DELAY_S = 8.0
PLAN_SETTLE_MAX_WAIT_S = 15.0

# Moc znamionowa falownika [kW] — mianownik 100 % dla rejestru 4304/4306.
# Używana do przeliczenia p_batt [W] na power_percent [%].
CONF_INVERTER_RATED_POWER_KW = "inverter_rated_power_kw"
DEFAULT_INVERTER_RATED_POWER_KW = 10
