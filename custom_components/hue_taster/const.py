"""Konstanten für Hue Taster."""

from __future__ import annotations

from typing import Final

DOMAIN: Final = "hue_taster"
NAME: Final = "Hue Taster"
PANEL_URL: Final = "hue-taster"
CONF_PANEL: Final = "panel"

HUE_DOMAIN: Final = "hue"
HUE_EVENT: Final = "hue_event"

SOURCE_HUE: Final = "hue"
SOURCE_Z2M: Final = "z2m"
SOURCE_ENTITIES: Final = "entities"

SIGNAL_MESSAGE: Final = f"{DOMAIN}_message"
EVENT_TRIGGERED: Final = f"{DOMAIN}_triggered"

STORAGE_VERSION: Final = 1

# Reihenfolge wie beim Drücken, Namen wie in der Hue-Integration
EVENT_TYPES: Final = {
    "initial_press": "Erstes Drücken",
    "short_release": "Kurzes Drücken",
    "long_press": "Langes Drücken",
    "repeat": "Wiederholung",
    "long_release": "Langes Loslassen",
    "double_short_release": "Doppeltes Drücken",
}

MODE_RESTART: Final = "restart"
MODE_SINGLE: Final = "single"
MODE_QUEUED: Final = "queued"
MODE_PARALLEL: Final = "parallel"
MODES: Final = (MODE_RESTART, MODE_SINGLE, MODE_QUEUED, MODE_PARALLEL)


def kind_name(kind: str) -> str:
    """Lesbarer Name, auch für Druckarten fremder Integrationen."""
    return EVENT_TYPES.get(kind, kind.replace("_", " "))
