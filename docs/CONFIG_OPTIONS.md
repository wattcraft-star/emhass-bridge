# Opcje konfiguracji — EMHASS Hoymiles Bridge

Dwa poziomy ustawień:

1. **Opcje wpisu (config flow)** — zapisane w `.storage/core.config_entries`.
   Zmiana opcji spoza `LIVE_OPTION_KEYS` przeładowuje integrację.
2. **Encje runtime** — ustawienia mostu zmieniane z dashboardu (bez YAML-a).

## 1. Kontrakt

| Klucz | Co to |
|---|---|
| `p_batt_forecast` | planowana moc baterii [W] |
| `soc_batt_forecast` | planowany SOC [%] |
| `p_grid_forecast` | planowana moc sieci [W] |
| `p_load_forecast` | prognoza obciążenia [W] |
| `optim_status` | status optymalizacji EMHASS |
| `soc_now` | bieżący SOC magazynu [%] |

## 2. Ceny i EMHASS

### Połączenie z EMHASS

| Klucz | Domyślnie | Opis |
|---|---|---|
| `emhass_url` | auto | adres API EMHASS; puste = wykrycie add-onu przez Supervisora |
| `emhass_api_token` | puste | token API EMHASS (nagłówek `Authorization: Bearer`) |

### Ceny (adapter PEP)

| Klucz | Domyślnie | Opis |
|---|---|---|
| `pep_buy_sensor` | `sensor.enea…g12_cena_energii_brutto` | encja ceny zakupu (atrybut `forecast`, sloty 60 min) |
| `pep_sell_sensor` | `sensor.enea…cena_energii_wprowadzonej_do_sieci` | encja ceny sprzedaży (15-min `rce_netto`/`cena_netto`) |
| `pep_rcem_sensor` | puste | stała stawka RCEm (tylko `sell_price_mode: rcem`) |
| `sell_price_mode` | `rce` | `none`, `rce`, `rce_x1_23`, `rcem`, `fixed`, `buy` |
| `sell_price_fixed` | 0 | stała cena sprzedaży [PLN/kWh] (tryb `fixed`) |
| `sell_price_buy_factor` | 1,0 | mnożnik ceny zakupu w trybie `buy` (net metering: 0,8 / 0,7) |
| `buy_price_mode` | `auto` | `auto`, `tariff` (G12 brutto), `rce` (rynkowa + marża × mnożnik) |
| `buy_price_margin` | 0 | marża dostawcy do RCE [PLN/kWh] |
| `buy_price_multiplier` | 1,23 | mnożnik ceny rynkowej (1,23 = ustawowy) |
| `price_tail_source` | `rdn_jest_pro` | źródło ogona: `rdn_jest_pro`, `same_weekday`, `typical_day`, `hold_last`, `lear` |
| `price_fallback` | true | optymalizuj bez pełnej prognozy cen (EMHASS użyje własnej taryfy) |

### Optymalizacja

| Klucz | Domyślnie | Opis |
|---|---|---|
| `optimize_action` | `naive-mpc-optim` | `dayahead-optim` (cała doba z góry) albo `naive-mpc-optim` (co slot od bieżącego stanu) |
| `optimize_horizon_h` | 27 | wymagane pokrycie horyzontu: 27 (24+3), 51 (48+3), 75 (72+3) |
| `optimization_step_min` | 30 | krok EMHASS: 15 lub 30 min; zmiana przeładowuje integrację |

### Price guard

| Klucz | Domyślnie | Opis |
|---|---|---|
| `price_guard_enabled` | false | blokuj epizody po cenie |
| `price_guard_min_sell` | 0 | minimalna cena sprzedaży [PLN/kWh] (guard używa `cena_netto`) |
| `price_guard_max_buy` | 2 | maksymalna cena zakupu [PLN/kWh] (siatka błędu danych) |

### Prognoza PV i model LEAR

| Klucz | Domyślnie | Opis |
|---|---|---|
| `pv_forecast_sensor` | lista Solcast | encje z atrybutem `detailedForecast` |
| `price_forecast_enabled` | false | trening/prognoza modelu LEAR-lite |
| `price_forecast_use_own_pv` | false | użyj własnej prognozy PV jako GHI zamiast Open-Meteo |
| `price_forecast_latitude` / `_longitude` | 0 | 0 = lokalizacja Home Assistanta |
| `price_forecast_pv_kwp` | 0 | moc szczytowa instalacji [kWp] |
| `price_forecast_pv_tilt` / `_azimuth` | 35 / 180 | nachylenie i azymut [°] |
| `price_forecast_pv_efficiency` | 0,976 | sprawność systemu |
| `price_forecast_pv_source` | `solcast` | `solcast` / `forecast_solar` |
| `price_forecast_pv_use_openmeteo_fallback` | true | uzupełniaj brakujące godziny PV z Open-Meteo |

### Obciążenie

| Klucz | Domyślnie | Opis |
|---|---|---|
| `load_exclude_entities` | [] | encje odejmowane od `hoymiles_actual_load_power`; wynik to `sensor.emhass_hm_bridge_power_load_no_var_loads` |

