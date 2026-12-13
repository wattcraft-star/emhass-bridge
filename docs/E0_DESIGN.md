# E0 — Projekt integracji `emhass_hoymiles_bridge` (bridge jako custom component)

**Status:** zaakceptowany 2026-10-18; decyzje 1–7 zatwierdzone (sekcja 8). Dokument wykonawczy dla etapów E1–E7.
**Zmiany w działającym HA w ramach E0:** brak (wyłącznie dokumentacja).

## 1. Cel i zakres

Przenieść 1:1 zachowanie mostu z 4 pakietów YAML do integracji
`custom_components/emhass_hoymiles_bridge`, instalowanej docelowo przez HACS,
bez zmiany filozofii:

- **EMHASS = jedyny mózg** — most nie planuje; tłumaczy plan EMHASS na zweryfikowane zapisy,
- **jedna ścieżka zapisu** — setery: zapis → odczyt zwrotny → potwierdzenie kompletu 430x,
- **nigdy `off_grid`** z automatyki mostu,
- **Level A domyślnie** — uzbrojenie zawsze OFF po starcie HA.

**Poza zakresem v0.1:** firmware ESPHome (egzemplarz H użytkownika), optymalizacja
(EMHASS), stare funkcje wycofywanej paczki (RCE / RCEm / taryfa / harmonogramy —
zastąpione kontraktem wg nagłówka pliku 2: „Stary arbiter (RCE/Taryfa/RCEm/cykle
ręczne) zastąpiony kontraktem”), wydanie HACS (E7), dashboardy.

Źródło prawdy (zamrożone pliki YAML, katalog `reference/`):

| plik | linie | sha256 (12) | rola |
|---|---|---|---|
| `emhass_hm_bridge_setters.yaml` | 1597 | `e26445b23bb9` | 8 seterów + weryfikator (E3) |
| `emhass_hm_bridge_sensors.yaml` | 215 | `1a3ea8e56836` | szyny mostu (E2) |
| `emhass_hm_bridge_emhass.yaml` | 708 | `8ea65ee2a58c` | adapter + transakcja (E2/E4) |
| `emhass_hm_bridge_balancing.yaml` | 7294 | `bbc752452a42` | balansowanie v1.1 (E5) |

Razem 9814 linii, **92 identyfikatory**: 30 script · 16 automation · 14 sensor ·
7 input_text · 7 input_number · 6 input_boolean · 6 binary_sensor · 2 timer ·
2 input_datetime · 1 input_select · 1 counter.

## 2. Architektura integracji

- **Jeden config entry = jedno urządzenie** „EMHASS Hoymiles Bridge”; wszystkie
  encje zgrupowane pod nim.
- **Zero YAML** — cała logika w Pythonie; jedyne zależności zewnętrzne: encje
  kontraktu EMHASS oraz raw encje firmware (adresowane po `entity_id`, nie po
  `device_id` — odporne na przebudowy rejestru ESPHome).
- **Runtime event-driven:** nasłuchy `state_changed` na 4 encjach kontraktu +
  tick 60 s + zdarzenia uzbrojenia/balansowania; transakcja serializowana
  (odpowiednik `mode: single`, preemption pojedynczego setera jak `mode: restart`).
- **Cykl życia:** start HA → `armed` OFF, `write_active` wyzerowany; zadanie
  +30 s przywraca uzbrojenie tylko przy `auto_arm` ON i spełnionych warunkach
  (brak konfliktu, tryb ≠ off_grid) — bez ponawiania. Reload/restart ESP nie
  rozbraja (parytet z YAML).
- **Transakcja zapisu (parytet file 3):** plan → epizod wykonalny (próg ≥ 5,0 pp
  od SOC, inaczej `self_use`) → bramki **A–E** → `write_active` ON + znacznik
  czasu → **parametry przed trybem** (moc ≥ 0,1 pp, próg ≥ 0,5 pp) →
  potwierdzenie odczytów → tryb (tylko po potwierdzonych parametrach) →
  licznik dobowy (tylko po zapisie potwierdzonym) → `write_active` OFF
  (zawsze, także po błędzie). Stery wewnątrz transakcji omijają wyłącznie
  bramki blokujące samą transakcję (`a:write_active`, `e:cadence`) — kontekst
  `internal_write`; wywołanie ręczne sprawdza pełny zestaw bramek.
