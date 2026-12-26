# Changelog

All notable changes to this repository are documented here.

## [2026.12.22] - 2026-12-21

### Changed
- **GEN Port Mode (303) bez zapisu.** Rejestr nie jest trybem złącza GEN:
  dla Disable/PV/Generator/Smart Load nie mapuje się stabilnie (wartość `1`
  tylko przed pierwszą zmianą, potem stale `0`), a zewnętrzne mapy traktują go
  jako read-only. Select usunięty; pozostaje surowy odczyt
  `sensor.hoymiles_inverter_gen_port_mode_readback` (0/1) bez interpretacji.
- **Ustawienia EMS jako pola liczbowe.** 12 encji `number` (259, 306–311,
  4301, 4303–4306) ma `mode: box` zamiast suwaka.
- **`flash_chip: generic`** w konfiguracji ESP32 (oszczędność IRAM przy
  wykrywaniu układu flash).
- Dystrybucyjny entry point ESPHome przywrócony do zdalnych paczek
  (`dashboard_import` + `packages` z GitHuba), ref podbity do `v2026.12.22`.

### Fixed
- **Zalew recordera przez `sensor.emhass_hm_bridge_plan_timeline`.**
  Atrybut `slots` (>16 KB) wyłączony z zapisu recordera
  (`_unrecorded_attributes`); pozostaje dostępny w runtime dla dashboardu.

## [2026.12.21] - 2026-12-21

### Added
- **Backfill Energy Ledgera ze statystyk recordera.** Usługa
  `emhass_hoymiles_bridge.backfill_energy_ledger` (opcjonalnie `days`, 1–60)
  odtwarza zamknięte godziny: przyrosty liczników energii oraz średnie ceny
  zakupu/sprzedaży, i scala je do `Store` (statystyka wygrywa z live).
- **ImportGuard.** Ochrona przyłącza przed przeciążeniem: po utrzymanym
  przekroczeniu progu importu most blokuje plan (bramka `k:import_guard`)
  i jednorazowo wymusza self-use. Powrót po stabilnej nadwyżce PV, niskim
  imporcie albo maksymalnym czasie przejęcia, z cooldownem. Encje:
  `switch.emhass_hm_bridge_import_guard`,
  `binary_sensor.emhass_hm_bridge_import_guard`; parametry w sekcji
  *ImportGuard* config flow.
- **Migawka rejestrów EPS/backup** w atrybutach
  `binary_sensor.emhass_hm_bridge_offgrid`: `hardware_mode`, `eps_mode`
  (323), `pv_island` (324), `backup_soc` (4302), `discharge_rb` (4306) —
  diagnostyka pracy wyspowej bez zapisów do falownika.

### Fixed
- **Znak mocy sieci w ImportGuard.** Firmware Hoymiles raportuje moc sieci
  dodatnią przy eksporcie, a ujemną przy imporcie; most normalizuje ją do
  importu dodatniego, inaczej guard nie reagował na pobór. `zapas_w`
  ograniczony do 0…próg, dodany atrybut `eksport_w`.
- Usunięcie zbędnego `sensor.emhass_hm_bridge_import_guard_headroom` (dane
  pozostają w atrybutach) i wyłączenie zmiennych atrybutów ImportGuard oraz
  off-grid z recordera.

## [2026.12.20] - 2026-12-20

### Added
- Widok **EEPROM** (budżet, plan 24 h, firmware `ems_guard`, balansowanie).
- **Energy Ledger**: bilans godzinowy z uśrednianiem cen, podsuma dnia/miesiąca,
  jakość danych, średnie ceny, energia baterii i szacowana oszczędność;
  karta dashboardu z przełącznikiem 13 miesięcy / 30 dni i szczegółami słupka.
- Detekcja **off-grid** zdarzeniowa (opcjonalny sensor zewnętrzny, histereza,
  encja diagnostyczna, bramka zapisu).
- Diagnostyka akcji **EPS** w awarii (bez zapisów).
- **i18n** nazw encji (51 encji, PL/EN).
- **Blokada zapisu** (`asyncio.Lock`) dla transakcji i usług seterów.
- **MPC pending rerun** po zakończeniu trwającego przebiegu.

### Fixed
- Thread-safety callbacku ponownej próby ogona ceny.
- Puste domyślne selektory encji w formularzu.
- Blokujące I/O instalatora paczek.
- Guardy szablonów balansowania przy brakujących encjach.
- `"plan": null` z EMHASS.
- Migracja kluczy Energy Wallet.
- Wykresy: encja serii z atrybutu, normalizacja historii, etykiety.

## [2026.12.19] - 2026-12-19

### Changed
- **Nazewnictwo EMS.** „Zapis do EMS" → „zapis do falownika" w dashboardzie
  i README PL/EN.

