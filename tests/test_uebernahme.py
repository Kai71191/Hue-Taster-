"""Übernahme vorhandener Automationen: danach muss jeder Druck dasselbe bewirken."""

import pytest

from custom_components.hue_taster import importer

BETT = "automation.taster_bett_links"
BUERO = "automation.taster_buro_wand"
BETT_EVENT = "event.schlafzimmer_taster_bett_links_taste_4"
LAMPS = ("nachttisch_links", "nachttisch_rechts", "bett")


async def test_automationen_werden_lesbar(haus):
    await haus.automations()
    await haus.start()
    taster, result = await haus.add("bett_links", BETT)
    assert result == [{"name": "Taster Bett Links", "error": None}]
    assert haus.state(BETT).state == "off"
    assert taster.config["mode"] == "restart"
    keys = taster.config["keys"]
    assert set(keys) == {"1", "4"}
    assert keys["1"]["events"] == {
        "initial_press": {
            "cases": [
                {
                    "conditions": [],
                    "actions": [
                        {
                            "action": "light.toggle",
                            "target": {"entity_id": "light.nachttisch_links"},
                            "data": {"rgb_color": [194, 0, 0], "brightness_pct": 33},
                        }
                    ],
                }
            ]
        }
    }

    taster, _ = await haus.add("buero_wand", BUERO)
    keys = taster.config["keys"]
    assert set(keys) == {"2", "3", "4"}
    case = keys["2"]["events"]["initial_press"]["cases"][0]
    # Die Gerätebedingung wird zur Entitätsbedingung und bleibt bedienbar
    assert case["conditions"] == [
        {"condition": "state", "entity_id": "light.buero_decke", "state": "off"}
    ]
    assert case["actions"][0]["action"] == "cover.open_cover"


async def _record(haus):
    """Alle Tasten in beiden Lichtzuständen drücken und das Ergebnis notieren."""
    log = []
    for on in (False, True):
        for name in (*LAMPS, "buero_decke"):
            await haus.light(name, on, **({"brightness": 200} if on else {}))
        for slug in ("bett_links", "buero_wand"):
            for key in range(1, 5):
                await haus.press(slug, key)
                await haus.press(slug, key, "short_release")
                log.append(
                    (
                        slug,
                        key,
                        haus.is_on(*LAMPS, "buero_decke"),
                        haus.shutters(),
                        haus.state("light.nachttisch_links").attributes.get("rgb_color"),
                    )
                )
    return log


async def test_gleiches_verhalten_vorher_und_nachher(haus):
    await haus.automations()
    before = await _record(haus)
    assert any(entry[3] != [50, 50] for entry in before)
    # Ausgangslage wiederherstellen
    for shutter in haus.hass.states.async_entity_ids("cover"):
        await haus.hass.services.async_call(
            "cover", "set_cover_position", {"entity_id": shutter, "position": 50}, blocking=True
        )
    await haus.start()
    await haus.add("bett_links", BETT)
    await haus.add("buero_wand", BUERO)
    assert await _record(haus) == before


async def test_nicht_uebernehmbar_bleibt_eingeschaltet(haus):
    device = haus.devices["bett_links"]
    button = {"trigger": "device", "domain": "hue", "device_id": device, "type": "initial_press", "subtype": 1}
    action = [{"action": "light.turn_on", "target": {"entity_id": "light.bett"}}]
    await haus.automations(
        [
            {"alias": "Mit Lampe", "triggers": [button, {"trigger": "state", "entity_id": "light.bett"}], "actions": action},
            {"alias": "Mit Variablen", "variables": {"x": 1}, "triggers": [button], "actions": action},
            {"alias": "Zwei Taster", "triggers": [button, {**button, "device_id": haus.devices["bett_rechts"]}], "actions": action},
            {"alias": "Event", "triggers": [{"trigger": "state", "entity_id": BETT_EVENT}], "actions": action},
        ]
    )
    await haus.start()
    taster, result = await haus.add(
        "bett_links", "automation.mit_lampe", "automation.mit_variablen", "automation.zwei_taster"
    )
    assert [bool(r["error"]) for r in result] == [True, True, True]
    assert "Taster Bett Rechts" in result[2]["error"]
    assert taster.config["keys"] == {}
    for name in ("mit_lampe", "mit_variablen", "zwei_taster", "event"):
        assert haus.state(f"automation.{name}").state == "on"
    found = importer.async_find_automations(
        haus.hass, device, {BETT_EVENT}
    )
    assert {f["name"]: f["reason"] for f in found} == {
        "Mit Lampe": "hat noch andere Auslöser als Tasten",
        "Mit Variablen": "arbeitet mit eigenen Variablen",
        "Zwei Taster": None,
        "Event": "löst über die Event-Entität aus",
    }


