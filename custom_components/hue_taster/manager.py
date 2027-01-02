"""Tastendrücke empfangen, Fälle prüfen und Aktionen ausführen."""

from __future__ import annotations

import asyncio
from copy import deepcopy
from dataclasses import dataclass, field
import logging
from typing import Any
import uuid

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_ENTITY_ID
from homeassistant.core import CALLBACK_TYPE, Context, Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import (
    condition,
    config_validation as cv,
    entity_registry as er,
)
from homeassistant.helpers.area_registry import (
    EVENT_AREA_REGISTRY_UPDATED,
    async_get as async_get_areas,
)
from homeassistant.helpers.device_registry import EVENT_DEVICE_REGISTRY_UPDATED
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.entity_registry import EVENT_ENTITY_REGISTRY_UPDATED
from homeassistant.helpers.event import (
    async_call_later,
    async_track_state_change_event,
)
from homeassistant.helpers.script import Script, async_validate_actions_config
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from . import importer
from .const import (
    DEFAULT_INTERVAL,
    DOMAIN,
    EVENT_TRIGGERED,
    HOLD_STARTS,
    HUE_EVENT,
    MODE_PARALLEL,
    MODE_QUEUED,
    MODE_RESTART,
    MODE_SINGLE,
    PRESS_STARTS,
    REPEAT,
    SIGNAL_MESSAGE,
    SOURCE_ENTITIES,
    SOURCE_HUE,
    SOURCE_Z2M,
    STORAGE_VERSION,
    kind_name,
)
from .devices import (
    Layout,
    Source,
    async_battery,
    async_describe,
    async_device_id,
    async_entities_layout,
    async_entity_id,
    async_find_hue,
    async_hue_layout,
    async_key_entities,
    async_z2m_switch,
    sort_switches,
)
from .zigbee2mqtt import Zigbee2Mqtt

_LOGGER = logging.getLogger(__name__)

# So alt darf ein Zeitstempel sein, damit er als neuer Tastendruck zählt
FRESH_SECONDS = 5
# Hue und Zigbee2MQTT melden sich beim Halten etwa jede Sekunde. Bleibt das aus,
# ging das Loslassen verloren. Andere Taster schweigen, dann gilt die Obergrenze.
SIGNAL_TIMEOUT = 3
HOLD_TIMEOUT = 30

type TasterConfigEntry = ConfigEntry[TasterManager]


class InvalidCase(HomeAssistantError):
    """Bedingung oder Aktion ist ungültig."""


@dataclass
class Case:
    """Ein geprüfter Fall: Bedingungen und das Skript dazu."""

    checker: condition.ConditionsChecker | None
    script: Script | None

    async def async_unload(self) -> None:
        """Laufendes Skript beenden und Bedingungen freigeben."""
        if self.script:
            await self.script.async_unload()
        if self.checker:
            self.checker.async_unload()


@dataclass
class Hold:
    """Eine Taste wird gerade gedrückt gehalten."""

    started: float
    signal: float
    # Ein Eintrag im Logbuch je Halten, nicht je Wiederholung
    context: Context = field(default_factory=Context)
    logged: bool = False
    seen: set[str] = field(default_factory=set)
    # Der Fall, mit dem das Halten begonnen hat
    case: int | None = None
    unsub: CALLBACK_TYPE | None = None


@dataclass
class Taster:
    """Ein freigegebener Taster."""

    config: dict[str, Any]
    cases: dict[tuple[str, str], list[Case]] = field(default_factory=dict)
    errors: dict[tuple[str, str], str] = field(default_factory=dict)
    running: set[Script] = field(default_factory=set)
    last: dict[str, Any] | None = None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    unsub: CALLBACK_TYPE | None = None
    holds: dict[str, Hold] = field(default_factory=dict)

    @property
    def source(self) -> Source:
        """Woher die Tastendrücke kommen."""
        return self.config["source"]

    def event_config(self, key: str, kind: str) -> dict[str, Any] | None:
        """Belegung einer Druckart."""
        events = self.config["keys"].get(key, {}).get("events", {})
        event = events.get(kind)
        return event if event and event["cases"] else None

    def interval(self, key: str) -> float | None:
        """Eigener Takt beim Halten; ohne gibt ihn der Taster vor."""
        if (event := self.event_config(key, REPEAT)) is None:
            return None
        if interval := event.get("interval"):
            return interval
        timer = self.config["layout"].get(key, {}).get("timer")
        return DEFAULT_INTERVAL if timer else None

    @callback
    def end_hold(self, key: str) -> None:
        """Taste ist losgelassen."""
        if (hold := self.holds.pop(key, None)) and hold.unsub:
            hold.unsub()


