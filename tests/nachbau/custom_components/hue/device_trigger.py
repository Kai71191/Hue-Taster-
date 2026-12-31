"""Schema und Auslösung wie homeassistant/components/hue/v2/device_trigger.py."""

import voluptuous as vol

from homeassistant.components.device_automation import DEVICE_TRIGGER_BASE_SCHEMA
from homeassistant.components.homeassistant.triggers import event as event_trigger

from . import DOMAIN, TYPES

TRIGGER_SCHEMA = DEVICE_TRIGGER_BASE_SCHEMA.extend(
    {
        vol.Required("type"): str,
        vol.Required("subtype"): vol.Union(int, str),
        vol.Optional("unique_id"): str,
    }
)


async def async_validate_trigger_config(hass, config):
    return TRIGGER_SCHEMA(config)


async def async_attach_trigger(hass, config, action, trigger_info):
    event_config = event_trigger.TRIGGER_SCHEMA(
        {
            "platform": "event",
            "event_type": "hue_event",
            "event_data": {k: config[k] for k in ("device_id", "type", "subtype")},
        }
    )
    return await event_trigger.async_attach_trigger(
        hass, event_config, action, trigger_info, platform_type="device"
    )


async def async_get_triggers(hass, device_id):
    if device_id not in hass.data.get(DOMAIN, {}):
        return []
    slug, count = hass.data[DOMAIN][device_id]
    return [
        {
            "device_id": device_id,
            "domain": DOMAIN,
            "platform": "device",
            "type": kind,
            "subtype": key,
            "unique_id": f"{slug}-{key}",
        }
        for kind in TYPES
        for key in range(1, count + 1)
    ]
