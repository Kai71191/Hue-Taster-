from homeassistant.components.event import EventDeviceClass, EventEntity
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from . import DOMAIN, TYPES, buttons


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(
        Button(slug, str(key))
        for slug, _, _, count in buttons(entry)
        for key in range(1, count + 1)
    )


class Button(EventEntity):
    _attr_has_entity_name = True
    _attr_device_class = EventDeviceClass.BUTTON
    _attr_event_types = TYPES

    def __init__(self, slug, key):
        self._attr_name = f"Taste {key}"
        self._attr_unique_id = f"{slug}-{key}"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, slug)})
        self._signal = f"hue_{slug}_{key}"

    async def async_added_to_hass(self):
        def pressed(kind):
            self._trigger_event(kind)
            self.async_write_ha_state()

        from homeassistant.core import callback

        self.async_on_remove(
            async_dispatcher_connect(self.hass, self._signal, callback(pressed))
        )