async def _async_build_case(hass: HomeAssistant, name: str, raw: dict[str, Any]) -> Case:
    """Bedingungen und Aktionen wie eine HA-Automation prüfen und vorbereiten."""
    raw = deepcopy(raw)
    checker = script = None
    try:
        if raw["conditions"]:
            conditions = await condition.async_validate_conditions_config(
                hass, cv.CONDITIONS_SCHEMA(raw["conditions"])
            )
            checker = await condition.async_conditions_from_config(
                hass, conditions, _LOGGER, name
            )
        if raw["actions"]:
            actions = await async_validate_actions_config(
                hass, cv.SCRIPT_SCHEMA(raw["actions"])
            )
            script = Script(
                hass,
                actions,
                name,
                DOMAIN,
                running_description="Tastenbelegung",
                script_mode=MODE_PARALLEL,
                logger=_LOGGER,
            )
    except (vol.Invalid, HomeAssistantError, ValueError, KeyError) as err:
        if checker:
            checker.async_unload()
        raise InvalidCase(str(err)) from err
    return Case(checker, script)


async def _async_build_cases(
    hass: HomeAssistant, name: str, raw: list[dict[str, Any]]
) -> list[Case]:
    built: list[Case] = []
    for index, case in enumerate(raw, 1):
        try:
            built.append(await _async_build_case(hass, name, case))
        except InvalidCase as err:
            for done in built:
                await done.async_unload()
            prefix = f"Fall {index}: " if len(raw) > 1 else ""
            raise InvalidCase(f"{prefix}{err}") from err
    return built


def empty_key() -> dict[str, Any]:
    """Unbelegte Taste."""
    return {"label": None, "icon": None, "events": {}}


