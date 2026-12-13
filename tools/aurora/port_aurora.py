#!/usr/bin/env python3
"""Port dashboardu aurora (1.5.8) na swiat mostu EMHASS<->Hoymiles.

Wejscie: aurora_pl.json (pregenerowany dashboard z upstreamu 1.5.8).
Wyjscie: dashboard.yaml (port) + raport.json (co zmapowano, co wycieto).

Zasady:
  1. `*.hoymiles_hit_*` -> `*.hoymiles_inverter_*` (przemianowanie portu).
     Referencja zostaje tylko wtedy, gdy odpowiednik istnieje w firmware.
  2. Reczna tabela mapowan (MANUAL) — tam, gdzie semantyka sie zmienila.
  3. Encje bez odpowiednika (silniki 1.5.8, stary scheduler) sa usuwane
     z konfiguracji kart; widoki calkowicie zalezne od silnikow sa wycinane.
  4. Wstawiane sa dwa nowe widoki: "Plan EMHASS" i "Ceny RCE".
"""
from __future__ import annotations

import json
import pathlib
import re

HERE = pathlib.Path(__file__).resolve().parent
RX_ENT = re.compile(
    r"^(?:sensor|binary_sensor|number|select|switch|text|datetime|input_boolean"
    r"|input_number|input_select|input_text|input_datetime|counter|timer|button"
    r"|script|automation|event)\.[a-z0-9_]+$"
)

# ---------------------------------------------------------------- mapowania
MANUAL = {
    # Tryb EMS: firmwareowy select "Tryb EMS" jest POWIERZCHNIA DO ZAPISU.
    # Most czyta zweryfikowany readback -> token maszynowy.
    "select.hoymiles_hit_ems_mode": "sensor.hoymiles_ems_hardware_mode",
    # Obciazenie: readback mostu (rejestr 2169) zamiast surowego overview.
    "sensor.hoymiles_hit_overview_load_active_power": "sensor.hoymiles_actual_load_power",
    # Prognoza PV: proxy 1.5.8 -> realne encje Solcast.
    "sensor.hoymiles_solcast_forecast_today": "sensor.solcast_pv_forecast_prognoza_na_dzisiaj",
    "sensor.hoymiles_solcast_forecast_tomorrow": "sensor.solcast_pv_forecast_prognoza_na_jutro",
    "sensor.hoymiles_solcast_forecast_remaining_today": "sensor.solcast_pv_forecast_pozostala_prognoza_na_dzis",
    # Moc znamionowa: helper balansowania zachowal nazwe z 1.5.8.
    "input_select.hoymiles_ems_inverter_rated_power_each": "input_select.hoymiles_rce_inverter_rated_power",
    # Flaga aktywnosci cyklu: w 1.5.8 input_boolean, w portcie binary_sensor.
    "input_boolean.hoymiles_battery_balancing_active": "binary_sensor.hoymiles_battery_balancing_active",
    # Dobowe zuzycie domu: helper 1.5.8 (srednia z 4 dni) / szyna mostu ->
    # energia z portu "load" falownika (rejestr zuzycia, po E6b).
    "sensor.hoymiles_load_average_4_days": "sensor.hoymiles_inverter_load_energy_use_today",
    "sensor.hoymiles_actual_load_energy_today": "sensor.hoymiles_inverter_load_energy_use_today",
    "sensor.hoymiles_actual_load_energy_total": "sensor.hoymiles_inverter_load_energy_use_total",
}