- **Seter (parytet file 1):** preflight kompletnego snapshotu 430x (supported >
  0,5; generacje ≤ 180 s; wszystkie odczyty liczbowe) → zapis (select/number) →
  czekanie ≤ 60 s na *nowszą* generację + pełna zgodność krotki (mode dokładnie,
  SOC ±0,5, moce ±0,05; obsługa przejścia przez 16 000 000) → brak potwierdzenia =
  błąd. Ponowne sprawdzenie off_grid w ostatnim momencie; nowsze polecenie
  przerywa oczekiwanie.
- **Status:** `sensor.emhass_hm_bridge_status` (`ready` / `degraded:powody`) —
  diagnostyczny (decyzja nr 4).

## 3. Mapowanie YAML → integracja

### 3a. Encje (file 2 + file 3)

| teraz (YAML) | w integracji | uwagi |
|---|---|---|
| `input_boolean.emhass_hm_bridge_armed` | `switch.emhass_hm_bridge_armed` | start HA: zawsze OFF |
| `input_boolean.emhass_hm_bridge_auto_arm` | `switch.emhass_hm_bridge_auto_arm` | przywracany; zadanie +30 s |
| `input_boolean.emhass_hm_bridge_write_active` | `binary_sensor.emhass_hm_bridge_write_active` (read-only) + stan wewnętrzny | sprzątany zawsze (start + finally + watchdog 10 s) |
| `input_number.…_soc_floor_percent` | `number.emhass_hm_bridge_soc_floor_percent` | 5–50 / 1 / 20 % |
| `input_datetime.…_last_write` | `sensor.emhass_hm_bridge_last_write` (timestamp) | przywracany |
| `counter.…_writes_today` | `sensor.emhass_hm_bridge_writes_today` | przywracany; reset 00:05 |
| `sensor.emhass_hm_bridge_plan` | `sensor.emhass_hm_bridge_plan` | **identyczne atrybuty**: detail, emhass_fresh, emhass_age_s, power_percent, charge_stop_soc, discharge_stop_soc, soc_now, p_batt_w, p_grid_w |
| `sensor.hoymiles_ems_hardware_mode` | `sensor.hoymiles_ems_hardware_mode` | **id bez zmian**; availability z readbacków |
| `sensor.hoymiles_actual_load_power` | `sensor.hoymiles_actual_load_power` | **id bez zmian** (legacy) |
| `sensor.hoymiles_ems_control_owner` | `sensor.hoymiles_ems_control_owner` | **id bez zmian**; atrybut `owner_code` |
| `binary_sensor.hoymiles_ems_control_conflict` | `binary_sensor.hoymiles_ems_control_conflict` | **id bez zmian** |
| `sensor.hoymiles_parallel_aggregate_physical_response` | `sensor.hoymiles_parallel_aggregate_physical_response` | **id bez zmian**; karmiony zdarzeniem (nazwa zdarzenia i schemat pól bez zmian) |

### 3b. Automatyzacje/skrypty (file 3) → zadania wewnętrzne

| YAML | w integracji |
|---|---|
| automation `emhass_hm_bridge_evaluate` | listenery: 4× kontrakt + tick 60 s + armed/balancing; plan liczony zawsze, transakcja tylko przy armed (parytet) |
| `emhass_hm_bridge_g_fuse_reset` | zadanie cron 00:05 (reset budżetu + dismiss powiadomienia) |
| `emhass_hm_bridge_start_disarm` | hook startu HA |
| `emhass_hm_bridge_auto_arm` | zadanie startu HA +30 s |
| `emhass_hm_bridge_write_flag_cleanup` | watchdog (10 s) + sprzątanie przy starcie — w kodzie, bez encji |
| script `emhass_hm_bridge_apply_plan` | rdzeń transakcji + usługa `apply_plan` |

