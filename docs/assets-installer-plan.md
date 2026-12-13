# Plan: instalator zasobów i strategia dashboardu (parytet 1.5.x)

Cel: po instalacji integracji przez HACS użytkownik nie kopiuje ręcznie
`dashboard.yaml`, `packages/*.yaml` ani JS. Wzorzec pochodzi z upstreamu
`hoymiles-hit-g3-ems` 1.5.7/1.5.8 (`custom_components/hoymiles_hit_modbus/assets.py`),
który instaluje pliki do `/config`, rejestruje zasób Lovelace i migruje
dashboardy na strategię.

## 1. Stan obecny

- **A1 (zrobione):** integracja serwuje własny bundle JS z
  `/emhass_hoymiles_bridge_frontend/` i rejestruje go przez `add_extra_js_url`.
- **Ręczne:** `dashboard.yaml` + wpis `lovelace:` w `configuration.yaml`,
  paczki `packages/*.yaml`.
- **Brak:** strategii dashboardu, instalatora plików, Repairów.

## 2. Zasady (inwarianty)

1. Integracja **nie edytuje** `.storage/lovelace.*` bezpośrednio; używa
   obiektu Lovelace (`hass.data[LOVELACE_DATA].resources`) albo API.
2. Instalator nadpisuje **tylko pliki, które sam utworzył** i których
   użytkownik nie zmodyfikował (hash manifest).
3. Każdy zapis pliku jest atomowy; brak nadpisania bez `overwrite`.
4. Brak `packages:` w `configuration.yaml` → **Repair**, nie wyjątek.
5. Strategia nigdy nie usuwa dashboardów użytkownika; migruje tylko te
   rozpoznane po markerach.
6. Wszystko działa też bez EMHASS (poziom A), ale z ograniczonym planem.

## 3. Fazy

### Faza 0 — spec i inwentaryzacja (bez kodu runtime)

- Odczytać `assets.py`, `hoymiles-dashboard-strategy.js` i manifest zasobów z 1.5.8.
- Spisać: listę plików, schemat hash manifestu, markery dashboardu,
  zachowanie przy konflikcie i Repair.
- Wynik: sekcja „parytet" w tym dokumencie.
- Akceptacja: spec pokrywa wszystkie zachowania upstreamu.

### Faza 1 — synchronizacja zasobu Lovelace ✅ (2026-12-13)

- `resources.py` + `resource_logic.py`: jeden wpis naszego modułu w kolekcji
  Lovelace (storage), aktualizacja adresu/typu i usuwanie duplikatów przez
  publiczne API; fallback do A1 (`add_extra_js_url`), gdy tryb nie-storage.
- 8 asercji offline (`tests/test_resource_logic.py`).
- Usuwać tylko zasób zarządzany przez most (znany URL), nigdy obcy.
- Testy: fake `lovelace_data` (tryb storage / yaml / brak), brak duplikatu.
- Akceptacja: po restarcie zasób jest w UI Raz i pochodzi z integracji.

### Faza 2 — strategia dashboardu: proof of concept

- Nowa klasa strategii w bundlu (`hoymiles-aurora-strategy`), rejestracja
  przez `window.customStrategies`.
- Generuje **jeden** widok („Konfiguracja") z encji mostu.
- Użytkownik tworzy dashboard w UI i wybiera strategię.
- Akceptacja: dashboard bez YAML-a pokazuje sekcje konfiguracji; brak ręcznego
  `dashboard.yaml` dla tego widoku.

### Faza 3 — pełne pokrycie strategii ✅ (2026-12-13, wariant JSON)

- Zamiast ręcznego przepisywania 18 widoków: `dashboard_strategy.json`
  generowany z `dashboard.yaml` przez `yq`
  (`tools/aurora/build_strategy_json.sh`), strategia go pobiera, a gdy plik
  jest niedostępny — wraca do widoków zbudowanych w JS (Przegląd, Plan,
  Ceny, EV, Konfiguracja).
- JSON jest serwowany z tego samego katalogu co bundle
  (`frontend/dashboard_strategy.json`), więc działa też przy ręcznym
  zasobie `/local/` (kopia w `www/`).
- Akceptacja: strategia zwraca pełny dashboard (18 widoków), parytet z
  `dashboard.yaml`; ręczny YAML pozostaje jako fallback.

### Faza 4 — instalator paczek i legacy dashboardu ✅ (2026-12-13, paczki + ESPHome)

- `assets.py` w moście: kopiuje `packages/*.yaml` i (opcjonalnie)
  `dashboard.yaml` do `/config`, tylko własne pliki, atomowo.
- Hash manifest w `.storage/emhass_hoymiles_bridge.assets` (przez `Store`).
- `overwrite`/`install_assets` jako usługa; Repair gdy brak `packages:`
  w `configuration.yaml` lub plik został zmodyfikowany.
- Akceptacja: czysta instalacja → po HACS i restarcie pliki są, Repair
  pojawia się tylko przy braku `packages:`; ręczne zmiany nie są nadpisywane.

### Faza 5 — migracja i sprzątanie ✅ (2026-12-13)

- Usunięta rejestracja legacy dashboardu YAML z `configuration.yaml`
  oraz sam `dashboard.yaml`; strategia korzysta wyłącznie z
  `frontend/dashboard_strategy.json`.

- Jednorazowa migracja zarządzanych dashboardów YAML → strategia (markery).
- Usunięcie starych wpisów z dashboardu/zasobu, które teraz obsługuje strategia.
- Aktualizacja README/CHANGELOG; usunięcie nieużywanych plików.

### Faza 6 — weryfikacja i release

- Testy offline nowych helperów (manifest, decyzja nadpisz/nie, markery).
- Test ręczny: świeża instalacja HA (bez Twoich encji) + HACS.
- Release z wersją daty i wpisem w CHANGELOG.

## 4. Testy

- Czyste funkcje: `should_manage_file(existing_hash, managed_hash, source_hash)`,
  `is_managed_dashboard(serialized)`, `resource_present(resources, url)`.
- Fake Lovelace: storage vs YAML vs brak.
- Scenariusze konfliktu: plik użytkownika, plik stary zarządzany, brak pliku.
- Test braku restartu: instalator nie restartuje HA.

## 5. Ryzyka

- **Prawo zapisu do `/config`** z procesu integracji (upstream to robi; u nas
  trzeba potwierdzić na HA 2026.12).
- **Migracja dashboardów**: fałszywy marker może ruszyć dashboard użytkownika
  → markery muszą być specyficzne, a migracja opt-in.
- **Duży bundle JS** (1,5 MB) w `custom_components` — akceptowalne, ale
  warto rozważyć `zip_release`.
- **Podwójne ładowanie JS** (A1 + zasób Lovelace) → guard w bundlu już jest,
  ale docelowo jedno źródło.

## 6. Decyzje otwarte

- Czy strategia ma obejmować **wszystkie** widoki, czy tylko kluczowe?
- Czy instalator paczek domyślnie działa przy setupie, czy tylko przez usługę?
- ~~Czy zostawiamy `dashboard.yaml` jako legacy na zawsze, czy usuwamy po migracji?~~
  Rozstrzygnięte 2026-12-13: usunięty, strategia korzysta z JSON-a.
- Czy manifest zasobów trzymać w `Store`, czy w pliku obok instalowanych paczek?
