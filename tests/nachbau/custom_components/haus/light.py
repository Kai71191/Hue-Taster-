from homeassistant.components.light import ColorMode, LightEntity
from homeassistant.helpers.device_registry import DeviceInfo


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(Lamp(*row) for row in entry.data["lampen"])


class Lamp(LightEntity):
    _attr_should_poll = False
    _attr_supported_color_modes = {ColorMode.COLOR_TEMP, ColorMode.RGB}
    _attr_color_mode = ColorMode.COLOR_TEMP
    _attr_min_color_temp_kelvin = 2000
    _attr_max_color_temp_kelvin = 6500
    _attr_color_temp_kelvin = 2700
    _attr_brightness = 128

    def __init__(self, object_id, name, area, on=False):
        self.entity_id = f"light.{object_id}"
        self._attr_unique_id = object_id
        self._attr_name = name
        self._attr_is_on = on
        self._attr_device_info = DeviceInfo(
            identifiers={("haus", object_id)}, name=name, suggested_area=area
        )

    async def async_turn_on(self, **kwargs):
        self._attr_is_on = True
        if "brightness" in kwargs:
            self._attr_brightness = kwargs["brightness"]
        if "rgb_color" in kwargs:
            self._attr_rgb_color = kwargs["rgb_color"]
            self._attr_color_mode = ColorMode.RGB
        if "color_temp_kelvin" in kwargs:
            self._attr_color_temp_kelvin = kwargs["color_temp_kelvin"]
            self._attr_color_mode = ColorMode.COLOR_TEMP
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs):
        self._attr_is_on = False
        self.async_write_ha_state()