### 3c. Usługi (domena `emhass_hoymiles_bridge`) — setery 1:1 z file 1

| usługa | pola (selektor z YAML) |
|---|---|
| `set_ems_mode` | `option`: self_use / off_grid / grid_charge / grid_discharge |
| `set_ems_maximum_charge_power` | `value` 0–100 / 0,1 |
| `set_ems_force_charge_soc` | `value` 0–100 / 1 |
| `set_ems_maximum_discharge_power` | `value` 0–100 / 0,1 |
| `set_ems_force_discharge_soc` | `value` 0–100 / 1 |
| `set_battery_max_charge_power` | `value` 0–100 / 0,1 |
| `set_gcf_export_limit` | `value` −10–200 / 0,1 |
| `verify_parallel_aggregate_discharge_response` | 11 pól jak w YAML (transaction_id, transaction_started_epoch, baseline_generation, latched_esp_uptime_seconds, owner, latched_machine_type, latched_inverter_count, topology_known, requires_parallel_proof, expected_power_kw, authoritative_expected_power) |
| `apply_plan` | — (ręczne wywołanie transakcji) |
| `start_balancing` / `stop_balancing` / `abort_balancing` | — (abort: potwierdzenie zakresu w E5) |

**Kontrakt odpowiedzi:** setery zwracają słownik
`{result: verified|timeout|guarded|unsupported, reason, requested, readback, generation_before/after, transaction_id}`;
przy niepowodzeniu `HomeAssistantError` z kodem powodu (w YAML było ciche
`continue_on_error`). Uwaga: `off_grid` pozostaje **dozwolony wyłącznie manualnie**
w usłudze (parytet setera); automatyka mostu nigdy go nie wysyła.

### 3d. Balansowanie (file 4) → pakiet `balancing/` (E5; skrót — pełna mapa w E5)

- **Wejścia:** `balancing_enabled` → `switch.hoymiles_battery_balancing_enabled`,
  `balancing_active` → `binary_sensor` (id bez zmian), `push_notifications_enabled`
  → `switch`, `rated_power` → `select.hoymiles_rce_inverter_rated_power`
  (10 kW domyślnie), `interval_days` / `hold_hours` → `number` (1–180 / 0,5–12;
  domyślnie 30 d / 2 h), rekordy `saved_*` / `cycle_sequence` → diagnostyka
  wewnętrzna, `last_completed` → `sensor` (id bez zmian), `phase` / `lifecycle` /
  `timing` / `abort_request` / `notification_outbox` / `morning_notification_date`
  → stan wewnętrzny (Store), `notify_target` → `text.hoymiles_ems_push_notify_target`,
  2× timer → asyncio.
- **Sensory z id bez zmian:** `…_status`, `…_next_run`, `…_slow_charge_power`,
  `…_bms_safe_charge_power`, `…_due`, `…_control_data_ready`,
  `hoymiles_ems_execution_ready`.
- **21 skryptów → metody wewnętrzne + 3 usługi**; **11 automatyzacji →
  listenery** (m.in. 8× hard-stop capture na ryzyka napięciowe/off_grid);
  powiadomienia: outbox + dyspozytor na `notify.send_message` (te same retry/leases).
- Balansowanie nadal używa seterów (mode / max charge / force charge soc) i
  bramek mostu — bez zmian.

## 4. Konfiguracja (config flow + options)

- **Config flow:** jeden wpis; formularz startowy = sekcja **Kontrakt**
  (5 encji, wartości domyślne = most referencyjny):
  `sensor.p_batt_forecast`, `sensor.soc_batt_forecast`, `sensor.p_grid_forecast`,
  `sensor.optim_status`, `sensor.hoymiles_inverter_battery_soc_bms`.
- **Options (reload bez restartu HA):**
  - *Kontrakt* — 5 encji (wymienne bez restartu),
  - *Sprzęt* — `firmware_prefix` (domyślnie `hoymiles_inverter`) + katalog ról
    raw (mode select, 6× number, ~20 readbacków) z nadpisaniami per rola,
  - *Strojenie (zaawansowane)* — świeżość 1200 s, wiek preflight 180 s,
    deadbandy 5 pp / 1 pp, kadencja 300 s, budżet 24/dobę, P_ref 10 000 W,
    fallbacki progów (charge → 100 %, discharge → floor),
  - *Balansowanie* — interval / hold / rated power / notify target.

