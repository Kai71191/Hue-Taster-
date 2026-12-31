"""Zigbee2MQTT und einzelne Entitäten als Quelle."""

import json

import pytest
from pytest_homeassistant.common import MockConfigEntry, async_fire_mqtt_message

from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr, entity_registry as er

IEEE = "0x0017880100000001"
KINDS = ("press", "press_release", "hold", "hold_release")
RWL022 = [f"{b}_{k}" for b in ("on", "off", "up", "down") for k in KINDS] + ["recall_0"]
Z2M = {"kind": "z2m", "ieee": IEEE}
BETT = "automation.taster_bett_links"
LAMPS = ("nachttisch_links", "nachttisch_rechts", "bett")


@pytest.fixture
def expected_lingering_timers():
    """Der nachgestellte MQTT-Client von Home Assistant lässt seinen Takt stehen."""
    return True


def toggle(lamp):
    return {"action": "light.toggle", "target": {"entity_id": f"light.{lamp}"}}


def case(*actions):
    return {"conditions": [], "actions": list(actions)}


class Z2m:
    def __init__(self, haus):
        self.haus, self.hass = haus, haus.hass

    def devices(self, name="Taster Bett Links", base="zigbee2mqtt", retain=True):
        listed = [
            {"ieee_address": "0x00", "type": "Coordinator", "friendly_name": "Coordinator", "definition": None},
            {
                "ieee_address": "0x01",
                "friendly_name": "Lampe",
                "definition": {"description": "Lampe", "exposes": [{"type": "light", "features": []}]},
            },
            {
                "ieee_address": IEEE,
                "friendly_name": name,
                "definition": {
                    "description": "Hue dimmer switch gen 2",
                    "exposes": [
                        {"type": "numeric", "property": "battery"},
                        {"type": "enum", "property": "action", "values": RWL022},
                    ],
                },
            },
        ]
        async_fire_mqtt_message(self.hass, f"{base}/bridge/devices", json.dumps(listed), retain=retain)

    def register(self, name="Taster Bett Links", area="Schlafzimmer"):
        entry = self.hass.config_entries.async_entries("mqtt")[0]
        device = dr.async_get(self.hass).async_get_or_create(
            config_entry_id=entry.entry_id,
            identifiers={("mqtt", f"zigbee2mqtt_{IEEE}")},
            name=name,
            suggested_area=area,
        )
        er.async_get(self.hass).async_get_or_create(
            "sensor", "mqtt", f"{IEEE}_battery", device_id=device.id,
            config_entry=entry, original_device_class="battery", suggested_object_id="bett_batterie",
        )
        return device.id

    async def send(self, action, name="Taster Bett Links", base="zigbee2mqtt", **kwargs):
        async_fire_mqtt_message(
            self.hass, f"{base}/{name}", json.dumps({"action": action, "battery": 90}), **kwargs
        )
        await self.hass.async_block_till_done()

    async def taster(self, *automations):
        self.devices()
        await self.hass.async_block_till_done()
        return await self.haus.add_source(Z2M, *automations)


@pytest.fixture
async def z2m(haus, mqtt_mock):
    helper = Z2m(haus)
    helper.device_id = helper.register()
    return helper


async def _started(haus):
    await haus.start()
    await haus.hass.async_block_till_done(wait_background_tasks=True)


async def test_liste_und_druckarten(haus, z2m):
    await _started(haus)
    z2m.devices()
    await haus.hass.async_block_till_done()
    found = await haus.manager.async_available()
    assert [d["device_name"] for d in found["z2m"]] == ["Taster Bett Links"]
    assert found["z2m"][0]["area"] == "Schlafzimmer"
    assert found["z2m"][0]["layout"] == {
        key: {"types": ["initial_press", "short_release", "long_press", "repeat", "long_release"]}
        for key in "1234"
    }
    taster, _ = await haus.add_source(Z2M)
    assert (await haus.manager.async_available())["z2m"] == []
    snapshot = haus.manager.snapshot()["tasters"][0]
    assert (snapshot["name"], snapshot["source"], snapshot["missing"]) == ("Taster Bett Links", "z2m", False)
    assert snapshot["keys"][0]["entity_id"] == "sensor.bett_batterie"
    with pytest.raises(HomeAssistantError, match="Gehört schon zu"):
        await haus.add_source(Z2M)
    with pytest.raises(HomeAssistantError, match="kennt diesen Taster nicht"):
        await haus.add_source({"kind": "z2m", "ieee": "0xdead"})