# Encje bez odpowiednika — silniki 1.5.8 i helpery starego schedulera.
DROP_EXACT = {
    "sensor.hoymiles_hit_ems_shared_inputs",
    "sensor.hoymiles_hit_ems_supervisor",
    "sensor.hoymiles_hit_ems_supervisor_canonical_plan",
    "sensor.hoymiles_hit_setup_status",
    "sensor.hoymiles_ems_baseline_energy_timeline",
    "sensor.hoymiles_grid_to_battery_today",
    "sensor.hoymiles_load_history_coverage",
    "sensor.hoymiles_night_load_average_4_days",
    "sensor.hoymiles_night_load_history_coverage",
    "binary_sensor.hoymiles_ems_export_allowed",
    "script.hoymiles_start_grid_charge",
    "script.hoymiles_start_grid_discharge",
    "script.hoymiles_stop_scheduled_cycle",
    "input_boolean.hoymiles_charge_schedule_enabled",
    "input_boolean.hoymiles_discharge_schedule_enabled",
    "input_datetime.hoymiles_charge_start",
    "input_datetime.hoymiles_discharge_start",
    "input_number.hoymiles_charge_duration",
    "input_number.hoymiles_discharge_duration",
    "timer.hoymiles_charge",
    "timer.hoymiles_discharge",
}
DROP_PREFIX = (
    "sensor.hoymiles_rce_",
    "sensor.hoymiles_rcm_",
    "sensor.hoymiles_rcem_",
    "sensor.hoymiles_tariff_",
    "sensor.hoymiles_hit_rce_",
    "sensor.hoymiles_hit_rcm_",
    "sensor.hoymiles_hit_tariff_",
    "input_boolean.hoymiles_rce_",
    "input_boolean.hoymiles_rcm_",
    "input_boolean.hoymiles_tariff_",
    "input_boolean.hoymiles_ems_supervisor_",
    "input_boolean.hoymiles_ems_policy_preference_",
    "input_boolean.hoymiles_ev_",
    "input_boolean.hoymiles_pv_charge_delay_",
    "input_boolean.hoymiles_sale_block_",
    "input_number.hoymiles_rce_",
    "input_number.hoymiles_rcm_",
    "input_number.hoymiles_tariff_",
    "input_number.hoymiles_ev_",
    "input_number.hoymiles_ems_battery_to_home_",
    "input_number.hoymiles_ems_fallback_",
    "input_number.hoymiles_ems_pv_to_battery_",
    "input_select.hoymiles_dynamic_sale_",
    "input_select.hoymiles_ems_supervisor_",
    "input_select.hoymiles_profit_",
    "input_select.hoymiles_pv_charge_delay_",
    "input_select.hoymiles_tariff_",
    "input_text.hoymiles_ems_pv_forecast_",
    "input_text.hoymiles_ev_",
    "input_text.hoymiles_tariff_",
    "input_datetime.hoymiles_sale_block_",
    "input_datetime.hoymiles_tariff_",
    "binary_sensor.hoymiles_rce_",
    "binary_sensor.hoymiles_rcem_",
    "binary_sensor.hoymiles_sale_block_",
    "binary_sensor.hoymiles_tariff_",
    "sensor.hoymiles_ems_push_notification_status",
)

# Widoki calkowicie zalezne od usunietych silnikow.
CUT_VIEWS = {
    "EMS",  # zastapiony przez nowy widok "Plan EMHASS"
    "Automatyka EMS",
    "Ustawienia EMS",
    "Sprzedaż dynamiczna",
    "Ładowanie taryfowe",
    "Ochrona napięciowa",
    "Zyski",
}

# Karty w sidebarze "Sterowanie" zalezne od starego schedulera / supervisora.
CUT_CARD_TITLES = {
    "Harmonogramy ręczne",
    "Bezpieczne zakończenie działania",
    "Sterowanie systemem",
}


def load() -> tuple[dict, set[str], set[str]]:
    doc = json.loads((HERE / "aurora_pl.json").read_text(encoding="utf-8"))
    firmware = set(json.loads((HERE / "firmware_entity_ids.json").read_text()))
    registry = set(
        (HERE / "registry_entity_ids.txt").read_text(encoding="utf-8").split()
    )
    return doc, firmware, registry


def is_dropped(entity: str) -> bool:
    if entity in DROP_EXACT:
        return True
    return any(entity.startswith(p) for p in DROP_PREFIX)