class TasterManager:
    """Verwaltet alle freigegebenen Taster."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.tasters: dict[str, Taster] = {}
        self.z2m = Zigbee2Mqtt(hass, self._async_z2m_changed)
        self._batteries: dict[str, str | None] = {}
        self._store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, DOMAIN)

    # --- Start und Ende -----------------------------------------------------

    async def async_start(self) -> None:
        """Belegungen laden und auf Tastendrücke hören."""
        stored = await self._store.async_load() or {}
        for config in stored.get("tasters", []):
            # Bis 1.0.0 kamen alle Taster von der Hue Bridge
            if device_id := config.pop("device_id", None):
                config.setdefault("source", {"kind": SOURCE_HUE, "device_id": device_id})
            self.tasters[config["id"]] = Taster(config)
        self.entry.async_on_unload(
            self.hass.bus.async_listen(HUE_EVENT, self._async_hue_event)
        )
        self.entry.async_on_unload(
            self.hass.bus.async_listen(
                EVENT_DEVICE_REGISTRY_UPDATED, self._async_device_updated
            )
        )
        self.entry.async_on_unload(
            self.hass.bus.async_listen(
                EVENT_ENTITY_REGISTRY_UPDATED, self._async_entity_updated
            )
        )
        self.entry.async_on_unload(
            self.hass.bus.async_listen(
                EVENT_AREA_REGISTRY_UPDATED, self._async_areas_updated
            )
        )
        for taster in self.tasters.values():
            await self._async_listen(taster)
        self.entry.async_on_unload(async_at_started(self.hass, self._async_started))

    async def _async_started(self, hass: HomeAssistant) -> None:
        """Erst jetzt sind alle Integrationen da: Belegungen prüfen."""
        changed = False
        # MQTT kann auf sich warten lassen, der Rest soll nicht darauf warten
        self.entry.async_create_background_task(
            hass, self.z2m.async_start(), f"{DOMAIN} z2m start"
        )
        for taster in list(self.tasters.values()):
            layout = await self._async_layout(taster.source)
            if any(e["types"] for e in layout.values()) and (
                layout != taster.config["layout"]
            ):
                taster.config["layout"] = layout
                changed = True
            await self._async_build_all(taster)
        if changed:
            await self._async_save()
        self.async_push_state()

    async def async_stop(self) -> None:
        """Laufende Aktionen beenden."""
        for taster in self.tasters.values():
            if taster.unsub:
                taster.unsub()
                taster.unsub = None
            await self._async_clear(taster)
        self.z2m.async_stop()

    async def _async_save(self) -> None:
        # Nur bei echten Änderungen, nie bei einem Tastendruck
        await self._store.async_save(
            {"tasters": [taster.config for taster in self.tasters.values()]}
        )

    # --- Quellen ----------------------------------------------------------------

    async def _async_layout(self, source: Source) -> Layout:
        """Aktuelle Tasten einer Quelle, leer wenn sie gerade nicht da ist."""
        if source["kind"] == SOURCE_HUE:
            return await async_hue_layout(self.hass, source["device_id"])
        if source["kind"] == SOURCE_Z2M:
            return self.z2m.devices.get(source["ieee"], {}).get("layout", {})
        return async_entities_layout(self.hass, source["entities"])

    async def _async_listen(self, taster: Taster) -> None:
        """Auf die Tastendrücke eines Tasters hören."""
        if taster.unsub:
            taster.unsub()
            taster.unsub = None
        source = taster.source
        # Hue meldet alle Taster über ein gemeinsames Ereignis, siehe unten
        if source["kind"] == SOURCE_Z2M:

            @callback
            def z2m_pressed(key: str, kind: str, data: dict[str, Any]) -> None:
                # Ohne eigene Belegung für lang beginnt gleich die Wiederholung
                if kind == "long_press" and not taster.event_config(key, kind):
                    if taster.event_config(key, "repeat"):
                        kind = "repeat"
                self._async_pressed(taster, key, kind, data)

            await self.z2m.async_watch(source["ieee"], source["topic"], z2m_pressed)
        elif source["kind"] == SOURCE_ENTITIES:
            keys = {
                async_entity_id(self.hass, value): key
                for key, value in source["entities"].items()
            }

            @callback
            def entity_changed(event: Event) -> None:
                old, new = event.data["old_state"], event.data["new_state"]
                if old is None or new is None or old.state == new.state:
                    return
                # Nach einem Neustart erscheint der letzte Druck noch einmal
                pressed = dt_util.parse_datetime(new.state)
                if pressed is None or (
                    abs((dt_util.utcnow() - pressed).total_seconds()) > FRESH_SECONDS
                ):
                    return
                if kind := new.attributes.get("event_type"):
                    self._async_pressed(taster, keys[new.entity_id], str(kind), event)

            taster.unsub = async_track_state_change_event(
                self.hass, list(keys), entity_changed
            )

    async def _async_unlisten(self, taster: Taster) -> None:
        if taster.unsub:
            taster.unsub()
            taster.unsub = None
        if taster.source["kind"] == SOURCE_Z2M:
            await self.z2m.async_unwatch(taster.source["ieee"])

    @callback
    def _async_z2m_changed(self) -> None:
        """Umbenannte oder neue Geräte in Zigbee2MQTT übernehmen."""
        changed = False
        for taster in self.tasters.values():
            source = taster.source
            if source["kind"] != SOURCE_Z2M:
                continue
            if not (device := self.z2m.devices.get(source["ieee"])):
                continue
            if source["topic"] != device["topic"]:
                source["topic"] = device["topic"]
                changed = True
            if taster.config["layout"] != device["layout"]:
                taster.config["layout"] = device["layout"]
                changed = True
        if changed:
            self.hass.async_create_task(self._async_save(), f"{DOMAIN} save")
        self.async_push_state()

    def _other_user(self, source: Source, own: Taster | None) -> Taster | None:
        """Taster, der dieselbe Quelle schon benutzt."""
        device_id = async_device_id(self.hass, source)
        entities = {
            async_entity_id(self.hass, e) for e in source.get("entities", {}).values()
        }
        for taster in self.tasters.values():
            if taster is own:
                continue
            other = taster.source
            if SOURCE_ENTITIES == source["kind"] == other["kind"]:
                # Ein Gerät mit acht Tasten darf zwei Taster ergeben
                if entities & {
                    async_entity_id(self.hass, e) for e in other["entities"].values()
                }:
                    return taster
            elif device_id and device_id == async_device_id(self.hass, other):
                return taster
            elif source["kind"] == other["kind"] == SOURCE_Z2M and (
                source["ieee"] == other["ieee"]
            ):
                return taster
        return None

    async def _async_resolve(
        self, source: Source, own: Taster | None = None
    ) -> tuple[Source, Layout]:
        """Quelle prüfen und vervollständigen."""
        if source["kind"] == SOURCE_Z2M:
            await self.z2m.async_list()
            device = self.z2m.devices.get(source["ieee"])
            if device is None:
                raise HomeAssistantError("Zigbee2MQTT kennt diesen Taster nicht")
            source = {
                "kind": SOURCE_Z2M,
                "ieee": source["ieee"],
                "topic": device["topic"],
            }
        elif source["kind"] == SOURCE_ENTITIES:
            entity_ids = list(source["entities"].values())
            if not entity_ids:
                raise HomeAssistantError("Bitte mindestens eine Entität auswählen")
            if len(set(entity_ids)) != len(entity_ids):
                raise HomeAssistantError("Jede Taste braucht eine eigene Entität")
            registry = er.async_get(self.hass)
            # Registry-ID statt Name, damit Umbenennen nichts kaputt macht
            source = {
                "kind": SOURCE_ENTITIES,
                "entities": {
                    key: entry.id if (entry := registry.async_get(value)) else value
                    for key, value in source["entities"].items()
                },
            }
        layout = await self._async_layout(source)
        if not layout or (
            source["kind"] == SOURCE_ENTITIES
            and not all(entry["types"] for entry in layout.values())
        ):
            raise HomeAssistantError(
                {
                    SOURCE_HUE: "Zu diesem Gerät meldet die Hue-Integration keine Tasten",
                    SOURCE_Z2M: "Dieses Gerät meldet keine Tasten",
                    SOURCE_ENTITIES: "Eine der Entitäten ist gerade nicht erreichbar "
                    "oder meldet keine Tastendrücke",
                }[source["kind"]]
            )
        if other := self._other_user(source, own):
            raise HomeAssistantError(f"Gehört schon zu „{self.name(other)}“")
        return source, layout

    async def async_available(self) -> dict[str, Any]:
        """Noch freie Taster aus allen Quellen."""
        listed = await self.z2m.async_list()
        found = {
            SOURCE_HUE: await async_find_hue(self.hass),
            SOURCE_Z2M: [async_z2m_switch(self.hass, device) for device in listed],
        }
        for kind, switches in found.items():
            free = [s for s in switches if self._other_user(s["source"], None) is None]
            for switch in free:
                switch["automations"] = importer.async_find_automations(
                    self.hass,
                    switch["device_id"],
                    set(
                        async_key_entities(
                            self.hass, switch["source"], switch["layout"]
                        ).values()
                    )
                    if kind == SOURCE_HUE
                    else set(),
                )
            found[kind] = sort_switches(free)
        imported = {e for t in self.tasters.values() for e in t.config["imported"]}
        return {
            **found,
            "mqtt": bool(self.hass.config_entries.async_entries("mqtt")),
            "orphans": [
                orphan
                for orphan in importer.async_find_orphans(self.hass)
                if orphan["entity_id"] not in imported
            ],
        }

    @callback
    def async_automations(self, taster_id: str) -> list[dict[str, Any]]:
        """Automationen, die ebenfalls auf diesen Taster reagieren."""
        taster = self.get(taster_id)
        entities: set[str] = set()
        if taster.source["kind"] != SOURCE_Z2M:
            entities = set(
                async_key_entities(
                    self.hass, taster.source, taster.config["layout"]
                ).values()
            )
        return importer.async_find_automations(
            self.hass, async_device_id(self.hass, taster.source), entities
        )

    # --- Belegungen vorbereiten ---------------------------------------------

    def name(self, taster: Taster) -> str:
        """Eigener Name oder Name des Geräts."""
        return (
            taster.config["name"]
            or async_describe(self.hass, taster.source)["device_name"]
            or taster.source.get("topic", "").partition("/")[2]
            or "Taster"
        )

    async def _async_clear(self, taster: Taster, key: str | None = None) -> None:
        for held in [k for k in taster.holds if key is None or k == key]:
            taster.end_hold(held)
        for slot in [s for s in taster.cases if key is None or s[0] == key]:
            for case in taster.cases.pop(slot):
                await case.async_unload()
        for slot in [s for s in taster.errors if key is None or s[0] == key]:
            del taster.errors[slot]

    async def _async_cases(self, taster: Taster, key: str, kind: str) -> list[Case]:
        """Fertige Fälle; nach einem Fehler wird jedes Mal neu versucht."""
        slot = (key, kind)
        if slot in taster.cases:
            return taster.cases[slot]
        event = taster.event_config(key, kind)
        if event is None:
            return []
        name = f"{self.name(taster)}, Taste {key}"
        try:
            cases = await _async_build_cases(self.hass, name, event["cases"])
        except InvalidCase as err:
            taster.errors[slot] = str(err)
            raise
        taster.errors.pop(slot, None)
        if slot in taster.cases:
            # Ein zweiter Druck war schneller
            for case in cases:
                await case.async_unload()
            return taster.cases[slot]
        taster.cases[slot] = cases
        return cases

    async def _async_build_all(self, taster: Taster, key: str | None = None) -> None:
        for number, config in taster.config["keys"].items():
            if key is not None and number != key:
                continue
            for kind in config["events"]:
                try:
                    await self._async_cases(taster, number, kind)
                except InvalidCase as err:
                    _LOGGER.warning(
                        "%s, Taste %s (%s): %s",
                        self.name(taster),
                        number,
                        kind_name(kind),
                        err,
                    )

    # --- Tastendruck ----------------------------------------------------------

    @callback
    def _async_hue_event(self, event: Event) -> None:
        key = str(event.data.get("subtype"))
        if not key.isdigit():
            return
        for taster in self.tasters.values():
            source = taster.source
            if (
                source["kind"] == SOURCE_HUE
                and source["device_id"] == event.data.get("device_id")
            ):
                self._async_pressed(taster, key, str(event.data.get("type")), event)

    @callback
    def _async_pressed(self, taster: Taster, key: str, kind: str, event: Any) -> None:
        """Jeder Tastendruck, gleich aus welcher Quelle, landet hier."""
        if kind != REPEAT and kind not in HOLD_STARTS:
            taster.end_hold(key)
            self._async_fire(taster, key, kind, event)
            return

        now = self.hass.loop.time()
        hold = taster.holds.get(key)
        fresh = (
            hold is None
            or now - hold.signal > SIGNAL_TIMEOUT
            # Ein zweiter Anfang ohne Ende dazwischen ist ein neues Halten
            or (kind != REPEAT and kind in hold.seen)
        )
        if hold is None or fresh:
            taster.end_hold(key)
            hold = taster.holds[key] = Hold(now, now)
        hold.signal = now
        hold.seen.add(kind)

        if taster.interval(key) is None:
            self._async_fire(taster, key, kind, event, hold)
            return
        # Ab hier gibt unser Takt die Wiederholungen vor
        if fresh:
            self._async_schedule(taster, key, hold, event)
        if kind != REPEAT and taster.event_config(key, kind):
            self._async_fire(taster, key, kind, event, hold)
        elif fresh:
            self._async_fire(taster, key, REPEAT, event, hold)

    @callback
    def _async_schedule(self, taster: Taster, key: str, hold: Hold, event: Any) -> None:
        """Nächste Wiederholung vormerken."""

        @callback
        def tick(_now: Any) -> None:
            hold.unsub = None
            now = self.hass.loop.time()
            if REPEAT in hold.seen:
                over = now - hold.signal > SIGNAL_TIMEOUT
            else:
                over = now - hold.started > HOLD_TIMEOUT
            if over or taster.holds.get(key) is not hold:
                return
            self._async_schedule(taster, key, hold, event)
            # Läuft die vorige Wiederholung noch, würde diese sie abwürgen
            if not any(
                case.script and case.script.is_running
                for case in taster.cases.get((key, REPEAT), [])
            ):
                self._async_fire(taster, key, REPEAT, event, hold)

        if (interval := taster.interval(key)) is not None:
            hold.unsub = async_call_later(self.hass, interval, tick)

    @callback
    def _async_fire(
        self,
        taster: Taster,
        key: str,
        kind: str,
        event: Any,
        hold: Hold | None = None,
    ) -> None:
        """Druck anzeigen und die Belegung starten."""
        assigned = taster.event_config(key, kind) is not None
        used = any(
            taster.event_config(key, other)
            for other in taster.config["keys"].get(key, {}).get("events", {})
        )
        if not assigned and used and kind not in PRESS_STARTS:
            # Zum Beispiel das Loslassen nach einem Druck, der schon etwas getan
            # hat. Das soll die Anzeige nicht auf „nicht belegt“ stellen.
            async_dispatcher_send(
                self.hass,
                SIGNAL_MESSAGE,
                {"kind": "seen", "id": taster.config["id"], "key": key, "event": kind},
            )
            return
        taster.last = {
            "key": key,
            "event": kind,
            "time": dt_util.utcnow().isoformat(),
            "status": "pressed" if used else "unassigned",
            "message": None,
        }
        self._push_press(taster)
        if assigned:
            self.hass.async_create_task(
                self._async_press(
                    taster,
                    key,
                    kind,
                    event,
                    taster.last,
                    hold if kind == REPEAT else None,
                ),
                f"{DOMAIN} {key} {kind}",
            )

    async def _async_press(
        self,
        taster: Taster,
        key: str,
        kind: str,
        event: Any,
        press: dict[str, Any],
        hold: Hold | None,
    ) -> None:
        try:
            cases = await self._async_cases(taster, key, kind)
        except InvalidCase as err:
            _LOGGER.error("%s, Taste %s: %s", self.name(taster), key, err)
            self._report(taster, press, "error", str(err))
            return
        await self._async_execute(
            taster, key, kind, cases, press, event, hold.context if hold else None, hold
        )

    async def _async_execute(
        self,
        taster: Taster,
        key: str,
        kind: str,
        cases: list[Case],
        press: dict[str, Any] | None,
        event: Any,
        context: Context | None = None,
        hold: Hold | None = None,
    ) -> dict[str, Any]:
        """Ersten passenden Fall ausführen und das Ergebnis melden."""
        config = taster.event_config(key, kind) or {}
        variables = {
            "trigger": {
                "platform": "device",
                "id": config.get("trigger_id", key),
                "description": f"Taste {key}, {kind_name(kind)}",
                "event": event,
            }
        }
        for index, case in enumerate(cases):
            if case.checker is None or case.checker.async_check(variables=variables):
                break
        else:
            return self._report(taster, press, "no_match", None)
        if hold:
            # Ist das Licht heruntergedimmt und aus, soll beim Weiterhalten nicht
            # plötzlich das Rollo losfahren. Ein neuer Druck entscheidet neu.
            if hold.case is None:
                hold.case = index
            elif hold.case != index:
                return self._report(taster, press, "no_match", None)
        if case.script is None:
            return self._report(taster, press, "done", None, index)

        mode = taster.config["mode"]
        if mode == MODE_SINGLE and taster.running:
            return self._report(taster, press, "busy", None, index)
        if mode == MODE_RESTART:
            for script in list(taster.running):
                await script.async_stop()

        context = context or Context()
        if hold is None or not hold.logged:
            self.hass.bus.async_fire(
                EVENT_TRIGGERED,
                {
                    "name": self.name(taster),
                    "device_id": async_device_id(self.hass, taster.source),
                    "key": key,
                    "type": kind,
                },
                context=context,
            )
        if hold:
            hold.logged = True
        self._report(taster, press, "done", None, index)
        script = case.script
        taster.running.add(script)
        try:
            if mode == MODE_QUEUED:
                async with taster.lock:
                    await script.async_run(variables, context)
            else:
                await script.async_run(variables, context)
        except (vol.Invalid, HomeAssistantError) as err:
            message = str(err) or type(err).__name__
            return self._report(taster, press, "error", message, index)
        except Exception as err:
            _LOGGER.exception("%s, Taste %s", self.name(taster), key)
            return self._report(taster, press, "error", str(err), index)
        finally:
            if not script.is_running:
                taster.running.discard(script)
        return {"status": "done", "message": None, "case": index}

    def _report(
        self,
        taster: Taster,
        press: dict[str, Any] | None,
        status: str,
        message: str | None,
        case: int | None = None,
    ) -> dict[str, Any]:
        result = {"status": status, "message": message, "case": case}
        if press is not None:
            press.update(result)
            if press is taster.last:
                self._push_press(taster)
        return result

    # --- Anzeige --------------------------------------------------------------

    def _push_press(self, taster: Taster) -> None:
        async_dispatcher_send(
            self.hass,
            SIGNAL_MESSAGE,
            {"kind": "press", "id": taster.config["id"], "last": dict(taster.last or {})},
        )

    @callback
    def async_push_state(self) -> None:
        """Alle offenen Karten auf den neuen Stand bringen."""
        async_dispatcher_send(self.hass, SIGNAL_MESSAGE, self.snapshot())

    @callback
    def _async_device_updated(self, event: Event) -> None:
        """Umbenannte, verschobene oder entfernte Geräte sofort anzeigen."""
        if any(
            taster.source["kind"] != SOURCE_HUE
            or taster.source["device_id"] == event.data.get("device_id")
            for taster in self.tasters.values()
        ):
            self.async_push_state()

    @callback
    def _async_areas_updated(self, event: Event) -> None:
        """Umbenannte und gelöschte Bereiche sofort anzeigen."""
        self.async_push_state()

    @callback
    def _async_entity_updated(self, event: Event) -> None:
        """Neuen und umbenannten Batteriesensoren und Event-Entitäten folgen."""
        if (
            event.data["entity_id"].startswith("sensor.")
            and self._find_batteries() != self._batteries
        ):
            self.async_push_state()
        if "old_entity_id" not in event.data:
            return
        for taster in self.tasters.values():
            if taster.source["kind"] == SOURCE_ENTITIES:
                self.hass.async_create_task(
                    self._async_listen(taster), f"{DOMAIN} listen"
                )

    @callback
    def _find_batteries(self) -> dict[str, str | None]:
        return {
            taster_id: async_battery(self.hass, taster.source)
            for taster_id, taster in self.tasters.items()
        }

    @callback
    def snapshot(self) -> dict[str, Any]:
        """Alles, was die Karte braucht."""
        tasters = []
        self._batteries = self._find_batteries()
        for taster in self.tasters.values():
            config = taster.config
            info = async_describe(self.hass, taster.source)
            if taster.source.get("ieee") in self.z2m.devices:
                info["missing"] = False
            # Hier gewählter Bereich geht vor dem des Geräts
            own_area = async_get_areas(self.hass).async_get_area(config.get("area") or "")
            info["device_area"] = info["area"]
            if own_area:
                info |= {"area": own_area.name, "area_id": own_area.id}
            entities = async_key_entities(self.hass, taster.source, config["layout"])
            numbers = sorted({*config["layout"], *config["keys"]}, key=int)
            tasters.append(
                info
                | {
                    "id": config["id"],
                    "source": taster.source["kind"],
                    "name": self.name(taster),
                    "own_name": config["name"],
                    "own_area": own_area.id if own_area else None,
                    "mode": config["mode"],
                    "imported": config["imported"],
                    "last": taster.last,
                    "battery": self._batteries[config["id"]],
                    "keys": [
                        empty_key()
                        | config["keys"].get(number, {})
                        | {
                            "key": number,
                            "types": config["layout"]
                            .get(number, {})
                            .get("types", []),
                            "timer": config["layout"].get(number, {}).get("timer", False),
                            "entity_id": entities.get(number),
                            "errors": {
                                kind: message
                                for (key, kind), message in taster.errors.items()
                                if key == number
                            },
                        }
                        for number in numbers
                    ],
                }
            )
        tasters.sort(key=lambda item: (item["area"] or "~", item["name"].casefold()))
        return {"kind": "state", "tasters": tasters}

    # --- Ändern ----------------------------------------------------------------

    def get(self, taster_id: str) -> Taster:
        """Taster nach ID."""
        if (taster := self.tasters.get(taster_id)) is None:
            raise HomeAssistantError("Diesen Taster gibt es nicht mehr")
        return taster

    async def async_add(self, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Taster freigeben, auf Wunsch samt Belegung aus Automationen."""
        added: list[tuple[Taster, list[str]]] = []
        for item in items:
            source, layout = await self._async_resolve(item["source"])
            taster = Taster(
                {
                    "id": uuid.uuid4().hex[:12],
                    "source": source,
                    "name": item.get("name"),
                    "area": item.get("area"),
                    "mode": MODE_RESTART,
                    "layout": layout,
                    "keys": {},
                    "imported": [],
                }
            )
            self.tasters[taster.config["id"]] = taster
            await self._async_listen(taster)
            added.append((taster, item["automations"]))
        results = await self._async_import(added)
        for taster, _ in added:
            await self._async_build_all(taster)
        await self._async_save()
        self.async_push_state()
        return results

    async def async_import(
        self, taster_id: str, automations: list[str]
    ) -> list[dict[str, Any]]:
        """Belegung nachträglich aus Automationen übernehmen."""
        taster = self.get(taster_id)
        results = await self._async_import([(taster, automations)])
        await self._async_build_all(taster)
        await self._async_save()
        self.async_push_state()
        return results

    async def _async_import(
        self, wanted: list[tuple[Taster, list[str]]]
    ) -> list[dict[str, Any]]:
        """Automationen übersetzen und nur bei Erfolg ausschalten."""
        by_automation: dict[str, list[Taster]] = {}
        for taster, automations in wanted:
            for entity_id in automations:
                by_automation.setdefault(entity_id, []).append(taster)

        results = []
        for entity_id, tasters in by_automation.items():
            state = self.hass.states.get(entity_id)
            result = {"name": state.name if state else entity_id, "error": None}
            results.append(result)
            try:
                raw = self._raw_automation(entity_id)
                self._take_over(entity_id, raw, tasters)
            except (importer.NotConvertible, HomeAssistantError) as err:
                result["error"] = str(err)
                continue
            await self.hass.services.async_call(
                "automation",
                "turn_off",
                {ATTR_ENTITY_ID: entity_id, "stop_actions": False},
                blocking=True,
            )
            if raw.get("initial_state"):
                result["error"] = (
                    "übernommen, schaltet sich aber wegen „initial_state: true“ "
                    "nach jedem Neustart wieder ein. Bitte löschen."
                )
        return results

    def _raw_automation(self, entity_id: str) -> dict[str, Any]:
        component = self.hass.data.get("automation")
        entity = component.get_entity(entity_id) if component else None
        raw = getattr(entity, "raw_config", None)
        if not isinstance(raw, dict):
            raise HomeAssistantError("Automation nicht gefunden")
        return raw

    def _take_over(
        self, entity_id: str, raw: dict[str, Any], tasters: list[Taster]
    ) -> None:
        """Erst alles prüfen, dann alles eintragen."""
        devices = importer.button_devices(raw)
        lost = importer.async_lost_devices(self.hass, raw)
        origins: list[tuple[Taster, str]] = []
        for taster in tasters:
            own = async_device_id(self.hass, taster.source)
            if own in devices:
                origins.append((taster, own))
            elif len(lost) == len(devices) == len(tasters) == 1:
                # Der alte Taster ist weg, dieser hier tritt an seine Stelle
                origins.append((taster, next(iter(lost))))
            else:
                raise importer.NotConvertible("gehört zu einem anderen Taster")
        if missing := devices - {device_id for _, device_id in origins}:
            names = ", ".join(
                sorted(
                    async_describe(
                        self.hass, {"kind": SOURCE_HUE, "device_id": device}
                    )["device_name"]
                    or "einen Taster, den es nicht mehr gibt"
                    for device in missing
                )
            )
            raise importer.NotConvertible(f"steuert auch {names}, bitte mit auswählen")
        plans = []
        for taster, device_id in origins:
            keys = importer.convert(self.hass, raw, device_id)
            for key, events in keys.items():
                for kind in events:
                    if taster.event_config(key, kind):
                        raise importer.NotConvertible(
                            f"Taste {key} ist bei „{kind_name(kind)}“ schon belegt"
                        )
            plans.append((taster, keys))
        for taster, keys in plans:
            if not taster.config["keys"]:
                taster.config["mode"] = importer.mode(raw)
            for key, events in keys.items():
                target = taster.config["keys"].setdefault(key, empty_key())
                target["events"].update(events)
            if entity_id not in taster.config["imported"]:
                taster.config["imported"].append(entity_id)

    async def async_remove(self, taster_id: str, restore: bool) -> None:
        """Taster entfernen, auf Wunsch alte Automationen wieder einschalten."""
        taster = self.get(taster_id)
        await self._async_unlisten(taster)
        await self._async_clear(taster)
        del self.tasters[taster_id]
        await self._async_save()
        self.async_push_state()
        if restore and (
            entity_ids := [e for e in taster.config["imported"] if self.hass.states.get(e)]
        ):
            await self.hass.services.async_call(
                "automation", "turn_on", {ATTR_ENTITY_ID: entity_ids}, blocking=True
            )

    async def async_update(self, taster_id: str, changes: dict[str, Any]) -> None:
        """Name, Bereich, Ablauf oder Quelle ändern. Die Belegung bleibt erhalten."""
        taster = self.get(taster_id)
        if source := changes.pop("source", None):
            source, layout = await self._async_resolve(source, taster)
            await self._async_unlisten(taster)
            taster.config |= {"source": source, "layout": layout}
            taster.last = None
            await self._async_listen(taster)
        taster.config.update(changes)
        await self._async_save()
        self.async_push_state()

    async def async_set_key(
        self, taster_id: str, key: str, config: dict[str, Any]
    ) -> None:
        """Belegung einer Taste prüfen und speichern."""
        taster = self.get(taster_id)
        old = taster.config["keys"].get(key, empty_key())
        events = {}
        for kind, event in config["events"].items():
            cases = [dict(case) for case in event["cases"]]
            while cases and not cases[-1]["actions"]:
                cases.pop()
            if not cases:
                continue
            try:
                built = await _async_build_cases(self.hass, "Prüfung", cases)
            except InvalidCase as err:
                raise HomeAssistantError(f"{kind_name(kind)}: {err}") from err
            for case in built:
                await case.async_unload()
            events[kind] = {"cases": cases}
            if kind == REPEAT and event.get("interval"):
                events[kind]["interval"] = event["interval"]
            if trigger_id := old["events"].get(kind, {}).get("trigger_id"):
                events[kind]["trigger_id"] = trigger_id
        await self._async_clear(taster, key)
        taster.config["keys"][key] = {
            "label": config["label"],
            "icon": config["icon"],
            "events": events,
        }
        await self._async_build_all(taster, key)
        await self._async_save()
        self.async_push_state()

    async def async_copy(self, source_id: str, target_id: str) -> None:
        """Komplette Belegung eines Tasters auf einen anderen übertragen."""
        source, target = self.get(source_id), self.get(target_id)
        await self._async_clear(target)
        target.config["keys"] = {
            key: deepcopy(config)
            for key, config in source.config["keys"].items()
            if key in target.config["layout"]
        }
        target.config["mode"] = source.config["mode"]
        await self._async_build_all(target)
        await self._async_save()
        self.async_push_state()

    async def async_test(
        self, taster_id: str, key: str, kind: str, raw: list[dict[str, Any]], context: Context
    ) -> dict[str, Any]:
        """Entwurf einmal ausführen, ohne ihn zu speichern."""
        taster = self.get(taster_id)
        cases = await _async_build_cases(self.hass, f"{self.name(taster)}, Test", raw)
        try:
            return await self._async_execute(
                taster, key, kind, cases, None, None, context
            )
        finally:
            for case in cases:
                await case.async_unload()