async def test_tasten_und_halten(haus, z2m):
    await _started(haus)
    taster, _ = await z2m.taster()

    async def seen(*actions):
        result = []
        for action in actions:
            taster.last = None
            await z2m.send(action)
            result.append(taster.last and (taster.last["key"], taster.last["event"]))
        return result

    assert await seen("on_press", "on_press_release", "up_press", "down_press", "off_press") == [
        ("1", "initial_press"), ("1", "short_release"), ("2", "initial_press"),
        ("3", "initial_press"), ("4", "initial_press"),
    ]
    hold = ("up_press", "up_hold", "up_hold", "up_hold", "up_hold_release")
    expected = ["initial_press", "long_press", "repeat", "repeat", "long_release"]
    assert await seen(*hold) == [("2", kind) for kind in expected]
    # Beim zweiten Mal beginnt alles von vorn
    assert await seen(*hold) == [("2", kind) for kind in expected]
    # Nur Wiederholung belegt: schon das erste Halten dimmt
    await haus.set_key(taster, "2", {"repeat": [case(toggle("bett"))]})
    assert [k for _, k in await seen(*hold)] == [
        "initial_press", "repeat", "repeat", "repeat", "long_release"
    ]
    # Fremdes und Leeres stört nicht
    assert await seen("recall_0", "", None) == [None, None, None]
    # Eine gespeicherte alte Nachricht ist kein Tastendruck
    taster.last = None
    await z2m.send("on_press", retain=True)
    assert taster.last is None


async def test_belegung_laeuft_und_folgt_umbenennung(haus, z2m, hass_storage):
    await _started(haus)
    taster, _ = await z2m.taster()
    await haus.set_key(taster, "1", {"initial_press": [case(toggle("bett"))]})
    await z2m.send("on_press")
    assert haus.is_on(*LAMPS) == ["bett"]
    # Laufende Änderungen kommen ohne das Merkmal „gespeichert“ an
    z2m.devices(name="Bett links neu", retain=False)
    await haus.hass.async_block_till_done()
    await z2m.send("on_press", name="Taster Bett Links")
    assert haus.is_on(*LAMPS) == ["bett"]
    await z2m.send("on_press", name="Bett links neu")
    assert haus.is_on(*LAMPS) == []
    assert hass_storage["hue_taster"]["data"]["tasters"][0]["source"]["topic"] == "zigbee2mqtt/Bett links neu"
    # Nach einem Neuladen sofort wieder da, auch bevor die Liste kommt
    assert await haus.hass.config_entries.async_reload(haus.entry.entry_id)
    await haus.hass.async_block_till_done(wait_background_tasks=True)
    await z2m.send("on_press", name="Bett links neu")
    assert haus.is_on(*LAMPS) == ["bett"]
    # Entfernt heißt still
    await haus.manager.async_remove(next(iter(haus.manager.tasters)), False)
    await z2m.send("on_press", name="Bett links neu")
    assert haus.is_on(*LAMPS) == ["bett"]


async def test_eigener_netzwerkname(haus, z2m):
    await _started(haus)
    z2m.devices(base="haus/zigbee")
    await haus.hass.async_block_till_done()
    taster, _ = await haus.add_source(Z2M)
    await z2m.send("off_press", base="haus/zigbee")
    assert taster.last["key"] == "4"


async def test_umzug_von_hue_behaelt_belegung(haus, z2m):
    """Taster ist von Hue nach Zigbee2MQTT gewandert."""
    await haus.automations()
    await _started(haus)
    taster, _ = await haus.add("bett_links", BETT)
    dr.async_get(haus.hass).async_remove_device(haus.devices["bett_links"])
    assert haus.manager.snapshot()["tasters"][0]["missing"]
    z2m.devices()
    await haus.hass.async_block_till_done()
    await haus.manager.async_update(taster.config["id"], {"source": Z2M})
    assert not haus.manager.snapshot()["tasters"][0]["missing"]
    await z2m.send("on_press")
    assert haus.is_on(*LAMPS) == ["nachttisch_links"]
    assert haus.state("light.nachttisch_links").attributes["rgb_color"] == (194, 0, 0)


