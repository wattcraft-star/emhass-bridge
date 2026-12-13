# Migracja balansowania magazynu do mostu (Faza 0/1)

Dokument zamraża semantykę YAML-a przed portem do Pythona. Nie zmienia runtime.

## 1. Inwentaryzacja

| Element | Wartość |
|---|---|
| Źródło | `packages/emhass_hm_bridge_balancing.yaml` |
| Rozmiar | 7346 linii, 362 KB |
| Kopia w repo | `emhass_hoymiles_bridge/packages/…` (identyczna z live) |
| Helpery | 16 `input_*` + 2 `timer` |
| Encje template | 14 |
| Skrypty | 21 (w tym worker transakcji: 3723 linie) |
| Automatyzacje | 11 |
| Fizyczne setery | `set_ems_maximum_charge_power`, `set_ems_mode`, `set_ems_force_charge_soc` (19 wywołań) |
| Bramka obcego zapisu | `binary_sensor.emhass_hm_bridge_write_active == off` |
| Właściciel sterowania | `sensor.hoymiles_ems_control_owner` (`balancing`) |

Źródło YAML: port v1.1 z projektu MIT (Kaluzaburza, `hoymiles-hit-g3-ems`).

## 2. Algorytm

1. **Harmonogram** (`binary_sensor.…_due`): włączone, brak aktywnego cyklu i
   `now >= północ(dnia ostatniego cyklu) + interval_days`.
2. **Start** (nie wcześniej niż po wschodzie słońca, przy gotowych danych):
   monotoniczny numer cyklu `c<N>`, właściciel `balancing`, migawka trzech
   wartości EMS (4303, 4304, tryb) + generacje odczytu.
3. **Ładowanie do ~95%**: tryb `self_use` w dzień (PV) albo `grid_charge` po
   zachodzie; limit 4304 wyliczany z BMS (self-use = sama bateria, grid =
   bateria + LOAD).
4. **Wolne ładowanie 95→100%**: cel ~0,4 kW netto, limit 4304 z BMS i mocy
   systemu (kwantyzacja do 0,1% w dół).
5. **Hold**: przy SOC ≥ 99,9% uzbrajany jest termin `hold_deadline` i timer
   `hold_hours`; spadek SOC poniżej 99,9% unieważnia generację hold.
6. **Restore**: 4304 → 4303 → tryb (dokładnie sprzed cyklu), potem zwolnienie
   właściciela i zdarzenie do outboxa powiadomień.
7. **Przerwania**: trwały latch `a1` o priorytecie rosnącym; worker przywraca
   nastawy wg priorytetu, a nie wg kolejności żądań.

## 3. Trwałe rekordy

### b2 — lifecycle (18 pól, ≤255 znaków)
```
b2|cycle|state|owner|owner_gen|snapshot_valid|snapshot_cycle|snapshot_mode|
4303|4304|ems_gen|topology_gen|snapshot_ms|write_started|reason|
operational_started|cooldown_ms|event_marker
```
Stany: `IDLE, REQUESTED, OWNER_ACQUIRED, SNAPSHOT_VALID, APPLYING,
OPERATIONAL, SLOW, HOLD_ARMING, HOLDING, ABORT_REQUESTED, RESTORING, RESTORED,
NOTIFICATION_PENDING, TERMINAL, RESTORE_FAILED, RECOVERY_REQUIRED`.

Warunki spójności: cykl `c<N>`/`idle`/`legacy`; `owner_gen == N` dla cykli;
migawka zaufana = `valid=1 ∧ snapshot_cycle==cycle ∧ mode∈{self_use,
grid_charge, grid_discharge} ∧ snapshot_ms>0`; właściciel wymagany od
`OWNER_ACQUIRED` do `RECOVERY_REQUIRED`.

**Warunkowy commit:** w `APPLYING` pole `cooldown_ms` może nieść token
`1xx/2xx/3xx/4xx` (operational/slow/hold_arming/holding × self_use/grid_charge).
Token jest ważny tylko przy zgodnym trybie sprzętowym, parzystości słońca
(`%100==1` dzień, `%100==2` noc), gotowych danych i braku oczekującego abortu.

### t1 — timing (8 pól, ≤160 znaków)
```
t1|cycle|gap_gen|gap_start_ms|gap_deadline_ms|hold_gen|hold_deadline_ms|state
```
`GAP`: `deadline == start + 60 000`. `HOLD_*`: `hold_gen>0 ∧ hold_deadline>0`.

### a1 — abort latch (7 pól, ≤160 znaków)
```
a1|cycle|generation|priority|reason|state|requested_ms
```
`state ∈ {NONE, PENDING, CONSUMED}`; `PENDING/CONSUMED` wymaga priorytetu 1…100
i powodu różnego od `none`.

## 4. Priorytety przerwań