## [2026.12.18] - 2026-12-16

### Added
- **Strategia dashboardu obejmuje cały dashboard mostu.** Strategia
  `emhass-bridge-config` pobiera `dashboard_strategy.json` wygenerowany
  z dashboardu YAML (jednorazowo), więc
  wszystkie widoki są dostępne bez ręcznego kopiowania YAML-a; fallback
  pozostaje w JS.
- **Automatyczna rejestracja zasobu frontendu (A1 + Faza 1).** Integracja
  serwuje własny bundle kart Aurora z `/emhass_hoymiles_bridge_frontend/`
  i synchronizuje go jako zasób Lovelace w trybie storage (jeden wpis,
  duplikaty usuwane przez żywą kolekcję Lovelace), z fallbackiem
  `add_extra_js_url`. HACS instaluje tylko `custom_components`, więc
  wcześniej użytkownik musiał kopiować JS do `www/` i dodawać zasób ręcznie.
- **Obciążenie bez zmiennych odbiorów dla EMHASS.**
  `sensor.emhass_hm_bridge_power_load_no_var_loads` odejmuje od
  `sensor.hoymiles_actual_load_power` moc encji wybranych w opcjach (np.
  ładowarki EV). Jednostki źródłowe są normalizowane do W (W/kW/MW), wynik nie
  schodzi poniżej zera. Wpisujemy go w EMHASS jako
  `sensor_power_load_no_var_loads`, żeby uniknąć podwójnego liczenia odbiorów.
- **Regulacja prądem ładowania EV.** Nowe opcje `ev_current_entity`,
  `ev_phases`, `ev_voltage`, `ev_min_current_a`, `ev_max_current_a`. Most
  przelicza plan W na ampery, zaokrągla w dół, ogranicza do zakresu i wyłącza
  ładowanie, gdy plan nie osiąga mocy minimalnej. Obsługa ładowarek Tuya local
  (m.in. Feyree) i encji `select` jako włącznika. Pomiar mocy ładowarki jest
  osobny od encji zapisu (`ev_power_sensor`).

### Changed
- **ESPHome: `ems_guard.h` instalowany razem z firmwarem.** Remote package
  dostarcza tylko YAML-e, a `ems_guard.yaml` robi `includes: hoymiles/ems_guard.h`
  — instalator kopiuje nagłówek do `/config/esphome/hoymiles/`. Wersja 2026.12.15.
- **Nazwa bundla frontendu: `emhass-bridge-dashboard.js`.** Stary zasób
  Lovelace (`/emhass_hoymiles_bridge_frontend/hoymiles-rce-chart-card.bridge.js`
  oraz `/local/hoymiles-rce-chart-card.bridge.js`) jest automatycznie usuwany
  przy migracji; zbędne kopie w `www/` zostały usunięte.
- **Dystrybucyjny YAML ESPHome z remote packages.** Integracja kopiuje do
  `/config/esphome` tylko `hoymiles-inverter.yaml`; paczki rejestrów ESPHome
  pobiera z GitHuba w wersji pinowanej tagiem `v2026.12.13` (jak upstream
  1.5.x). Samo wgranie firmware pozostaje krokiem ESPHome.
- **README skrócone i uporządkowane.** Opisy plików przeniesione do
  `docs/FILES.md`; instrukcja instalacji obejmuje HACS, paczki, firmware,
  konfigurację i dashboard.
- **Paczki YAML instalowane przez integrację.** Pliki z
  `custom_components/emhass_hoymiles_bridge/packages/` są kopiowane do
  `/config/packages` przy starcie, z manifestem hashy: nadpisywane są tylko
  pliki zarządzane i niezmienione. Brak `packages:` w `configuration.yaml`
  daje Repair; usługa `install_assets` pozwala wymusić `overwrite`.

### Removed
- **Migracja wpisu: klucze Energy Wallet usunięte.** Opcje `price_source`,
  `price_sensor`, `price_sell_sensor` i `price_sell_enabled` są usuwane przy
  starcie (minor_version 2), a dashboard nie odwołuje się już do
  `sensor.energy_wallet_*` (zastąpione encjami cen mostu). Wersja 2026.12.17.
- **Rejestracja dashboardu YAML w `configuration.yaml` usunięta.** Dashboard
  mostu tworzy się ze strategii „EMHASS ↔ Hoymiles"; `dashboard.yaml`
  został usunięty, a strategia korzysta z `dashboard_strategy.json`.
- **Encje tekstowe ustawień EV usunięte.** `text.emhass_hm_bridge_ev_charger_entity`
  i `text.emhass_hm_bridge_ev_power_entity` nie są już rejestrowane; ustawienia EV
  zmienia się w config flow (sekcja EV). Opcje wpisu pozostają bez zmian.