async def test_eine_automation_fuer_zwei_taster(haus):
    button = {"trigger": "device", "domain": "hue", "type": "initial_press", "subtype": 1}
    await haus.automations(
        [
            {
                "alias": "Beide",
                "triggers": [
                    {**button, "device_id": haus.devices["bett_links"], "id": "links"},
                    {**button, "device_id": haus.devices["bett_rechts"], "id": "rechts"},
                ],
                "actions": [
                    {
                        "if": [{"condition": "trigger", "id": "links"}],
                        "then": [{"action": "light.turn_on", "target": {"entity_id": "light.nachttisch_links"}}],
                        "else": [{"action": "light.turn_on", "target": {"entity_id": "light.nachttisch_rechts"}}],
                    }
                ],
            }
        ]
    )
    await haus.start()
    await haus.manager.async_add(
        [
            {"source": haus.hue(s), "automations": ["automation.beide"]}
            for s in ("bett_links", "bett_rechts")
        ]
    )
    assert haus.state("automation.beide").state == "off"
    await haus.press("bett_rechts", 1)
    assert haus.is_on(*LAMPS) == ["nachttisch_rechts"]
    await haus.press("bett_links", 1)
    assert haus.is_on(*LAMPS) == ["nachttisch_links", "nachttisch_rechts"]


async def test_entfernen_schaltet_alte_automation_wieder_ein(haus):
    await haus.automations()
    await haus.start()
    taster, _ = await haus.add("bett_links", BETT)
    await haus.manager.async_remove(taster.config["id"], True)
    assert haus.state(BETT).state == "on"
    await haus.press("bett_links", 1)
    assert haus.is_on(*LAMPS) == ["nachttisch_links"]


T = {"condition": "trigger", "id": ["a", "b"]}
S = {"condition": "state", "entity_id": "light.x", "state": "on"}


@pytest.mark.parametrize(
    ("condition", "for_a", "for_c"),
    [
        (T, True, False),
        ({"condition": "trigger", "id": "a"}, True, False),
        (S, S, S),
        ({"condition": "and", "conditions": [T, S]}, S, False),
        ({"and": [T, S]}, S, False),
        ({"condition": "or", "conditions": [T, S]}, True, S),
        ({"condition": "not", "conditions": [T]}, False, True),
        ({"condition": "not", "conditions": [T, S]}, False, {"condition": "not", "conditions": [S]}),
        ({"or": [{"and": [T, S]}, {"not": [T]}]}, S, True),
        ({**T, "enabled": False}, {**T, "enabled": False}, {**T, "enabled": False}),
    ],
)
def test_ausloeser_bedingungen(condition, for_a, for_c):
    assert importer._resolve(condition, "a") == for_a
    assert importer._resolve(condition, "c") == for_c


def _raw(actions, conditions=()):
    return {
        "triggers": [
            {"trigger": "device", "domain": "hue", "device_id": "d", "type": kind, "subtype": 1, "id": kind}
            for kind in ("initial_press", "long_press")
        ],
        "conditions": list(conditions),
        "actions": actions,
    }


def _on(name):
    return {"action": "light.turn_on", "target": {"entity_id": f"light.{name}"}}


def _if(kind):
    return {"condition": "trigger", "id": kind}


async def test_verschiedene_schreibweisen(hass):
    def cases(raw, kind):
        event = importer.convert(hass, raw, "d").get("1", {}).get(kind)
        return event and event["cases"]

    # Mehrere Blöcke nacheinander, Standardzweig, Bedingung mitten im Ablauf
    raw = _raw([_on("immer"), {"if": [_if("long_press")], "then": [_on("lang")]}])
    assert cases(raw, "initial_press") == [{"conditions": [], "actions": [_on("immer")]}]
    assert cases(raw, "long_press") == [
        {"conditions": [], "actions": [_on("immer"), _on("lang")]}
    ]
    raw = _raw(
        [{"choose": [{"conditions": [_if("long_press"), S], "sequence": [_on("a")]}], "default": [_on("b")]}]
    )
    assert cases(raw, "initial_press") == [{"conditions": [], "actions": [_on("b")]}]
    assert cases(raw, "long_press") == [
        {"conditions": [S], "actions": [_on("a")]},
        {"conditions": [], "actions": [_on("b")]},
    ]
    raw = _raw([_if("long_press"), _on("a")])
    assert cases(raw, "initial_press") is None
    assert cases(raw, "long_press") == [{"conditions": [], "actions": [_on("a")]}]
    # Bedingung der ganzen Automation gilt für jeden Fall
    raw = _raw([{"choose": [{"conditions": [], "sequence": [_on("a")]}]}], [S])
    assert cases(raw, "long_press") == [{"conditions": [S], "actions": [_on("a")]}]
    # Alte Schreibweise
    old = {
        "trigger": {"platform": "device", "domain": "hue", "device_id": "d", "type": "initial_press", "subtype": 1},
        "action": {"service": "light.turn_on", "entity_id": "light.a", "data": {}},
    }
    assert cases(old, "initial_press") == [{"conditions": [], "actions": [_on("a") | {"target": {"entity_id": "light.a"}}]}]


async def test_ausloeser_id_in_vorlagen_bleibt_gueltig(haus):
    device = haus.devices["bett_links"]
    await haus.automations(
        [
            {
                "alias": "Vorlage",
                "triggers": [
                    {"trigger": "device", "domain": "hue", "device_id": device, "type": "initial_press", "subtype": n, "id": lamp}
                    for n, lamp in ((1, "bett"), (2, "nachttisch_rechts"))
                ],
                "actions": [
                    {"action": "light.turn_on", "target": {"entity_id": "light.{{ trigger.id }}"}}
                ],
            }
        ]
    )
    await haus.start()
    taster, result = await haus.add("bett_links", "automation.vorlage")
    assert result[0]["error"] is None
    await haus.press("bett_links", 2)
    assert haus.is_on(*LAMPS) == ["nachttisch_rechts"]
