"""Batteriestand in der Übersicht."""

from homeassistant.core import callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from .conftest import singles
from .test_quellen import Z2M, _started, expected_lingering_timers, z2m  # noqa: F401


def batteries(haus):
    return [t["battery"] for t in haus.manager.snapshot()["tasters"]]


async def test_hue(haus):
    await haus.start()
    await haus.add("bett_links")
    (battery,) = batteries(haus)
    assert haus.state(battery).state == "87"
    assert haus.state(battery).attributes["device_class"] == "battery"


async def test_zigbee2mqtt(haus, z2m):  # noqa: F811
    await _started(haus)
    await z2m.taster()
    assert batteries(haus) == ["sensor.bett_batterie"]


async def test_einzelne_entitaeten(haus):
    await haus.start()
    await haus.add_source(singles(1, 2, 3, 4))
    assert haus.state(batteries(haus)[0]).state == "14"


async def test_ohne_geraet_oder_sensor(haus):
    haus.hass.states.async_set("event.fremd", "unknown", {"event_types": ["initial_press"]})
    await haus.start()
    await haus.add_source({"kind": "entities", "entities": {"1": "event.fremd"}})
    assert batteries(haus) == [None]


async def test_aenderungen_kommen_sofort_an(haus):
    await haus.start()
    await haus.add("bett_links")
    (battery,) = batteries(haus)
    pushed = []
    async_dispatcher_connect(
        haus.hass,
        "hue_taster_message",
        callback(lambda m: pushed.append(m["tasters"][0]["battery"])),
    )
    registry = er.async_get(haus.hass)
    registry.async_update_entity(battery, new_entity_id="sensor.neuer_name")
    await haus.hass.async_block_till_done()
    assert pushed == ["sensor.neuer_name"]
    # Andere Sensoren lösen nichts aus
    registry.async_get_or_create("sensor", "test", "fremd")
    await haus.hass.async_block_till_done()
    assert len(pushed) == 1
    registry.async_update_entity("sensor.neuer_name", disabled_by=er.RegistryEntryDisabler.USER)
    await haus.hass.async_block_till_done()
    assert pushed == ["sensor.neuer_name", None]
