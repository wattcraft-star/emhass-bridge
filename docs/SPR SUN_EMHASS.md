# Pompa ciepła Sprsun w EMHASS

Mapowanie encji Sprsun-Logger-V2 i sposób podłączenia do modelu termicznego EMHASS (`thermal_config`).

## 1. Encje Sprsun dostępne w Home Assistant

Sprsun-Logger-V2 to logger Modbus dla pompy ciepła powietrze-woda. Kluczowe encje:

### Moc i energia
| Encja | Opis | Przykład |
|-------|------|----------|
| `sensor.sprsun_moc_pobierana` | Pobór elektryczny pompy [W] | ~2250 W |
| `sensor.sprsun_moc_cieplna` | Moc cieplna CO [W] | ~7000 W |
| `sensor.sprsun_moc_cieplna_cwu` | Moc cieplna CWU [W] | ~6800 W |
| `sensor.sprsun_produkcja_ciepla_energia` | Całkowita energia ciepła [kWh] | ~10100 kWh |
| `sensor.sprsun_produkcja_ciepla_energia_co` | Energia ciepła CO [kWh] | ~126 kWh |
| `sensor.sprsun_produkcja_ciepla_energia_cwu` | Energia ciepła CWU [kWh] | ~183 kWh |

### Temperatury
| Encja | Opis | Przykład |
|-------|------|----------|
| `sensor.sprsun_temperatura_zasilania` | Temp. zasilania CO [°C] | 44.7 °C |
| `sensor.sprsun_temperatura_powrotu` | Temp. powrotu CO [°C] | 40.7 °C |
| `sensor.sprsun_temperatura_zewnetrzna` | Temp. zewnętrzna [°C] | 7.5 °C |
| `sensor.sprsun_temperatura_cwu` | Temp. CWU [°C] | 29 °C |
| `sensor.sprsun_delta_woda` | Różnica zasilanie-powrót [°C] | 3.8 °C |

### Sterowanie
| Encja | Typ | Opcje | Przykład |
|-------|-----|-------|----------|
| `select.sprsun_logger_v2_heat_pump_on_off_switch` | select | OFF, ON | ON |
| `select.sprsun_logger_v2_sprsun_tryb_kompresora` | select | Dzienny, ECO, Nocny, Testowy | ECO |
| `number.sprsun_logger_v2_sprsun_p01_nastawa_co` | number | — | 30 °C |
| `number.sprsun_logger_v2_sprsun_p03_histereza_co` | number | — | 4 °C |
| `number.sprsun_logger_v2_sprsun_p04_nastawa_cwu` | number | — | 45 °C |
| `number.sprsun_logger_v2_sprsun_p05_histereza_cwu` | number | — | 18 °C |
| `switch.sprsun_logger_v2_grza_ka_cwu` | switch | on/off | off |
| `climate.sprsun_logger_v2_termostat_cwu` | climate | — | off |

### Wskaźniki
| Encja | Opis | Przykład |
|-------|------|----------|
| `sensor.sprsun_wspolczynnik_cop` | COP ogólny | 3.13 |
| `sensor.sprsun_wspolczynnik_cop_dla_co` | COP dla CO | 0.0 (gdy CO wyłączone) |
| `sensor.sprsun_wspolczynnik_cop_dla_cwu` | COP dla CWU | 3.13 |
| `sensor.sprsun_kompresor_freq` | Częstotliwość sprężarki [Hz] | 55 Hz |
| `sensor.sprsun_kompresor_zadana` | Zadana częstotliwość [Hz] | 55 Hz |

## 2. SCOP (historia)

SCOP jest śledzony w `packages/scop_history.yaml`:
- `sensor.scop_miesieczny_co` — SCOP miesięczny CO (przykład: 4.37)
- `sensor.scop_miesieczny_cwu` — SCOP miesięczny CWU (przykład: 3.36)
- `sensor.scop_sezonowy_co` / `sensor.scop_sezonowy_cwu` — SCOP sezonowy

## 3. Automatyzacje istniejące

- `packages/sprsun_wznowienie_co.yaml` — wznowienie cyklu CO po przerwie przez CWU (wymusza tryb Dzienny + podniesione P01)
- `automations.yaml` — „Sterowanie grzaniem CWU w taniej strefie" (wymusza grzanie CWU o 05:35, 14:35, 22:01)

## 4. Model termiczny EMHASS (`thermal_config`)

EMHASS obsługuje deferrable load z modelem termicznym (linia: `T_in[k+1] = T_in[k] + S · P_def[k] · α_h · Δt / P_def^nom − γ_c · Δt · (T_in[k] − T_out[k])`).

### Parametry do ustalenia (nie zgadywać — oparcie na pomiarach)

| Parametr | Opis | Wartość przykładowa |
|----------|------|---------------------|
| `heating_rate` | Zmiana temp. na godzinę przy mocy nominalnej [°C/h] | do oszacowania z historii |
| `cooling_constant` | Utrata temp. na godzinę na stopień różnicy [°C/h/°C] | do oszacowania z historii |
| `thermal_inertia` | Opóźnienie reakcji [h] | 1.0 (bufor) |
| `start_temperature` | Temp. początkowa [°C] | z `sensor.sprsun_temperatura_zasilania` |
| `sense` | Kierunek: `"heat"` | `"heat"` |
| `min_temperatures` | Pasa komfortowa dolna [°C] | np. 19.5 |
| `max_temperatures` | Pasa komfortowa górna [°C] | np. 21.5 |
| `desired_temperatures` | Temp. docelowa per slot [°C] | opcjonalnie |

### Konfiguracja w `/addon_configs/5b918bf2_emhass/config.json`

```json
"number_of_deferrable_loads": 1,
"def_load_config": [{"thermal_config": {
  "heating_rate": 5.0,
  "cooling_constant": 0.1,
  "thermal_inertia": 1.0,
  "start_temperature": 20.0,
  "sense": "heat",
  "min_temperatures": [19.5] * 102,
  "max_temperatures": [21.5] * 102
}}],
"weather_forecast_method": "open-meteo"
```

`outdoor_temperature_forecast` jest pobierane automatycznie z Open-Meteo (już ustawione w config.json).

## 5. Wynik optymalizacji

EMHASS publikuje:
- `sensor.p_deferrable0` — planowana moc pompy ciepła [W]
- `sensor.temp_predicted0` — przewidywana temperatura [°C]

### Automatyzacja do napisania

Po wdrożeniu `thermal_config` należy stworzyć automatyzację, która:
1. Czyta `sensor.p_deferrable0` lub `sensor.temp_predicted0`
2. Ustawia `select.sprsun_logger_v2_sprsun_tryb_kompresora` → „Dzienny" lub „ECO"
3. Ustawia `number.sprsun_logger_v2_sprsun_p01_nastawa_co` zgodnie z planem
4. Po zakończeniu cyklu CO wraca do ECO i przywraca P01

Wzorzec: `packages/sprsun_wznowienie_co.yaml`.

## 5. Ograniczenia

- Sprsun ma własną termostykę (P01 + histereza P03) — EMHASS powinien współpracować z nią, nie zastępować
- Grzałka CWU (`switch.sprsun_logger_v2_grza_ka_cwu`) jest osobnym źródłem ciepła — można ją modelować jako drugi deferrable load lub wykluczyć z optymalizacji
- Brak pomiaru ciepła oddawanego do bufora w czasie rzeczywistym (tylko energia skumulowana)
