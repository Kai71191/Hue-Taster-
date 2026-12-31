"""Stufenlos dimmen, solange eine Taste gehalten wird.

Die Aktion wird beim Halten immer wieder aufgerufen. Wie weit gedimmt wird,
hängt von der vergangenen Zeit ab und nicht von der Zahl der Aufrufe. Dadurch
ist das Tempo gleich, egal wie oft sich der Taster meldet.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import voluptuous as vol

from homeassistant.components.light import brightness_supported
from homeassistant.core import HomeAssistant, ServiceCall, State, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.service import async_extract_entity_ids

from .const import DOMAIN

SERVICE_DIM = "dim"
DIRECTIONS = {"auto": 0, "up": 1, "down": -1}

DEFAULT_DURATION = 4
# Ganz aus geht das Licht beim Dimmen nie, dafür ist der kurze Druck da
MIN_LEVEL = 1.0
MAX_LEVEL = 100.0
# Der erste Schritt hat noch keinen Vorgänger, an dem sich die Zeit messen lässt
FIRST_STEP = 0.3
LONGEST_STEP = 1.5

SCHEMA = cv.make_entity_service_schema(
    {
        vol.Optional("direction", default="auto"): vol.In(DIRECTIONS),
        vol.Optional("duration", default=DEFAULT_DURATION): vol.All(
            vol.Coerce(float), vol.Range(min=1, max=30)
        ),
    }
)


@dataclass
class Run:
    """Ein Dimmvorgang, vom Halten bis zum Loslassen."""

    context_id: str
    direction: int
    levels: dict[str, float]
    last: float | None = None
    sent: dict[str, int] = field(default_factory=dict)


def _dimmable(state: State | None) -> bool:
    return (
        state is not None
        and state.state in ("on", "off")
        and brightness_supported(state.attributes.get("supported_color_modes"))
    )


class Dimmer:
    """Merkt sich je Lampengruppe Richtung und Helligkeit."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._runs: dict[frozenset[str], Run] = {}

    async def async_dim(self, call: ServiceCall) -> None:
        """Ein Stück weiter dimmen."""
        lights = frozenset(
            entity_id
            for entity_id in await async_extract_entity_ids(call)
            if entity_id.startswith("light.")
        )
        run = self._runs.get(lights)
        # Alle Wiederholungen eines Haltens haben denselben Kontext
        if run is None or run.context_id != call.context.id:
            run = self._start(lights, run, call)
            self._runs[lights] = run

        now = self.hass.loop.time()
        step = FIRST_STEP if run.last is None else min(now - run.last, LONGEST_STEP)
        run.last = now
        change = run.direction * step * MAX_LEVEL / call.data["duration"]
        targets: dict[int, list[str]] = {}
        for entity_id, level in run.levels.items():
            level = min(MAX_LEVEL, max(MIN_LEVEL, level + change))
            run.levels[entity_id] = level
            brightness = max(1, round(level * 2.55))
            if run.sent.get(entity_id) != brightness:
                run.sent[entity_id] = brightness
                targets.setdefault(brightness, []).append(entity_id)
        for brightness, entity_ids in targets.items():
            await self.hass.services.async_call(
                "light",
                "turn_on",
                {
                    "entity_id": entity_ids,
                    "brightness": brightness,
                    # Weich bis zum nächsten Schritt überblenden
                    "transition": round(step, 2),
                },
                blocking=True,
                context=call.context,
            )

    @callback
    def _start(self, lights: frozenset[str], last: Run | None, call: ServiceCall) -> Run:
        """Richtung und Ausgangslage bestimmen."""
        wanted = DIRECTIONS[call.data["direction"]]
        states = [s for e in sorted(lights) if _dimmable(s := self.hass.states.get(e))]
        levels = {
            state.entity_id: brightness / 2.55
            for state in states
            if state.state == "on"
            and (brightness := state.attributes.get("brightness")) is not None
        }
        if not levels:
            # Alles aus: von ganz dunkel hochdimmen, dunkler geht nicht
            if wanted < 0:
                return Run(call.context.id, wanted, {})
            return Run(call.context.id, 1, {s.entity_id: 0 for s in states})
        top = max(levels.values())
        if wanted:
            direction = wanted
        elif top >= MAX_LEVEL - 1:
            direction = -1
        elif top <= MIN_LEVEL + 1:
            direction = 1
        elif last:
            direction = -last.direction
        else:
            direction = -1 if top > MAX_LEVEL / 2 else 1
        return Run(call.context.id, direction, levels)


@callback
def async_register_service(hass: HomeAssistant) -> None:
    """Als normale Aktion anbieten, damit sie auch im HA-Editor funktioniert."""
    dimmer = Dimmer(hass)

    async def dim(call: ServiceCall) -> Any:
        await dimmer.async_dim(call)

    hass.services.async_register(DOMAIN, SERVICE_DIM, dim, schema=SCHEMA)