def resolve(entity: str, firmware: set[str], registry: set[str]) -> str | None:
    """Nowa nazwa encji albo None, gdy nie ma odpowiednika."""
    if is_dropped(entity):
        return None
    if entity in MANUAL:
        return MANUAL[entity]
    if entity in registry:
        return entity
    if ".hoymiles_hit_" in entity:
        dom, obj = entity.split(".", 1)
        renamed = f"{dom}.{obj.replace('hoymiles_hit_', 'hoymiles_inverter_')}"
        return renamed if renamed in firmware else None
    # nieznana encja zewnetrzna — zostawiamy (np. wallbox, energy wallet)
    return entity


def walk_strings(obj, fn):
    """Zastapuje wartosci stringow, ktore wygladaja jak encje."""
    if isinstance(obj, dict):
        return {k: walk_strings(v, fn) for k, v in obj.items()}
    if isinstance(obj, list):
        return [walk_strings(v, fn) for v in obj]
    if isinstance(obj, str) and RX_ENT.match(obj):
        return fn(obj)
    return obj


RX_ANY = re.compile(
    r"(?:sensor|binary_sensor|number|select|switch|text|datetime|input_boolean"
    r"|input_number|input_select|input_text|input_datetime|counter|timer|button"
    r"|script|automation)\.[a-z0-9_]+"
)


def rewrite_text(text: str, firmware, registry) -> tuple[str, bool]:
    """Podmienia encje wewnatrz tekstu (markdown/Jinja).

    Zwraca (tekst, czy_w_tekście_jest_encja_bez_odpowiednika).
    """
    missing = False

    def repl(m: re.Match) -> str:
        nonlocal missing
        entity = m.group(0)
        new = resolve(entity, firmware, registry)
        if new is None:
            missing = True
            return entity
        return new

    return RX_ANY.sub(repl, text), missing


def map_card(card: dict, firmware, registry, stats) -> dict | None:
    """Mapuje pojedyncza karte; None = do wyciecia."""
    if isinstance(card, dict):
        out: dict = {}
        for key, value in card.items():
            if isinstance(value, str):
                if RX_ENT.match(value):
                    new = resolve(value, firmware, registry)
                    if new is None:
                        stats["dropped"] += 1
                        continue
                    if new != value:
                        stats["mapped" if value in MANUAL else "renamed"] += 1
                    out[key] = new
                    continue
                new_text, missing = rewrite_text(value, firmware, registry)
                if missing:
                    stats["dropped"] += 1
                    return None  # karta opiera sie na usunietej encji
                out[key] = new_text
                continue
            if isinstance(value, list):
                items = []
                for item in value:
                    if isinstance(item, dict):
                        mapped = map_card(item, firmware, registry, stats)
                        if mapped is None:
                            stats["dropped"] += 1
                            continue
                        items.append(mapped)
                        continue
                    if isinstance(item, str):
                        if RX_ENT.match(item):
                            new = resolve(item, firmware, registry)
                            if new is None:
                                stats["dropped"] += 1
                                continue
                            if new != item:
                                stats["mapped" if item in MANUAL else "renamed"] += 1
                            item = new
                        new_text, missing = rewrite_text(item, firmware, registry)
                        if missing:
                            stats["dropped"] += 1
                            continue
                        item = new_text
                    items.append(item)
                out[key] = items
                continue
            if isinstance(value, dict):
                mapped = map_card(value, firmware, registry, stats)
                if mapped is None:
                    return None
                out[key] = mapped
                continue
            out[key] = value
        # puste listy encji -> karta bez sensu
        if out.get("type", "").endswith("entities-card") and not out.get("entities"):
            return None
        return out
    return card


