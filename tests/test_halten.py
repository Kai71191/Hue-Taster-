"""Gedrückt halten: Takt des Tasters, eigenes Intervall und sicheres Ende."""

import asyncio
from unittest.mock import patch

import pytest

from homeassistant.util import dt as dt_util

from .conftest import singles

LAMP = "light.buero_decke"


def count(haus):
    calls = []
    haus.hass.services.async_register("test", "zaehl", lambda call: calls.append(call.context.id))
    return calls


def assign(interval=None, **extra):
    event = {"cases": [{"conditions": [], "actions": [{"action": "test.zaehl"}]}]}
    return {"label": None, "icon": None, "events": {"repeat": event | ({"interval": interval} if interval else {}), **extra}}


async def wait(haus, seconds):
    await asyncio.sleep(seconds)
    await haus.hass.async_block_till_done()


@pytest.fixture
async def taster(haus):
    await haus.start()
    result, _ = await haus.add("buero_wand")
    return result


async def test_ohne_intervall_gibt_der_taster_den_takt_vor(haus, taster):
    calls, logged = count(haus), []
    haus.hass.bus.async_listen("hue_taster_triggered", lambda e: logged.append(e.context.id))
    await haus.manager.async_set_key(taster.config["id"], "2", assign())
    for kind in ("initial_press", "long_press", "repeat", "repeat", "repeat", "long_release"):
        await haus.press("buero_wand", 2, kind)
    assert len(calls) == 3
    # Ein Eintrag im Logbuch je Halten, alle Schritte gehören dazu
    assert logged == [calls[0]] and len(set(calls)) == 1
    await haus.press("buero_wand", 2, "repeat")
    assert len(logged) == 2 and len(set(calls)) == 2


async def test_eigenes_intervall(haus, taster):
    calls = count(haus)
    await haus.manager.async_set_key(taster.config["id"], "2", assign(0.2))
    assert taster.config["keys"]["2"]["events"]["repeat"]["interval"] == 0.2
    await haus.press("buero_wand", 2, "initial_press")
    assert calls == []
    await haus.press("buero_wand", 2, "long_press")
    # Sofort der erste Schritt, das Signal des Tasters zählt nicht extra
    await haus.press("buero_wand", 2, "repeat")
    assert len(calls) == 1
    await wait(haus, 0.7)
    assert len(calls) == 4
    assert taster.last["event"] == "repeat"
    await haus.press("buero_wand", 2, "long_release")
    await wait(haus, 0.5)
    assert len(calls) == 4
    assert not taster.holds


async def test_lang_und_halten_zusammen(haus, taster):
    calls = count(haus)
    long_press = {"cases": [{"conditions": [], "actions": [{"action": "light.toggle", "target": {"entity_id": LAMP}}]}]}
    await haus.manager.async_set_key(taster.config["id"], "2", assign(0.2, long_press=long_press))
    await haus.press("buero_wand", 2, "long_press")
    assert haus.is_on("buero_decke") and calls == []
    await wait(haus, 0.3)
    assert len(calls) == 1
    await haus.press("buero_wand", 2, "long_release")


async def test_halten_wechselt_nicht_die_funktion(haus, taster):
    """„Dunkler, sonst Rollo runter“: Licht geht aus, das Rollo bleibt stehen."""
    on = [{"condition": "state", "entity_id": [LAMP], "state": "on"}]
    dim = {"action": "light.turn_on", "target": {"entity_id": LAMP}, "data": {"brightness_step_pct": -40}}
    close = {"action": "cover.close_cover", "target": {"entity_id": haus.hass.states.async_entity_ids("cover")}}
    cases = [{"conditions": on, "actions": [dim]}, {"conditions": [], "actions": [close]}]
    await haus.set_key(taster, "3", {"repeat": cases})
    await haus.light("buero_decke", True, brightness=150)
    for _ in range(5):
        await haus.press("buero_wand", 3, "repeat")
    assert haus.is_on("buero_decke") == [] and haus.shutters() == [50, 50]
    await haus.press("buero_wand", 3, "long_release")
    await haus.press("buero_wand", 3, "initial_press")
    await haus.press("buero_wand", 3, "repeat")
    assert haus.shutters() == [0, 0]


async def test_verlorenes_loslassen(haus, taster):
    calls = count(haus)
    await haus.manager.async_set_key(taster.config["id"], "2", assign(0.2))
    with patch("custom_components.hue_taster.manager.SIGNAL_TIMEOUT", 0.3):
        await haus.press("buero_wand", 2, "repeat")
        await wait(haus, 0.9)
        assert len(calls) == 2
        # Danach geht es normal weiter
        await haus.press("buero_wand", 2, "repeat")
        assert len(calls) == 3
        await haus.press("buero_wand", 2, "long_release")


async def test_langsame_aktion_wird_nicht_abgewuergt(haus, taster):
    calls = count(haus)
    config = assign(0.2)
    config["events"]["repeat"]["cases"][0]["actions"].insert(0, {"delay": {"milliseconds": 300}})
    await haus.manager.async_set_key(taster.config["id"], "2", config)
    await haus.press("buero_wand", 2, "repeat")
    await wait(haus, 1)
    await haus.press("buero_wand", 2, "long_release")
    assert len(calls) >= 2


async def test_aendern_und_entfernen_beendet_das_halten(haus, taster):
    calls = count(haus)
    await haus.manager.async_set_key(taster.config["id"], "2", assign(0.2))
    await haus.press("buero_wand", 2, "repeat")
    await haus.manager.async_remove(taster.config["id"], False)
    await wait(haus, 0.5)
    assert len(calls) == 1


async def test_entitaet_ohne_eigene_wiederholung(haus):
    """Neue einheitliche Druckarten: nur Anfang und Ende des Haltens."""
    types = {"event_types": ["press_start", "press_end", "long_press_start", "long_press_end"]}
    haus.hass.states.async_set("event.fremd", "unknown", types)

    async def send(kind):
        haus.hass.states.async_set("event.fremd", dt_util.utcnow().isoformat(), types | {"event_type": kind})
        await haus.hass.async_block_till_done()

    await haus.start()
    calls = count(haus)
    taster, _ = await haus.add_source({"kind": "entities", "entities": {"1": "event.fremd"}})
    assert taster.config["layout"]["1"] == {
        "types": ["press_start", "press_end", "long_press_start", "repeat", "long_press_end"],
        "timer": True,
    }
    await haus.manager.async_set_key(taster.config["id"], "1", assign())
    await send("press_start")
    await send("long_press_start")
    assert len(calls) == 1
    await wait(haus, 0.6)
    assert len(calls) == 2
    await send("long_press_end")
    await wait(haus, 0.6)
    assert len(calls) == 2


async def test_hue_entitaeten_senden_selbst(haus):
    await haus.start()
    await haus.press("buero_wand", 1)
    taster, _ = await haus.add_source(singles(1))
    assert "timer" not in taster.config["layout"]["1"]
