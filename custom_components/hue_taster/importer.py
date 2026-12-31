"""Vorhandene Taster-Automationen in Belegungen übersetzen.

Jeder Auslöser wird einzeln betrachtet: Alle Bedingungen auf die Auslöser-ID
stehen damit fest und fallen weg. Übrig bleibt genau das, was dieser eine
Tastendruck in der Automation getan hätte.
"""

from __future__ import annotations

import json
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr, entity_registry as er

from .const import HUE_DOMAIN, MODES
from .zigbee2mqtt import MQTT_DOMAIN, parse_action

type Step = dict[str, Any]


class NotConvertible(Exception):
    """Automation lässt sich nicht übernehmen."""


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    return list(value) if isinstance(value, (list, tuple)) else [value]


def _get(config: Step, plural: str, singular: str) -> list[Any]:
    return _as_list(config.get(plural, config.get(singular)))


# --- Auslöser ---------------------------------------------------------------


def _triggers(raw: Step) -> list[Step]:
    """Auslöser mit fester ID, verschachtelte Listen aufgelöst."""
    flat: list[Step] = []

    def collect(items: list[Any]) -> None:
        for item in items:
            if isinstance(item, dict) and "triggers" in item:
                collect(_as_list(item["triggers"]))
            elif isinstance(item, dict):
                flat.append(item)

    collect(_get(raw, "triggers", "trigger"))
    return [
        {**item, "id": str(item.get("id", index))}
        for index, item in enumerate(flat)
        if item.get("enabled") is not False
    ]


def _trigger_entities(trigger: Step) -> set[str]:
    target = trigger.get("target")
    ids = _as_list(trigger.get("entity_id"))
    if isinstance(target, dict):
        ids += _as_list(target.get("entity_id"))
    return {str(item) for item in ids}


# „hold“ kommt beim Halten immer wieder, genau wie die Wiederholung bei Hue
_Z2M_KINDS = {
    "press": "initial_press",
    "press_release": "short_release",
    "hold": "repeat",
    "hold_release": "long_release",
}


def _button(trigger: Step) -> tuple[str, str] | None:
    """Taste und Druckart, falls es ein Taster von Hue oder Zigbee2MQTT ist."""
    if trigger.get("trigger", trigger.get("platform")) != "device":
        return None
    subtype = str(trigger.get("subtype", ""))
    if trigger.get("domain") == HUE_DOMAIN and subtype.isdigit():
        return subtype, str(trigger.get("type"))
    if trigger.get("domain") == MQTT_DOMAIN and trigger.get("type") == "action":
        if parsed := parse_action(subtype):
            return parsed[0], _Z2M_KINDS[parsed[1]]
    return None


# --- Bedingungen auf die Auslöser-ID auswerten --------------------------------


def _resolve(condition: Any, trigger_id: str) -> Any:
    """True oder False, wenn die Bedingung feststeht, sonst die Bedingung."""
    if not isinstance(condition, dict) or condition.get("enabled") is False:
        return condition
    for kind in ("and", "or", "not"):
        if kind in condition or condition.get("condition") == kind:
            items = _as_list(condition.get(kind, condition.get("conditions")))
            return _resolve_group(kind, items, condition, trigger_id)
    if condition.get("condition") == "trigger":
        return trigger_id in [str(item) for item in _as_list(condition.get("id"))]
    return condition


def _resolve_group(kind: str, items: list[Any], original: Step, trigger_id: str) -> Any:
    resolved = [_resolve(item, trigger_id) for item in items]
    if resolved == items:
        return original
    fixed = [item for item in resolved if isinstance(item, bool)]
    rest = [item for item in resolved if not isinstance(item, bool)]
    if kind == "and" and False in fixed:
        return False
    if kind != "and" and True in fixed:
        return kind == "or"
    if not rest:
        return kind != "or"
    if len(rest) == 1 and kind != "not":
        return rest[0]
    return {"condition": kind, "conditions": rest}


