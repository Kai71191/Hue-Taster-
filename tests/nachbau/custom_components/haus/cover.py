from homeassistant.components.cover import (
    CoverDeviceClass,
    CoverEntity,
    CoverEntityFeature,
)
from homeassistant.helpers.device_registry import DeviceInfo


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities(Shutter(*row) for row in entry.data["rollos"])


class Shutter(CoverEntity):
    _attr_should_poll = False
    _attr_device_class = CoverDeviceClass.SHUTTER
    _attr_supported_features = (
        CoverEntityFeature.OPEN
        | CoverEntityFeature.CLOSE
        | CoverEntityFeature.STOP
        | CoverEntityFeature.SET_POSITION
    )
    _attr_current_cover_position = 50

    def __init__(self, object_id, name, area):
        self.entity_id = f"cover.{object_id}"
        self._attr_unique_id = object_id
        self._attr_name = name
        self._attr_device_info = DeviceInfo(
            identifiers={("haus", object_id)}, name=name, suggested_area=area
        )

    @property
    def is_closed(self):
        return self._attr_current_cover_position == 0

    async def _move(self, position):
        self._attr_current_cover_position = position
        self.async_write_ha_state()

    async def async_open_cover(self, **kwargs):
        await self._move(100)

    async def async_close_cover(self, **kwargs):
        await self._move(0)

    async def async_stop_cover(self, **kwargs):
        await self._move(42)

    async def async_set_cover_position(self, **kwargs):
        await self._move(kwargs["position"])
