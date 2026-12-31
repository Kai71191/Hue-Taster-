"""Tastendruck, Doppelfunktion, Fehler und Speichern."""

import asyncio

import pytest

from homeassistant.core import callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from .conftest import C1, C2

LIGHT = "light.buero_decke"
ON = {"condition": "state", "entity_id": [LIGHT], "state": "on"}


def step(value):
    return {
        "action": "light.turn_on",
        "target": {"entity_id": LIGHT},
        "data": {"brightness_step_pct": value},
    }


def cover(service):
    return {"action": f"cover.{service}", "target": {"entity_id": [f"cover.{C1}", f"cover.{C2}"]}}


def case(*actions, when=()):
    return {"conditions": list(when), "actions": list(actions)}


async def test_doppelfunktion_licht_sonst_rollo(haus):
    await haus.start()
    taster, _ = await haus.add("buero_wand")
    await haus.set_key(taster, "2", {"initial_press": [case(step(20), when=[ON]), case(cover("open_cover"))]})
    await haus.set_key(taster, "3", {"initial_press": [case(step(-20), when=[ON]), case(cover("close_cover"))]})
    await haus.light("buero_decke", True, brightness=128)
    await haus.press("buero_wand", 2)
    assert haus.state(LIGHT).attributes["brightness"] == 178
    assert haus.shutters() == [50, 50]
    assert (taster.last["status"], taster.last["case"]) == ("done", 0)
    await haus.light("buero_decke", False)
    await haus.press("buero_wand", 2)
    assert haus.shutters() == [100, 100]
    assert haus.is_on("buero_decke") == []
    assert taster.last["case"] == 1
    # Ganz heruntergedimmt geht das Licht aus, der nächste Druck fährt das Rollo
    await haus.light("buero_decke", True, brightness=40)
    await haus.press("buero_wand", 3)
    assert haus.is_on("buero_decke") == [] and haus.shutters() == [100, 100]
    await haus.press("buero_wand", 3)
    assert haus.shutters() == [0, 0]


async def test_meldungen_an_die_karte(haus):
    await haus.start()
    taster, _ = await haus.add("buero_wand")
    await haus.set_key(
        taster,
        "1",
        {
            "initial_press": [case({"action": "light.toggle", "target": {"entity_id": LIGHT}})],
            "long_press": [case(cover("open_cover"), when=[ON])],
            "short_release": [case({"action": "gibt.es_nicht"})],
        },
    )
    seen = []
    async_dispatcher_connect(
        haus.hass,
        "hue_taster_message",
        callback(lambda m: seen.append(m["last"]["status"] if m["kind"] == "press" else m["kind"])),
    )

    async def press(key, kind):
        seen.clear()
        await haus.press("buero_wand", key, kind)
        return list(seen)

    assert await press(1, "initial_press") == ["pressed", "done"]
    assert await press(1, "initial_press") == ["pressed", "done"]
    assert await press(1, "long_press") == ["pressed", "no_match"]
    assert await press(1, "short_release") == ["pressed", "done", "error"]
    assert "gibt.es_nicht" in taster.last["message"]
    assert await press(4, "initial_press") == ["unassigned"]
    # Was nach einem belegten Druck noch kommt, stellt die Anzeige nicht um
    await press(1, "initial_press")
    last = dict(taster.last)
    assert await press(1, "repeat") == ["seen"]
    assert await press(1, "long_release") == ["seen"]
    assert taster.last == last and last["status"] == "done"
    # Anfang eines Drucks, bei dem erst das Loslassen etwas tut
    await haus.set_key(taster, "2", {"short_release": [case(step(10))]})
    assert await press(2, "initial_press") == ["pressed"]
    assert await press(2, "short_release") == ["pressed", "done"]
    # Fremder Taster meldet nichts
    seen.clear()
    await haus.press("bett_links", 1)
    assert seen == []


async def test_ungueltige_belegung_wird_abgelehnt(haus):
    await haus.start()
    taster, _ = await haus.add("buero_wand")
    good = case({"action": "light.toggle", "target": {"entity_id": LIGHT}})
    await haus.set_key(taster, "1", {"initial_press": [good]})
    with pytest.raises(HomeAssistantError, match="Erstes Drücken: Fall 2"):
        await haus.set_key(taster, "1", {"initial_press": [good, case({"quatsch": 1})]})
    assert taster.config["keys"]["1"]["events"]["initial_press"]["cases"] == [good]
    await haus.press("buero_wand", 1)
    assert haus.is_on("buero_decke")


@pytest.mark.parametrize(("mode", "expected"), [("restart", 1), ("single", 1), ("parallel", 2), ("queued", 2)])
async def test_ablauf(haus, mode, expected):
    await haus.start()
    taster, _ = await haus.add("buero_wand")
    await haus.manager.async_update(taster.config["id"], {"mode": mode})
    calls = []
    haus.hass.services.async_register("test", "zaehl", lambda call: calls.append(call.data["n"]))
    for key in ("1", "2"):
        await haus.set_key(
            taster,
            key,
            {"initial_press": [case({"delay": {"milliseconds": 80}}, {"action": "test.zaehl", "data": {"n": key}})]},
        )
    for key in (1, 2):
        await haus.hass.services.async_call(
            "hue", "druecken", {"taster": "buero_wand", "taste": key, "art": "initial_press"}, blocking=True
        )
        await asyncio.sleep(0.02)
    await asyncio.sleep(0.3)
    await haus.hass.async_block_till_done()
    assert len(calls) == expected
    if expected == 1:
        assert calls == (["2"] if mode == "restart" else ["1"])
    assert not taster.running