async def test_verwaiste_automation_uebernehmen(haus, z2m):
    """Ohne vorherige Freigabe: Die Automation zeigt noch auf das alte Hue Gerät."""
    await haus.automations()
    await _started(haus)
    assert (await haus.manager.async_available())["orphans"] == []
    dr.async_get(haus.hass).async_remove_device(haus.devices["bett_links"])
    z2m.devices()
    await haus.hass.async_block_till_done()
    found = await haus.manager.async_available()
    assert [o["entity_id"] for o in found["orphans"]] == [BETT]
    taster, result = await haus.add_source(Z2M, BETT)
    assert result == [{"name": "Taster Bett Links", "error": None}]
    assert haus.state(BETT).state == "off"
    assert (await haus.manager.async_available())["orphans"] == []
    await z2m.send("off_press")
    assert haus.is_on(*LAMPS) == list(LAMPS)


async def test_verwaiste_automation_nach_neustart(haus, z2m):
    """Beim Start mit fehlendem Gerät ist die Automation „nicht verfügbar“."""
    dr.async_get(haus.hass).async_remove_device(haus.devices["bett_links"])
    await haus.automations()
    assert haus.state(BETT).state == "unavailable"
    await _started(haus)
    z2m.devices()
    await haus.hass.async_block_till_done()
    assert [o["entity_id"] for o in (await haus.manager.async_available())["orphans"]] == [BETT]
    _, result = await haus.add_source(Z2M, BETT)
    assert result[0]["error"] is None
    assert (await haus.manager.async_available())["orphans"] == []
    await z2m.send("on_press")
    assert haus.is_on(*LAMPS) == ["nachttisch_links"]


async def test_fremde_automation_wird_nicht_uebernommen(haus, z2m):
    await haus.automations()
    await _started(haus)
    _, result = await z2m.taster(BETT)
    assert result[0]["error"] == "gehört zu einem anderen Taster"
    assert haus.state(BETT).state == "on"


async def test_automation_mit_zigbee2mqtt_ausloesern(haus, z2m):
    trigger = {"trigger": "device", "domain": "mqtt", "device_id": z2m.device_id, "type": "action"}
    await haus.automations(
        [
            {
                "alias": "Z2M",
                "triggers": [{**trigger, "subtype": s, "id": s} for s in ("on_press_release", "up_hold")],
                "actions": [
                    {
                        "choose": [
                            {"conditions": [{"condition": "trigger", "id": "on_press_release"}], "sequence": [toggle("bett")]},
                            {"conditions": [{"condition": "trigger", "id": "up_hold"}], "sequence": [toggle("nachttisch_rechts")]},
                        ]
                    }
                ],
                "mode": "restart",
            }
        ]
    )
    await _started(haus)
    z2m.devices()
    await haus.hass.async_block_till_done()
    found = (await haus.manager.async_available())["z2m"][0]
    assert [(a["name"], a["reason"]) for a in found["automations"]] == [("Z2M", None)]
    taster, _ = await haus.add_source(Z2M, "automation.z2m")
    assert {k: list(v["events"]) for k, v in taster.config["keys"].items()} == {
        "1": ["short_release"], "2": ["repeat"],
    }


# --- Einzelne Entitäten ---------------------------------------------------------


def singles(*keys, slug="buro_taster_buro_wand"):
    return {"kind": "entities", "entities": {str(k): f"event.{slug}_taste_{k}" for k in keys}}


