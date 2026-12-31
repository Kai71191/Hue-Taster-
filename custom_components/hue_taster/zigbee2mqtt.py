"""Taster aus Zigbee2MQTT: Geräteliste lesen und Tastendrücke empfangen.

Gebraucht werden nur die normalen MQTT-Themen von Zigbee2MQTT. Die
experimentellen Event-Entitäten müssen dafür nicht eingeschaltet sein.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import json
import logging
import re
from typing import Any

from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback

_LOGGER = logging.getLogger(__name__)

MQTT_DOMAIN = "mqtt"
LIST_SUFFIX = "/bridge/devices"
# Der Name des Netzwerks ist frei wählbar und darf einen Schrägstrich enthalten
LIST_TOPICS = (f"+{LIST_SUFFIX}", f"+/+{LIST_SUFFIX}")
LIST_TIMEOUT = 3

_ACTION = re.compile(
    r"^(on|up|down|off|left|right|button_(\d))_(press|press_release|hold|hold_release)$"
)
# Reihenfolge von oben nach unten, wie auf der Hue Bridge
_NUMBERS = {"on": "1", "up": "2", "down": "3", "off": "4", "left": "1", "right": "2"}

type PressCallback = Callable[[str, str, dict[str, Any]], None]


def parse_action(action: Any) -> tuple[str, str] | None:
    """„up_hold_release“ → („2“, „hold_release“)."""
    if not isinstance(action, str) or not (match := _ACTION.match(action)):
        return None
    return match[2] or _NUMBERS[match[1]], match[3]


def layout_from_actions(actions: list[Any]) -> dict[str, dict[str, Any]]:
    """Tasten und Druckarten aus den Aktionen eines Geräts."""
    found: dict[str, set[str]] = {}
    for action in actions:
        if parsed := parse_action(action):
            found.setdefault(parsed[0], set()).add(parsed[1])
    layout = {}
    for key, kinds in sorted(found.items()):
        types = []
        if "press" in kinds:
            types.append("initial_press")
        if "press_release" in kinds:
            types.append("short_release")
        if "hold" in kinds:
            types += ["long_press", "repeat"]
        if "hold_release" in kinds:
            types.append("long_release")
        layout[key] = {"types": types}
    return layout


def _actions(device: dict[str, Any]) -> list[Any]:
    for expose in (device.get("definition") or {}).get("exposes") or []:
        if expose.get("property") == "action":
            return expose.get("values") or []
    return []


class Zigbee2Mqtt:
    """Verbindung zu einer oder mehreren Zigbee2MQTT-Installationen."""

    def __init__(self, hass: HomeAssistant, on_change: Callable[[], None]) -> None:
        self.hass = hass
        self.devices: dict[str, dict[str, Any]] = {}
        self._on_change = on_change
        self._lock = asyncio.Lock()
        self._listed = asyncio.Event()
        self._unsub_lists: list[CALLBACK_TYPE] = []
        self._watched: dict[str, tuple[str, PressCallback]] = {}
        self._topics: dict[str, tuple[str, CALLBACK_TYPE]] = {}
        self._holding: set[tuple[str, str]] = set()

    async def async_start(self) -> bool:
        """Anmelden, sobald MQTT da ist. Mehrfacher Aufruf schadet nicht."""
        if not self.hass.config_entries.async_entries(MQTT_DOMAIN):
            return False
        # Erst hier laden: ohne MQTT fehlt die Bibliothek unter Umständen
        from homeassistant.components import mqtt  # noqa: PLC0415

        async with self._lock:
            if self._unsub_lists:
                return True
            if not await mqtt.async_wait_for_mqtt_client(self.hass):
                return False
            for topic in LIST_TOPICS:
                self._unsub_lists.append(
                    await mqtt.async_subscribe(self.hass, topic, self._async_list)
                )
        await self._async_sync()
        return True

    async def async_list(self) -> list[dict[str, Any]]:
        """Alle Taster; kurz warten, falls die Liste gerade erst unterwegs ist."""
        if await self.async_start() and not self._listed.is_set():
            try:
                async with asyncio.timeout(LIST_TIMEOUT):
                    await self._listed.wait()
            except TimeoutError:
                pass
        return list(self.devices.values())

    @callback
    def async_stop(self) -> None:
        """Alles abmelden."""
        for unsub in self._unsub_lists:
            unsub()
        self._unsub_lists.clear()
        for _, unsub in self._topics.values():
            unsub()
        self._topics.clear()
        self._watched.clear()

    @callback
    def _async_list(self, msg: Any) -> None:
        """Gerätelisten kommen beim Anmelden und nach jeder Änderung."""
        try:
            listed = json.loads(msg.payload)
        except ValueError:
            return
        if not isinstance(listed, list):
            return
        base = msg.topic.removesuffix(LIST_SUFFIX)
        devices = {k: v for k, v in self.devices.items() if v["base"] != base}
        for device in listed:
            layout = layout_from_actions(_actions(device))
            if not layout or device.get("disabled"):
                continue
            ieee, name = device["ieee_address"], device["friendly_name"]
            devices[ieee] = {
                "ieee": ieee,
                "base": base,
                "name": name,
                "topic": f"{base}/{name}",
                "model": (device.get("definition") or {}).get("description"),
                "layout": layout,
            }
        self._listed.set()
        if devices != self.devices:
            self.devices = devices
            self.hass.async_create_task(self._async_sync(), "hue_taster z2m sync")
            self._on_change()

    # --- Tastendrücke ----------------------------------------------------------

    async def async_watch(self, ieee: str, topic: str, pressed: PressCallback) -> None:
        """Auf einen Taster hören. Der Name darf sich später ändern."""
        self._watched[ieee] = (topic, pressed)
        await self._async_sync()

    async def async_unwatch(self, ieee: str) -> None:
        """Nicht mehr auf einen Taster hören."""
        self._watched.pop(ieee, None)
        await self._async_sync()

    async def _async_sync(self) -> None:
        """Angemeldete Themen an Tasterliste und Namen anpassen."""
        if not self._unsub_lists:
            return
        from homeassistant.components import mqtt  # noqa: PLC0415

        async with self._lock:
            wanted = {
                ieee: self.devices.get(ieee, {}).get("topic", topic)
                for ieee, (topic, _) in self._watched.items()
            }
            for ieee, (topic, unsub) in list(self._topics.items()):
                if wanted.get(ieee) != topic:
                    unsub()
                    del self._topics[ieee]
            for ieee, topic in wanted.items():
                if ieee in self._topics:
                    continue

                @callback
                def received(msg: Any, ieee: str = ieee) -> None:
                    self._async_message(ieee, msg)

                self._topics[ieee] = (
                    topic,
                    await mqtt.async_subscribe(self.hass, topic, received),
                )

    @callback
    def _async_message(self, ieee: str, msg: Any) -> None:
        # Gespeicherte Nachrichten sind alte Tastendrücke
        if msg.retain or ieee not in self._watched:
            return
        try:
            payload = json.loads(msg.payload)
        except ValueError:
            return
        if not isinstance(payload, dict):
            return
        if (parsed := parse_action(payload.get("action"))) is None:
            return
        key, action = parsed
        slot = (ieee, key)
        if action == "hold":
            # Beim Halten sendet der Taster immer wieder „hold“
            kind = "repeat" if slot in self._holding else "long_press"
            self._holding.add(slot)
        else:
            self._holding.discard(slot)
            kind = {
                "press": "initial_press",
                "press_release": "short_release",
                "hold_release": "long_release",
            }[action]
        self._watched[ieee][1](key, kind, {"action": payload["action"]})
