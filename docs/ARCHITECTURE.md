# Architektura

Most pomiędzy EMHASS a falownikiem Hoymiles HIT. Dokument opisuje warstwy,
ścieżkę zapisu i model bezpieczeństwa. Instrukcja wdrożenia: [README](../README.md).
Opis funkcji i modułów: sekcja *Funkcje mostu* w README.

## Zasady nadrzędne

- **EMHASS to jedyny planista.** Most nie tworzy własnych planów energii;
  wykonuje plan EMHASS i chroni przed jednoczesnym zapisem dwóch mechanizmów.
- **Jeden pisarz naraz.** Własność zapisu jest jawna (`owner_code`)
  i wymuszana bramkami.
- **Poziom A domyślnie.** Bez świadomego uzbrojenia most nie zapisuje niczego.
- **Uniwersalność.** Integracja nie zna żadnych konkretnych encji, cen,
  taryf ani adresów — wszystko wskazuje się w opcjach (config flow).

## Warstwy

| warstwa | lokalizacja | rola |
|---|---|---|
| firmware | `esphome/` (w repo) | surowe encje `sensor.hoymiles_inverter_*`; blokada zapisów `ems_guard` (`ems_guard.h`) |
| integracja (most) | `custom_components/emhass_hoymiles_bridge/` | plan, bramki, setery, encje, warstwa cen |
| paczka instalacyjna | `packages/emhass_publish.yaml` | przełącznik wysyłki PV + automatyzacje cykliczne |
| paczka seterów | `packages/emhass_hm_bridge_setters.yaml` | osiem skryptów `script.emhass_hm_bridge_set_*` z weryfikacją odczytu — **ścieżka zapisu balansowania** |
| balansowanie | `packages/emhass_hm_bridge_balancing.yaml` | cykl b2 (v1.1): własność, snapshot/restore, powiadomienia |

**Dwie ścieżki zapisu działają równolegle:** most (Python) zapisuje przez
usługi domenowe `emhass_hoymiles_bridge.set_*`, balansowanie (YAML) przez
skrypty `script.emhass_hm_bridge_set_*`. Rozdziela je własność zapisu
(`owner_code` + `write_active`).

Realizacja w Pythonie: patrz `reference/README.md` — dwa pliki specyfikacji
(`_sensors`, `_emhass`) zostały przeniesione do modułów integracji i są
historyczne.

## Moduły integracji

| moduł | odpowiedzialność |
|---|---|
| `hub.py` | stan runtime, odczyt encji surowych z urządzenia ESPHome (resolver z rejestru encji), cache planu |
| `plan.py` | czysta logika planu: kontrakt EMHASS → `self_use` / `grid_charge` / `grid_discharge` / `standby` + powody degradacji |
| `engine.py` | bramki transakcji: wykonalność, deadbandy, tryb EMS, kadencja, budżet dobowy |
| `applier.py` | rdzeń transakcji: uruchamia bramki A–E, sekwencję zapisu, licznik transakcji, sprzątanie flag |
| `setters.py` | osiem usług-setrów: zapis → odczyt zwrotny → porównanie (jedyna ścieżka zapisu) |
| `write.py` | bramka epoch (wykluczanie nakładających się zapisów), preflight 430x, weryfikacja potwierdzenia |
| `prices.py` | warstwa cen: normalizacja prognozy, payload EMHASS, profil typowego dnia, wypełnianie ogona |
| `price_forecast.py` | model LEAR-lite (czysta logika): profile, trening, prognoza, geometria NOAA |
| `rce_forecast.py` | dane rynkowe: API PSE + Open-Meteo, trening, prognoza na kolejny dzień |
| `emhass_client.py` | klient API EMHASS: optymalizacja z runtime payloadem, publikacja encji planu |
| `config_flow.py` | opcje: Kontrakt, Sprzęt (urządzenie ESPHome), Ceny i EMHASS |

## Ścieżka zapisu EMHASS

`sensor.emhass_hm_bridge_plan` liczy plan jako czystą funkcję wejść (encje
kontraktu EMHASS + tryb sprzętowy + podłoga SOC) — bez bramek wykonawczych.
Zapis wykonuje transakcja w `applier.py`, w kolejności:

1. znacznik `binary_sensor.emhass_hm_bridge_write_active` (ogranicza innych pisarzy),
2. znacznik czasu zapisu (`sensor.emhass_hm_bridge_last_write`) — kotwica kadencji,
3. parametry (moc i progi SOC) przez setery — **params-first**,
4. potwierdzenie parametrów (odczyt zwrotny),
5. tryb pracy falownika,
6. licznik dzienny (`sensor.emhass_hm_bridge_writes_today`) — **tylko po zapisie
   potwierdzonym odczytem zwrotnym** (próba bez zapisu nie zużywa budżetu),
7. zwolnienie `write_active`.

Stery wywoływane wewnątrz transakcji działają w kontekście `internal_write`:
pomijają wyłącznie bramki blokujące samą transakcję (`a:write_active`,
`e:cadence`), które most sprawdził przed transakcją — zanim ustawił własne
znaczniki. Wywołanie ręczne setera (dashboard, automatyzacja) poza transakcją
sprawdza pełny zestaw bramek.

Bramki w `engine.gate_reasons` (pusta lista = otwarte; kody widoczne w logach):

