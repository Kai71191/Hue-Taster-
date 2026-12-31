"""Nachbau der Hue-Integration: gleiche Geräte, Auslöser, Entitäten und Ereignisse."""

from homeassistant.const import Platform
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.dispatcher import async_dispatcher_send

DOMAIN = "hue"
PLATFORMS = [Platform.EVENT, Platform.SENSOR]
TYPES = ["initial_press", "repeat", "short_release", "long_press", "long_release"]


def buttons(entry):
    """[(slug, name, area, anzahl)]"""
    return entry.data["taster"]


async def async_setup_entry(hass, entry):
    registry = dr.async_get(hass)
    ids = hass.data[DOMAIN] = {}
    for slug, name, area, count in buttons(entry):
        device = registry.async_get_or_create(
            config_entry_id=entry.entry_id,
            identifiers={(DOMAIN, slug)},
            name=name,
            manufacturer="Signify Netherlands B.V.",
            model="Hue dimmer switch",
            suggested_area=area,
        )
        ids[device.id] = (slug, count)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    async def press(call):
        """Dienst nur im Nachbau: Taste drücken."""
        for device_id, (slug, _) in ids.items():
            if slug == call.data["taster"]:
                fire(hass, device_id, slug, call.data["taste"], call.data["art"])

    hass.services.async_register(DOMAIN, "druecken", press)
    return True


def fire(hass, device_id, slug, key, kind):
    """Wie homeassistant/components/hue/v2/hue_event.py."""
    hass.bus.async_fire(
        "hue_event",
        {
            "id": f"{slug}_button",
            "device_id": device_id,
            "unique_id": f"{slug}-{key}",
            "type": kind,
            "subtype": int(key),
        },
    )
    async_dispatcher_send(hass, f"hue_{slug}_{key}", kind)


async def async_unload_entry(hass, entry):
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
