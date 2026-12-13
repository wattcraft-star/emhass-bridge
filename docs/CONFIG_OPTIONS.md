# Opcje config flow — EMHASS Hoymiles Bridge

Wszystkie opcje są zapisane w wpisie konfiguracyjnym integracji (`.storage/core.config_entries`), nie jako encje Home Assistant. Zmiana opcji wymaga ponownego wczytania planu (`async_refresh_planned_writes()` + `update_entity`).

## Lista opcji

| Klucz | Typ | Domyślny | Zakres | Opis |
|-------|-----|----------|--------|------|
| `optimize_horizon_h` | float | 27.0 | > 0 | Horyzont optymalizacji [godziny]. Używany w payloadu `prediction_horizon` (obliczane jako `horizon_h × 60 / optimization_time_step`). |
| `power_deadband_pp` | float | 10.0 | ≥ 0 | Martwa strefa mocy [W]. Zmiany poniżej tego progu nie są liczone jako zapis EEPROM. |
| `fuse_cadence_s` | int | 600 | ≥ 0 | Kadencja bramki E [sekundy]. Zapisy bliżej niż ten interwał są scalane. Przy slotach 30 min (1800 s) i kadencji 600 s bramka jest bezczynna. |
| `daily_budget` | int | 24 | 1–200 | Dobowy budżet zapisów do falownika. Przekroczenie wyłącza `armed` i `auto_arm` (bezpiecznik G). |
| `safe_mode_on_disarm` | bool | true | true/false | Czy przy rozbrojeniu (przekroczenie budżetu) ustawić falownik na tryb self_use. |
| `price_forecast_enabled` | bool | false | true/false | Czy włączyć trening modelu LEAR-lite (prognoza cen RCE z PSE). |
| `price_forecast_pv_source` | select | solcast | solcast / forecast_solar | Źródło prognozy PV. |
| `price_forecast_pv_use_openmeteo_fallback` | bool | true | true/false | Czy uzupełniać brakujące godziny PV z Open-Meteo (tylko ogon). |
| `price_forecast_pv_kwp` | float | 9.63 | > 0 | Moc szczytowa instalacji PV [kWp]. |
| `price_forecast_pv_tilt` | float | 35 | 0–90 | Nachylenie paneli [stopnie]. |
| `price_forecast_pv_azimuth` | float | 180 | 0–360 | Azymut paneli [stopnie]. |
| `price_forecast_pv_efficiency` | float | 0.976 | 0–1 | Sprawność systemu (moduły × temperatura × falownik). |
| `price_forecast_latitude` | float | 53.283 | -90–90 | Szerokość geograficzna (dla Open-Meteo i modelu LEAR). |
| `price_forecast_longitude` | float | 17.960 | -180–180 | Długość geograficzna (dla Open-Meteo i modelu LEAR). |
| `price_forecast_use_own_pv` | bool | false | true/false | Czy używać własnej mocy PV jako źródła GHI dla modelu cen LEAR. |
| `ev_charger_entity` | str | "" | encja włączająca ładowarkę (`switch`/`select`) |
| `ev_current_entity` | str | "" | encja nastawy prądu ładowania [A] (`number`) |
| `ev_power_sensor` | str | "" | sensor mocy ładowarki (karta EV); puste = `ev_power_entity` |
| `ev_phases` | int | 1 | 1 lub 3 |
| `ev_voltage` | float | 230 | napięcie fazowe [V] |
| `ev_min_current_a` / `ev_max_current_a` | float | 6 / 16 | zakres prądu ładowarki [A] |
| `load_exclude_entities` | list[str] | [] | encje odejmowane od `hoymiles_actual_load_power` (sensor EMHASS) |

## Opcje tylko do odczytu (brak w config flow)

Te wartości są odczytywane dynamicznie z EMHASS przez `GET /get-config`, nie są opcjami wpisu:

| Klucz | Opis |
|-------|------|
| `optimization_time_step` | Krok czasowy optymalizacji [minuty], odczytywany z EMHASS |
| `battery_nominal_energy_capacity` | Pojemność nominalna baterii [Wh] |
| `soc_window` | Okno SOC (min / max) |

## LIVE_OPTION_KEYS

Opcje, których zmiana wymusza ponowne przeliczenie planowanych zapisów (`async_refresh_planned_writes()`):

```
(*EV_OPTION_KEYS, CONF_POWER_DEADBAND_PP, CONF_FUSE_CADENCE_S, CONF_DAILY_BUDGET,
 CONF_SAFE_MODE_ON_DISARM, CONF_PRICE_GUARD_ENABLED, CONF_PRICE_GUARD_MIN_SELL,
 CONF_PRICE_GUARD_MAX_BUY, CONF_LOAD_EXCLUDE_ENTITIES)
```

## Przykład zmiany opcji

Zmiana przez UI (config flow integracji) lub przez `number.emhass_hm_bridge_daily_budget` (zapis do opcji wpisu):

```
number.emhass_hm_bridge_daily_budget: 24 → 35
```

Po zmianie most automatycznie odświeża `planned_writes` i ocenia bezpiecznik G.