async def test_bleibt_nach_neustart_erhalten_und_schreibt_selten(haus, hass_storage):
    await haus.start()
    taster, _ = await haus.add("buero_wand")
    await haus.set_key(taster, "1", {"initial_press": [case(cover("open_cover"))]}, label="Auf")
    saved = str(hass_storage["hue_taster"])
    for _ in range(5):
        await haus.press("buero_wand", 1)
    assert str(hass_storage["hue_taster"]) == saved
    assert await haus.hass.config_entries.async_reload(haus.entry.entry_id)
    await haus.hass.async_block_till_done()
    await haus.hass.services.async_call(
        "cover", "close_cover", {"entity_id": [f"cover.{C1}", f"cover.{C2}"]}, blocking=True
    )
    await haus.press("buero_wand", 1)
    assert haus.shutters() == [100, 100]
    assert haus.manager.snapshot()["tasters"][0]["keys"][0]["label"] == "Auf"


async def test_kopieren_und_austauschen(haus):
    await haus.start()
    source, _ = await haus.add("buero_wand")
    target, _ = await haus.add("bett_rechts")
    small, _ = await haus.add("knopf")
    for key in ("1", "4"):
        await haus.set_key(source, key, {"initial_press": [case(cover("open_cover"))]})
    await haus.manager.async_copy(source.config["id"], target.config["id"])
    await haus.press("bett_rechts", 4)
    assert haus.shutters() == [100, 100]
    await haus.manager.async_copy(source.config["id"], small.config["id"])
    assert set(small.config["keys"]) == {"1"}
    # Neuer Taster, alte Belegung
    with pytest.raises(HomeAssistantError, match="Gehört schon zu „Knopf Flur“"):
        await haus.manager.async_update(source.config["id"], {"source": haus.hue("knopf")})
    await haus.manager.async_update(source.config["id"], {"source": haus.hue("bett_links")})
    await haus.set_key(source, "1", {"initial_press": [case(cover("close_cover"))]})
    await haus.press("bett_links", 1)
    assert haus.shutters() == [0, 0]
    await haus.press("buero_wand", 4)
    assert haus.shutters() == [0, 0]


async def test_testen_ohne_speichern(haus, hass_ws_client):
    await haus.start()
    taster, _ = await haus.add("buero_wand")
    client = await hass_ws_client(haus.hass)

    async def send(kind, **data):
        await client.send_json_auto_id({"type": f"hue_taster/{kind}", **data})
        while (msg := await client.receive_json())["type"] != "result":
            pass
        return msg

    draft = [case(step(20), when=[ON]), case(cover("open_cover"))]
    msg = await send("test", taster=taster.config["id"], key="2", event="initial_press", cases=draft)
    assert msg["result"] == {"status": "done", "message": None, "case": 1}
    assert haus.shutters() == [100, 100]
    assert taster.config["keys"] == {}
    msg = await send("test", taster=taster.config["id"], key="2", event="initial_press", cases=[case({"action": "a.b"})])
    assert msg["result"]["status"] == "error"
    msg = await send(
        "set_key", taster=taster.config["id"], key="2", label=" ", icon=None,
        events={"initial_press": {"cases": draft}, "long_press": {"cases": [case()]}},
    )
    assert msg["success"]
    assert taster.config["keys"]["2"] == {"label": None, "icon": None, "events": {"initial_press": {"cases": draft}}}
    msg = await send("available")
    assert [s["device_name"] for s in msg["result"]["hue"]] == ["Knopf Flur", "Taster Bett Links", "Taster Bett Rechts"]
    msg = await send("remove", taster="weg")
    assert msg["error"]["message"] == "Diesen Taster gibt es nicht mehr"


async def test_nur_admins_duerfen_aendern(haus, hass_ws_client, hass_read_only_access_token):
    await haus.start()
    taster, _ = await haus.add("buero_wand")
    client = await hass_ws_client(haus.hass, hass_read_only_access_token)
    await client.send_json_auto_id({"type": "hue_taster/subscribe"})
    assert (await client.receive_json())["success"]
    assert (await client.receive_json())["event"]["kind"] == "state"
    await client.send_json_auto_id({"type": "hue_taster/remove", "taster": taster.config["id"]})
    assert (await client.receive_json())["error"]["code"] == "unauthorized"


async def test_umbenanntes_und_geloeschtes_geraet(haus):
    await haus.start()
    taster, _ = await haus.add("buero_wand")
    registry = dr.async_get(haus.hass)
    registry.async_update_device(haus.devices["buero_wand"], name_by_user="Wand")
    assert haus.manager.snapshot()["tasters"][0]["name"] == "Wand"
    registry.async_remove_device(haus.devices["buero_wand"])
    assert haus.manager.snapshot()["tasters"][0]["missing"] is True
    assert len(haus.manager.snapshot()["tasters"][0]["keys"]) == 4


async def test_einrichtung_und_seitenleiste(haus):
    hass = haus.hass
    result = await hass.config_entries.flow.async_init("hue_taster", context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {"panel": True})
    assert result["type"] == "create_entry"
    await hass.async_block_till_done()
    assert "hue-taster" in hass.data["frontend_panels"]
    entry = hass.config_entries.async_entries("hue_taster")[0]
    result = await hass.config_entries.options.async_init(entry.entry_id)
    await hass.config_entries.options.async_configure(result["flow_id"], {"panel": False})
    await hass.async_block_till_done()
    assert "hue-taster" not in hass.data["frontend_panels"]