| Priorytet | Powody |
|---|---|
| 100 | `off_grid` |
| 95 | `ownership_lost`, `control_conflict` |
| 90 | `bms_fault`, `inverter_fault`, `bms_data_invalid`, `bms_limit_invalid`, `invalid_topology` |
| 85 | `max_charge_power_ack_failed`, `force_soc_ack_failed`, `mode_ack_failed`, `restore_ack_failed`, `physical_transaction_failure` |
| 80 | `user_disabled`, `watchdog_timeout` |
| 75 | `communication_failure`, `load_data_invalid` |
| 70 | `data_stale_timeout`, `clock_anomaly` |
| 65 | `snapshot_changed_before_transaction`, `lifecycle_invalid`, `legacy_untrusted` |
| 60 | `unknown_internal_error` |
| 10 | `completed` |

Równy priorytet **nie** zastępuje zapisanego latcha; wygrywa tylko wyższy
lub żądanie z innego cyklu.

## 4a. Własność EMS (inwariant)

- Własność balansowania jest **zatrzaskiem trwałego stanu cyklu**, a nie
  pochodną uruchomionego skryptu. Oryginał 1.5.7/1.5.8 trzymał
  `input_boolean.hoymiles_battery_balancing_active` od startu cyklu do końca
  restore; port mostu zastąpił go szablonem aktywności skryptów, co nie
  obejmowało holdu (timer nie jest skryptem).
- W Pythonie menedżer balansowania MUSI modelować `cycle_active` jawnie:
  ON od `REQUESTED` do zakończenia restore, OFF w `IDLE`, `TERMINAL`
  i `NOTIFICATION_PENDING`. `RESTORE_FAILED` i `RECOVERY_REQUIRED` pozostają
  ON, bo nastawy falownika nie zostały odtworzone.
- `owner_code = balancing` oraz bramka `a:balancing_active` są pochodnymi
  tego zatrzasku. Plan EMHASS nie może zapisywać do EMS przez cały cykl,
  także w holdzie.
- Wariant przejściowy B (most czyta rekord b2 jako uzupełnienie szablonu
  aktywności skryptów, `plan.balancing_cycle_active`) obowiązuje do Fazy 3
  i nie zmienia bramek samego YAML-a.

## 5. Bramki

- **START**: stan `IDLE|TERMINAL`, `0 ≤ sequence < MAX`, cooldown minął,
  brak aktywnego cyklu, włączone, due, dane gotowe, dzień, brak konfliktu
  i obcego zapisu.
- **APPLY**: stan w `SNAPSHOT_VALID…HOLDING`, zaufana migawka bieżącego
  cyklu, właściciel `balancing`, aktywny, włączone, brak konfliktu, dane
  gotowe, brak matching abortu.
- **RESTORE**: stan z listy restore, ta sama migawka i właściciel, aktywny,
  brak obcego zapisu, tryb != `off_grid`.
- **STEADY COMMIT**: faza w `OPERATIONAL/SLOW/HOLD_ARMING/HOLDING`, właściciel
  i generacja zgodne, tryb sprzętowy = `self_use` (dzień) / `grid_charge`
  (noc), brak matching abortu.

## 6. Faza 1 (czysta logika)

`custom_components/emhass_hoymiles_bridge/balancing_logic.py`:

| Funkcja | Odpowiednik YAML |
|---|---|
| `parse_lifecycle` | parser `sensor.…_transaction` (18 pól + token) |
| `parse_timing` | parser `sensor.…_timing_transaction` |
| `parse_abort` | parser `sensor.…_abort_request` |
| `abort_priority`, `abort_should_replace`, `abort_allowed` | `script.…_request_abort` |
| `start_allowed` | warunek startu workera |
| `apply_authorized` / `restore_authorized` | encje template bramek |
| `steady_commit_allowed` | `script.…_transition` |
| `due_at`, `balancing_due`, `next_run_code` | `…_next_run` i `…_due` |
| `next_cycle_sequence` | monotoniczny licznik cyklu |
| `bms_safe_charge_percent`, `slow_charge_percent` | szablony 4304 |
| `gap_deadline_ms`, `remaining_seconds`, `hold_soc_ok` | `t1` + hold guard |

Testy: `tests/test_balancing_logic.py` (82 asercje, offline).

## 7. Kolejne fazy

1. **Faza 2 (shadow)**: menedżer czyta istniejące encje, nie zapisuje; publikuje
   planowaną fazę do porównania z YAML-em.
2. **Faza 3 (cutover fizyczny)**: worker Pythona przejmuje setery; automatyzacje
   YAML sterujące cyklem wyłączone; pakiet zostaje jako backup.
3. **Faza 4**: harmonogram + powiadomienia.
4. **Faza 5**: usunięcie YAML-a, helperów i wpisów dashboardu po kilku cyklach.

## 8. Otwarte decyzje

- Przenosić helpery `input_*` do encji integracji od razu, czy dopiero w Fazie 5?
- Czy hold ma trwać nadal całą dobę watchdogiem (24 h), czy krócej?
- Czy powiadomienia mają korzystać z istniejącej usługi notify HA, czy własnego
  outboxa w `Store`? (Spec YAML zakłada outbox.)