- **Warstwa sterowania konfiguracją Energy Wallet usunięta z mostu.** Ceny
  pochodzą z adaptera Polish Energy Prices, więc encje
  `select/switch/text.emhass_hm_bridge_wallet_<opcja>` oraz usługa
  `emhass_hoymiles_bridge.set_wallet_option` nie są już rejestrowane.
  Sama integracja Energy Wallet i jej dane pozostają nienaruszone.
  Atrybut `source` price guardu pokazuje teraz rzeczywistą encję źródłową.

### Changed
- **Ceny i price guard wyłącznie z adaptera PEP.** Usunięto wybór
  `price_source` oraz pola `price_sensor` i `price_sell_sensor` z formularza.
  Guard czyta syntetyczny forecast PEP i jako cenę sprzedaży używa
  `cena_netto` (RCE × 1,23) z atrybutu `guard_sell_by_start`, niezależnie
  od `sell_price_mode=none`. Usunięto też nieużywane pole
  `price_sell_enabled`. Dane wysyłane do EMHASS pozostają bez zmian.

### Added
- **Zabezpieczenie SOC przed rozładowaniem (bramka `i:soc_below_floor`).**
  Gdy SOC pozostaje poniżej podłogi przez 30 s, most blokuje zapisy, które
  wyłączyłyby ładowanie albo zwiększyły rozładowanie. Dozwolone są tylko
  zapisy zwiększające ładowanie (`grid_charge`) oraz przejście
  `grid_discharge → self_use` zatrzymujące rozładowanie. Bramka zwalnia
  2 pp powyżej podłogi. Chroni też ścieżkę safe-mode przy przekroczeniu
  budżetu (`safe_mode_on_disarm`): zapis `self_use` jest pomijany, jeśli
  wyłączyłby ładowanie. Bramka jest ustawiana już przy starcie integracji:
  pierwszy odczyt SOC poniżej podłogi aktywuje ją natychmiast (bez 30 s),
  więc restart nie daje okna na wyłączenie ręcznego ładowania. Wynik widać
  w `write_blocked` i historii decyzji.

### Changed
- **Moc baterii z planu czyta się ze slotu wybranego po `date`, a ocena
  transakcji ma 8-sekundowe uspokojenie.** EMHASS publikował dwie wersje
  planu w odstępie ~3 s; most zdążył zapisać moc z wersji pośredniej
  (16,5% zamiast 11%). Teraz `hub.plan_input()` wybiera wpis z tablicy
  `battery_scheduled_power` obejmujący bieżący czas, a `applier`
  resetuje timer oceny przy każdej zmianie encji kontraktu (maks. 15 s).
  Ręczne `apply_plan` pozostaje natychmiastowe.
- **Wynik optymalizacji ma jednoznaczny opis publikacji.** Pole `published`
  zostaje jako alias ścisłego potwierdzenia (`published_confirmed`), a obok
  niego pojawiają się `publish_status` (`fresh` / `marker_stale` / `missing` /
  `failed`), `publish_note` z powodem oraz `plan_fresh` z prawdziwego stanu
  planu. Gdy `sensor.optim_status` nie zmienia wartości, `last_updated`
  zamarza — teraz wynik wyjaśnia to zamiast wyglądać jak błąd. Gwarancja
  świeżości treści (oparta na `last_updated`) pozostaje bez zmian.
- **Bezpiecznik G liczy bloki EEPROM, nie transakcje.** `writes_today` /
  `writes_total` rosną po każdym potwierdzonym seterze (moc, próg SOC, tryb),
  a `planned_writes` symuluje bloki w `plan.planned_write_blocks()` — z trybem,
  mocą i progiem SOC. Domyślny budżet dobowy spada z 24 do **20 bloków**, bo
  jedna transakcja „moc + próg + tryb” to 2–3 cykle EEPROM, a nie jeden.
  `engine.fuse_reasons(..., planned=N)` blokuje transakcję, która przekroczyłaby
  budżet, zamiast dopuszczać ją i przekraczać limit po fakcie.
- **Próg SOC (rejestr 4303) jest zatrzaskiwany przy wejściu w epizod**
  (wariant B). Dryf `charge_stop_soc` między publikacjami EMHASS nie wywołuje
  już transakcji; ponowny zapis następuje tylko wtedy, gdy bateria dojdzie do
  zatrzasku, a plan chce więcej o >= 3,0 pp (`STOP_REARM_PP`; podniesione
  z 1,0 pp 27.11, by odfiltrować 1–2 pp dryfu celu między optymalizacjami
  EMHASS co 15 min). Znika churn zapisów co 10–15 min.
