"""WebSocket-Befehle für Karte und Seitenleiste."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from functools import wraps
from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.components.websocket_api import ActiveConnection
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from .const import (
    DOMAIN,
    MAX_INTERVAL,
    MIN_INTERVAL,
    MODES,
    SIGNAL_MESSAGE,
    SOURCE_ENTITIES,
    SOURCE_HUE,
    SOURCE_Z2M,
)
from .manager import TasterManager

type Message = dict[str, Any]

CASES = [
    vol.Schema(
        {
            vol.Required("conditions"): [vol.Any(dict, str)],
            vol.Required("actions"): [dict],
        }
    )
]
KEY = vol.All(str, vol.Match(r"^\d{1,2}$"))
KIND = vol.All(str, vol.Match(r"^[a-z0-9_]{1,40}$"))
SOURCE = vol.Any(
    vol.Schema({vol.Required("kind"): SOURCE_HUE, vol.Required("device_id"): str}),
    vol.Schema(
        {
            vol.Required("kind"): SOURCE_Z2M,
            vol.Required("ieee"): str,
            vol.Optional("topic"): str,
        }
    ),
    vol.Schema(
        {
            vol.Required("kind"): SOURCE_ENTITIES,
            vol.Required("entities"): {
                KEY: vol.All(str, vol.Match(r"^event\.\w+$"))
            },
        }
    ),
)
TEXT = vol.Any(None, vol.All(str, vol.Length(max=60)))
AREA = vol.Any(None, str)


@callback
def _manager(hass: HomeAssistant) -> TasterManager:
    if entries := hass.config_entries.async_loaded_entries(DOMAIN):
        return entries[0].runtime_data
    raise HomeAssistantError("Die Integration Hue Taster ist nicht geladen")


def _command(
    name: str, schema: dict[Any, Any]
) -> Callable[..., Callable[[HomeAssistant, ActiveConnection, Message], None]]:
    """Befehl nur für Administratoren, Fehler landen lesbar in der Oberfläche."""

    def decorate(
        func: Callable[[HomeAssistant, TasterManager, ActiveConnection, Message], Awaitable[Any]],
    ) -> Callable[[HomeAssistant, ActiveConnection, Message], None]:
        @websocket_api.websocket_command(
            {vol.Required("type"): f"{DOMAIN}/{name}", **schema}
        )
        @websocket_api.require_admin
        @websocket_api.async_response
        @wraps(func)
        async def handle(
            hass: HomeAssistant, connection: ActiveConnection, msg: Message
        ) -> None:
            try:
                result = await func(hass, _manager(hass), connection, msg)
            except HomeAssistantError as err:
                connection.send_error(msg["id"], "hue_taster", str(err))
                return
            connection.send_result(msg["id"], result)

        return handle

    return decorate


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/subscribe"})
@callback
def ws_subscribe(
    hass: HomeAssistant, connection: ActiveConnection, msg: Message
) -> None:
    """Stand liefern, danach jede Änderung und jeden Tastendruck."""
    try:
        manager = _manager(hass)
    except HomeAssistantError as err:
        connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, str(err))
        return

    @callback
    def forward(message: Message) -> None:
        connection.send_message(websocket_api.event_message(msg["id"], message))

    # Über den Dispatcher, damit die Anzeige auch ein Neuladen übersteht
    connection.subscriptions[msg["id"]] = async_dispatcher_connect(
        hass, SIGNAL_MESSAGE, forward
    )
    connection.send_result(msg["id"])
    forward(manager.snapshot())


@_command("available", {})
async def ws_available(
    hass: HomeAssistant, manager: TasterManager, connection: ActiveConnection, msg: Message
) -> dict[str, Any]:
    """Freie Taster aus allen Quellen mit ihren Automationen."""
    return await manager.async_available()


@_command("automations", {vol.Required("taster"): str})
async def ws_automations(
    hass: HomeAssistant, manager: TasterManager, connection: ActiveConnection, msg: Message
) -> list[dict[str, Any]]:
    """Automationen, die ebenfalls auf diesen Taster reagieren."""
    return manager.async_automations(msg["taster"])


@_command(
    "add",
    {
        vol.Required("items"): [
            {
                vol.Required("source"): SOURCE,
                vol.Optional("name", default=None): TEXT,
                vol.Optional("area", default=None): AREA,
                vol.Optional("automations", default=[]): [str],
            }
        ]
    },
)
async def ws_add(
    hass: HomeAssistant, manager: TasterManager, connection: ActiveConnection, msg: Message
) -> list[dict[str, Any]]:
    """Taster freigeben."""
    items = [
        {**item, "name": (item["name"] or "").strip() or None} for item in msg["items"]
    ]
    return await manager.async_add(items)


@_command(
    "import", {vol.Required("taster"): str, vol.Required("automations"): [str]}
)
async def ws_import(
    hass: HomeAssistant, manager: TasterManager, connection: ActiveConnection, msg: Message
) -> list[dict[str, Any]]:
    """Belegung aus Automationen nachträglich übernehmen."""
    return await manager.async_import(msg["taster"], msg["automations"])


@_command(
    "remove", {vol.Required("taster"): str, vol.Optional("restore", default=False): bool}
)
async def ws_remove(
    hass: HomeAssistant, manager: TasterManager, connection: ActiveConnection, msg: Message
) -> None:
    """Taster entfernen."""
    await manager.async_remove(msg["taster"], msg["restore"])


@_command(
    "update",
    {
        vol.Required("taster"): str,
        vol.Optional("name"): TEXT,
        vol.Optional("area"): AREA,
        vol.Optional("mode"): vol.In(MODES),
        vol.Optional("source"): SOURCE,
    },
)
async def ws_update(
    hass: HomeAssistant, manager: TasterManager, connection: ActiveConnection, msg: Message
) -> None:
    """Name, Bereich, Ablauf oder Quelle ändern."""
    changes = {k: msg[k] for k in ("name", "area", "mode", "source") if k in msg}
    if "name" in changes:
        changes["name"] = (changes["name"] or "").strip() or None
    await manager.async_update(msg["taster"], changes)


@_command(
    "set_key",
    {
        vol.Required("taster"): str,
        vol.Required("key"): KEY,
        vol.Required("label"): TEXT,
        vol.Required("icon"): TEXT,
        vol.Required("events"): {
            KIND: {
                vol.Required("cases"): CASES,
                vol.Optional("interval"): vol.All(
                    vol.Coerce(float), vol.Range(min=MIN_INTERVAL, max=MAX_INTERVAL)
                ),
            }
        },
    },
)
async def ws_set_key(
    hass: HomeAssistant, manager: TasterManager, connection: ActiveConnection, msg: Message
) -> None:
    """Belegung einer Taste speichern."""
    await manager.async_set_key(
        msg["taster"],
        msg["key"],
        {
            "label": (msg["label"] or "").strip() or None,
            "icon": msg["icon"] or None,
            "events": msg["events"],
        },
    )


@_command("copy", {vol.Required("source"): str, vol.Required("target"): str})
async def ws_copy(
    hass: HomeAssistant, manager: TasterManager, connection: ActiveConnection, msg: Message
) -> None:
    """Belegung auf einen anderen Taster übertragen."""
    await manager.async_copy(msg["source"], msg["target"])


@_command(
    "test",
    {
        vol.Required("taster"): str,
        vol.Required("key"): KEY,
        vol.Required("event"): KIND,
        vol.Required("cases"): CASES,
    },
)
async def ws_test(
    hass: HomeAssistant, manager: TasterManager, connection: ActiveConnection, msg: Message
) -> dict[str, Any]:
    """Entwurf einmal ausführen."""
    return await manager.async_test(
        msg["taster"], msg["key"], msg["event"], msg["cases"], connection.context(msg)
    )


@callback
def async_register_commands(hass: HomeAssistant) -> None:
    """Befehle anmelden."""
    for command in (
        ws_subscribe,
        ws_available,
        ws_automations,
        ws_add,
        ws_import,
        ws_remove,
        ws_update,
        ws_set_key,
        ws_copy,
        ws_test,
    ):
        websocket_api.async_register_command(hass, command)
