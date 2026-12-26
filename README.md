# EMHASS ↔ Hoymiles Bridge

Integracja Home Assistanta łącząca **EMHASS** z falownikiem **Hoymiles HIT**
(rodzina HIT-10L-G3) i opcjonalnym balansowaniem magazynu. EMHASS pozostaje
jedynym planistą: most tłumaczy plan na zweryfikowane zapisy do falownika, pilnuje
własności zapisu i nie pozwala, by dwa mechanizmy pisały jednocześnie.

> English translation: [`README.en.md`](README.en.md).

## Co dostajesz

**Sterowanie falownikiem z potwierdzeniem sprzętowym**
- zapisy trybu, mocy ładowania/rozładowania i progów SOC przez setery mostu,
  z odczytem zwrotnym 430x i potwierdzeniem ACK,
- bramki: uzbrojenie, własność sterowania, świeżość planu, martwe strefy,
  preflight rejestrów, kadencja 300 s i dobowy budżet EEPROM,
- podwójna ochrona pamięci falownika: bramki w HA + `ems_guard` w firmware,
- guardy: podłoga SOC, price guard, off-grid/zanik sieci, konflikt właścicieli
  i blokada zapisu przy końcu slotu.
- **ImportGuard**: ochrona przyłącza (próg W) — po utrzymanym przekroczeniu
  blokuje plan (bramka `k:import_guard`) i raz wymusza self-use; powrót po
  nadwyżce PV, niskim imporcie albo maksymalnym czasie. Konfiguracja w sekcji
  *ImportGuard*, encje: switch i binary_sensor.

**Planowanie z EMHASS**
- most buduje wejścia cenowe, PV i obciążenia oraz wysyła je do EMHASS,
- MPC co 15/30 min na granicy slotu (:00:05 / :30:05), z zegara zamiast YAML-a,
- odtworzenie planu po restarcie, watchdog i cache zysku planu,
- sensor planowanych zapisów EEPROM, energii i cykli baterii.

**Ceny i price guard**
- warstwa PEP: cena zakupu, sprzedaży i prognozy na wybrany horyzont,
- wypełnianie ogona cen (rdn.jest.pro, LEAR, profil dnia, hold_last) z fallbackiem,
- guard minimalnej ceny sprzedaży i maksymalnej ceny zakupu, niezależny od
  trybu sprzedaży.

**Magazyn i EV**
- balansowanie magazynu (cykl b2) jako opcjonalny pakiet YAML,
- cień balansowania: Python porównuje swoje decyzje z YAML-em bez zapisu do falownika,
- sterowanie ładowarką EV: on/off albo prąd 6–16 A z planu W→A, `switch`/`select`,
- pomiar mocy ładowarki osobno od encji zapisu,
- sensor obciążenia domu bez wybranych odbiorów (wejście EMHASS).

**Dashboard i diagnostyka**
- dashboard Aurora (18 widoków) jako **strategia Lovelace**; JS rejestruje się sam,
- karty z podglądem próbki, wyborem okna horyzontu i limitem szerokości,
- sensory diagnostyczne: status, powody blokady zapisu, właściciel sterowania,
  odpowiedź fizyczna, decyzje, obciążenie, ceny, zysk planu i shadow.

**Instalacja i utrzymanie**
- HACS oraz automatyczny instalator paczek YAML i YAML-a ESPHome,
- opcje przez config flow; część ustawień jako encje runtime,
- usługi: `run_optimization`, `publish_data`, `install_assets`,
- testy offline (bez HA) i dokumentacja w `docs/`.

## Wymagania

**Do uruchomienia mostu:**
- Home Assistant 2026.10+ z Recorderem,
- węzeł ESPHome falownika Hoymiles z firmwarem `ems_guard`
  (`custom_components/emhass_hoymiles_bridge/esphome/hoymiles-inverter.yaml`),
- HACS (zalecany) albo ręczna instalacja integracji.

**Do pełnego planu i cen:**
- EMHASS add-on z tokenem API (`emhass_api_token`),
- adapter Polish Energy Prices (PEP). <https://github.com/jchrzaniuk/PolishEnergyPrices>

**Zalecane / opcjonalne:** Solcast lub Forecast.Solar (prognoza PV),
Tuya local lub OCPP (ładowarka EV), statystyki energii HA.

Bez EMHASS/PEP most działa w trybie tylko-odczytu (poziom A).

## Instalacja

1. **Integracja (HACS)**
   - HACS → *Repozytoria niestandardowe* → `https://github.com/wattcraft-star/emhass-bridge`
     (kategoria **Integration**) → zainstaluj → restart HA.
   - Ręcznie: skopiuj `custom_components/emhass_hoymiles_bridge/` do
     `<config>/custom_components/` i zrestartuj HA.

2. **Paczki YAML** (skrypty zapisu i balansowanie)
   Integracja kopiuje je do `<config>/packages` przy starcie. Wymagany wpis
   w `configuration.yaml`:

   ```yaml
   homeassistant:
     packages: !include_dir_named packages
   ```

   (albo `!include_dir_merge_named packages`). Bez niego w *Ustawienia →
   Naprawy* pojawi się Repair z instrukcją. Po zmianie zrestartuj HA.

