"""Tastendrücke im Logbuch lesbar machen."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from homeassistant.components.logbook import (
    LOGBOOK_ENTRY_ICON,
    LOGBOOK_ENTRY_MESSAGE,
    LOGBOOK_ENTRY_NAME,
)
from homeassistant.core import HomeAssistant, callback

from .const import DOMAIN, EVENT_TRIGGERED, kind_name


@callback
def async_describe_events(
    hass: HomeAssistant,
    async_describe_event: Callable[[str, str, Callable[[Any], dict[str, Any]]], None],
) -> None:
    """Ereignis beschreiben, damit bei Lampen der auslösende Taster steht."""

    @callback
    def describe(event: Any) -> dict[str, Any]:
        data = event.data
        kind = kind_name(str(data.get("type")))
        return {
            LOGBOOK_ENTRY_NAME: data.get("name"),
            LOGBOOK_ENTRY_MESSAGE: f"Taste {data.get('key')}: {kind}",
            LOGBOOK_ENTRY_ICON: "mdi:light-switch",
        }

    async_describe_event(DOMAIN, EVENT_TRIGGERED, describe)
