# Third-party notices

This repository is licensed under the MIT License — see [LICENSE](LICENSE).

## hoymiles-hit-g3-ems (upstream project)

- Project: <https://github.com/Kaluzaburza/hoymiles-hit-g3-ems>
- License: MIT License — Copyright (c) 2026 Kaluzaburza
- Portions reused in this repository:

| file in this repo | source in upstream | notes |
|---|---|---|
| `reference/emhass_hm_bridge_setters.yaml` | `home_assistant/hoymiles_ems_scheduler.yaml` @ **v1.5.7** | verified setter scripts; renamed to the `emhass_hm_bridge_*` namespace |
| `reference/emhass_hm_bridge_balancing.yaml` | `home_assistant/hoymiles_ems_scheduler.yaml` @ **v1.5.8** (balancing v1.1) | helpers, templates, scripts and automations of the balancing cycle; raw-entity references renamed to the local node namespace; old-engine write gates replaced by this bridge's write-ownership gate |

The upstream MIT permission notice (Copyright (c) 2026 Kaluzaburza) is
reproduced in this repository's [LICENSE](LICENSE) and covers the portions
listed above. The change lists for adapted files are documented in those files'
headers.

## Names and marks

Hoymiles, Home Assistant, ESPHome, EMHASS and related names and marks belong to
their respective owners. This independent project is not endorsed by those
organizations.

## ha-smart-storage-ems

- Project: https://github.com/jannowakk/ha-smart-storage-ems
- License: AGPL-3.0
- Portions reused in this repository:
  - `custom_components/emhass_hoymiles_bridge/contracts.py` — wzorce kontraktu EMS
  - `custom_components/emhass_hoymiles_bridge/costfun.py` — funkcja celu costfun
  - `custom_components/emhass_hoymiles_bridge/soc_floor_logic.py` — logika podłogi SOC
  - `packages/emhass_hm_bridge_balancing.yaml` — selekcja encji balansowania
  - `packages/emhass_hm_bridge_setters.yaml` — skrypty seterów EMS/GCF

Oryginalny tekst licencji AGPL-3.0 znajduje się w pliku `LICENSE` (część
 `ha-smart-storage-ems`).
