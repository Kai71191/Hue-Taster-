"""Taster finden und ihre Tasten auslesen, egal woher sie kommen.

Eine Quelle ist eines von:
  {"kind": "hue", "device_id": …}
  {"kind": "z2m", "ieee": …, "topic": …}
  {"kind": "entities", "entities": {"1": …, "2": …}}
"""

from __future__ import annotations

from enum import Enum
from typing import Any

from homeassistant.components.device_automation import (
    DeviceAutomationType,
    async_get_device_automations,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import (
    area_registry as ar,
    device_registry as dr,
    entity_registry as er,
)

from .const import (
    EVENT_TYPES,
    HOLD_ENDS,
    HOLD_STARTS,
    HUE_DOMAIN,
    REPEAT,
    SOURCE_ENTITIES,
    SOURCE_HUE,
    SOURCE_Z2M,
)
from .zigbee2mqtt import MQTT_DOMAIN

type Source = dict[str, Any]
type Layout = dict[str, dict[str, Any]]


def _plain(value: Any) -> str:
    return str(value.value if isinstance(value, Enum) else value)


def sort_kinds(kinds: list[str]) -> list[str]:
    """Bekannte Druckarten zuerst und in der Reihenfolge des Drückens."""
    order = list(EVENT_TYPES)
    return sorted(
        kinds, key=lambda k: (order.index(k) if k in order else len(order), k)
    )


async def async_hue_layout(hass: HomeAssistant, device_id: str) -> Layout:
    """Tasten und Druckarten, so wie Home Assistant sie als Auslöser anbietet."""
    try:
        found = await async_get_device_automations(
            hass, DeviceAutomationType.TRIGGER, [device_id]
        )
    except HomeAssistantError:
        return {}
    layout: Layout = {}
    for trigger in found.get(device_id, []):
        key, kind = _plain(trigger.get("subtype")), _plain(trigger.get("type"))
        # Nur echte Tasten; der Drehring des Tap Dial hat keine Nummer
        if (
            trigger.get("domain") != HUE_DOMAIN
            or not key.isdigit()
            or kind not in EVENT_TYPES
        ):
            continue
        entry = layout.setdefault(
            key, {"unique_id": trigger.get("unique_id"), "types": []}
        )
        if kind not in entry["types"]:
            entry["types"].append(kind)
    for entry in layout.values():
        entry["types"] = sort_kinds(entry["types"])
    return dict(sorted(layout.items(), key=lambda item: int(item[0])))


@callback
def async_entity_id(hass: HomeAssistant, value: str) -> str:
    """Aktuelle Entitäts-ID, auch nach dem Umbenennen."""
    return er.async_resolve_entity_id(er.async_get(hass), value) or value


@callback
def async_entities_layout(hass: HomeAssistant, entities: dict[str, str]) -> Layout:
    """Druckarten, die jede einzelne Event-Entität melden kann."""
    layout: Layout = {}
    for key, value in sorted(entities.items(), key=lambda item: int(item[0])):
        entity_id = async_entity_id(hass, value)
        types: Any = None
        if state := hass.states.get(entity_id):
            types = state.attributes.get("event_types")
        if not types and (entry := er.async_get(hass).async_get(entity_id)):
            types = (entry.capabilities or {}).get("event_types")
        kinds = [str(kind) for kind in types or []]
        # Beginn und Ende reichen, die Wiederholung dazwischen zählen wir selbst
        timer = REPEAT not in kinds and bool(
            {*HOLD_STARTS} & {*kinds} and {*HOLD_ENDS} & {*kinds}
        )
        layout[key] = {"types": sort_kinds([*kinds, REPEAT] if timer else kinds)}
        if timer:
            layout[key]["timer"] = True
    return layout


@callback
def async_device_id(hass: HomeAssistant, source: Source) -> str | None:
    """Gerät in Home Assistant, das zu einer Quelle gehört."""
    if source["kind"] == SOURCE_HUE:
        return source["device_id"]
    if source["kind"] == SOURCE_Z2M:
        registry = dr.async_get(hass)
        for entry in hass.config_entries.async_entries(MQTT_DOMAIN):
            if device := registry.async_get_device_by_identifier(
                (MQTT_DOMAIN, f"zigbee2mqtt_{source['ieee']}"), entry.entry_id
            ):
                return device.id
        return None
    first = next(iter(source["entities"].values()))
    entry = er.async_get(hass).async_get(async_entity_id(hass, first))
    return entry.device_id if entry else None


@callback
def async_describe(hass: HomeAssistant, source: Source) -> dict[str, Any]:
    """Name, Bereich und Modell für die Anzeige."""
    device_id = async_device_id(hass, source)
    device = dr.async_get(hass).async_get(device_id) if device_id else None
    area = None
    if device and device.area_id:
        area = ar.async_get(hass).async_get_area(device.area_id)
    missing = device is None
    if source["kind"] == SOURCE_ENTITIES:
        missing = all(
            hass.states.get(async_entity_id(hass, value)) is None
            for value in source["entities"].values()
        )
    return {
        "device_name": (device.name_by_user or device.name) if device else None,
        "area": area.name if area else None,
        "area_id": area.id if area else None,
        "model": device.model if device else None,
        "missing": missing,
    }


@callback
def async_battery(hass: HomeAssistant, source: Source) -> str | None:
    """Sensor mit dem Batteriestand des Tasters."""
    if (device_id := async_device_id(hass, source)) is None:
        return None
    for entry in er.async_entries_for_device(er.async_get(hass), device_id):
        if (
            entry.domain == "sensor"
            and (entry.device_class or entry.original_device_class) == "battery"
        ):
            return entry.entity_id
    return None


@callback
def async_key_entities(
    hass: HomeAssistant, source: Source, layout: Layout
) -> dict[str, str]:
    """Je Taste eine Entität, an der sich die Erreichbarkeit ablesen lässt."""
    registry = er.async_get(hass)
    if source["kind"] == SOURCE_ENTITIES:
        return {k: async_entity_id(hass, v) for k, v in source["entities"].items()}
    if source["kind"] == SOURCE_HUE:
        found = {
            key: registry.async_get_entity_id("event", HUE_DOMAIN, entry["unique_id"])
            for key, entry in layout.items()
            if entry.get("unique_id")
        }
        return {key: entity_id for key, entity_id in found.items() if entity_id}
    if device_id := async_device_id(hass, source):
        entities = er.async_entries_for_device(registry, device_id)
        # Taster haben immer eine Batterie, alles andere tut es zur Not auch
        entities.sort(key=lambda e: e.original_device_class != "battery")
        if entities:
            return dict.fromkeys(layout, entities[0].entity_id)
    return {}


async def async_find_hue(hass: HomeAssistant) -> list[dict[str, Any]]:
    """Alle Geräte mit Tasten an der Hue Bridge."""
    entities = er.async_get(hass)
    device_ids: dict[str, None] = {}
    for entry in hass.config_entries.async_entries(HUE_DOMAIN):
        for entity in er.async_entries_for_config_entry(entities, entry.entry_id):
            if entity.domain == "event" and entity.device_id:
                device_ids[entity.device_id] = None
    switches = []
    for device_id in device_ids:
        source = {"kind": SOURCE_HUE, "device_id": device_id}
        if layout := await async_hue_layout(hass, device_id):
            switches.append(
                {"source": source, "device_id": device_id, "layout": layout}
                | async_describe(hass, source)
            )
    return switches


@callback
def async_z2m_switch(hass: HomeAssistant, device: dict[str, Any]) -> dict[str, Any]:
    """Eintrag aus der Zigbee2MQTT-Liste für die Auswahl aufbereiten."""
    source = {
        "kind": SOURCE_Z2M,
        "ieee": device["ieee"],
        "topic": device["topic"],
    }
    info = async_describe(hass, source)
    return {
        "source": source,
        "device_id": async_device_id(hass, source),
        "layout": device["layout"],
        **info,
        "device_name": info["device_name"] or device["name"],
        "model": info["model"] or device["model"],
        "missing": False,
    }


def sort_switches(switches: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Nach Bereich und Name."""
    return sorted(
        switches,
        key=lambda s: (s["area"] or "~", (s["device_name"] or "").casefold()),
    )