3. **Firmware ESPHome**
   - skopiuj `custom_components/emhass_hoymiles_bridge/esphome/hoymiles-inverter.yaml`
     do `<config>/esphome` oraz `…/esphome/ems_guard.h` do
     `<config>/esphome/hoymiles/` (integracja robi to przy starcie, jeśli plików
     jeszcze nie ma; installacja bez integracji wymaga ręcznej kopii nagłówka),
   - w ESPHome Device Builder zbuduj i wgraj firmware (pierwszy raz USB, potem OTA),
   - dodaj urządzenie do HA przez integrację ESPHome.

   Plik pobiera paczki rejestrów z GitHuba w wersji przypiętej tagiem
   (`v2026.12.13`), więc potrzebny jest dostęp do internetu przy kompilacji.
   Sekrety (`wifi_ssid`, `wifi_pass`, `fallback_password`, `api_key`) trzymaj
   w `secrets.yaml` poza repo.

4. **Konfiguracja integracji**
   *Ustawienia → Urządzenia i usługi → EMHASS Hoymiles Bridge → Konfiguruj*:
   - **Kontrakt**: encje planu EMHASS (`p_batt_forecast`, `soc_batt_forecast`,
     `p_grid_forecast`, `p_load_forecast`, `optim_status`) i bieżący SOC,
   - **Sprzęt**: urządzenie ESPHome falownika,
   - **Ceny i EMHASS**: adres EMHASS + token, sensory PEP, tryb ceny
     zakupu/sprzedaży, horyzont, źródło ogona cen, prognoza PV,
   - **EV** (opcjonalnie): encja ładowarki (`switch`/`select`), encja prądu,
     sensor mocy, fazy, napięcie, min/max A.

5. **Dashboard**
   *Ustawienia → Pulpit y → Dodaj pulpit* → wybierz strategię
   **„EMHASS ↔ Hoymiles"**. Zasób JS rejestruje sama integracja.

6. **Pierwszy tydzień — tylko odczyt**
   `switch.emhass_hm_bridge_armed` jest domyślnie OFF i wymuszany OFF przy
   każdym starcie HA. Po weryfikacji możesz włączyć uzbrojenie (albo
   `auto_arm`).

## Konfiguracja

Ekran **Konfiguracja** w dashboardzie zbiera ustawienia dostępne jako encje:
uzbrojenie, podłogę SOC, martwą strefę mocy, kadencję i budżet zapisów,
price guard, prognozy PV/LEAR, balansowanie i EV.

Najważniejsze wybory w config flow (sekcja *Ceny i EMHASS*):
- akcja optymalizacji: `dayahead-optim` / `naive-mpc-optim`,
- horyzont 27 / 51 / 75 h i krok 15 / 30 min,
- tryb ceny zakupu i sprzedaży oraz źródło ogona cen,
- price guard (progi min. sprzedaży / maks. zakupu),
- dynamiczna podłoga SOC (temperatura, alerty, prognoza PV).

Funkcja celu EMHASS (`keep/auto/cost/profit/self-consumption`) jest osobną encją
`select.emhass_hm_bridge_cost_function` (ustawienie runtime), nie opcją config
flow. Pełna lista opcji: [`docs/CONFIG_OPTIONS.md`](docs/CONFIG_OPTIONS.md).

Usługi: `run_optimization`, `publish_data`, `install_assets` (instalator
pakietów YAML).

## Konfiguracja EMHASS

Most nie planuje sam: EMHASS musi mieć poprawne wejścia i token API.

### Połączenie

- W moście ustaw **adres EMHASS** (`emhass_url`) i **token API**
  (`emhass_api_token`).
- W EMHASS ustaw `hass_url` (adres Home Assistanta widziany z add-onu) oraz
  `long_lived_token` (token HA do publikacji encji planu).
- Most wysyła do EMHASS parametry runtime (m.in. `load_cost_forecast`,
  `prod_price_forecast`, `pv_power_forecast`, `prediction_horizon`, `soc_init`,
  `soc_final`, progi SOC, `def_load_config`) i czyta `/api/v1/plan` oraz
  `GET /get-config`.

### Encje EMHASS do podpięcia

| parametr EMHASS | encja w HA |
|---|---|
| `sensor_power_photovoltaics` | `sensor.hoymiles_inverter_pv_total_power_direct` |
| `sensor_power_load_no_var_loads` | `sensor.emhass_hm_bridge_power_load_no_var_loads` |
| `sensor_battery_state_of_charge` | `sensor.hoymiles_inverter_battery_soc_bms` |
| `sensor_power_battery` | `sensor.hoymiles_inverter_battery_power_bms` |
| `sensor_power_photovoltaics_forecast` | `sensor.solcast_pv_forecast_aktualna_moc` |
| `hass_url` | adres HA, np. `http://192.168.1.184:8123` |
| `long_lived_token` | token HA (publikacja encji planu) |

