# Bezpiecznik G — dobowy budżet zapisów EEPROM

Bezpiecznik G chroni falownik Hoymiles przed nadmierną liczbą zapisów do pamięci EEPROM. Działa na zasadzie budżetu dobowego i wyłącza sterowanie, gdy plan przewiduje więcej zapisów niż budżet pozwala.

## 1. Jak działa liczenie zapisów

Jednostką budżetu jest **blok EEPROM 4300–4306**, nie transakcja. Każdy seter EMS (moc, próg SOC, tryb) zapisuje cały blok, więc transakcja „moc + próg + tryb” zużywa 2–3 bloki.

Licznik `sensor.emhass_hm_bridge_planned_writes` wywołuje `plan.planned_write_blocks()`, który symuluje transakcje mostu na trajektorii EMHASS w oknie 24 h (od pierwszego slotu planu):

- dla każdego slotu wyznacza tryb mostu (`bridge_mode`: `grid_charge`, `grid_discharge` albo `self_use`),
- epizod liczy się tylko wtedy, gdy próg stopu jest odległy od SOC o >= 5,0 pp,
- zmiana trybu i zmiana mocy >= `power_deadband_pp` to osobne bloki,
- próg SOC jest **zatrzaskiwany przy wejściu w epizod** (wariant B): dryf celu w trakcie epizodu nie jest zapisem; ponowny zapis następuje tylko wtedy, gdy bateria dojdzie do zatrzasku, a plan chce więcej o >= 1,0 pp,
- transakcje bliżej niż `fuse_cadence_s` są pomijane (bramka E),
- wynik to liczba bloków w pierwszym oknie 24 h.

`writes_today` i `writes_total` rosną w tej samej jednostce: po jednym za każdy seter potwierdzony odczytem zwrotnym (`engine.confirmed_writes`).

## 2. Bezpiecznik G (`engine.fuse_reasons`)

```python
def fuse_reasons(
    writes_today: int, budget: int = FUSE_DAILY_BUDGET, *, planned: int = 1
) -> list[str]:
    planned = max(1, planned)
    if writes_today + planned > budget:
        if planned == 1:
            return [f"daily_budget:{writes_today}/{budget}"]
        return [f"daily_budget:{writes_today}+{planned}/{budget}"]
    return []
```

`planned` to liczba bloków, które zapisze bieżąca transakcja — budżet nie jest przekraczany o całą transakcję.

Gdy `planned_writes > daily_budget`:
- `switch.emhass_hm_bridge_armed` → **off**
- `switch.emhass_hm_bridge_auto_arm` → **off**
- Wysyłane jest powiadomienie persistent notification (raz na przekroczenie)
- Tekst powiadomienia kończy się: „Zmień ustawienia EMHASS lub zwiększ Bridge Fuse Cadence i/lub Bridge Power Deadband."

## 3. Auto-uzbrojenie

- Auto-rearm tylko jeśli most był uzbrojony **przed** przekroczeniem budżetu
- Znacznik `_plan_limit_notified` kasuje się gdy plan wróci w budżet (powiadomienie może iść ponownie przy następnym przekroczeniu)
- Safe mode na disarm (opcja `safe_mode_on_disarm`, domyślnie włączona) — ustawia falownik na self_use

## 4. Stan obecny

| Parametr | Wartość |
|----------|---------|
| `daily_budget` | 20 |
| `fuse_cadence_s` | 600 |
| `power_deadband_pp` | 10 |
| `planned_writes` | liczba bloków EEPROM w 24 h |

## 5. Przyjęta konfiguracja

- **Wariant B progu SOC (4303):** zapis tylko przy wejściu w epizod i przy ponownym uzbrojeniu, gdy bateria dojdzie do zatrzasku, a plan chce więcej. Dryf celu między publikacjami EMHASS nie generuje zapisów.
- **Liczniki per blok:** `writes_today`/`writes_total` po potwierdzonym seterze, `planned_writes` z symulacji bloków.
- **Budżet 20:** po usunięciu churnu typowa doba to ~12–18 bloków, więc 20 zostawia margines na balansowanie i zapisy ręczne. Kadencja pozostaje 600 s.

## 6. Pliki źródłowe

| Plik | Rola |
|------|------|
| `custom_components/emhass_hoymiles_bridge/hub.py` | `daily_budget`, `async_check_plan_writes()`, `armed_before_breach` |
| `custom_components/emhass_hoymiles_bridge/engine.py` | `fuse_reasons(...)`, `confirmed_writes(...)`, `_stop_rearm(...)` |
| `custom_components/emhass_hoymiles_bridge/applier.py` | `planned_blocks` przed bramką G, licznik per potwierdzony seter |
| `custom_components/emhass_hoymiles_bridge/plan.py` | `plan_timeline()` (`stop_soc`), `planned_write_blocks()` |
| `custom_components/emhass_hoymiles_bridge/binary_sensor.py` | `binary_sensor.emhass_hm_bridge_plan_limit` (device_class: problem) |
| `custom_components/emhass_hoymiles_bridge/sensor.py` | `BridgePlannedWritesSensor` → `planned_write_blocks()` |
| `custom_components/emhass_hoymiles_bridge/const.py` | `CONF_DAILY_BUDGET`, `FUSE_DAILY_BUDGET = 20`, `STOP_REARM_PP`, `LIVE_OPTION_KEYS` |
| `custom_components/emhass_hoymiles_bridge/number.py` | `BridgeTuningNumber` + rejestracja `number.emhass_hm_bridge_daily_budget` |

## 7. Bramka E (fuse_cadence_s)

Przy slotach 30 min (1800 s) i `fuse_cadence_s = 600` s każda kolejna transakcja jest co najmniej 1800 s po poprzedniej, więc bramka E nie scala nic. `zmiany_planu` (atrybut diagnostyczny) liczy surowe przejścia trybu/mocy, a `zapisy_planowane` — bloki EEPROM po symulacji. Bramka E zacznie scalać dopiero przy kadencji > 1800 s.
