# EMHASS ↔ Hoymiles Bridge

Integracja Home Assistanta łącząca **EMHASS** z falownikiem **Hoymiles HIT**
(rodzina HIT-10L-G3) i opcjonalnym balansowaniem magazynu. EMHASS pozostaje
jedynym planistą: most tłumaczy plan na zweryfikowane zapisy EMS, pilnuje
własności zapisu i nie pozwala, by dwa mechanizmy pisały jednocześnie.

> **Status:** 2026-12-13, wersja `2026.12.13`.
> Repozytorium: <https://github.com/wattcraft-star/emhass-bridge>
> English translation: [`README.en.md`](README.en.md).

## Co dostajesz

- integrację HACS: setery EMS z potwierdzeniem odczytu, bramki bezpieczeństwa,
  budżet zapisów EEPROM i most do API EMHASS,
- dashboard Aurora (18 widoków) jako **strategia Lovelace** — bez kopiowania
  YAML-a,
- paczki YAML (setery + balansowanie) instalowane automatycznie,
- opcjonalne sterowanie ładowarką EV (on/off lub regulacja prądem 6–16 A),
- sensor obciążenia domu bez wybranych odbiorów (wejście EMHASS).

## Wymagania

**Do uruchomienia mostu:**
- Home Assistant 2026.10+ z Recorderem,
- węzeł ESPHome falownika Hoymiles z firmwarem `ems_guard`
  (`esphome/hoymiles-inverter.yaml`),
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
     do `<config>/esphome` (integracja robi to przy starcie, jeśli pliku jeszcze nie ma),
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

Usługi: `run_optimization`, `publish_data`, `install_assets` (instalator
pakietów YAML).

## Bezpieczeństwo

- Karty w dashboardzie **nie mają powierzchni do zapisu** — tryb EMS pokazuje
  zweryfikowany odczyt zwrotny, a zmiany idą przez setery z potwierdzeniem.
- Każdy zapis przechodzi przez bramki: uzbrojenie, właściciel, świeżość planu,
  martwe strefy, preflight 430x, kadencję i dobowy budżet EEPROM.
- Most nie zastępuje zabezpieczeń elektrycznych ani sieciowych instalacji.

### Warstwa zabezpieczeń w firmware ESPHome (`ems_guard`)

Firmware ma własną bramkę zapisów do rejestrów EMS (`hoymiles/ems_guard.yaml`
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