def main() -> None:
    doc, firmware, registry = load()
    stats = {
        "renamed": 0,
        "mapped": 0,
        "dropped": 0,
        "kept": 0,
    }
    dropped_by_view: dict[str, list[str]] = {}

    def mapper_unused(entity: str) -> str:
        raise NotImplementedError

    new_views = []
    for view in doc["views"]:
        title = view.get("title", "")
        if title in CUT_VIEWS:
            dropped_by_view[title] = ["<widok wyciety: silniki 1.5.8>"]
            continue
        cards = []
        for card in view.get("cards", []):
            ctitle = card.get("title") or card.get("name") or ""
            if ctitle in CUT_CARD_TITLES:
                dropped_by_view.setdefault(title, []).append(f"karta: {ctitle}")
                continue
            mapped = map_card(card, firmware, registry, stats)
            if mapped is None:
                dropped_by_view.setdefault(title, []).append(
                    f"karta odwolujaca sie do usunietej encji: {ctitle or card.get('type')}"
                )
                continue
            cards.append(mapped)
        # puste vertical-stack po wycięciu zawartości
        cards = [
            c
            for c in cards
            if not (
                c.get("type") == "vertical-stack" and not c.get("cards")
            )
        ]
        v = dict(view)
        v["cards"] = cards
        new_views.append(v)

    # --- nowe widoki ---------------------------------------------------
    plan_view = {
        "title": "Plan EMHASS",
        "path": "plan-emhass",
        "type": "panel",
        "badges": [],
        "cards": [
            {
                "type": "vertical-stack",
                "cards": [
                    {
                        "type": "custom:hoymiles-aurora-status-card",
                        "system_entity": "sensor.hoymiles_inverter_overview_system_work_status",
                        "inverter_entity": "sensor.hoymiles_inverter_inverter_work_status",
                        "meter_entity": "sensor.hoymiles_inverter_meter_link_status",
                        "battery_entity": "sensor.hoymiles_inverter_battery_link_status",
                        "parallel_entity": "sensor.hoymiles_inverter_parallel_ems_control_status",
                        "setup_entity": None,
                        "alarm_entities": [],
                        "details_path": "stany-alarmy",
                    },
                    {
                        "type": "custom:hoymiles-zebra-entities-card",
                        "title": "Stan mostu",
                        "state_color": True,
                        "entities": [
                            {
                                "entity": "sensor.emhass_hm_bridge_plan",
                                "name": "Plan (self_use / grid_charge / grid_discharge / standby)",
                            },
                            {
                                "entity": "sensor.emhass_hm_bridge_status",
                                "name": "Status (ready / degraded:…)",
                            },
                            {
                                "entity": "sensor.hoymiles_ems_hardware_mode",
                                "name": "Tryb EMS — zweryfikowany readback",
                            },
                            {
                                "entity": "sensor.hoymiles_ems_control_owner",
                                "name": "Właściciel sterowania EMS",
                            },
                            {
                                "entity": "binary_sensor.hoymiles_ems_control_conflict",
                                "name": "Konflikt właścicieli",
                            },
                            {
                                "entity": "binary_sensor.hoymiles_ems_execution_ready",
                                "name": "Gotowość do wykonania",
                            },
                            {
                                "entity": "binary_sensor.emhass_hm_bridge_write_active",
                                "name": "Trwa zapis",
                            },
                            {
                                "entity": "sensor.hoymiles_actual_load_power",
                                "name": "Obciążenie (readback 2169)",
                            },
                            {
                                "entity": "switch.emhass_hm_bridge_armed",
                                "name": "Most uzbrojony",
                            },
                            {
                                "entity": "number.emhass_hm_bridge_soc_floor_percent",
                                "name": "Podłoga SOC [%]",
                            },
                        ],
                    },
                    {
                        "type": "custom:hoymiles-zebra-entities-card",
                        "title": "Balansowanie magazynu",
                        "state_color": True,
                        "entities": [
                            {
                                "entity": "sensor.hoymiles_battery_balancing_status",
                                "name": "Status cyklu",
                            },
                            {
                                "entity": "binary_sensor.hoymiles_battery_balancing_active",
                                "name": "Cykl aktywny",
                            },
                            {
                                "entity": "input_boolean.hoymiles_battery_balancing_enabled",
                                "name": "Automatyka włączona",
                            },
                            {
                                "entity": "sensor.hoymiles_battery_balancing_next_run",
                                "name": "Następny cykl",
                            },
                            {
                                "entity": "input_number.hoymiles_battery_balancing_interval_days",
                                "name": "Odstęp między cyklami [dni]",
                            },
                            {
                                "entity": "input_number.hoymiles_battery_balancing_hold_hours",
                                "name": "Czas trwania [h]",
                            },
                            {
                                "entity": "input_select.hoymiles_rce_inverter_rated_power",
                                "name": "Moc znamionowa falownika",
                            },
                            {
                                "entity": "sensor.hoymiles_battery_balancing_slow_charge_power",
                                "name": "Moc ładowania (cel)",
                            },
                        ],
                    },
                ],
            }
        ],
    }
    ceny_view = {
        "title": "Ceny RCE",
        "path": "ceny-rce",
        "type": "panel",
        "badges": [],
        "cards": [
            {
                "type": "vertical-stack",
                "cards": [
                    {
                        "type": "custom:hoymiles-aurora-history-card",
                        "title": "Ceny RCE — 48 godzin",
                        "hours_to_show": 48,
                        "value_mode": "raw",
                        "unit": "zł/kWh",
                        "digits": 4,
                        "entities": [
                            {
                                "entity": "sensor.energy_wallet_aktualna_cena_sprzedazy",
                                "name": "Cena sprzedaży (RCE)",
                                "color": "#00B0FF",
                            },
                            {
                                "entity": "sensor.energy_wallet_aktualna_cena_zakupu",
                                "name": "Cena zakupu",
                                "color": "#FFD600",
                            },
                        ],
                    },
                    {
                        "type": "custom:hoymiles-zebra-entities-card",
                        "title": "Warstwa cen mostu",
                        "state_color": True,
                        "entities": [
                            {
                                "entity": "sensor.emhass_hm_bridge_price_status",
                                "name": "Stan warstwy cen (ceny bieżące w atrybutach)",
                            },
                            {
                                "entity": "sensor.energy_wallet_aktualna_cena_sprzedazy",
                                "name": "Cena sprzedaży (RCE)",
                            },
                            {
                                "entity": "sensor.energy_wallet_aktualna_cena_zakupu",
                                "name": "Cena zakupu",
                            },
                            {
                                "entity": "sensor.emhass_hm_bridge_plan",
                                "name": "Plan EMHASS",
                            },
                            {
                                "entity": "sensor.emhass_hm_bridge_status",
                                "name": "Status mostu",
                            },
                            {
                                "entity": "sensor.emhass_hm_bridge_writes_today",
                                "name": "Zapisy dzisiaj",
                            },
                            {
                                "entity": "sensor.emhass_hm_bridge_last_write",
                                "name": "Ostatni zapis",
                            },
                            {
                                "entity": "switch.emhass_hm_bridge_armed",
                                "name": "Most uzbrojony (zapis do EMS)",
                            },
                            {
                                "entity": "switch.emhass_hm_bridge_auto_arm",
                                "name": "Auto-uzbrojenie po starcie HA",
                            },
                        ],
                    },
                ],
            }
        ],
    }
    # nowe widoki wstawiamy po "Przeglad"
    out_views = []
    for v in new_views:
        out_views.append(v)
        if v.get("title") == "Przegląd":
            out_views.append(plan_view)
            out_views.append(ceny_view)

    # --- nowy widok: konfiguracja Energy Wallet ----------------------------
    wallet_view = {
        "title": "Konfiguracja",
        "path": "energy-wallet",
        "type": "panel",
        "badges": [],
        "cards": [
            {
                "type": "vertical-stack",
                "cards": [
                    {
                        "type": "custom:hoymiles-zebra-entities-card",
                        "title": "Taryfa i pomiar",
                        "state_color": True,
                        "entities": [
                            {
                                "entity": "select.emhass_hm_bridge_wallet_seller",
                                "name": "Sprzedawca",
                            },
                            {
                                "entity": "select.emhass_hm_bridge_wallet_tariff_group",
                                "name": "Grupa taryfowa",
                            },
                            {
                                "entity": "select.emhass_hm_bridge_wallet_dso",
                                "name": "Operator dystrybucji (DSO)",
                            },
                            {
                                "entity": "select.emhass_hm_bridge_wallet_phases",
                                "name": "Liczba faz przyłącza",
                            },
                            {
                                "entity": "select.emhass_hm_bridge_wallet_capacity_tier",
                                "name": "Roczne zużycie (opłata mocowa)",
                            },
                            {
                                "entity": "select.emhass_hm_bridge_wallet_sale_mode",
                                "name": "Rozliczenie oddanej energii",
                            },
                            {
                                "entity": "switch.emhass_hm_bridge_wallet_dynamic",
                                "name": "Cena dynamiczna (gieldowa)",
                            },
                            {
                                "entity": "text.emhass_hm_bridge_wallet_import_entity",
                                "name": "Energia kupiona (pobór z sieci)",
                            },
                            {
                                "entity": "text.emhass_hm_bridge_wallet_export_entity",
                                "name": "Energia sprzedana (oddanie do sieci)",
                            },
                        ],
                    },
                    {
                        "type": "custom:hoymiles-zebra-entities-card",
                        "title": "Ładowarka EV",
                        "state_color": True,
                        "entities": [
                            {
                                "entity": "sensor.emhass_hm_bridge_ev_power",
                                "name": "Moc ładowarki (zmierzona)",
                            },
                        ],
                    },
                ],
            }
        ],
    }

    # --- widok EV: plan ladowania z EMHASS ---------------------------------
    ev_view = {
        "title": "EV — ładowanie",
        "path": "ev",
        "type": "panel",
        "badges": [],
        "cards": [
            {
                "type": "vertical-stack",
                "cards": [
                    {
                        "type": "custom:hoymiles-aurora-frame-card",
                        "accent": "battery",
                        "card": {
                            "type": "entities",
                            "title": "Stan ładowania",
                            "show_header_toggle": False,
                            "entities": [
                                {
                                    "entity": "switch.emhass_hm_bridge_ev_auto",
                                    "name": "Automatycznie wg planu EMHASS",
                                },
                                {
                                    "entity": "sensor.p_deferrable0",
                                    "name": "Moc ładowania (plan EMHASS)",
                                },
                                {
                                    "entity": "sensor.p_deferrable0_state",
                                    "name": "Polecenie ładowania (EMHASS)",
                                },
                                {
                                    "entity": "sensor.emhass_hm_bridge_ev_power",
                                    "name": "Moc ładowarki (zmierzona)",
                                },
                                {
                                    "entity": "sensor.emhass_hm_bridge_plan",
                                    "name": "Plan mostu",
                                },
                                {
                                    "entity": "sensor.emhass_hm_bridge_status",
                                    "name": "Status mostu",
                                },
                                {
                                    "entity": "sensor.energy_wallet_aktualna_cena_zakupu",
                                    "name": "Cena zakupu",
                                },
                                {
                                    "entity": "sensor.energy_wallet_aktualna_cena_sprzedazy",
                                    "name": "Cena sprzedaży RCE",
                                },
                            ],
                        },
                    },
                    {
                        "type": "custom:hoymiles-aurora-frame-card",
                        "accent": "battery",
                        "card": {
                            "type": "markdown",
                            "title": "Plan ładowania — kolejne kroki",
                            "content": (
                                "{% set sch = state_attr("
                                "'sensor.p_deferrable0', 'deferrables_schedule') or [] %}\n"
                                "{% set ns = namespace(lad=[]) %}\n"
                                "{% for s in sch %}\n"
                                "{% if s.p_deferrable0 | float(0) > 0 %}\n"
                                "{% set ns.lad = ns.lad + [s] %}\n"
                                "{% endif %}\n"
                                "{% endfor %}\n"
                                "{% set lad = ns.lad %}\n"
                                "{% if sch | length == 0 %}\n"
                                "Brak planu ładowania — encja "
                                "`sensor.p_deferrable0` nie ma atrybutu "
                                "`deferrables_schedule`.\n"
                                "{% elif lad | length == 0 %}\n"
                                "W najbliższym horyzoncie plan **nie przewiduje "
                                "ładowania** — stawka zbyt wysoka, żeby "
                                "zmieścić przebieg w limicie kosztu "
                                "(35 zł).\n"
                                "{% else %}\n"
                                "Ładowanie zaplanowane na **"
                                "{{ lad | length * 0.5 | round(1) }} h** "
                                "({{ (lad | map(attribute='p_deferrable0') | map('float')"
                                " | sum) * 0.5 / 1000 | round(1) }} kWh), "
                                "{{ lad[0].date[11:16] }}–"
                                "{{ lad[-1].date[11:16] }}.\n\n"
                                "| godzina | moc | stan |\n"
                                "|---|---|---|\n"
                                "{% for s in lad[:8] -%}\n"
                                "| {{ as_datetime(s.date).strftime('%H:%M') }}"
                                " | {{ (s.p_deferrable0 | float(0) / 1000) | round(1) }} kW"
                                " | ładuje |\n"
                                "{% endfor -%}\n"
                                "{% if lad | length > 8 %}\n"
                                "\n… i {{ lad | length - 8 }} dalszych kroków.\n"
                                "{% endif %}\n"
                                "{% endif %}"
                            ),
                        },
                    },
                    {
                        "type": "custom:hoymiles-aurora-frame-card",
                        "accent": "neutral",
                        "card": {
                            "type": "markdown",
                            "title": "Jak to jest ustawione",
                            "content": (
                                "EV jest **obciążeniem oddeferrable** w EMHASS-ie:\n\n"
                                "- moc znamionowa ładowarki: **7,4 kW**\n"
                                "- budżet dobowy: **7 h** (maks. **52 kWh**)\n"
                                "- maksymalny koszt całego przebiegu: **35 zł** "
                                "(przy stawce 0,5863 zł/kWh wychodzi ok. 30 zł)\n\n"
                                "**EMHASS nie zna okna godzinowego** dla obciążenia "
                                "oddeferrable — dostaje budżet energii (moc × "
                                "godziny) i limit kosztu, a sam wybiera kroki. "
                                "Limit kosztu pilnuje, żeby przebieg zmieścił się w "
                                "najtańszej strefie doby — konkretne okno "
                                "ładowania widać w tabeli powyżej. Gdy strefa "
                                "tania się kurczy, limit blokuje ładowanie.\n\n"
                                "Encja włączania ładowarki i encja z aktualną "
                                "mocą są w widoku **Konfiguracja**; "
                                "przełącznik automatycznego sterowania — tutaj, "
                                "w karcie **Stan ładowania**. Gdy przełącznik jest "
                                "włączony, most włącza wskazaną encję, gdy plan "
                                "przewiduje ładowanie, i wyłącza ją przy postoju."
                            ),
                        },
                    },
                ],
            }
        ],
    }

    out = {"title": "EMHASS ↔ Hoymiles (most)", "views": out_views}
    # --- karta "Przeglad": podlaczenie do semantyki mostu -------------------
    for view in out_views:
        if view.get("title") != "Przegląd":
            continue
        card = view["cards"][0]
        card.update(
            {
                # trajektoria planu EMHASS (nastepne bloki)
                "canonical_timeline_entity": "sensor.emhass_hm_bridge_plan_timeline",
                # stan mostu + wykonanie planu
                "supervisor_entity": "sensor.emhass_hm_bridge_status",
                "supervisor_mode_entity": "switch.emhass_hm_bridge_armed",
                "control_conflict_entity": "binary_sensor.hoymiles_ems_control_conflict",
                # przycisk "Otworz EMS" -> widok "Plan EMHASS"
                "ems_path": "plan-emhass",
            }
        )
    # --- widok konfiguracji Energy Wallet ----------------------------------
    for index, view in enumerate(out_views):
        if view.get("title") == "Ceny RCE":
            out_views.insert(index + 1, wallet_view)
            break
    # --- widok EV ----------------------------------------------------------
    for index, view in enumerate(out_views):
        if view.get("title") == "Konfiguracja":
            out_views.insert(index + 1, ev_view)
            break
    (HERE / "dashboard.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    report = {
        "stats": stats,
        "wyciete_widoki": sorted(CUT_VIEWS),
        "wyciete_karty": dropped_by_view,
        "widoki": [
            {"tytul": v.get("title"), "typ": v.get("type"), "kart": len(v.get("cards", []))}
            for v in out_views
        ],
    }
    (HERE / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(report, ensure_ascii=False, indent=2)[:3000])


if __name__ == "__main__":
    main()