- **Przełącznik wysyłki prognozy PV** (`emhass_pv_forecast_enabled`) jest teraz
  encją integracji `switch.emhass_hm_bridge_pv_forecast_enabled` — trzymany w
  opcjach wpisu konfiguracyjnego. Usunięto `input_boolean` z paczki YAML i opcję
  z config flow; pozostaje jeden przełącznik tworzony przez integrację mostu.

### Added
- **Historia decyzji i natywna diagnostyka HA** — `sensor.emhass_hm_bridge_decisions`
  trzyma 10 ostatnich decyzji EMS (z deduplikacją powtórzeń) oraz
  `emhass_summary` z ostatniego przeliczenia (costfun, publish_status,
  plan_fresh, soc_init, horyzont). Platforma `diagnostics` pozwala pobrać
  z UI zredagowany raport z konfiguracją (token EMHASS maskowany), stanem
  zapisów, decyzjami i walidacją kontraktów. `plan_attributes()` nietknięte.
- **Semantyczna walidacja kontraktów i Safety Halt** — nowy moduł `contracts.py`
  sprawdza domenę, jednostki, klasę, zakres i wektory siedmiu pól kontraktu.
  Błąd krytyczny w encji krytycznej wstrzymuje transakcję zapisu
  (`h:contract_invalid`) — także przy ręcznym `apply_plan`. Wyniki są
  widoczne w `sensor.emhass_hm_bridge_contract_validation`. Wzorzec:
  `ha-smart-storage-ems/contracts.py` (AGPL-3.0), własna implementacja.
- **Funkcja celu EMHASS w locie** — `select.emhass_hm_bridge_cost_function`
  z opcjami `keep` (domyślnie — bez wysyłania parametru), `auto`, `cost`,
  `profit` i `self-consumption`. Wybór nie przeładowuje wpisu i jest
  przywracany po restarcie. W trybie `auto` most wybiera `profit` przy
  skoku RCE w najbliższych slotach, `self-consumption` w miesiącach IV–IX,
  a poza tym `cost`. Użyty `costfun` i powód widać w atrybutach selekta
  oraz w wyniku usługi `run_optimization`.
- **Encja `button.emhass_hm_bridge_recalculate_mpc`** — przycisk „Przelicz MPC"
  wywołuje dokładnie ten sam klient EMHASS co usługa `run_optimization`
  (prognoza cen → `naive-mpc-optim` → `publish-data` → odświeżenie planu).
  Działa w tle, nie blokuje websocketu, a wynik ostatniego przeliczenia
  (razem z powodem ewentualnej odmowy przez antyflooding) widać w atrybutach.
- **Sensory pełnodobowej prognozy zużycia domu** —
  `sensor.emhass_hm_bridge_forecast_load_today` i `..._tomorrow` (kWh).
  „Dziś" jest w 100 % prognozą: część doby, która już minęła, odtwarzamy
  z migawki prognozy z 00:00 zapisanej w rejestratorze, a resztę z bieżącego
  atrybutu `forecasts` z `sensor.p_load_forecast`. Licznik energii nie jest
  używany ani jako fallback. „Jutro" to pełne 24 h z bieżącego horyzontu.
  Dodano pole kontraktu `p_load_forecast` (domyślnie `sensor.p_load_forecast`).
- **Encja `sensor.emhass_hm_bridge_last_write_confirmed`** — czas ostatniego
  zapisu, który **dotarł do falownika** (seter potwierdził wartość odczytem
  zwrotnym). Przetrwa restart HA. Dotychczasowy `sensor.emhass_hm_bridge_last_write`
  to kotwica kadencji (start transakcji — przesuwa się także przy próbie
  bez potwierdzenia), więc zmieniono jego nazwę wyświetlaną na „Ostatnia próba
  transakcji”, a encja blokady pokazuje oba czasy (`ostatni_potwierdzony_zapis`,
  `kotwica_kadencji`).
- **Encja `binary_sensor.emhass_hm_bridge_write_blocked`** — mówi wprost, czy
  most **w tej chwili zapisuje** do falownika i **dlaczego nie**. Stan `on` =
  zapis wstrzymany; atrybuty: wynik ostatniej transakcji (`written`,
  `no_write`, `blocked`, `fuse`, `disarmed`), lista powodów (`a:not_armed`,
  `b:contract_stale`, `c:no_change`, `d:…`, `e:cadence`, `g:daily_budget`,
  powody nieudanych seterów), tryb docelowy, zapisane wartości i dane budżetu.
  Do tej pory powody blokady były widoczne tylko w logu (`DEBUG`), więc
  „most nie zapisuje" dało się stwierdzić, ale nie wyjaśnić.