## 5. Analiza kolizji i przejście (cutover)

**Kolizje policzone z plików: 28 wspólnych identyfikatorów** (wcześniejsze ~23
było szacunkiem) między mostem a obecną paczką
`packages/hoymiles_ems_scheduler.yaml` (13 390 linii):

| # | wspólne id | w integracji |
|---|---|---|
| 1 | automation `hoymiles_battery_balancing_control` | zadanie wewnętrzne |
| 2–5 | binary_sensor: `…_control_data_ready`, `…_due`, `ems_control_conflict`, `ems_execution_ready` | **id bez zmian** |
| 6–8 | input_boolean: `…_balancing_active`, `…_balancing_enabled`, `ems_push_notifications_enabled` | → `binary_sensor` (active) / `switch` ×2 |
| 9 | input_datetime `…_balancing_last_completed` | → `sensor` (timestamp) |
| 10–13 | input_number: `interval_days`, `hold_hours`, `saved_charge_power`, `saved_force_charge_soc` | → `number` ×2, wewn./diag ×2 |
| 14 | input_select `hoymiles_rce_inverter_rated_power` | → `select` (id + 10 kW zachowane) |
| 15–16 | input_text: `…_balancing_phase`, `ems_push_notify_target` | wewn. / → `text` |
| 17–18 | script `hoymiles_start/stop_battery_balancing` | → usługi |
| 19–26 | sensor: `actual_load_power`, `…_balancing_bms_safe_charge_power`, `…_next_run`, `…_slow_charge_power`, `…_status`, `ems_control_owner`, `ems_hardware_mode`, `parallel_aggregate_physical_response` | **id bez zmian** |
| 27–28 | timer: `…_balancing_hold`, `…_balancing_watchdog` | timery asyncio (bez encji) |

**Polityka ID:** sensory/binary_sensor zachowują dokładne id (12 szt.); helpery
zmieniają domenę (input_boolean → switch itd.) z zachowanym `object_id`; encje
`emhass_hm_bridge_*` bez zmian. Konsekwencja: ewentualne referencje do helperów
(dashboards / automatyzacje użytkownika) wymagają podmiany — w YAML-ach poza
starą paczką **nie znaleziono żadnych konsumentów** (skan całego configu).

**Orphanty rejestru:** po usunięciu starej paczki wpisy rejestru encji template
(z unique_id) mogą zostać; jeśli zablokują przejęcie któregoś z 12 id — **nic nie
czyszczono samodzielnie**; lista trafia do decyzji użytkownika. 260 martwych encji
hoymiles — nietykane, także tutaj.

**E6 dzielone na dwa mikro-kroki:**

- **E6a — „smoke na sucho" (decyzja: po E4):** usunięcie starej paczki (kopia
  `.bak-20261016` + upstream = rollback) + instalacja integracji (kopiowanie do
  `custom_components/`; HACS dopiero E7) + restart + **Level A** (bez sprzętu:
  encje firmware niedostępne, plan w STANDBY, zero zapisów — licznik 0). Pierwszy
  prawdziwy test ładowania integracji w HA.
- **E6b — przy sprzęcie:** H wgrane (użytkownik, USB) + falowniki dodane +
  EMHASS (F1: potwierdzenie nazw raw, znak/skala `p_batt`, P_ref, kształt
  atrybutów horyzontu, wybór `soc_now`) → tydzień Level A na żywych danych →
  **F5: uzbrojenie**.
- Rollback E6a: przywrócić plik paczki + usunąć katalog integracji + restart.

## 6. Strategia testów

