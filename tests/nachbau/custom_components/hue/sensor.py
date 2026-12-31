"""Batteriesensoren wie in homeassistant/components/hue/v2/sensor.py."""

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity
from homeassistant.const import PERCENTAGE, EntityCategory
from homeassistant.helpers.device_registry import DeviceInfo

from . import DOMAIN, buttons

LEVELS = {"bett_links": 87, "bett_rechts": 100, "buero_wand": 14}


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(Battery(slug) for slug, *_ in buttons(entry))


class Battery(SensorEntity):
    _attr_has_entity_name = True
    _attr_device_class = SensorDeviceClass.BATTERY
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, slug):
        self._attr_unique_id = f"{slug}-battery"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, slug)})
        self._attr_native_value = LEVELS.get(slug)
