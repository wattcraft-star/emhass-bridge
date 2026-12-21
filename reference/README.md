# `reference/` — zamrożona specyfikacja

Katalog zawiera **specyfikację** (nie kod wykonawczy) mostu: pliki YAML,
z których powstała integracja `custom_components/emhass_hoymiles_bridge/`.
Są wersjonowane razem z nią, bo to kontrakt: nazwy encji, bramki i progi
weryfikowane są testami offline (`tests/`).

| plik | co opisuje | stan |
|---|---|---|
| `emhass_hm_bridge_sensors.yaml` | szyny stanu mostu: pojemność, podłoga SOC, flaga `write_active` | **historyczna** — realizacja przeniesiona do Pythona (`hub.py`, `sensor.py`, `switch.py`, `number.py`, `binary_sensor.py`) |
| `emhass_hm_bridge_emhass.yaml` | adapter EMHASS: sensor planu, bramki, uzbrojenie | **historyczna** — realizacja przeniesiona do Pythona (`plan.py`, `engine.py`, `applier.py`) |

Oba pliki opisują realizacje, które **w całoności przeniesiono do Pythona**.
Trzymamy je jako ślad projektu (mapowanie 1:1 z E2/E3/E4 opisane w
`docs/E0_DESIGN.md`), ale **nie są już źródłem prawdy** — źródłem są moduły
integracji.

## Gdzie jest żywy kod

| warstwa | lokalizacja |
|---|---|
| integracja (most) | `custom_components/emhass_hoymiles_bridge/` |
| paczki YAML instalowane w HA | `packages/` — trzy pliki, kopiowane do `<config>/packages/` |
| firmware falownika | `esphome/hoymiles/` — pakiet rejestrów (węzeł dystrybucyjny: `custom_components/emhass_hoymiles_bridge/esphome/`) |
| specyfikacja | `reference/` (ten katalog) |

## Trzy paczki YAML — dlaczego wszystkie trzy

Paczki w `packages/` **nie są dokumentacją** — Home Assistant je wczytuje
(`packages: !include_dir_named packages`), więc repozytorium musi je zawierać,
żeby instalacja była powtarzalna:

| paczka | rola | kto z niej korzysta |
|---|---|---|
| `emhass_hm_bridge_setters.yaml` | osiem skryptów `script.emhass_hm_bridge_set_*` z weryfikacją odczytu | **balansowanie** wywołuje je 19× (cykl b2 zapisuje przez nie) |
| `emhass_hm_bridge_balancing.yaml` | balansowanie magazynu v1.1: cykl b2, bramki, powiadomienia | automatyzacje i skrypty paczki |
| `emhass_publish.yaml` | publikacja planu EMHASS i warstwy cen (przełącznik PV + automatyzacje cykliczne) | most integracyjny |

**Uwaga — dwie ścieżki zapisu działają równolegle:**

- most (Python) zapisuje przez usługi domenowe `emhass_hoymiles_bridge.set_*`,
- balansowanie (YAML) zapisuje przez skrypty `script.emhass_hm_bridge_set_*`.

Rozdziela je własność zapisu (`sensor.hoymiles_ems_control_owner` +
`binary_sensor.emhass_hm_bridge_write_active`). Do czasu cutoveru obie ścieżki
muszą istnieć, bo balansowanie zależy od skryptów YAML.

## Zasada: nazwy encji jak w źródle

Szlaki mostu (`sensor.hoymiles_ems_hardware_mode`,
`sensor.hoymiles_actual_load_power`, `sensor.hoymiles_ems_control_owner`,
`sensor.hoymiles_parallel_aggregate_physical_response`) **zachowują nazwy
z oryginalnej specyfikacji**. Powód: pakiet YAML balansowania referencjonuje je
w 103 miejscach, a YAML nie może znać nazwy urządzenia ESPHome (zależy od
`friendly_name` w konfiguracji węzła). Most dodatkowo normalizuje wartości
(np. kod trybu EMS → token `off_grid`), bo pakiet porównuje `is_state(...,
'off_grid')`, a firmware publikuje etykietę `„Off-Grid"`.

Reszta encji (`sensor.emhass_hm_bridge_*`) ma jednolity, nowy prefiks.
Przemianowanie szlaków na `emhass_hm_bridge_*` wymagałoby jednoczesnej
zmiany 103 referencji w YAML — planowane przy cutoverze (E6b/E7).