1. **Offline (pytest, venv `/data/venvs/emhass-bridge`):** rdzeń jako czyste
   funkcje + harness `FakeHass` (states/events/services). Wektory złote m.in.:
   granice świeżości (1200 s / −5 s), skan trajektorii (progi stopu
   charge/discharge, fallbacki, clampy 10–100 / floor–99), mapowanie znaku
   `p_batt`, deadbandy, każda bramka A–E osobno, budżet G, rollover generacji
   16 M, timeout/preemption setera, pełny tuple-match 430x, błędy topologii w
   weryfikatorze, przejścia maszyny balansowania (snapshot → hold → restore →
   complete, recovery, abort).
2. **Statyczne:** `py_compile` wszystkich plików, walidacja `manifest.json` /
   `hacs.json`, przegląd importów HA-only (pełny import testuje dopiero
   ładowanie w HA — E6a).
3. **Live:** E6a (ładowanie, graf encji, STANDBY z powodami, brak jakichkolwiek
   zapisów), E6b (Level A na danych; metryki: powody planu zgodne z
   oczekiwaniem, licznik zapisów 0, brak wpisów błędów w logu), F (pojedyncza,
   nadzorowana transakcja na sprzęcie → równość odczytów + bump generacji →
   tydzień A → F5).

## 7. Kryteria akceptacji etapów

- **E0** — ten dokument zaakceptowany; zero zmian w live config.
- **E1** — szkielet repo: `custom_components/emhass_hoymiles_bridge/`
  (manifest `version 0.1.0`, min HA 2026.10 wg `hacs.json`), config flow +
  options z sekcją Kontrakt (reszta sekcji w E2+), `strings.json` +
  `translations/pl.json`; `packages/` → `reference/`; kontrole offline
  przechodzą. Bez instalacji w HA (instalacja = E6a).
- **E2** — pełny odczyt (file 2+3, strona odczytu): encje z 3a, plan z
  atrybutami, właściciel/konflikt, cykl uzbrojenia; brak ścieżki zapisu.
  Wektory offline zielone.
- **E3** — 8 usług seterów + weryfikator, 1:1 mechanika (preflight, ACK,
  rollover, preemption); kontrakt odpowiedzi; testy harness.
- **E4** — rdzeń EMS: listenery, bramki A–E, transakcja params-first/mode-last,
  G-fuse, start/auto-arm; checklist parytetu vs file 3 punkt po punkcie.
- **E5** — port balansowania (maszyna stanu, rekordy/restore, snapshot,
  powiadomienia, hard-stopy); checklist vs file 4.
- **E6a/E6b** — jak w sekcji 5; **E7** — HACS: wydanie repo (git + GitHub +
  tag), README/ARCHITECTURE przepisane na instalację przez HACS, CHANGELOG.

## 8. Decyzje (zatwierdzone 2026-10-18)

1. Domena/nazwa: `emhass_hoymiles_bridge`, „EMHASS Hoymiles Bridge” — **tak**.
2. Polityka ID wg sekcji 5 (sensory/binary bez zmian, helpery → nowe domeny;
   brak konsumentów w YAML) — **tak**.
3. Cutover: E6a po E4 (usunięcie starej paczki + instalacja integracji „na
   sucho", Level A), E6b przy sprzęcie — **tak**.
4. `sensor.emhass_hm_bridge_status` — **tak** (dodawany w E2).
5. P_ref: jedno ustawienie 10 kW wspólne dla adaptera i balansowania — **tak**.
6. Usługi: 10 jak w 3c + `abort_balancing` (potwierdzenie zakresu w E5) — **tak**.
7. `packages/` → `reference/` (sha pozostają w tym dokumencie) — **tak**.

## 9. Ryzyka (skrót)

| ryzyko | mitygacja |
|---|---|
| import HA-only nieprzetestowany do E6a | E6a wcześnie + proste moduły + smoke reload |
| orphanty rejestru po starej paczce | weryfikacja przy E6a; lista do decyzji użytkownika; ghostów nie ruszamy |
| nazwy raw encji to predykcja | katalog ról + nadpisania w options; F1 potwierdza na żywo |
| HACS wymaga GitHuba | E7; do E6 wystarczy kopiowanie katalogu |
| duży port balansowania | E5 osobno + checklista parytetu |
