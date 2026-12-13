# Wektory offline mostu (E2 + E3 + E4 + E10)

Uruchomienie bez zależności (czysty Python 3, bez pytest i Home Assistant):

```bash
for f in tests/test_*.py; do python3 "$f" || exit 1; done
```

Pełny, aktualny zestaw to wszystkie pliki `tests/test_*.py`. Opisy sekcji
E2–E4 poniżej pochodzą z pierwszego etapu portu; liczba asercji rośnie wraz
z kolejnymi zmianami i podane niżej liczby mogą być nieaktualne.

## E2 — `test_plan_logic.py` (143 asercje)

Zakres: czysta logika z `custom_components/emhass_hoymiles_bridge/plan.py`
(strona odczytu plików `reference/emhass_hm_bridge_sensors.yaml` i
`reference/emhass_hm_bridge_emhass.yaml`):

- plan EMHASS: drabinka stanu i `detail`, świeżość kontraktu (1200 s / −5 s),
- progi stopu z trajektorii horyzontu (fallbacki, clampy, ochrony kształtu),
- tryb sprzętowy (mapa kodów + availability), obciążenie (suma faz),
- właściciel/konflikt automatyki, status `ready`/`degraded:*`,
- zdarzenie weryfikatora (`hoymiles_parallel_aggregate_physical_response`),
- warunki auto-uzbrojenia (+30 s po starcie HA),
- **trajektoria planu jako bloki kanoniczne** (sekcja J): mapowanie trybu planu
  na parę akcja/polityka aurory (`rce_export`/`rce`,
  `tariff_battery_charge`/`tariff`, `none`/`none`), ciągłość granic bloków,
  dołączenie SOC po dacie, odporność na uszkodzone wejścia,
- **planowane bloki EEPROM** (sekcja O): `stop_soc` na końcu przebiegu,
  dopasowanie SOC po czasie (offset vs `Z`), symulacja tryb + moc + próg
  z zatrzaskiem progu (wariant B), kadencja, horyzont 24 h i blokada `off_grid`.

## E3 — `test_setters_logic.py` (111 asercji)

Zakres: czysta logika z `custom_components/emhass_hoymiles_bridge/write.py`
(strona zapisu `reference/emhass_hm_bridge_setters.yaml`, plik 1):

- formuły generacji z rolloverem 16 000 000 (`after_not_older`, `newer_than`),
- bramka epok (`EpochGate`) i oczekiwanie ACK (`AckWait`: acked/timeout/
  preempted — testy asyncio),
- preflight kompletnego snapshotu 430x (wsparcie, generacje, wiek −5…180 s,
  odczyty liczbowe) i guard `off_grid` przed zapisem,
- zgodność krotki (tryb dokładnie, SOC ±0,5, moce ±0,05) i pełny warunek ACK,
- grupy RCEm/GCF: preflight i ACK (nowsza generacja + odczyt ±0,05),
- weryfikator: walidacja zlecenia, okna stabilne, kierunek, tolerancja,
  spread, drabinka wyniku i powody (confirmed / not_confirmed / not_evaluable).

## E4 — `test_engine_logic.py` (81 asercji)

Zakres: czysta logika z `custom_components/emhass_hoymiles_bridge/engine.py`
(rdzeń transakcji `reference/emhass_hm_bridge_emhass.yaml`, plik 3):

- `desired_mode`: epizod tylko wykonalny (próg >= 5,0 pp od SOC), `self_use`
  poza epizodem i przy SOC nieznanym, `none` przy trybie nieznanym/`off_grid`
  (w tym dosłowny parytet fallbacku `float(-1)` dla progu rozładowania),
- deadbandy oceny (tryb dowolny, moc >= 5,0 pp); próg SOC jest zatrzaskiwany
  przy wejściu w epizod, a ponowny zapis następuje po dojściu baterii do
  zatrzasku i celu >= 3,0 pp dalej (`STOP_REARM_PP`),
- bramki A–E (uzbrojenie/balansowanie/znacznik/guard, świeżość kontraktu
  tylko dla epizodów, brak zmian, powody preflight 430x, kadencja 300 s),
- bezpiecznik G (< 20 bloków EEPROM/dobę) z `planned=N` dla transakcji
  wieloblokowych,
