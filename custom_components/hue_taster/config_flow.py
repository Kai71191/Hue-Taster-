"""Einrichtung über die Oberfläche."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.core import callback

from .const import CONF_PANEL, DOMAIN, NAME


def _schema(panel: bool) -> vol.Schema:
    return vol.Schema({vol.Required(CONF_PANEL, default=panel): bool})


class TasterConfigFlow(ConfigFlow, domain=DOMAIN):
    """Einmalige Einrichtung, die Taster kommen danach in der Oberfläche dazu."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Kurz bestätigen."""
        if user_input is None:
            return self.async_show_form(step_id="user", data_schema=_schema(True))
        return self.async_create_entry(title=NAME, data={}, options=user_input)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Einstellungen."""
        return TasterOptionsFlow()


class TasterOptionsFlow(OptionsFlow):
    """Seitenleiste ein- oder ausblenden."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Einzige Seite."""
        if user_input is None:
            return self.async_show_form(
                step_id="init",
                data_schema=_schema(self.config_entry.options.get(CONF_PANEL, True)),
            )
        return self.async_create_entry(data=user_input)
