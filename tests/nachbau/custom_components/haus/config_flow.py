from homeassistant.config_entries import ConfigFlow


class HausFlow(ConfigFlow, domain="haus"):
    VERSION = 1