async def test_einzelne_entitaeten(haus, freezer):
    await haus.start()
    for key in range(1, 5):
        await haus.press("buero_wand", key)
    taster, _ = await haus.add_source(singles(1, 2, 3, 4), name="Wand")
    assert list(taster.config["layout"]["1"]["types"]) == [
        "initial_press", "short_release", "long_press", "repeat", "long_release",
    ]
    await haus.set_key(taster, "3", {"short_release": [case(toggle("bett"))]})
    freezer.tick(2)
    await haus.press("buero_wand", 3, "short_release")
    assert haus.is_on(*LAMPS) == ["bett"]
    assert (taster.last["key"], taster.last["status"]) == ("3", "done")
    # Umbenannte Entität
    er.async_get(haus.hass).async_update_entity(
        "event.buro_taster_buro_wand_taste_3", new_entity_id="event.wand_unten"
    )
    await haus.hass.async_block_till_done()
    freezer.tick(2)
    await haus.press("buero_wand", 3, "short_release")
    assert haus.is_on(*LAMPS) == []
    assert haus.manager.snapshot()["tasters"][0]["keys"][2]["entity_id"] == "event.wand_unten"


async def test_alter_zustand_ist_kein_druck(haus, freezer):
    await haus.start()
    entity = "event.buro_taster_buro_wand_taste_1"
    await haus.press("buero_wand", 1)
    taster, _ = await haus.add_source(singles(1))
    old = haus.state(entity)
    freezer.tick(60)
    haus.hass.states.async_set(entity, "unavailable")
    haus.hass.states.async_set(entity, old.state, old.attributes)
    await haus.hass.async_block_till_done()
    assert taster.last is None
    # Der erste echte Druck nach einem Ausfall zählt dagegen
    haus.hass.states.async_set(entity, "unavailable")
    await haus.press("buero_wand", 1)
    assert taster.last["event"] == "initial_press"


async def test_falsche_auswahl_wird_erklaert(haus):
    await haus.start()
    first = singles(1)["entities"]["1"]
    for entities, text in (
        ({}, "mindestens eine"),
        ({"1": first, "2": first}, "eigene Entität"),
        ({"1": "event.gibt_es_nicht"}, "nicht erreichbar"),
    ):
        with pytest.raises(HomeAssistantError, match=text):
            await haus.add_source({"kind": "entities", "entities": entities})
    await haus.add("buero_wand")
    with pytest.raises(HomeAssistantError, match="Taster Büro Wand"):
        await haus.add_source(singles(1))


async def test_andere_druckarten(haus):
    """Entitäten anderer Hersteller dürfen eigene Druckarten haben."""
    haus.hass.states.async_set("event.fremd", "unknown", {"event_types": ["multi_press_2", "initial_press"]})
    await haus.start()
    taster, _ = await haus.add_source({"kind": "entities", "entities": {"1": "event.fremd"}})
    assert taster.config["layout"]["1"]["types"] == ["initial_press", "multi_press_2"]
    await haus.set_key(taster, "1", {"multi_press_2": [case(toggle("bett"))]})
    from homeassistant.util import dt as dt_util

    haus.hass.states.async_set(
        "event.fremd", dt_util.utcnow().isoformat(), {"event_types": ["multi_press_2"], "event_type": "multi_press_2"}
    )
    await haus.hass.async_block_till_done()
    assert haus.is_on(*LAMPS) == ["bett"]


async def test_daten_aus_1_0_0(haus, hass_storage):
    hass_storage["hue_taster"] = {
        "version": 1, "minor_version": 1, "key": "hue_taster",
        "data": {"tasters": [{
            "id": "alt", "device_id": haus.devices["buero_wand"], "name": None, "mode": "restart",
            "layout": {}, "imported": [],
            "keys": {"1": {"label": None, "icon": None, "events": {"initial_press": {"cases": [case(toggle("bett"))]}}}},
        }]},
    }
    await haus.start()
    await haus.press("buero_wand", 1)
    assert haus.is_on(*LAMPS) == ["bett"]
    assert haus.manager.snapshot()["tasters"][0]["source"] == "hue"


async def test_ohne_mqtt(haus):
    await haus.start()
    found = await haus.manager.async_available()
    assert found["mqtt"] is False and found["z2m"] == []


async def test_leere_mqtt_verbindung(haus, mqtt_mock):
    assert isinstance(haus.hass.config_entries.async_entries("mqtt")[0], MockConfigEntry)
    await _started(haus)
    haus.manager.z2m._listed.set()
    assert (await haus.manager.async_available())["z2m"] == []
