from homeassistant.components.scene import Scene


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([Evening()])


class Evening(Scene):
    _attr_name = "Abendlicht"
    _attr_unique_id = "abend"
    entity_id = "scene.abendlicht"

    async def async_activate(self, **kwargs):
        pass
