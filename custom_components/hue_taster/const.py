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

# In der Reihenfolge des Drückens: die Druckarten von Hue und dazwischen die
# einheitlichen, die Home Assistant für Event-Entitäten vorsieht
EVENT_TYPES: Final = {
    "initial_press": "Erstes Drücken",
    "press_start": "Erstes Drücken",
    "short_release": "Kurzes Drücken",
    "single_press": "Kurzes Drücken",
    "press_end": "Loslassen",
    "double_short_release": "Doppeltes Drücken",
    "multi_press": "Mehrfaches Drücken",
    "long_press": "Langes Drücken",
    "long_press_start": "Langes Drücken",
    "repeat": "Gedrückt halten",
    "long_release": "Langes Loslassen",
    "long_press_end": "Langes Loslassen",
}

REPEAT: Final = "repeat"
PRESS_STARTS: Final = ("initial_press", "press_start")
# Damit beginnt und endet das Gedrückthalten, je nach Hersteller
HOLD_STARTS: Final = ("long_press", "long_press_start")
HOLD_ENDS: Final = ("long_release", "long_press_end")
# Sekunden zwischen zwei Wiederholungen, wenn der Taster selbst keine sendet
DEFAULT_INTERVAL: Final = 0.5
MIN_INTERVAL: Final = 0.2
MAX_INTERVAL: Final = 10

MODE_RESTART: Final = "restart"
MODE_SINGLE: Final = "single"
MODE_QUEUED: Final = "queued"
MODE_PARALLEL: Final = "parallel"
MODES: Final = (MODE_RESTART, MODE_SINGLE, MODE_QUEUED, MODE_PARALLEL)


def kind_name(kind: str) -> str:
    """Lesbarer Name, auch für Druckarten fremder Integrationen."""
    return EVENT_TYPES.get(kind, kind.replace("_", " "))
