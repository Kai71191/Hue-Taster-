"""Bereich eines Tasters: eigener geht vor dem des Geräts."""

from homeassistant.core import callback
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers.dispatcher import async_dispatcher_connect


def area(haus):
    (taster,) = haus.manager.snapshot()["tasters"]
    return {k: taster[k] for k in ("area", "area_id", "own_area", "device_area")}


async def test_bereich_des_geraets(haus):
    await haus.start()
    await haus.add("bett_links")
    shown = area(haus)
    assert shown["area"] == shown["device_area"]
    assert ar.async_get(haus.hass).async_get_area(shown["area_id"]).name == shown["area"]
    assert shown["own_area"] is None


async def test_eigener_bereich(haus):
    await haus.start()
    kitchen = ar.async_get(haus.hass).async_create("Küche").id
    await haus.manager.async_add(
        [{"source": haus.hue("bett_links"), "automations": [], "area": kitchen}]
    )
    (taster_id,) = haus.manager.tasters
    device = area(haus)["device_area"]
    assert area(haus) == {
        "area": "Küche", "area_id": kitchen, "own_area": kitchen, "device_area": device,
    }
    await haus.manager.async_update(taster_id, {"area": None})
    assert area(haus)["area"] == device
    assert area(haus)["own_area"] is None


async def test_umbenannter_und_geloeschter_bereich(haus):
    await haus.start()
    areas = ar.async_get(haus.hass)
    kitchen = areas.async_create("Küche").id
    taster, _ = await haus.add("bett_links")
    await haus.manager.async_update(taster.config["id"], {"area": kitchen})
    pushed = []
    async_dispatcher_connect(
        haus.hass,
        "hue_taster_message",
        callback(lambda m: pushed.append(m["tasters"][0]["area"])),
    )
    areas.async_update(kitchen, name="Wohnküche")
    await haus.hass.async_block_till_done()
    assert pushed[-1] == "Wohnküche"
    areas.async_delete(kitchen)
    await haus.hass.async_block_till_done()
    assert pushed[-1] == area(haus)["device_area"]
    assert area(haus)["own_area"] is None
