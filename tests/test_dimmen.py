"""An/aus und Dimmen auf einer Taste, stufenlos und im Wechsel."""

import asyncio

import pytest

from homeassistant.core import Context

LAMP = "light.buero_decke"
LAMPS = ["light.nachttisch_links", "light.nachttisch_rechts"]


def dim(*entities, direction="auto", duration=4):
    return {
        "action": "hue_taster.dim",
        "target": {"entity_id": list(entities or (LAMP,))},
        "data": {"direction": direction, "duration": duration},
    }


def level(haus, entity_id=LAMP):
    state = haus.state(entity_id)
    return round(state.attributes["brightness"] / 2.55) if state.state == "on" else 0


@pytest.fixture
async def taster(haus):
    await haus.start()
    result, _ = await haus.add("buero_wand")
    config = {
        "label": None,
        "icon": None,
        "events": {
            "short_release": {"cases": [{"conditions": [], "actions": [{"action": "light.toggle", "target": {"entity_id": LAMP}}]}]},
            "repeat": {"interval": 0.2, "cases": [{"conditions": [], "actions": [dim()]}]},
        },
    }
    await haus.manager.async_set_key(result.config["id"], "1", config)
    return result


async def short(haus):
    await haus.press("buero_wand", 1, "initial_press")
    await haus.press("buero_wand", 1, "short_release")


async def hold(haus, seconds):
    await haus.press("buero_wand", 1, "initial_press")
    await haus.press("buero_wand", 1, "long_press")
    await asyncio.sleep(seconds)
    await haus.press("buero_wand", 1, "long_release")


async def test_eine_taste_fuer_alles(haus, taster):
    await haus.light("buero_decke", True, brightness=115)
    await short(haus)
    assert level(haus) == 0
    await short(haus)
    assert level(haus) == 45
    # Halten dimmt und schaltet nicht, jedes Mal andersherum
    await hold(haus, 0.7)
    up = level(haus)
    assert 60 <= up <= 80
    await asyncio.sleep(0.4)
    assert level(haus) == up
    await hold(haus, 0.7)
    down = level(haus)
    assert 30 <= down <= 60
    await hold(haus, 0.5)
    assert level(haus) > down


async def _dim(haus, action, context, times=1, wait=0.0):
    for _ in range(times):
        await haus.hass.services.async_call(
            "hue_taster", "dim", action["target"] | action["data"], blocking=True, context=context
        )
        await asyncio.sleep(wait)


async def test_nie_ganz_aus_und_an_den_enden_schluss(haus):
    await haus.start()
    await haus.light("buero_decke", True, brightness=60)
    context = Context()
    await _dim(haus, dim(direction="down", duration=1), context, 4, 0.15)
    assert level(haus) == 1
    context = Context()
    await _dim(haus, dim(duration=1), context, 6, 0.2)
    assert level(haus) == 100
    # Oben angekommen dreht dasselbe Halten nicht um, erst das nächste
    await _dim(haus, dim(duration=1), context)
    assert level(haus) == 100
    await _dim(haus, dim(duration=1), Context())
    assert level(haus) == 70


async def test_tempo_haengt_nicht_am_takt(haus):
    await haus.start()
    results = []
    for pause in (0.1, 0.4):
        await haus.light("buero_decke", True, brightness=26)
        await _dim(haus, dim(direction="up", duration=4), Context(), int(0.8 / pause) + 1, pause)
        results.append(level(haus))
    assert abs(results[0] - results[1]) <= 6


async def test_licht_aus(haus):
    await haus.start()
    await haus.light("buero_decke", False)
    await _dim(haus, dim(direction="down"), Context())
    assert level(haus) == 0
    await _dim(haus, dim(), Context())
    assert 1 <= level(haus) <= 10


async def test_mehrere_lampen(haus):
    """Unterschiede bleiben, ausgeschaltete Lampen bleiben aus."""
    await haus.start()
    await haus.light("nachttisch_links", True, brightness=51)
    await haus.light("nachttisch_rechts", True, brightness=128)
    await haus.light("bett", False)
    await _dim(haus, dim(*LAMPS, "light.bett", direction="up"), Context())
    assert [level(haus, e) for e in (*LAMPS, "light.bett")] == [27, 58, 0]
    haus.hass.states.async_set("light.nur_an", "on", {"supported_color_modes": ["onoff"]})
    await _dim(haus, dim("light.nur_an", "light.gibt_es_nicht"), Context())