- **Nowy powód diagnostyczny `plan_stale:<n>s`** — status mostu zgłasza teraz,
  że **treść** planu w Home Assistant pochodzi ze starszego przebiegu
  optymalizacji, nawet jeśli sama publikacja jest świeża. Wiek publikacji
  (`contract_age_s`) tego nie widzi: EMHASS zapisuje wynik optymalizacji do
  plików i wrzuca go do HA własną pętlą `continual_publish`, więc publikacja
  potrafi wyprzedzić treść o cały cykl. Most zna moment swojej ostatniej
  optymalizacji, więc porównuje go z najstarszą encją kontraktu — sygnał jest
  niezależny od wieku publikacji. Przekroczenie tolerancji (300 s) ustawia
  plan w stanie `standby` i **blokuje zapisy do EMS** (jak `contract_stale`).
  Po restarcie HA, gdy moment optymalizacji nie jest jeszcze znany, sygnału
  brak — nie raportujemy fałszywej świeżości. Nowy atrybut
  `plan_age_s` encji `sensor.emhass_hm_bridge_status` pokazuje wiek treści.

### Fixed
- **Zatrzask trybu epizodu puścił, gdy plan chce rozładować do domu.** Decyzja
  o zatrzasku opierała się na stanie planu po **wariancie A**, który tłumaczy
  rozładowanie do domu na `self_use`. Stan `self_use` traktowany był jako
  „plan milczy o epizodzie", więc po nocnym ładowaniu most trzymał
  `grid_charge` bez końca: bateria pełna i pusta (27 W), a poranny pobór
  kupowany z sieci (2026-11-13). Decyzja bierze teraz **surowy** znak `P_batt`
  (`plan_p_batt_w`): > 0 → intent rozładowania, < 0 → intent ładowania,
  ≈ 0 → bezczynność. Zatrzask nadal trzyma tryb, dopóki plan prosi o ten sam
  rodzaj epizodu, ale puści, gdy plan chce rozładować (w tym do domu).
- **Most nie przełącza się sam między ładowaniem a `self_use`.** Próg
  wykonalności epizodu (5 pp) oceniał **wejście** do epizodu przy każdej
  ocenie, więc bateria dochodząca do progu SOC wyrzucała most z ładowania,
  a po spadku SOC wracała — tryb skakał `grid_charge` → `self_use` →
  `grid_charge` co kilkanaście minut (6 bloków EEPROM w 35 minut,
  2026-11-12). Teraz tryb epizodu jest **zatrzaskiwany**: trzymany, dopóki plan
  prosi o ten sam rodzaj epizodu. Wyjście z epizodu: plan prosi o inny rodzaj
  (ładowanie ↔ rozładowanie) albo tryb sprzętowy jest zablokowany. Most
  wreszcie wygląda tak jak plan EMHASS.
- **Licznik `esp_writes_total` nie dubluje już sesji po restarcie HA.** Po
  restarcie `esp_writes_accumulated` było przywracane z ostatniego stanu
  sensora (już `accumulated + current`), a `_last_esp_writes` startowało od
  `None`; pierwszy odczyt dodawał bieżący licznik ESP ponownie. Teraz przy
  pierwszym odczycie odejmowany jest bieżący `current`, więc historia się
  zachowuje, a sesja nie jest liczona dwukrotnie.
- **Most nie zapisuje już EEPROM przy każdym przeliczeniu planu.** Przyczyną
  były dwa niezależne mechanizmy: (1) `charge_stop_soc` był traktowany jako
  bieżący cel i zapisywany przy każdej zmianie >= 0,5 pp, a EMHASS przesuwa go
  co 15 min; (2) licznik budżetu rósł raz na transakcję, podczas gdy ESPHome
  widzi każdy seter jako osobny blok 4300–4306. Noc 2026-11-10/11 zużyła 24
  bloki do 04:00 i zakończyła się odrzuceniem 25. zapisu przez ESP. Po zmianie
  próg jest zatrzaskiwany, a liczniki i bezpiecznik G pracują na blokach.
- **Wiek danych z EMHASS liczony jest z właściwego znacznika czasu.** W HA
  2026.10 `last_reported` oznacza moment **publikacji** (HA odświeża go przy
  każdym ponownym zapisie encji, nawet gdy wartość i atrybuty się nie
  zmieniły), a `last_updated` — moment **zmiany** stanu lub atrybutów (dla
  encji o stałej wartości, np. `sensor.optim_status` = „Optimal", zamarza na
  pierwszej publikacji). Liczenie wieku z `last_updated` uznawałoby regularnie
  publikowany plan za stary i blokowało zapisy do EMS bez powodu. Wiek mierzy
  więc publikację, a proweniencję treści opisuje osobny sygnał `plan_stale`.