### Dynamiczna podłoga SOC

| Klucz | Domyślnie | Opis |
|---|---|---|
| `dynamic_floor_enabled` | false | licz podłogę z temperatury/produkcji zamiast stałej |
| `dynamic_floor_temp_sensors` | [] | czujniki temperatury |
| `dynamic_floor_alert_sensors` | [] | encje alertów |
| `dynamic_floor_frost_sensors` | [] | czujniki mrozu |
| `dynamic_floor_lightning_sensor` | puste | sensor burz |
| `dynamic_floor_pv_today` / `_tomorrow` | puste | prognoza PV [kWh] |

## 3. EV

| Klucz | Domyślnie | Opis |
|---|---|---|
| `ev_plan_entity` | `sensor.p_deferrable0` | plan ładowania z EMHASS |
| `ev_charger_entity` | puste | encja włączająca: `switch`, `input_boolean` lub `select` (`on`/`off`) |
| `ev_current_entity` | puste | encja nastawy prądu [A] (`number`/`input_number`) |
| `ev_power_sensor` | puste | sensor zmierzonej mocy ładowarki (karta EV) |
| `ev_power_entity` | puste | [legacy] encja zapisu mocy [W] dla ładowarek on/off |
| `ev_charger_semi_continuous` | false | true = tylko on/off, false = regulacja prądem |
| `ev_phases` | 1 | liczba faz (1 lub 3) |
| `ev_voltage` | 230 | napięcie fazowe [V] |
| `ev_min_current_a` / `ev_max_current_a` | 6 / 16 | zakres prądu ładowarki [A] |
| `ev_auto` | false | steruj ładowarką według planu |

## 4. Ustawienia runtime (encje mostu)

| Encja | Rola |
|---|---|
| `switch.emhass_hm_bridge_armed` | uzbrojenie zapisów do EMS |
| `switch.emhass_hm_bridge_auto_arm` | auto-uzbrojenie po starcie HA |
| `select.emhass_hm_bridge_cost_function` | funkcja celu EMHASS (`keep/auto/cost/profit/self-consumption`) |
| `number.emhass_hm_bridge_soc_floor_percent` | twarda podłoga SOC [%] |
| `switch.emhass_hm_bridge_dynamic_soc_floor_send` | wysyłaj dynamiczną podłogę do EMHASS |
| `sensor.emhass_hm_bridge_soc_floor_dynamic` | wyliczona dynamiczna podłoga |
| `number.emhass_hm_bridge_power_deadband` | martwa strefa mocy [%] |
| `number.emhass_hm_bridge_fuse_cadence` | kadencja zapisów [s] |
| `number.emhass_hm_bridge_daily_budget` | dobowy budżet zapisów EEPROM |
| `switch.emhass_hm_bridge_price_guard` | price guard włączony |
| `number.emhass_hm_bridge_price_guard_min_sell` / `_max_buy` | progi guardu |
| `binary_sensor.emhass_hm_bridge_price_guard` | aktualna blokada guardu |
| `switch.emhass_hm_bridge_pv_forecast_enabled` | wysyłaj prognozę PV do EMHASS |
| `switch.emhass_hm_bridge_lear_price_forecast_enabled` | model LEAR |
| `switch.emhass_hm_bridge_ev_auto` | sterowanie EV według planu |
| `input_boolean.hoymiles_battery_balancing_enabled` | automatyka balansowania |
| `input_number…interval_days` / `…hold_hours` | harmonogram i czas holdu |

Diagnostyka: m.in. `sensor.emhass_hm_bridge_status`,
`sensor.emhass_hm_bridge_plan`, `sensor.emhass_hm_bridge_price_status`,
`binary_sensor.emhass_hm_bridge_write_blocked`,
`sensor.emhass_hm_bridge_planned_writes`,
`sensor.emhass_hm_bridge_power_load_no_var_loads`,
`sensor.emhass_hm_bridge_balancing_shadow`.

## 5. LIVE_OPTION_KEYS

Zmiana tych kluczy nie przeładowuje integracji:

```
(*EV_OPTION_KEYS, power_deadband_pp, fuse_cadence_s, daily_budget,
 safe_mode_on_disarm, price_guard_enabled, price_guard_min_sell,
 price_guard_max_buy, load_exclude_entities)
```

## 6. Usługi

| Usługa | Działanie |
|---|---|
| `emhass_hoymiles_bridge.run_optimization` | optymalizacja EMHASS z prognozą cen + publikacja |
| `emhass_hoymiles_bridge.publish_data` | publikacja encji planu bez optymalizacji |
| `emhass_hoymiles_bridge.refresh_plan_profit` | odświeżenie cache zysku planu |
| `emhass_hoymiles_bridge.backfill_energy_ledger` | odtworzenie godzinowych rekordów bilansu ze statystyk recordera (`days`, domyślnie 14) |
| `emhass_hoymiles_bridge.install_assets` | instalacja paczek YAML i `ems_guard.h` (`overwrite: true` = nadpisz) |
| `emhass_hoymiles_bridge.set_ems_*` | zapisy EMS z potwierdzeniem odczytu 430x |