def _resolve_all(conditions: list[Any], trigger_id: str) -> list[Any] | None:
    """Verbleibende Bedingungen oder None, wenn es nie zutrifft."""
    rest = []
    for condition in conditions:
        resolved = _resolve(condition, trigger_id)
        if resolved is False:
            return None
        if resolved is not True:
            rest.append(resolved)
    return rest


# --- Aktionen vereinfachen ----------------------------------------------------


def _is_condition(step: Step) -> bool:
    return "condition" in step or any(kind in step for kind in ("and", "or", "not"))


def _simplify(steps: list[Any], trigger_id: str, *, top: bool = True) -> list[Any]:
    result: list[Any] = []
    for step in steps:
        if not isinstance(step, dict) or step.get("enabled") is False:
            result.append(step)
        elif "choose" in step:
            result.extend(_simplify_choose(step, trigger_id))
        elif "if" in step:
            result.extend(_simplify_if(step, trigger_id))
        elif top and _is_condition(step):
            resolved = _resolve(step, trigger_id)
            if resolved is False:
                break
            if resolved is not True:
                result.append(resolved)
        else:
            result.append(step)
    return result


def _simplify_choose(step: Step, trigger_id: str) -> list[Any]:
    options: list[Step] = []
    default = _as_list(step.get("default"))
    for option in _as_list(step["choose"]):
        conditions = _resolve_all(_as_list(option.get("conditions")), trigger_id)
        if conditions is None:
            continue
        sequence = _simplify(_as_list(option.get("sequence")), trigger_id, top=False)
        if not conditions:
            # Trifft immer zu, alles danach käme nie dran
            default = sequence
            break
        options.append({"conditions": conditions, "sequence": sequence})
    else:
        default = _simplify(default, trigger_id, top=False)
    if not options:
        return default
    simplified: Step = {"choose": options}
    if default:
        simplified["default"] = default
    return [simplified]


def _simplify_if(step: Step, trigger_id: str) -> list[Any]:
    conditions = _resolve_all(_as_list(step["if"]), trigger_id)
    otherwise = _simplify(_as_list(step.get("else")), trigger_id, top=False)
    if conditions is None:
        return otherwise
    then = _simplify(_as_list(step.get("then")), trigger_id, top=False)
    if not conditions:
        return then
    simplified: Step = {"if": conditions, "then": then}
    if otherwise:
        simplified["else"] = otherwise
    return [simplified]


def _to_cases(steps: list[Any]) -> list[Step]:
    """Eine einzelne Verzweigung wird zu Fällen, alles andere zu einem Ablauf."""
    step = steps[0] if len(steps) == 1 else None
    if isinstance(step, dict) and step.get("enabled") is not False:
        if "choose" in step:
            cases = [
                {"conditions": option["conditions"], "actions": option["sequence"]}
                for option in step["choose"]
            ]
            if step.get("default"):
                cases.append({"conditions": [], "actions": step["default"]})
            return cases
        if "if" in step:
            cases = [{"conditions": step["if"], "actions": step["then"]}]
            if step.get("else"):
                cases.append({"conditions": [], "actions": step["else"]})
            return cases
    return [{"conditions": [], "actions": steps}] if steps else []


# --- Geräteaktionen in Entitätsaktionen umschreiben ---------------------------

_COVER_ACTIONS = {
    "open": "open_cover",
    "close": "close_cover",
    "stop": "stop_cover",
}


