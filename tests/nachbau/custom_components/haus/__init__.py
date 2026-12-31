"""Echte Entitäten ohne Hardware: Lampen, Rollos, Szene."""

from homeassistant.const import Platform

PLATFORMS = [Platform.LIGHT, Platform.COVER, Platform.SCENE]


async def async_setup_entry(hass, entry):
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True
