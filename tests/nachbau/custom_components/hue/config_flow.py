from homeassistant.config_entries import ConfigFlow


class HueFlow(ConfigFlow, domain="hue"):
    VERSION = 1