class _Tidy:
    """Schreibt Geräteschritte auf Entitäten um, wo beides dasselbe bewirkt."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._registry = er.async_get(hass)

    def _entity(self, value: Any) -> str | None:
        if not isinstance(value, str):
            return None
        return er.async_resolve_entity_id(self._registry, value)

    def condition(self, item: Any) -> Any:
        if not isinstance(item, dict):
            return item
        for kind in ("conditions", "and", "or", "not"):
            if isinstance(item.get(kind), list):
                return {**item, kind: [self.condition(sub) for sub in item[kind]]}
        if (
            item.get("condition") == "device"
            and item.get("type") in ("is_on", "is_off")
            and (entity_id := self._entity(item.get("entity_id")))
        ):
            state: Step = {
                "condition": "state",
                "entity_id": entity_id,
                "state": "on" if item["type"] == "is_on" else "off",
            }
            return state | {k: item[k] for k in ("for", "enabled") if k in item}
        return item

    def action(self, step: Any) -> Any:
        if not isinstance(step, dict):
            return step
        if _is_condition(step):
            return self.condition(step)
        if "device_id" in step and "type" in step and "domain" in step:
            return self._device_action(step)
        step = dict(step)
        if "service" in step and "action" not in step:
            step = {"action": step.pop("service"), **step}
        if "action" in step:
            if isinstance(step.get("entity_id"), (str, list)) and "target" not in step:
                step["target"] = {"entity_id": step.pop("entity_id")}
            for key in ("data", "metadata"):
                if step.get(key) == {}:
                    del step[key]
            return step
        for key in ("then", "else", "default", "sequence", "parallel"):
            if isinstance(step.get(key), list):
                step[key] = [self.action(sub) for sub in step[key]]
        if isinstance(step.get("if"), list):
            step["if"] = [self.condition(sub) for sub in step["if"]]
        if isinstance(step.get("choose"), list):
            step["choose"] = [
                {
                    **option,
                    "conditions": [
                        self.condition(c) for c in _as_list(option.get("conditions"))
                    ],
                    "sequence": [
                        self.action(s) for s in _as_list(option.get("sequence"))
                    ],
                }
                for option in step["choose"]
            ]
        return step

    def _device_action(self, step: Step) -> Step:
        entity_id = self._entity(step.get("entity_id"))
        extra = set(step) - {"device_id", "domain", "entity_id", "type", "metadata"}
        kind, domain = step["type"], step["domain"]
        if entity_id is None:
            return step
        target = {"target": {"entity_id": entity_id}}
        if domain == "light" and kind == "turn_on" and extra <= {"brightness_pct"}:
            data = {"data": {k: step[k] for k in extra}} if extra else {}
            return {"action": "light.turn_on", **target, **data}
        if extra:
            if domain == "cover" and kind == "set_position" and extra == {"position"}:
                return {
                    "action": "cover.set_cover_position",
                    **target,
                    "data": {"position": step["position"]},
                }
            return step
        if kind in ("toggle", "turn_on", "turn_off"):
            return {"action": f"{domain}.{kind}", **target}
        if domain == "light" and kind in ("brightness_increase", "brightness_decrease"):
            change = 10 if kind == "brightness_increase" else -10
            return {
                "action": "light.turn_on",
                **target,
                "data": {"brightness_step_pct": change},
            }
        if domain == "cover" and kind in _COVER_ACTIONS:
            return {"action": f"cover.{_COVER_ACTIONS[kind]}", **target}
        return step


# --- Öffentliche Funktionen ---------------------------------------------------


def _uses_trigger(cases: list[Step]) -> bool:
    text = json.dumps(cases)
    return "trigger." in text or "trigger[" in text or '"trigger"' in text


def button_devices(raw: Step) -> set[str]:
    """Alle Taster, auf die eine Automation reagiert."""
    return {
        str(trigger.get("device_id"))
        for trigger in _triggers(raw)
        if _button(trigger)
    }


def check(raw: Step) -> None:
    """Prüfen, ob sich eine Automation übernehmen lässt."""
    triggers = _triggers(raw)
    if not all(_button(trigger) for trigger in triggers):
        raise NotConvertible("hat noch andere Auslöser als Tasten")
    if raw.get("variables") or raw.get("trigger_variables"):
        raise NotConvertible("arbeitet mit eigenen Variablen")
    if any(trigger.get("variables") for trigger in triggers):
        raise NotConvertible("arbeitet mit eigenen Variablen")


@callback
def convert(hass: HomeAssistant, raw: Step, device_id: str) -> dict[str, dict[str, Step]]:
    """Belegung je Taste und Druckart aus einer Automation lesen."""
    check(raw)
    # Kopie ohne YAML-Klassen, die Vorlage bleibt unberührt
    raw = json.loads(json.dumps(raw, default=str))
    tidy = _Tidy(hass)
    keys: dict[str, dict[str, Step]] = {}
    for trigger in _triggers(raw):
        if trigger.get("device_id") != device_id:
            continue
        trigger_id = trigger["id"]
        common = _resolve_all(_get(raw, "conditions", "condition"), trigger_id)
        if common is None:
            continue
        cases = _to_cases(_simplify(_get(raw, "actions", "action"), trigger_id))
        cases = [
            {
                "conditions": [
                    tidy.condition(item) for item in [*common, *case["conditions"]]
                ],
                "actions": [tidy.action(item) for item in case["actions"]],
            }
            for case in cases
        ]
        while cases and not cases[-1]["actions"]:
            cases.pop()
        if not cases:
            continue
        event: Step = {"cases": cases}
        if _uses_trigger(cases):
            event["trigger_id"] = trigger_id
        key, kind = _button(trigger) or ("", "")
        events = keys.setdefault(key, {})
        if kind in events:
            raise NotConvertible(f"löst bei Taste {key} mehrfach dasselbe aus")
        events[kind] = event
    return keys


def mode(raw: Step) -> str:
    """Ablaufmodus der Automation."""
    value = raw.get("mode", "single")
    return value if value in MODES else "single"


def _automations(hass: HomeAssistant) -> list[tuple[Any, Step]]:
    component = hass.data.get("automation")
    return [
        (automation, automation.raw_config)
        for automation in getattr(component, "entities", [])
        if isinstance(getattr(automation, "raw_config", None), dict)
    ]


def _entry(hass: HomeAssistant, automation: Any, reason: str | None) -> dict[str, Any]:
    state = hass.states.get(automation.entity_id)
    return {
        "entity_id": automation.entity_id,
        "name": state.name if state else automation.entity_id,
        "on": state is not None and state.state == "on",
        "reason": reason,
        "devices": sorted(button_devices(automation.raw_config)),
    }


@callback
def async_find_automations(
    hass: HomeAssistant, device_id: str | None, event_entities: set[str]
) -> list[dict[str, Any]]:
    """Automationen, die auf diesen Taster reagieren."""
    found: list[dict[str, Any]] = []
    for automation, raw in _automations(hass):
        if device_id and device_id in button_devices(raw):
            reason = None
            try:
                convert(hass, raw, device_id)
            except NotConvertible as err:
                reason = str(err)
        elif any(event_entities & _trigger_entities(t) for t in _triggers(raw)):
            reason = "löst über die Event-Entität aus"
        else:
            continue
        found.append(_entry(hass, automation, reason))
    return found


@callback
def async_lost_devices(hass: HomeAssistant, raw: Step) -> set[str]:
    """Taster aus einer Automation, die es in Home Assistant nicht mehr gibt."""
    registry = dr.async_get(hass)
    return {d for d in button_devices(raw) if registry.async_get(d) is None}


@callback
def async_find_orphans(hass: HomeAssistant) -> list[dict[str, Any]]:
    """Automationen, deren Taster verschwunden ist, etwa nach einem Umzug."""
    found = []
    for automation, raw in _automations(hass):
        lost = async_lost_devices(hass, raw)
        if len(lost) != 1 or lost != button_devices(raw):
            continue
        try:
            keys = convert(hass, raw, next(iter(lost)))
        except NotConvertible:
            continue
        # Ohne Gerät ist die Automation nach einem Neustart „nicht verfügbar“,
        # nur bewusst ausgeschaltete bleiben außen vor
        state = hass.states.get(automation.entity_id)
        if keys and state is not None and state.state != "off":
            found.append(_entry(hass, automation, None))
    return found