| bramka | warunek | kody |
|---|---|---|
| **A** | uzbrojenie, brak balansowania, brak cudzej transakcji, tryb sprzętowy znany i różny od `off_grid` | `a:not_armed`, `a:balancing_active`, `a:write_active`, `a:hw_mode:…` |
| **B** | świeżość kontraktu (tylko dla epizodów; powrót do `self_use` bezpieczny przy nieświeżych danych) | `b:contract_stale` |
| **C** | deadbandy: tryb, moc 5 pp, próg SOC 1 pp | `c:no_change` |
| **D** | preflight 430x (kotwica logicznie identyczna z plikiem seterów) | `d:…` |
| **E** | kadencja ≥ 300 s oraz budżet dobowy < 24 transakcje | `e:cadence`, `daily_budget:…` |

Mapowanie trybu EMHASS na firmware: `charge → grid_charge`,
`discharge → grid_discharge`, `shallow`/`idle → self_use`.
Znak `p_batt`: dodatni = rozładowanie, ujemny = ładowanie.
Bieżący SOC: `sensor.hoymiles_inverter_overview_battery_soc`.

**Zatrzask trybu epizodu.** Tryb `grid_charge`/`grid_discharge` trzymany jest
do momentu, gdy plan poprosi o inny rodzaj epizodu — dzięki temu bateria
dochodząca do progu SOC nie wyrzuca mostu z epizodu (charge → self_use →
charge co kilkanaście minut). Decyzja bierze **surowy** znak `p_batt`
(`engine._raw_episode_kind`), nie stan po wariancie A: rozładowanie do domu
(`self_use`) musi puścić zatrzask ładowania.

**Odczyt zamiast zapisu.** Tryb EMS most bierze z **zweryfikowanego readbacku**
(kod 4300 + licznik generacji + flaga „supported"), nie z `select` „Tryb EMS" —
`select` jest powierzchnią do zapisu, której most nie tyka. Z tego samego
powodu bramka A blokuje zapis, gdy odczytu nie ma (`degraded:mode_unknown`).

## Własność zapisu

- `sensor.hoymiles_ems_control_owner` niesie atrybut `owner_code`
  (`emhass` / `balancing` / `manual`).
- `binary_sensor.emhass_hm_bridge_write_active` = on ⇒ most aktualnie pisze.
- Przejęcie własności przez balansowanie wymaga braku obcego zapisu;
  most nie rozpoczyna epizodu, gdy cykl balansowania jest aktywny (bramka A).
- Kolizja ⇒ `binary_sensor.hoymiles_ems_control_conflict` = on; zapisy
  wstrzymane do wyjaśnienia.

## Warstwa cen

Ceny i prognoza PV idą do EMHASS jako **parametry runtime**
(`load_cost_forecast`, `prod_price_forecast`, `pv_power_forecast`), przez co
EMHASS liczy plan dokładnymi cenami, a nie własną taryfą.

Gdy dostawca nie opublikował jeszcze cen na jutro (rynek PSE: publikacja
w godzinach 13:40–14:50 czasu lokalnego, codziennie), ogon horyzontu
wypełnia **profil typowego dnia** (mediana cen z ostatnich 3 dni dla każdego
kwadratu 15-minutowego, wzięta z historii sensora w recorderze HA — zero
zapytań do dostawcy cen w pętli). Dalsze warianty: trzymana ostatnia cena,
a w końcu taryfa EMHASS (wariant A).

Prognoza cen na kolejny dzień (opcjonalnie, rynek PSE RCE) to model LEAR-lite
`p̂(d,h) = α(dow,h) + β₀ + β₁·r(d−1,h) + β₂·s(d,h)` — profil wg dnia tygodnia,
reszta ceny wczoraj i odchylenie nasłonecznienia (efekt merit order).

## Balansowanie (cykl b2, v1.1)

Port z upstream 1.5.8 (MIT; zob. THIRD_PARTY_NOTICES.md). Cykl prowadzi
transakcję: zapis snapshotu parametrów roboczych → ładowanie lub rozładowanie
do celu → przywrócenie snapshotu. Bramki wejścia i wyjścia pilnują granic
(podłoga SOC, tryb sprzętowy, brak cudzego zapisu). Powiadomienia przechodzą
przez outbox i dyspozytor; przy wyłączonych powiadomieniach wpisy są wyciszane,
nie wysyłane.

## Bezpieczeństwo — obrona w głąb

1. **HA, most** — jedna ścieżka zapisu (setery z odczytem zwrotnym),
   nigdy `off_grid`, uzbrojenie OFF przy starcie HA (opcjonalne auto-uzbrojenie
   za przełącznikiem `switch.emhass_hm_bridge_auto_arm`, po warunkach: brak
   konfliktu, tryb ≠ `off_grid`), sprzątanie znaczników.
2. **HA, własność** — `owner_code` + `write_active` + konflikt.
3. **HA, rytm** — kadencja ≥ 300 s, budżet < 24 transakcje/dobę (bramka E).
4. **Firmware** — `ems_guard` niezależnie egzekwuje okna zapisów i cooldown,
   nawet gdyby HA wysłał coś poza rytmem.

## Poziomy wdrożenia

1. **A — obserwacja (tylko odczyt).** Uzbrojenie OFF; most liczy plan i pozwala
   porównać go z rzeczywistością, nic nie zapisując.
2. **EMHASS.** Podłączenie add-onu i encji kontraktu; dalsza obserwacja na żywych danych.
3. **Uzbrojenie.** Świadome włączenie zapisów (`switch.emhass_hm_bridge_armed`;
   opcjonalne auto-uzbrojenie po starcie HA — `switch.emhass_hm_bridge_auto_arm`).
