# Zawartość repozytorium

    custom_components/emhass_hoymiles_bridge/  # integracja HACS — cały most
      frontend/                                # bundle JS + dashboard_strategy.json
      packages/                                # paczki YAML instalowane do HA
      esphome/hoymiles-inverter.yaml           # dystrybucyjny YAML ESPHome (remote packages)
    packages/                                  # robocze paczki YAML (balancing, setters, publish)
    esphome/                                   # roboczy firmware falownika (!include)
      hoymiles-inverter.yaml                   # węzeł główny
      hoymiles/*.yaml                          # pakiet: liczniki, EMS, guard
    reference/                                 # zamrożona specyfikacja YAML
      README.md                                # co jest w referencji i dlaczego
      emhass_hm_bridge_sensors.yaml            # [historyczna] szyny stanu mostu
      emhass_hm_bridge_emhass.yaml             # [historyczna] adapter EMHASS
    docs/                                      # dokumentacja (indeks niżej)
    tools/aurora/                              # skrypty portu dashboardu
    tests/                                     # wektory offline (czysty Python, bez HA)
    hacs.json
    LICENSE  README.md  CHANGELOG.md  THIRD_PARTY_NOTICES.md  .gitignore

## Najważniejsze pliki

| Plik | Rola |
|---|---|
| `custom_components/emhass_hoymiles_bridge/manifest.json` | wersja, `documentation`, `issue_tracker`, `codeowners`, wymagania |
| `custom_components/…/frontend/emhass-bridge-dashboard.js` | karty Aurora + strategia dashboardu |
| `custom_components/…/frontend/dashboard_strategy.json` | pełny układ 18 widoków używany przez strategię |
| `custom_components/…/packages/*.yaml` | paczki YAML instalowane automatycznie do `/config/packages` |
| `custom_components/…/esphome/hoymiles-inverter.yaml` | YAML ESPHome instalowany do `/config/esphome` (paczki rejestrów pobierane z GitHuba) |
| `esphome/hoymiles-inverter.yaml` | roboczy YAML z lokalnymi `!include` (dla dewelopmentu urządzenia) |
| `esphome/hoymiles/*.yaml` | źródła pakietów rejestrów Modbus/EMS |
| `docs/` | architektura, opcje, budżet EEPROM, migracje |

## Dokumentacja (`docs/`)

| Dokument | Temat |
|---|---|
| `ARCHITECTURE.md` | architektura, ścieżka zapisu, model bezpieczeństwa |
| `BRIDGE_ARCHITECTURE.md` | przepływ danych HA ↔ most ↔ EMHASS |
| `CONFIG_OPTIONS.md` | opcje config flow i `LIVE_OPTION_KEYS` |
| `BUDŻET_DOBOWY.md` | bezpiecznik G: dobowy budżet zapisów EEPROM |
| `E0_DESIGN.md` | [historyczny] projekt integracji (mapowanie 1:1) |
| `balancing-migration.md` | plan migracji balansowania YAML → Python |
| `assets-installer-plan.md` | plan: strategia dashboardu + instalator zasobów |
| `SPR SUN_EMHASS.md` | [referencja] pompa ciepła Sprsun w EMHASS |

Kopie robocze w `packages/` i w `custom_components/…/packages/` powinny być
identyczne. `esphome/` (roboczy, lokalne `!include`) i
`custom_components/…/esphome/` (dystrybucyjny, remote packages) są celowo
różne: pierwszy służy do pracy nad urządzeniem, drugi do instalacji użytkownika.