- zapisy parametrów params-first (epsilony 0,1/0,5 pp, round bankierski,
  próg tylko gdy `plan.stop_change`) i potwierdzenie mode-last (tolerancje
  0,5/1,0 pp, `check_stop=False` przy samej zmianie mocy, `self_use` bez
  wymagań),
- `confirmed_writes`: liczba potwierdzonych bloków (parametry + tryb).

Moduły integracji ładowane są przez shim pakietu (relative importy `.const` /
`.plan` bez instalacji i bez importów Home Assistant). Testy ustawiają
`sys.dont_write_bytecode = True` — bez `__pycache__`.

Testy ładowania w Home Assistant (encje, listenery, setery na sprzęcie,
transakcja) dochodzą przy E6a — pierwszym realnym ładowaniu integracji.

## E10 — `test_prices_logic.py` (171 asercji)

Zakres: czysta logika z `custom_components/emhass_hoymiles_bridge/prices.py`
(warstwa cen i prognozy PV przekazywanej do EMHASS jako parametr runtime):

- parsowanie znaczników czasu: tekst ISO 8601 z offsetem oraz obiekt
  `datetime` (tak zwraca integracja Solcast przez `detailedForecast`),
- normalizacja prognozy cen: odrzucanie `None`, wartości nienumeryczne,
  brakujących znaczników, sortowanie,
- wycena sprzedaży: tryb rynkowy (`rce`) ze sceny oraz tryby stałe
  (`rcem`) z jedną stawką powieloną na horyzont,
- budowa payloadu `load_cost_forecast` / `prod_price_forecast` w formacie
  słownika `{znacznik: cena}` oraz walidacja pokrycia horyzontu (luka w
  danych nie może zostać po cichu uzupełniona),
- warstwa prognozy PV: normalizacja `detailedForecast`, przeskalowanie
  z kW na W (jawna jednostka mocy ma pierwszeństwo przed heurystyką
  rozpoznawania Solcast po prefixie encji), odrzucanie pozycji przeszłych,
- klasyfikacja źródeł prognozy PV: encja poprawna (ma `detailedForecast`),
  wadliwa (brak encji albo brak atrybutu) oraz chwilowo niedostępna
  (stan `unknown`/`unavailable`, np. integracja tuż po starcie HA),
- decyzja o wyłączeniu przełącznika wysyłki PV: brak wskazanych encji
  albo którakolwiek wadliwa encja → przełącznik wyłączony, a prognozę PV
  liczy sam EMHASS; encja chwilowo niedostępna przełącznika nie wyłącza,
- scenariusze awarii dostawcy cen (prognoza zamrożona, luka w horyzoncie,
  za krótka prognoza) — każdy musi kończyć się błędem, nie cichym
  planem na uzupełnionych danych.

## E10 — `test_emhass_client_logic.py` (8 asercji)

Zakres: funkcje warstwy transportowej z
`custom_components/emhass_hoymiles_bridge/emhass_client.py`, które nie
wymagają instancji Home Assistant:

- rozpoznawanie przejściowego błędu reconnectu WebSocket (po restarcie
  Core: „Reconnection timed out", `ConnectionError`, „Server disconnected")
  — takie żądanie warto powtórzyć, w odróżnieniu od błędu trwałego
  (np. wyczerpany limit API Solcast).

## E10 — `test_price_forecast_logic.py` (46 asercji)

Zakres: model prognozy cen na kolejny dzień z
`custom_components/emhass_hoymiles_bridge/price_forecast.py` (czysta logika)
oraz pomocniki w `prices.py`:

- profile cen per dzień tygodnia i slot (mediana ignorująca pojedynczy
  odstęp) — weekendy mają inną strukturę cen,
- profile nasłonecznienia per dzień tygodnia i godzina,
- trening modelu (za mało danych → brak modelu), serializacja do cache
  `Store` i odczyt — prognoza z odczytanego modelu identyczna z oryginałem,
- wpływ nasłonecznienia na cenę (efekt merit order: więcej Słońca →
  niższa cena) i wpływ reszty z wczoraj (autoregresja),
- wypełnianie ogona horyzontu przewidzianymi cenami (z zachowaniem
  opublikowanych kwadratów i fallbackiem na ostatnią znaną cenę),
- rozpoznawanie zakupu po cenie rynkowej (czy prognoza rynkowa ma
  zastosowanie do strony zakupu).