- **Plan w dashboardzie był o jeden cykl za stary** (i miał nieaktualne ceny).
  Przy włączonym `continual_publish` EMHASS po optymalizacji **zapisuje** encje
  do plików, ale nie wrzuca ich do Home Assistant — robi to dopiero osobna
  pętla `continual_publish`, która w 0.18.6 nie działa wiarygodnie. Dlatego po
  optymalizacji most **sprawdza świeżość kontraktu** (`sensor.optim_status`)
  i gdy plan jest starszy niż przebieg, wymusza `publish-data`. Bez tego
  dashboard pokazywał plan policzony z cen sprzed wielu cykli.
- **Zapis opcji Energy Wallet nie kasuje już parametrów modelu taryfy**
  (cen szczytu/poza szczytem, stawek dystrybucji, marży dynamicznej). Wcześniej
  zmiana dowolnej opcji taryfy zerowała ceny — zakup spadał do samej akcyzy
  (0,0062 zł/kWh). Zmiany cen dokonuje się w options flow integracji
  Energy Wallet (tam katalog podpowiada wartości domyślne).

### Added

- **Widok „EV — ładowanie" w aurorze** — pokazuje plan ładowania z EMHASS-a:
  moc ładowania (`sensor.p_deferrable0`), plan i status mostu, bieżące ceny oraz
  tabelę kolejnych kroków z atrybutu `deferrables_schedule` (48 slotów
  30-min). Zakładane w EMHASS-ie obciążenie oddeferrable: moc znamionowa
  **7400 W** (7,4 kW — EMHASS oczekuje **watów**), budżet **7 h** (52 kWh),
  maks. koszt **całego przebiegu 35 zł** (to nie limit ceny za kWh, tylko budżet
  przebiegu — przy stawce 0,5863 zł/kWh wychodzi ok. 30 zł, więc EV ładuje
  wyłącznie w najtańszej strefie doby; gdy strefa się kurczy, limit blokuje
  ładowanie). Okno godzinowe **nie istnieje** w EMHASS-ie dla obciążeń
  oddeferrable — dostaje budżet energii i limit kosztu, a kroki wybiera sam.
- **Sterowanie ładowaniem według planu EMHASS — encjami integracji** (bez
  plików YAML, więc trafia razem z integracją przez HACS):
  - `switch.emhass_hm_bridge_ev_auto` — przełącznik: most steruje ładowarką
    według planu EMHASS (domyślnie wyłączony),
  - `text.emhass_hm_bridge_ev_charger_entity` — identyfikator encji włączającej
    ładowarkę,
  - `text.emhass_hm_bridge_ev_power_entity` — identyfikator encji z aktualną
    mocą ładowarki,
  - `sensor.emhass_hm_bridge_ev_power` — zmierzona moc ładowarki (jednostka
    jak w encji źródłowej),
  - sekcja *EV* w config flow (te same ustawienia poza dashboardem),
  - tick mostu (60 s) włącza wskazaną encję, gdy plan przewiduje ładowanie,
    i wyłącza ją przy postoju; przy wyłączonym przełączniku most nie dotyka
    ładowarki, a nieistniejąca encja jest pomijana.
  Ustawienia żyją w opcjach wpisu integracji; **zmiana samych ustawień EV nie
  przeładowuje mostu** (kontraktu ani warstwy cen nie dotykają), więc pole
  tekstowe nie znika w trakcie pisania.
  Poprzednia wersja (paczka `packages/emhass_hm_bridge_ev.yaml` z helperami
  `input_text`/`input_boolean` i automatyzacją) została **usunięta** —
  ustawienia mieszkają teraz w integracji, a automatyzację zastąpił tick
  mostu.
- **Sterowanie konfiguracją integracji Energy Wallet** — most odczytuje i zapisuje
  jej opcje (sprzedawca, grupa taryfowa, DSO, fazy, moc przyłączeniowa, tryb
  sprzedaży, ceny taryfy, encje licznika):
  - encje `select/switch/text.emhass_hm_bridge_wallet_<opcja>` — **9 opcji z
    pierwszego kroku flow** (*Liczniki i taryfa*: encje licznika, sprzedawca,
    grupa taryfowa, DSO, liczba faz, moc przyłączeniowa, tryb rozliczenia,
    cena dynamiczna). Parametry modelu taryfy z drugiego kroku (ceny szczytu,
    akcyza, VAT, godziny poza szczytem) celowo **nie** mają encji — są rzadko
    zmieniane, a pełna lista zaśmiecałaby rejestr; zapisuje je usługa.
  - usługa `emhass_hoymiles_bridge.set_wallet_option` (`option`, `value`),
  - dashboard „Konfiguracja Energy Wallet" z kontrolkami wszystkich opcji.
  Wartości odczytujemy z wpisu konfiguracji integracji Energy Wallet
  (`data` + `options`), a zapisujemy **wprost do wpisu**
  (`async_update_entry`), **nie przez jej options flow**. Powód: jej flow
  buduje schemat, ładując katalog taryf z dysku (`tariff.py: load_catalog`)
  w pętli zdarzeń — HA 2026.10 odrzuca blokujący I/O wyjątkiem, więc zapis
  przez flow był losowo nieudany, a otwarcie flowu potrafiło wywrócić setup
  integracji mostu. Dozwolone wartości list trzymamy w `const.py`
  (`EW_SELECT_OPTIONS` — katalog taryf zmienia się raz w roku). Zmiana
  opcji taryfy unieważnia parametry cen poprzedniej taryfy — tak samo, jak
  robi to flow Energy Wallet.
  Funkcja opcjonalna: brak integracji Energy Wallet nie jest błędem.
  Moduły: `wallet_options.py` (czysta logika, testy offline) i
  `wallet_config.py` (odczyt/zapis wpisu); testy w
  `tests/test_wallet_options_logic.py` (48 asercji).
