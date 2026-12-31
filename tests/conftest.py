"""Nachgestelltes Haus: Hue Taster, Lampen und Rollos wie in den Beispiel-Automationen."""

from pathlib import Path

import pytest
from pytest_homeassistant.common import MockConfigEntry
import yaml

from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.setup import async_setup_component

HERE = Path(__file__).parent

C1 = "rollo_buero_links"
C2 = "rollo_buero_rechts"
TASTER = [
    ["bett_links", "Taster Bett Links", "Schlafzimmer", 4],
    ["bett_rechts", "Taster Bett Rechts", "Schlafzimmer", 4],
    ["buero_wand", "Taster Büro Wand", "Büro", 4],
    ["knopf", "Knopf Flur", "Flur", 1],
]
LAMPEN = [
    ["nachttisch_links", "Nachttisch links", "Schlafzimmer"],
    ["nachttisch_rechts", "Nachttisch rechts", "Schlafzimmer"],
    ["bett", "Bett", "Schlafzimmer"],
    ["buero_decke", "Büro Decke", "Büro"],
]
ROLLOS = [[C1, "Rollo Büro links", "Büro"], [C2, "Rollo Büro rechts", "Büro"]]


def beispiel_automationen(ids):
    text = (HERE / "beispiele.yaml").read_text()
    for name in sorted(ids, key=len, reverse=True):
        text = text.replace(name, ids[name])
    return yaml.safe_load(text)


class Haus:
    def __init__(self, hass):
        self.hass = hass
        self.entry = None

    async def setup(self):
        hass = self.hass
        assert await async_setup_component(hass, "homeassistant", {})
        for domain, data in (
            ("hue", {"taster": TASTER}),
            ("haus", {"lampen": LAMPEN, "rollos": ROLLOS}),
        ):
            entry = MockConfigEntry(domain=domain, data=data)
            entry.add_to_hass(hass)
            assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        self.devices = {slug: self.device("hue", slug) for slug, *_ in TASTER}

    def device(self, domain, slug):
        return next(
            d.id
            for d in dr.async_get(self.hass).devices
            if (domain, slug) in d.identifiers
        )

    async def automations(self, configs=None):
        registry = er.async_get(self.hass)
        ids = {
            "BETT_LINKS": self.devices["bett_links"],
            "BUERO_WAND": self.devices["buero_wand"],
            "BUERO_LICHT": self.device("haus", "buero_decke"),
            "BUERO_LICHT_ENTITY": registry.async_get("light.buero_decke").id,
        }
        assert await async_setup_component(
            self.hass, "automation", {"automation": configs or beispiel_automationen(ids)}
        )
        await self.hass.async_block_till_done()

    async def start(self):
        self.entry = MockConfigEntry(domain="hue_taster", title="Hue Taster")
        self.entry.add_to_hass(self.hass)
        assert await self.hass.config_entries.async_setup(self.entry.entry_id)
        await self.hass.async_block_till_done()
        return self.entry.runtime_data

    @property
    def manager(self):
        return self.entry.runtime_data

    async def add(self, slug, *automations):
        return await self.add_source(self.hue(slug), *automations)

    def hue(self, slug):
        return {"kind": "hue", "device_id": self.devices[slug]}

    async def add_source(self, source, *automations, name=None):
        known = set(self.manager.tasters)
        result = await self.manager.async_add(
            [{"source": source, "automations": list(automations), "name": name}]
        )
        (new,) = set(self.manager.tasters) - known
        return self.manager.tasters[new], result

    async def press(self, slug, key, kind="initial_press"):
        await self.hass.services.async_call(
            "hue", "druecken", {"taster": slug, "taste": key, "art": kind}, blocking=True
        )
        await self.hass.async_block_till_done()

    async def light(self, name, on, **data):
        await self.hass.services.async_call(
            "light",
            "turn_on" if on else "turn_off",
            {"entity_id": f"light.{name}", **data},
            blocking=True,
        )

    def state(self, entity_id):
        return self.hass.states.get(entity_id)

    def is_on(self, *names):
        return [n for n in names if self.state(f"light.{n}").state == "on"]

    def shutters(self):
        return [
            self.state(f"cover.{c}").attributes["current_position"] for c in (C1, C2)
        ]

    async def set_key(self, taster, key, events, label=None, icon=None):
        await self.manager.async_set_key(
            taster.config["id"],
            key,
            {
                "label": label,
                "icon": icon,
                "events": {kind: {"cases": cases} for kind, cases in events.items()},
            },
        )


def singles(*keys, slug="buro_taster_buro_wand"):
    return {"kind": "entities", "entities": {str(k): f"event.{slug}_taste_{k}" for k in keys}}


@pytest.fixture
async def haus(hass):
    house = Haus(hass)
    await house.setup()
    return house