## E10 — `test_imports_logic.py` (518 asercji)

Zakres: spójność importów integracji.

- każda nazwa importowana z modułu rodzeństwa (`from .prices import X`)
  istnieje w tym module — `py_compile` tego **nie** sprawdza, a brak
  zauważony dopiero przy starcie Home Assistant (`ImportError`),
- w każdym module nie ma odwołań do niezdefiniowanych nazw (literówki
  w wywołaniach funkcji własnych).

## E11 — `test_hub_listener_logic.py` (16 asercji)

Zakres: cykl życia listenerów `hub.py` (moduł importuje `homeassistant.*`,
więc test podstawia atrapy — działa bez Home Assistant).

- jednorazowy listener startu HA (`homeassistant_start`) wypada z listy
  removerów w momencie wystąpienia zdarzenia — inaczej unload woła martwy
  remover i HA loguje `Unable to remove unknown job listener`,
- unload przeżywa remover, który rzuca `HomeAssistantError`, i wycofuje
  pozostałe listenery,
- każdy remover wołany dokładnie raz.

## E11 — `test_plan_fetch_throttle_logic.py` (15 asercji)

Zakres: throttling pobrań planu z API EMHASS w `hub.py` (wariant B) —
`async_refresh_plan_profit` wołane przez `notify()` przy ticku 60 s i każdej
zmianie surowców. Moduł importuje `homeassistant.*`, więc test podstawia
atrapy (działa bez HA) i steruje zegarem monotonicznym.

- pierwsze pobranie zawsze przechodzi i ustawia znacznik czasu,
- drugie w oknie `PLAN_PROFIT_MIN_INTERVAL_S` (55 s) jest pomijane — bez
  requestu i bez kasowania cache,
- `force=True` (po optymalizacji, z usługi) pomija limit,
- po 100 s pobranie znów przechodzi bez `force` (tick 60 s zawsze mija),
- request w locie blokuje kolejny, nawet wymuszony,
- `finally` zeruje flagę także przy wyjątku zapisu cache — błąd nie
  zablokuje odświeżania do restartu.

## E2 — `test_soc_floor_dynamic_logic.py` (9 przypadków)

Zakres: czysta logika dynamicznej podłogi SOC z `soc_floor_logic.py`.

- łańcuch fallbacku temperatury: pierwsza encja niedostępna, druga poza
  zakresem −40…60 °C, trzecia (`weather.*`) ważna,
- odrzucenie odczytu starszego niż 30 min (6 h dla `weather.*`),
- klasyfikacja alertów: `_aktywne_` → 35%, zwykłe z bliźniakiem → 30%,
  encja bez bliźniaka → 35% (wyższy próg),
- krzywa mrozu: 0 °C → 35%, −10 °C → 42,5%, −20 °C → 50%,
- alert mrozu +−20 °C → cap 55%,
- ciemne jutro z pominięciem stosunku przez floor 0,5 kWh,
- lato → baza 17%, alerty letnie 30/35%, brak temperatury → rezerwa 35%.


## E2 — `test_plan_stale_logic.py` (22 asercje)

Zakres: czysta logika proweniencji planu z `plan.py` — sygnał `plan_stale`,
niezależny od wieku publikacji kontraktu.

Kontekst: wiek publikacji (`contract_age_s`) mówi, **kiedy** zapisano dane w
HA; nie mówi, **z jakiego przebiegu** pochodzi treść. EMHASS zapisuje wynik
optymalizacji do plików i wrzuca go do HA pętlą `continual_publish`, więc
publikacja bywa świeża, a treść starsza o cykl.

- plan z bieżącej optymalizacji → brak powodu `plan_stale` w statusie,
- treść starsza niż ostatnia optymalizacja → powód `plan_stale:<n>s`,
  stan `standby` (blokada zapisów do EMS jak przy `contract_stale`),
- tolerancja 300 s: plan wciąż uznawany za aktualny,
- brak wiedzy o ostatniej optymalizacji (np. po restarcie HA) → brak alarmu,
  żeby nie raportować fałszywej świeżości,
- brak kontraktu → `contract_missing` bez `plan_stale` (nie ma czego oceniać),
- atrybuty encji planu bez zmian (parytet aurory 1.5.8); wiek treści trafia
  do atrybutów encji statusu (`plan_age_s`).