- **Encja `sensor.emhass_hm_bridge_plan_timeline`** — trajektoria planu EMHASS
  (kolejne kroki 30-min z kontraktu `p_batt_forecast`) w formacie kanonicznym
  aurora 1.5.8: `starts_at`, `ends_at`, `selected_action`, `selected_policy`,
  `power_w`, `soc`. Stan `current` (kontrakt świeży) albo `stale`.
  Mapowanie trybu planu na akcję aurory: `grid_discharge` → `rce_export`/`rce`
  (sprzedaż po cenie RCE), `grid_charge` → `tariff_battery_charge`/`tariff`
  (ładowanie z sieci w oknie niskiej ceny), `self_use` → `none`/`none`.
  Dzięki temu karta „Przegląd" pokazuje **następne 3 bloki planu** zamiast
  „Plan chwilowo niedostępny". Logika czysta w `plan.py` (`plan_timeline`),
  testy offline w `tests/test_plan_logic.py` (sekcja J).
- **Dashboard „EMHASS ↔ Hoymiles"** — port interfejsu *aurora* z projektu
  `hoymiles-hit-g3-ems` 1.5.8 (MIT) na świat mostu. 17 widoków, 419 referencji
  encji, **0 nierozwiązanych**:
  - `dashboard.yaml` — konfiguracja dashboardu (YAML, `lovelace.dashboards`),
  - `www/hoymiles-rce-chart-card.bridge.js` — moduł JS z kartami aurora (13 elementów),
    z łatami nazw encji, domyślnych wartości kart i nawigacji,
  - `tools/aurora/port_aurora.py`, `tools/aurora/patch_js.py` — powtarzalny port.
- Przeporządkowanie dashboardu: wycięte widoki silników 1.5.8 (RCE / taryfa /
  RCEm / supervisor / zyski), w ich miejsce **„Plan EMHASS"** (plan, status,
  własność zapisu, balansowanie) i **„Ceny RCE"** (wykres cen z recordera +
  stan warstwy cen).
- Karty aurora **nie mają powierzchni do zapisu** — tryb EMS pokazuje
  zweryfikowany readback mostu (`sensor.hoymiles_ems_hardware_mode`), a zapis
  z UI jest zablokowany (`_legacyModeWriteAllowed()` wymaga supervisora 1.5.8).
- Łatki modułu aurora pod semantykę mostu: nawigacja → nasze widoki, tryb
  (`active`/`on`) i brak flag polityk (w architekturze jednego planisty
  decyzję o aktywności podejmuje uzbrojenie mostu).

The YAML package is now a **Home Assistant integration**; the YAML files became
the frozen specification the integration was built from.

### Integration (`custom_components/emhass_hoymiles_bridge/`)

- Python implementation of the whole bridge: plan (`plan.py`), transaction gates
  (`engine.py`, `applier.py`), read-back-verified setters (`setters.py`,
  `write.py`), hub/runtime state and raw-entity resolution (`hub.py`).
- Entities: `sensor.emhass_hm_bridge_plan`, `_status`, `_last_write`,
  `_writes_today`, `_price_status`, `switch.emhass_hm_bridge_armed`,
  `switch.emhass_hm_bridge_auto_arm`,
  `binary_sensor.emhass_hm_bridge_write_active`, plus the four legacy-named
  rails (`sensor.hoymiles_actual_load_power`, `sensor.hoymiles_ems_hardware_mode`,
  `sensor.hoymiles_ems_control_owner`,
  `binary_sensor.hoymiles_ems_control_conflict`).
- Config flow: *Contract*, *Hardware* (ESPHome device picker; raw entity names
  resolved from the entity registry) and *Pricing & EMHASS*.
