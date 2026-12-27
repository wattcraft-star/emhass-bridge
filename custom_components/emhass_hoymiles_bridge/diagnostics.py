"""Natywna diagnostyka HA dla mostu EMHASS ↔ Hoymiles.

Dostępne w UI: Ustawienia → Urządzenia i usługi → EMHASS Hoymiles Bridge
→ ⋮ → Pobierz diagnostykę. Dane wrażliwe (token EMHASS) są maskowane.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import CONF_EMHASS_API_TOKEN, DOMAIN, ENTITY_PLAN

TO_REDACT = {
    CONF_EMHASS_API_TOKEN,
    "emhass_api_token",
    "token",
    "api_key",
    "password",
    "secret",
}

_VERSION = json.loads(
    Path(__file__).with_name("manifest.json").read_text(encoding="utf-8")
).get("version")


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ConfigEntry
) -> dict[str, Any]:
    """Zwróć zredagowany stan mostu do pobrania z interfejsu HA."""
    hub = hass.data[DOMAIN][entry.entry_id]
    config = {**entry.data, **entry.options}
    plan = hass.states.get(ENTITY_PLAN)
    return {
        "version": _VERSION,
        "entry": {
            "title": entry.title,
            "state": str(entry.state),
            "config": async_redact_data(config, TO_REDACT),
        },
        "write_status": hub.write_status(),
        "eeprom_stats": hub.eeprom_summary(),
        "decisions": hub.decisions(),
        "contract_validation": hub.contract_validation(),
        "cost_function": hub.cost_function,
        "emhass_summary": hub.last_emhass_result(),
        # Bez plan_timeline — jego atrybuty >16 KB zanieczyszczają bazę.
        "plan": (
            {
                "state": plan.state,
                "attributes": async_redact_data(dict(plan.attributes), TO_REDACT),
            }
            if plan is not None
            else None
        ),
    }
