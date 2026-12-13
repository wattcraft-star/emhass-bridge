#!/usr/bin/env python3
"""Lata do modulu aurora (1.5.8) — przystosowanie do swiata mostu.

Trzy rodzaje zmian:
  1. masowe przemianowanie `hoymiles_hit_*` -> `hoymiles_inverter_*`
     (port zmienil nazwy surowych encji falownika),
  2. poprawka helperow, ktore w porcie zachowaly nazwe ze swiata 1.5.8,
  3. podmiana domyslnych wartosci kart silnikow (RCE / taryfa / RCEm /
     supervisor) na zywe encje mostu — dzieki temu zadna karta nie pokazuje
     encji, ktora nie istnieje.

Zapisuje `hoymiles-rce-chart-card.js` (poprawiony) obok skryptu.
"""
from __future__ import annotations

import json
import pathlib
import re

HERE = pathlib.Path(__file__).resolve().parent
SRC = pathlib.Path(
    "/homeassistant/hoymiles-hit-g3-ems-main_1.5.8/hoymiles-hit-g3-ems-main"
    "/home_assistant/www/hoymiles-rce-chart-card.js"
)
DST = HERE / "emhass-bridge-dashboard.js"

# 2) helpery, ktore w porcie balansowania zachowaly nazwy ze swiata 1.5.8
HELPERS = {
    "input_boolean.hoymiles_battery_balancing_active": (
        "binary_sensor.hoymiles_battery_balancing_active"
    ),
    "input_select.hoymiles_ems_inverter_rated_power_each": (
        "input_select.hoymiles_rce_inverter_rated_power"
    ),
}

# 3) domyslne wartosci kart silnikow -> zywe encje mostu / instalacji
ENGINES = {
    # tryb EMS: powierzchnia do zapisu -> zweryfikowany readback mostu
    "select.hoymiles_hit_ems_mode": "sensor.hoymiles_ems_hardware_mode",
    # supervisor / plan
    "sensor.hoymiles_hit_ems_supervisor_canonical_plan": "sensor.emhass_hm_bridge_plan",
    "sensor.hoymiles_hit_ems_supervisor": "sensor.emhass_hm_bridge_status",
    # plan silnikow -> plan mostu
    "sensor.hoymiles_hit_rce_optimized_plan": "sensor.emhass_hm_bridge_plan",
    "sensor.hoymiles_hit_rce_automation_plan_timeline": "sensor.emhass_hm_bridge_plan",
    "sensor.hoymiles_hit_tariff_charge_plan": "sensor.emhass_hm_bridge_plan",
    "sensor.hoymiles_hit_tariff_automation_plan_timeline": "sensor.emhass_hm_bridge_plan",
    # plan RCEm (napiecia) -> napiecie sieci z falownika
    "sensor.hoymiles_hit_rcm_voltage_plan": "sensor.hoymiles_inverter_grid_voltage_l1",
    "sensor.hoymiles_hit_rcm_automation_plan_timeline": "sensor.hoymiles_inverter_grid_voltage_l1",
    # wejscia wspoldzielone -> status mostu
    "sensor.hoymiles_hit_ems_shared_inputs": "sensor.emhass_hm_bridge_status",
    # stan instalacji
    "sensor.hoymiles_hit_setup_status": "sensor.emhass_hm_bridge_status",
    # cena rynkowa
    "sensor.hoymiles_hit_pstryk_public_net_price": "sensor.energy_wallet_aktualna_cena_sprzedazy",
    # proxy prognozy PV 1.5.8 -> realne encje Solcast
    "sensor.hoymiles_solcast_forecast_today": "sensor.solcast_pv_forecast_prognoza_na_dzisiaj",
    "sensor.hoymiles_solcast_forecast_tomorrow": "sensor.solcast_pv_forecast_prognoza_na_jutro",
    "sensor.hoymiles_solcast_forecast_remaining_today": (
        "sensor.solcast_pv_forecast_pozostala_prognoza_na_dzis"
    ),
    "input_text.hoymiles_ems_pv_forecast_today_entity": (
        "sensor.solcast_pv_forecast_prognoza_na_dzisiaj"
    ),
    "input_text.hoymiles_ems_pv_forecast_tomorrow_entity": (
        "sensor.solcast_pv_forecast_prognoza_na_jutro"
    ),
}


