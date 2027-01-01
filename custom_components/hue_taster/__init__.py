"""Hue Taster als Bild anzeigen, beschriften und direkt belegen."""

from __future__ import annotations

from pathlib import Path

from homeassistant.components import frontend, panel_custom
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.storage import Store
from homeassistant.helpers.typing import ConfigType
from homeassistant.loader import async_get_integration

from .const import CONF_PANEL, DOMAIN, NAME, PANEL_URL, STORAGE_VERSION
from .dimmer import async_register_service
from .manager import TasterConfigEntry, TasterManager
from .websocket import async_register_commands

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
SCRIPT_URL = f"/{DOMAIN}_static/karte.js"


async def _async_script_url(hass: HomeAssistant) -> str:
    """Adresse mit Version, damit Browser nach einem Update neu laden."""
    return f"{SCRIPT_URL}?v={(await async_get_integration(hass, DOMAIN)).version}"


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Karte und Schnittstelle bereitstellen."""
    script = Path(__file__).parent / "frontend" / "karte.js"
    await hass.http.async_register_static_paths(
        [StaticPathConfig(SCRIPT_URL, str(script), False)]
    )
    frontend.add_extra_js_url(hass, await _async_script_url(hass))
    async_register_commands(hass)
    async_register_service(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: TasterConfigEntry) -> bool:
    """Integration starten."""
    manager = TasterManager(hass, entry)
    entry.runtime_data = manager
    await manager.async_start()
    entry.async_on_unload(entry.add_update_listener(_async_options_changed))
    await _async_update_panel(hass, entry)
    return True


async def _async_options_changed(hass: HomeAssistant, entry: TasterConfigEntry) -> None:
    await _async_update_panel(hass, entry)


async def _async_update_panel(hass: HomeAssistant, entry: TasterConfigEntry) -> None:
    """Seitenleiste nach Wunsch ein- oder ausblenden."""
    wanted = entry.options.get(CONF_PANEL, True)
    shown = PANEL_URL in hass.data.get(frontend.DATA_PANELS, {})
    if wanted and not shown:
        await panel_custom.async_register_panel(
            hass,
            frontend_url_path=PANEL_URL,
            webcomponent_name="hue-taster-panel",
            sidebar_title=NAME,
            sidebar_icon="mdi:light-switch",
            module_url=await _async_script_url(hass),
            # Sonst rückt Home Assistant die Seite zusätzlich unter die Statusleiste
            handle_safe_area=True,
        )
    elif shown and not wanted:
        frontend.async_remove_panel(hass, PANEL_URL)


async def async_unload_entry(hass: HomeAssistant, entry: TasterConfigEntry) -> bool:
    """Integration beenden."""
    frontend.async_remove_panel(hass, PANEL_URL, warn_if_unknown=False)
    await entry.runtime_data.async_stop()
    return True


async def async_remove_entry(hass: HomeAssistant, entry: TasterConfigEntry) -> None:
    """Gespeicherte Belegungen mit löschen."""
    await Store(hass, STORAGE_VERSION, DOMAIN).async_remove()
