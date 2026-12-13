# Architektura mostu EMHASS ↔ Hoymiles

Przepływ danych i podział odpowiedzialności między Home Assistant, mostkiem (integracja `emhass_hoymiles_bridge`) a zewnętrznym EMHASS (add-on na porcie 5000).

## 1. Przegląd komponentów

```
HA (konfiguracja YAML, encje)
    │
    ├── integration: emhass_hoymiles_bridge
    │       ├── hub.py — koordynacja, cache planu, bezpieczniki
    │       ├── emhass_client.py — HTTP do EMHASS (restart, optymalizacja, publish)
    │       ├── prices.py — warstwa cen (normalizacja, payload, pokrycie)
    │       ├── pv_forecast.py — prognoza PV (Solcast, Open-Meteo, pvlib)
    │       ├── lear_forecast.py — model LEAR-lite prognozy cen RCE
    │       ├── applier.py — zapis parametrów do falownika Hoymiles
    │       ├── engine.py — bezpiecznik G (budżet dobowy zapisów)
    │       ├── sensor.py — encje sensoryczne mostu
    │       ├── switch.py, number.py, select.py — sterowanie
    │       └── config_flow.py — opcje wpisu konfiguracyjnego
    │
    EMHASS add-on (http://<emhass-host>:5000)
    │       ├── GET /get-config — konfiguracja optymalizacji
    │       ├── POST /action/naive-mpc-optim — uruchomienie optymalizacji
    │       ├── GET /api/v1/plan — wynik planu
    │       └── POST /action/publish-data — publikacja encji do HA
```

## 2. Cykl optymalizacji (co krok: 15 lub 30 min)

1. **`get-config`** — most czyta konfigurację EMHASS (top-level klucze: `optimization_time_step`, `battery_nominal_energy_capacity`, `soc_window`, itd.). `prediction_horizon` jest przekazywane dynamicznie w payloadu POST, nie w statycznym `config.json`.

2. **`async_build_pv_payload()`** — buduje prognozę PV:
   - Źródło główne: Solcast (`pv_estimate` × 1000 = W) z atrybutu `detailedForecast`
   - Fallback: Open-Meteo tylko jako **ogon** (tail) poza ostatnim slocie Solcast — nigdy w środku zakresu
   - Model fizyczny pvlib dla Open-Meteo (POA, temperatura ogniwa, clipping falownika)

3. **`run_optimization`** — POST na `/action/naive-mpc-optim` z payloadem:
   - `prediction_horizon` — liczba kroków (obliczana z `optimize_horizon_h` × 60 / `optimization_time_step`)
   - `soc_init` — z realnego SOC BMS (tylko jeśli świeży, max 30 min)
   - `soc_final` — celowo pominięty (EMHASS ustawia równe `soc_init`)
   - `pv_power_forecast`, `load_cost_forecast`, `prod_price_forecast`
   - `def_load_config` — pompa ciepła (jeśli skonfigurowana)

4. **`publish-data`** — publikacja encji do HA:
   - `sensor.p_deferrable0` — planowana moc deferrable load (gdy EMHASS ma skonfigurowane obciążenie oddeferrable, np. EV lub pompę)
   - `sensor.soc_batt_forecast` — planowany SOC
   - `sensor.p_grid_forecast` — planowana moc sieci
   - `sensor.p_pv_forecast` — planowana moc PV
   - `sensor.p_batt_forecast` — planowana moc baterii

## 3. Encje mostu (kluczowe)

| Encja | Rola |
|-------|------|
| `sensor.emhass_hm_bridge_plan_timeline` | Trajektoria planu (stan: `current`/`stale`, atrybut `slots`, `horizon_h`) |
| `sensor.emhass_hm_bridge_planned_writes` | Planowane bloki EEPROM (24h, bezpiecznik G) |
| `sensor.emhass_hm_bridge_price_status` | Źródło cen `buy:<src>/sell:<src>` |
| `sensor.emhass_hm_bridge_planned_battery_energy` | Energia baterii 24h (kWh) |
| `sensor.emhass_hm_bridge_planned_battery_cycles` | Cykle baterii 24h (EFC) |
| `switch.emhass_hm_bridge_armed` | Czy most może zapisywać do falownika |
| `switch.emhass_hm_bridge_auto_arm` | Czy auto-uzbrojenie po powrocie do budżetu |
| `number.emhass_hm_bridge_daily_budget` | Dobowy budżet zapisów (domyślnie 20) |
| `number.emhass_hm_bridge_power_deadband` | Martwa strefa mocy W (domyślnie 1000) |
| `number.emhass_hm_bridge_fuse_cadence` | Kadencja bramki E s (domyślnie 600) |
| `sensor.emhass_hm_bridge_last_write_confirmed` | Ostatni zapis potwierdzony odczytem zwrotnym (przetrwa restart) |
| `sensor.emhass_hm_bridge_last_write` | Kotwica kadencji — start ostatniej transakcji (próby) |
| `binary_sensor.emhass_hm_bridge_write_blocked` | Most nie zapisuje do EMS — wynik ostatniej transakcji i powody blokady (device_class: problem) |

## 4. Bezpiecznik G (budżet dobowy)

- Liczy zmiany planu w pierwszym oknie 24h (od pierwszego slotu)
- Gdy `planned_writes > daily_budget`: wyłącza `armed` i `auto_arm`, wysyła powiadomienie (raz na przekroczenie)
- Auto-uzbrojenie tylko jeśli most był uzbrojony przed przekroczeniem
- Safe mode na disarm (opcja `safe_mode_on_disarm`, domyślnie włączona)

## 5. Prognoza PV

- Solcast jako źródło główne, konwersja kW → W (×1000)
- Open-Meteo tylko jako ogon (tail) poza ostatnim slocie Solcast
- pvlib model: `PVLIB_GAMMA_PDC = -0.0035`, `PVLIB_SYSTEM_LOSSES = 0.86`, `PVLIB_ALBEDO = 0.2`
- Noc = 0 W (nie pomijana)

## 6. Prognoza cen

- Źródło główne: adapter Polish Energy Prices lub dowolny sensor cen z atrybutem `forecast`
- Ogon: RDN (rdn.jest.pro), same_weekday, typical_day, hold_last, lear (parametr `tail_source`)
- LEAR-lite dla RCE (model autoregresyjny z efektem merit order PV)
- Status: `buy:<src>/sell:<src>` — pokazuje źródło dla obu stron

## 7. Opcje config flow (źródło prawdy)

Wszystkie opcje są zapisane w wpisie konfiguracyjnym integracji (`.storage/core.config_entries`), nie jako encje HA:

| Opcja | Domyślny | Opis |
|-------|----------|------|
| `optimize_horizon_h` | 27 | Horyzont optymalizacji [h] |
| `power_deadband_pp` | 10 | Martwa strefa mocy [W] |
| `fuse_cadence_s` | 600 | Kadencja bramki E [s] |
| `daily_budget` | 24 | Dobowy budżet zapisów |
| `safe_mode_on_dispam` | true | Safe mode przy rozbrojeniu |

## 8. Ograniczenia

- `switch.emhass_hm_bridge_armed` — nigdy nie steruje `ev_auto` (EV charger nie jest problemem mostu)
- `fuse_cadence_s = 600` przy slotach 30 min (1800 s) oznacza, że bramka E jest bezczynna (każda zmiana przekracza 600 s)
- Brak restartu HA przy zmianie opcji — wymagane `async_refresh_planned_writes()` i `update_entity`