def main() -> None:
    src = SRC.read_text(encoding="utf-8")
    firmware = set(json.loads((HERE / "firmware_entity_ids.json").read_text()))
    report = {"przemianowania": 0, "helpery": 0, "silniki": 0, "bez_zmian": 0}

    # 2) i 3) najpierw — jawne podmiany
    for old, new in {**HELPERS, **ENGINES}.items():
        n = src.count(old)
        if n:
            src = src.replace(old, new)
            report["helpery" if old in HELPERS else "silniki"] += n

    # 1) reszta: hit_* -> inverter_* (tylko gdy odpowiednik jest w firmware)
    def repl(m: re.Match) -> str:
        entity = m.group(0)
        dom, obj = entity.split(".", 1)
        new = f"{dom}.{obj.replace('hoymiles_hit_', 'hoymiles_inverter_')}"
        if new in firmware:
            report["przemianowania"] += 1
            return new
        report["bez_zmian"] += 1
        return entity

    src = re.sub(
        r"(?:sensor|binary_sensor|number|select|switch|text|datetime|button)"
        r"\.hoymiles_hit_[a-z0-9_]+",
        repl,
        src,
    )

    # 1b) szablony stringow z indeksem: sensor.hoymiles_hit_pv${index}_...
    n_tpl = src.count("sensor.hoymiles_hit_pv${index}")
    if n_tpl:
        src = src.replace("sensor.hoymiles_hit_pv${index}", "sensor.hoymiles_inverter_pv${index}")
        report["przemianowania"] += n_tpl

    # 4) nawigacja: pozycje silnikow 1.5.8 -> nasze widoki.
    #    (w 1.5.8 prowadzila do stron RCE / taryfa / RCEm / EMS, ktore
    #     w swiecie mostu nie istnieja — linki byly martwe.)
    NAV_OLD = (
        '{ path: "ustawienia-ems", icon: "mdi:tune-vertical-variant", accent: "neutral", pl: "Ogólne", en: "General" }',
        '{ path: "automatyka-ems", icon: "mdi:transmission-tower-export", accent: "grid", pl: "Sprzedaż dynamiczna", en: "Dynamic sales" }',
        '{ path: "ladowanie-taryfowe", icon: "mdi:battery-clock-outline", accent: "battery", pl: "Ładowanie taryfowe", en: "Tariff charging" }',
        '{ path: "rcem-253v", icon: "mdi:sine-wave", accent: "warning", pl: "Ochrona napięciowa", en: "Voltage management" }',
    )
    NAV_NEW = (
        '{ path: "start", icon: "mdi:tune-vertical-variant", accent: "neutral", pl: "Przegląd", en: "Overview" }',
        '{ path: "ceny-rce", icon: "mdi:transmission-tower-export", accent: "grid", pl: "Ceny RCE", en: "RCE prices" }',
        '{ path: "plan-emhass", icon: "mdi:battery-clock-outline", accent: "battery", pl: "Plan EMHASS", en: "EMHASS plan" }',
        '{ path: "siec", icon: "mdi:sine-wave", accent: "warning", pl: "Sieć i napięcia", en: "Grid and voltage" }',
    )
    for old, new in zip(NAV_OLD, NAV_NEW):
        if old in src:
            src = src.replace(old, new)
            report["nawigacja"] = report.get("nawigacja", 0) + 1
        else:
            report["nawigacja_nie_znaleziona"] = (
                report.get("nawigacja_nie_znaleziona", 0) + 1
            )

    # 5) karta "Przeglad": tryb i flagi polityk 1.5.8 -> semantyka mostu.
    #    W 1.5.8 tryb supervisora mial stany "active"/"off", a kazda polityka
    #    (RCE / taryfa / RCEm) miala wlasny przełącznik. W naszej architekturze
    #    planista jest jeden (EMHASS), a o wykonaniu planu decyduje uzbrojenie
    #    mostu — dzieki temu karta akceptuje "on" i nie wymaga flag polityk.
    POLICY_OLD = (
        '    const state = String(this._state(this._config?.[key])?.state || "").toLowerCase();\n'
        '    return state === "on" ? true : state === "off" ? false : null;\n'
    )
    POLICY_NEW = (
        '    const state = String(this._state(this._config?.[key])?.state || "").toLowerCase();\n'
        '    if (state === "on") return true;\n'
        '    if (state === "off") return false;\n'
        '    return true;\n'
    )
    if POLICY_OLD in src:
        src = src.replace(POLICY_OLD, POLICY_NEW)
        report["polityki"] = report.get("polityki", 0) + 1
    else:
        report["polityki_nie_znalezione"] = report.get("polityki_nie_znalezione", 0) + 1

    MODE_OLD = (
        '    const enabled = modeState === "active";\n'
        '    if (!supervisor || !["on", "off"].includes(conflictState)'
        ' || !["active", "off"].includes(modeState)) {\n'
    )
    MODE_NEW = (
        '    const enabled = modeState === "active" || modeState === "on";\n'
        '    if (!supervisor || !["on", "off"].includes(conflictState)'
        ' || !["active", "on", "off"].includes(modeState)) {\n'
    )
    if MODE_OLD in src:
        src = src.replace(MODE_OLD, MODE_NEW)
        report["tryb"] = report.get("tryb", 0) + 1
    else:
        report["tryb_nie_znaleziony"] = report.get("tryb_nie_znaleziony", 0) + 1

    DST.write_text(src, encoding="utf-8")
    left = sorted(set(re.findall(r"[\w.]*hoymiles_hit_[a-z0-9_]+", src)))
    report["pozostale_hit_"] = left
    report["rozmiar_wejscie"] = SRC.stat().st_size
    report["rozmiar_wyjscie"] = DST.stat().st_size
    (HERE / "js_patch_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