- Price layer: runtime `load_cost_forecast` / `prod_price_forecast` payload for
  EMHASS, typical-day profile fill for the uncovered horizon tail, and an
  optional LEAR-lite forecast for the next day (PSE RCE prices + Open-Meteo
  irradiance). No credentials, no hard-coded entities, no hard-coded tariffs.
- PV forecast source is user-selectable; a missing or invalid source switches
  the PV forecast off instead of failing.

### Fixed

- **Przełącznik „Cena dynamiczna" (i zapis dowolnej opcji) nie działał.** Dwie
  przyczyny:
  1. `vol.Marker.default` przy braku wartości zwraca wewnętrzny sentinel
     voluptuous (funkcję), a nie `vol.UNDEFINED` — sentinel trafiał do danych
     wysyłanych do flow, a walidacja odrzucała go („expected float"). Teraz
     domyślna wartość jest normalizowana (`normalize_default`) i wszystko
     poza skalarami traktowane jest jako brak wartości.
  2. `options.async_init` **wznowił flow** pozostawiony otwarty (np. z
     niezakończonego okna konfiguracji), a wznowiony flow miał już zatwierdzony
     krok `init` — jego schemat kroku cen dotyczył tamtych wartości. Teraz
     przed każdym wejściem w flow przerywamy wisiały flow i otwieramy nowy
     (`async_fresh_options_flow`).
- Unloading the integration no longer logs `Unable to remove unknown job
  listener` in the Home Assistant log. The one-time `homeassistant_start`
  listener is kept in a dedicated `_start_unsub` and dropped from the
  unsubscriber list as soon as the event fires — HA removes that listener
  itself, so calling its remover afterwards raised. `async_unload` also
  survives a remover that raises `HomeAssistantError`.
  Covered by the new `tests/test_hub_listener_logic.py`.

### Removed

- `number.emhass_hm_bridge_battery_capacity_kwh` — encja pojemności magazynu.
  Żaden moduł integracji jej nie czytał: podłoga SOC (`_soc_floor_percent`)
  operuje na procentach, a nie na kWh, więc pojemność nie miała żadnego
  wpływu na plan, zapis ani balansowanie. Wartość w recoderze pozostaje jako
  historia. **Wymaga restartu Home Assistant** — encja zniknie z UI, a wpis w
  rejestrze encji trzeba usunąć ręcznie.

### Repository layout

- `packages/` now contains **all three** YAML packages that Home Assistant
  loads (`packages: !include_dir_named packages`):
  - `emhass_hm_bridge_setters.yaml` — eight read-back-verified scripts
    `script.emhass_hm_bridge_set_*`; the balancing cycle calls them 19×,
  - `emhass_hm_bridge_balancing.yaml` — battery-balancing v1.1,
  - `emhass_publish.yaml` — EMHASS plan publication and the price layer.
  Previously only the last one was in the repository; the other two lived
  only under `reference/`, although they are live packages, not a spec.
- `reference/` keeps only the two historical specification files
  (`_sensors`, `_emhass`); `reference/README.md` documents what is spec and
  what is implementation, and lists the two parallel write paths (Python
  domain services for the bridge, YAML scripts for the balancing cycle).
- `esphome/` — the inverter node firmware (`hoymiles-inverter.yaml` plus the
  `hoymiles/` package, including `ems_guard.h`); it was previously described as
  living outside the repository. Secrets stay in `secrets.yaml`.
- `docs/ARCHITECTURE.md` — rewritten for the Python implementation (gate codes
  `a:`–`e:`, write path, price layer, ownership).

## [0.1.0] — 2026-10-18

Initial release.

- `packages/emhass_hm_bridge_setters.yaml` — eight read-back-verified setter
  scripts; the single write path to the inverter's raw entities.
- `packages/emhass_hm_bridge_sensors.yaml` — bridge state buses (hardware mode,
  actual load, write owner, conflict), battery capacity and hard SOC floor
  inputs, write-active flag.
- `packages/emhass_hm_bridge_emhass.yaml` — EMHASS adapter: plan sensor,
  single write script with gates A–E, arming (default OFF, forced OFF at HA
  start), G-fuse reset, write-flag cleanup.
- Optional auto re-arm after HA start: switch
  `input_boolean.emhass_hm_bridge_auto_arm` (default OFF) plus safety
  conditions (no write conflict, hardware mode not `off_grid`).
- `packages/emhass_hm_bridge_balancing.yaml` — battery-balancing v1.1 ported
  from upstream 1.5.8 (MIT): cycle scripts and automations, notification
  pipeline with outbox and dispatcher, bridge write-ownership gate.
- Safety model: only verified setters write, `off_grid` is never set, single
  writer at a time, Level A (read-only) is the default.