`load_cost_forecast` i `prod_price_forecast` most wysyła z warstwy PEP, więc
taryfa w EMHASS jest tylko fallbackiem. `sensor_power_load_no_var_loads`
powinien być obciążeniem domu **bez** ładowarki EV i innych odbiorów
modelowanych osobno (wybiera się je na ekranie Konfiguracja).

### Parametry EMHASS

- `optimization_time_step`: 15 albo 30 min (most liczy `prediction_horizon`
  z horyzontu mostu),
- `number_of_deferrable_loads` + `nominal_power_of_deferrable_loads`,
  `minimum_power_of_deferrable_loads`, `operating_hours_of_each_deferrable_load`,
  `treat_deferrable_load_as_semi_cont` dla ładowarki EV,
- bateria: `battery_nominal_energy_capacity`, `battery_charge_power_max`,
  `battery_discharge_power_max`, `maximum_power_from_grid`,
- `load_forecast_method: naive`, `set_use_battery: true`, `set_use_pv: true`.

### Co most czyta z EMHASS

| encja EMHASS | rola w moście |
|---|---|
| `sensor.p_batt_forecast` | plan mocy baterii (Kontrakt) |
| `sensor.soc_batt_forecast` | plan SOC (Kontrakt) |
| `sensor.p_grid_forecast` | plan sieci (Kontrakt) |
| `sensor.p_load_forecast` | prognoza obciążenia (Kontrakt) |
| `sensor.optim_status` | status optymalizacji (Kontrakt) |
| `sensor.p_deferrable0` | plan EV (opcjonalnie, sekcja EV) |

## Bezpieczeństwo

- Karty w dashboardzie **nie mają powierzchni do zapisu** — tryb pracy falownika pokazuje
  zweryfikowany odczyt zwrotny, a zmiany idą przez setery z potwierdzeniem.
- Każdy zapis przechodzi przez bramki: uzbrojenie, właściciel, świeżość planu,
  martwe strefy, preflight 430x, kadencję i dobowy budżet EEPROM.
- Most nie zastępuje zabezpieczeń elektrycznych ani sieciowych instalacji.

### Warstwa zabezpieczeń w firmware ESPHome (`ems_guard`)

Firmware ma własną bramkę zapisów do rejestrów falownika (`hoymiles/ems_guard.yaml`
+ `ems_guard.h`), niezależną od bramek w Home Assistant:

- **H** — jeśli żądana wartość równa się odczytowi fizycznemu, zapis nie jest
  wysyłany (zero zużycia EEPROM),
- **limity tempa** — przesuwne okna na rejestr (burst / godzinowe / dobowe)
  plus cooldown; ciaśniejsze dla rejestrów RCEm (259, 306), luźniejsze dla
  pozostałych. Domyślnie A = 4/8/24, B = 6/12/24, okna 120 s / 1 h / 24 h,
  cooldown 10 min,
- **obserwator (write lock)** — wstrzymuje wysyłkę, ale okna liczą się dalej
  (symulacja zużycia). Pierwszy start ma blokadę włączoną; potem RESTORE
  pamięta wybór użytkownika,
- liczniki wysłanych / pominiętych / ograniczonych / zablokowanych i ostatni
  powód są dostępne jako encje diagnostyczne; log jest anty-flood,
- progi to `substitutions` — można je zmienić przez OTA bez edycji logiki.

Bramka w ESP32 chroni pamięć falownika, ale nie zastępuje zabezpieczeń
elektrycznych; ani ona, ani most nie zarządzają bezpieczeństwem sieci.

## Dokumentacja

Indeks plików i dokumentów: [`docs/FILES.md`](docs/FILES.md).

Najważniejsze: [architektura](docs/ARCHITECTURE.md),
[przepływ danych](docs/BRIDGE_ARCHITECTURE.md),
[opcje konfiguracji](docs/CONFIG_OPTIONS.md),
[budżet EEPROM](docs/BUDŻET_DOBOWY.md),
[migracja balansowania](docs/balancing-migration.md).

## Licencja i pochodzenie

MIT. Karty i układ dashboardu pochodzą z projektu
[hoymiles-hit-g3-ems](https://github.com/Kaluzaburza/hoymiles-hit-g3-ems)
(MIT, © 2026 Kaluzaburza) i zostały zaadaptowane do świata mostu EMHASS.
Szczegóły: `LICENSE`, `THIRD_PARTY_NOTICES.md`.

## ha-smart-storage-emu

W tym repozytorium użyte są fragmenty kodu z projektu
[jannowakk/ha-smart-storage-ems](https://github.com/jannowakk/ha-smart-storage-ems),
licencja AGPL-3.0. Kod ten obejmuje:

- wzorce kontraktu EMS (`contracts.py`),
- funkcję celu costfun (`costfun.py`),
- logikę podłogi SOC (`soc_floor_logic.py`),
- selekcję encji balansowania (`emhass_hm_bridge_balancing.yaml`),
- skrypty seterów EMS/GCF (`emhass_hm_bridge_setters.yaml`).

Oryginalny tekst licencji AGPL-3.0 znajduje się w pliku `LICENSE` (część
 `ha-smart-storage-ems`).
