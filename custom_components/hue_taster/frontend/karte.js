/* Hue Taster: Karte, Seitenleiste und Bearbeiten-Dialog. Ohne Build-Schritt. */
(async () => {
  const CARD = "hue-taster-card";
  const PANEL = "hue-taster-panel";
  const BOARD = "hue-taster-board";
  const DIALOG = "hue-taster-dialog";

  await customElements.whenDefined("home-assistant");
  if (customElements.get(CARD)) return;

  // ---------------------------------------------------------------- Hilfen

  /** Element bauen: h("div.klasse", {eigenschaft, onclick}, kinder…) */
  const h = (tag, props = {}, ...children) => {
    const [name, ...classes] = tag.split(".");
    const el = document.createElement(name);
    if (classes.length) el.className = classes.join(" ");
    for (const [key, value] of Object.entries(props || {})) {
      if (value === undefined || value === null) continue;
      if (key.startsWith("on")) el.addEventListener(key.slice(2), value);
      else if (key === "style" || key.includes("-") || key === "role") el.setAttribute(key, value);
      else el[key] = value;
    }
    el.append(...children.flat(3).filter((c) => c !== null && c !== undefined && c !== false));
    return el;
  };
  const icon = (name, cls = "") => {
    const el = document.createElement("ha-icon");
    el.setAttribute("icon", name);
    if (cls) el.className = cls;
    return el;
  };
  const fire = (el, type, detail) =>
    el.dispatchEvent(new CustomEvent(type, { detail, bubbles: true, composed: true }));
  const list = (value) => (value === undefined || value === null ? [] : Array.isArray(value) ? value : [value]);
  const clone = (value) => JSON.parse(JSON.stringify(value));
  const message = (err) => err?.message || err?.error || String(err);

  /** Editoren von Home Assistant laden, die es sonst erst auf anderen Seiten gibt. */
  let selectorsLoaded;
  const loadSelectors = () =>
    (selectorsLoaded ??= (async () => {
      if (customElements.get("ha-selector")) return;
      if (!window.loadCardHelpers) {
        const resolver = document.createElement("partial-panel-resolver");
        resolver.hass = { panels: [{ url_path: "tmp", component_name: "lovelace" }] };
        resolver._updateRoutes();
        await resolver.routerOptions.routes.tmp.load();
      }
      const helpers = await window.loadCardHelpers();
      const card = await helpers.createCardElement({ type: "entities", entities: [] });
      await card.constructor.getConfigElement();
      await customElements.whenDefined("ha-selector");
    })().catch((err) => {
      selectorsLoaded = undefined;
      throw err;
    }));

  // ------------------------------------------------- Gemeinsame Verbindung

  const store = {
    tasters: null,
    error: null,
    listeners: new Set(),
    connection: null,
    connect(hass) {
      if (this.connection === hass.connection) return;
      this.connection = hass.connection;
      const subscribe = () =>
        hass.connection
          .subscribeMessage((msg) => this.receive(msg), { type: "hue_taster/subscribe" })
          .catch((err) => {
            this.error = message(err);
            this.emit({ kind: "state" });
            setTimeout(subscribe, 5000);
          });
      subscribe();
    },
    receive(msg) {
      this.error = null;
      if (msg.kind === "state") this.tasters = msg.tasters;
      else if (msg.kind === "press") {
        const taster = this.get(msg.id);
        if (taster) taster.last = msg.last;
      }
      this.emit(msg);
    },
    emit(msg) {
      for (const listener of [...this.listeners]) listener(msg);
    },
    get(id) {
      return this.tasters?.find((t) => t.id === id);
    },
  };

  // ------------------------------------------------------------- Druckarten

  const EVENTS = {
    initial_press: {
      name: "Erstes Drücken",
      short: "",
      help: "Sofort beim Drücken, auch am Anfang eines langen Drucks.",
    },
    press_start: { name: "Erstes Drücken", short: "", help: "Sofort beim Drücken, auch am Anfang eines langen Drucks." },
    short_release: { name: "Kurzes Drücken", short: "", help: "Beim Loslassen nach einem kurzen Druck." },
    single_press: { name: "Kurzes Drücken", short: "", help: "Nach einem einzelnen kurzen Druck." },
    press_end: { name: "Loslassen", short: "Loslassen: ", help: "Bei jedem Loslassen." },
    double_short_release: { name: "Doppeltes Drücken", short: "Doppelt: ", help: "Nach zweimal kurz drücken." },
    multi_press: { name: "Mehrfaches Drücken", short: "Mehrfach: ", help: "Nach mehrmaligem schnellem Drücken." },
    long_press: { name: "Langes Drücken", short: "Lang: ", help: "Einmal, sobald die Taste lang gedrückt ist." },
    long_press_start: { name: "Langes Drücken", short: "Lang: ", help: "Einmal, sobald die Taste lang gedrückt ist." },
    repeat: {
      name: "Gedrückt halten",
      short: "Halten: ",
      help: "Immer wieder, solange die Taste gehalten wird. Gut zum Dimmen.",
    },
    long_release: { name: "Langes Loslassen", short: "Loslassen: ", help: "Beim Loslassen nach langem Halten." },
    long_press_end: { name: "Langes Loslassen", short: "Loslassen: ", help: "Beim Loslassen nach langem Halten." },
  };
  const LONG = ["long_press", "repeat", "long_release"];
  const USUAL = ["initial_press", "short_release", "long_press", "repeat", "long_release"];
  /** Einzelne Entitäten können auch Druckarten anderer Hersteller melden. */
  const kindInfo = (kind) => {
    if (EVENTS[kind]) return EVENTS[kind];
    const name = kind.replaceAll("_", " ");
    return { name, short: `${name}: `, help: "" };
  };
  const sortKinds = (kinds) => {
    const known = Object.keys(EVENTS).filter((k) => kinds.includes(k));
    return [...known, ...kinds.filter((k) => !EVENTS[k]).sort()];
  };

  const SOURCES = { hue: "Hue Bridge", z2m: "Zigbee2MQTT", entities: "4 einzelne Entitäten" };

  // -------------------------------------------------------------- Funktionen

  const LIGHT = ["light"];
  const COVER = ["cover"];
  const SWITCH = ["switch", "input_boolean", "fan", "media_player", "humidifier"];
  const FUNCTIONS = {
    light_toggle: { text: "Licht an/aus", icon: "mdi:lightbulb-on-outline", domains: LIGHT, action: "light.toggle", fields: ["together", "brightness", "color"] },
    light_on: { text: "Licht an", icon: "mdi:lightbulb-on", domains: LIGHT, action: "light.turn_on", fields: ["brightness", "color"] },
    light_off: { text: "Licht aus", icon: "mdi:lightbulb-off", domains: LIGHT, action: "light.turn_off", fields: [] },
    brighter: { text: "Heller", icon: "mdi:brightness-6", domains: LIGHT, action: "light.turn_on", fields: ["step"], sign: 1 },
    darker: { text: "Dunkler", icon: "mdi:brightness-4", domains: LIGHT, action: "light.turn_on", fields: ["step"], sign: -1 },
    // Nur beim Halten sinnvoll, siehe dimmer.py
    dim: { text: "Dimmen im Wechsel", icon: "mdi:brightness-percent", domains: LIGHT, action: "hue_taster.dim", fields: ["tempo"], direction: "auto" },
    dim_up: { text: "Stufenlos heller", icon: "mdi:brightness-7", domains: LIGHT, action: "hue_taster.dim", fields: ["tempo"], direction: "up" },
    dim_down: { text: "Stufenlos dunkler", icon: "mdi:brightness-5", domains: LIGHT, action: "hue_taster.dim", fields: ["tempo"], direction: "down" },
    cover_open: { text: "Rollo hoch", icon: "mdi:window-shutter-open", domains: COVER, action: "cover.open_cover", fields: [] },
    cover_close: { text: "Rollo runter", icon: "mdi:window-shutter", domains: COVER, action: "cover.close_cover", fields: [] },
    cover_stop: { text: "Rollo stopp", icon: "mdi:stop", domains: COVER, action: "cover.stop_cover", fields: [] },
    cover_position: { text: "Rollo auf Position", icon: "mdi:window-shutter-settings", domains: COVER, action: "cover.set_cover_position", fields: ["position"] },
    scene: { text: "Szene", icon: "mdi:palette", domains: ["scene"], action: "scene.turn_on", fields: [] },
    switch_toggle: { text: "Gerät an/aus", icon: "mdi:power", domains: SWITCH, action: "homeassistant.toggle", fields: [] },
    script: { text: "Skript starten", icon: "mdi:script-text-play", domains: ["script"], action: "script.turn_on", fields: [] },
    custom: { text: "Eigene Aktion", icon: "mdi:playlist-edit" },
  };
  const PRESETS = {
    one: {
      text: "An/aus und Dimmen auf einer Taste",
      icon: "mdi:gesture-tap-hold",
      help: "Kurz drücken schaltet an und aus. Halten dimmt, bei jedem Halten andersherum.",
    },
    up: { text: "Heller, sonst Rollo hoch", icon: "mdi:swap-vertical", light: "brighter", hold: "dim_up", cover: "cover_open" },
    down: {
      text: "Dunkler, sonst Rollo runter",
      icon: "mdi:swap-vertical",
      light: "darker",
      hold: "dim_down",
      cover: "cover_close",
      help: "Ganz heruntergedimmt geht das Licht aus. Erst der nächste Druck fährt dann das Rollo.",
    },
  };
  const STEP = 20;
  const TEMPO = [["2.5", "Schnell (2,5 Sekunden)"], ["4", "Normal (4 Sekunden)"], ["8", "Langsam (8 Sekunden)"]];
  const DEFAULT_TEMPO = 2.5;
  const LOW_BATTERY = 20;
  /** So oft wird beim Dimmen nachgestellt, das Tempo bleibt davon unberührt. */
  const DIM_INTERVAL = "0.3";
  const HOLD_FN = { brighter: "dim_up", darker: "dim_down" };
  const PRESSES = ["initial_press", "press_start", "short_release", "single_press"];
  const isDim = (fn) => Boolean(FUNCTIONS[fn]?.direction);

  const same = (a, b) => JSON.stringify([...a].sort()) === JSON.stringify([...b].sort());
  const onlyKeys = (object, keys) => Object.keys(object || {}).every((k) => keys.includes(k));

  /** Einfache Funktion → Aktionen für Home Assistant */
  const buildActions = ({ fn, entities, v }) => {
    const def = FUNCTIONS[fn];
    const target = { entity_id: entities };
    const data = {};
    if (def.fields.includes("brightness") && v.brightness) data.brightness_pct = v.brightness;
    if (def.fields.includes("color") && v.rgb) data.rgb_color = v.rgb;
    if (def.fields.includes("color") && v.kelvin) data.color_temp_kelvin = v.kelvin;
    if (def.fields.includes("step")) data.brightness_step_pct = def.sign * (v.step || STEP);
    if (def.fields.includes("position")) data.position = v.position ?? 50;
    if (def.direction) Object.assign(data, { direction: def.direction, duration: Number(v.tempo || DEFAULT_TEMPO) });
    const extra = Object.keys(data).length ? { data } : {};
    if (fn === "light_toggle" && v.together && entities.length > 1) {
      return [
        {
          if: [{ condition: "state", entity_id: entities, state: "on", match: "any" }],
          then: [{ action: "light.turn_off", target }],
          else: [{ action: "light.turn_on", target, ...extra }],
        },
      ];
    }
    const action =
      fn === "switch_toggle" && entities.length && entities.every((e) => e.startsWith("switch."))
        ? "switch.toggle"
        : def.action;
    return [{ action, target, ...extra }];
  };

  /** Aktionen → einfache Funktion, falls sie sich ohne Verlust darstellen lassen */
  const parseActions = (actions) => {
    if (actions.length !== 1) return null;
    const step = actions[0];
    if (step.if && onlyKeys(step, ["if", "then", "else"]) && step.if.length === 1) {
      const cond = step.if[0];
      const off = parseActions(list(step.then));
      const on = parseActions(list(step.else));
      if (
        off?.fn === "light_off" && on?.fn === "light_on" && same(off.entities, on.entities) &&
        cond.condition === "state" && cond.state === "on" && cond.match === "any" &&
        onlyKeys(cond, ["condition", "entity_id", "state", "match"]) && same(list(cond.entity_id), on.entities)
      )
        return { fn: "light_toggle", entities: on.entities, v: { ...on.v, together: true } };
      return null;
    }
    const target = step.target;
    if (!step.action || !onlyKeys(step, ["action", "target", "data"]) || !target || !onlyKeys(target, ["entity_id"]))
      return null;
    const entities = list(target.entity_id);
    if (!entities.length || entities.some((e) => !/^[a-z_]+\.\w+$/.test(e))) return null;
    const data = step.data || {};
    const v = {};
    if (step.action === "light.turn_on" && "brightness_step_pct" in data) {
      const change = data.brightness_step_pct;
      if (!onlyKeys(data, ["brightness_step_pct"]) || typeof change !== "number" || !change) return null;
      return { fn: change > 0 ? "brighter" : "darker", entities, v: { step: Math.abs(change) } };
    }
    if (step.action === "hue_taster.dim") {
      const { direction = "auto", duration = 4 } = data;
      const dim = Object.keys(FUNCTIONS).find((k) => FUNCTIONS[k].direction === direction);
      if (!dim || typeof duration !== "number" || !onlyKeys(data, ["direction", "duration"])) return null;
      return { fn: dim, entities, v: { tempo: duration } };
    }
    const fn =
      step.action === "switch.toggle"
        ? "switch_toggle"
        : Object.keys(FUNCTIONS).find((k) => FUNCTIONS[k].action === step.action && !FUNCTIONS[k].sign);
    if (!fn) return null;
    const { fields } = FUNCTIONS[fn];
    const allowed = [
      ...(fields.includes("brightness") ? ["brightness_pct"] : []),
      ...(fields.includes("color") ? ["rgb_color", "color_temp_kelvin"] : []),
      ...(fields.includes("position") ? ["position"] : []),
    ];
    if (!onlyKeys(data, allowed) || (data.rgb_color && data.color_temp_kelvin)) return null;
    if (data.brightness_pct !== undefined) {
      if (typeof data.brightness_pct !== "number" || data.brightness_pct < 1) return null;
      v.brightness = data.brightness_pct;
    }
    if (data.rgb_color) v.rgb = data.rgb_color;
    if (data.color_temp_kelvin) v.kelvin = data.color_temp_kelvin;
    if (data.position !== undefined) v.position = data.position;
    if ([v.kelvin, v.position].some((n) => n !== undefined && typeof n !== "number")) return null;
    return { fn, entities, v };
  };

  const buildConditions = ({ when, entities }) =>
    when === "always"
      ? []
      : [
          {
            condition: "state",
            entity_id: entities,
            state: when,
            ...(when === "on" && entities.length > 1 ? { match: "any" } : {}),
          },
        ];

  const parseConditions = (conditions) => {
    if (!conditions.length) return { when: "always", entities: [] };
    const [cond] = conditions;
    if (
      conditions.length !== 1 || cond.condition !== "state" || !["on", "off"].includes(cond.state) ||
      !onlyKeys(cond, ["condition", "entity_id", "state", "match"])
    )
      return null;
    const entities = list(cond.entity_id);
    const any = cond.match === "any";
    if (entities.length > 1 && any !== (cond.state === "on")) return null;
    return { when: cond.state, entities };
  };

  // --------------------------------------------------------- Beschriftungen

  const PLURAL = { light: "Lampen", cover: "Rollos", switch: "Schalter", scene: "Szenen", script: "Skripte" };
  const DOMAIN_ICON = {
    light: "mdi:lightbulb-outline", cover: "mdi:window-shutter", switch: "mdi:power-socket-de", input_boolean: "mdi:toggle-switch-outline",
    fan: "mdi:fan", media_player: "mdi:speaker", humidifier: "mdi:air-humidifier", scene: "mdi:palette", script: "mdi:script-text-play",
  };
  const entityName = (hass, id) => hass.states[id]?.attributes.friendly_name || id;

  const targetName = (hass, target = {}) => {
    const entities = list(target.entity_id);
    const names = [
      ...list(target.floor_id).map((id) => hass.floors?.[id]?.name || id),
      ...list(target.area_id).map((id) => hass.areas?.[id]?.name || id),
      ...list(target.device_id).map((id) => hass.devices?.[id]?.name_by_user || hass.devices?.[id]?.name || "Gerät"),
      ...list(target.label_id),
    ];
    if (!names.length && entities.length > 1) {
      const all = entities.map((id) => entityName(hass, id));
      const joined = all.join(" + ");
      if (all.length === 2 && joined.length <= 26) return joined;
      const domains = new Set(entities.map((id) => id.split(".")[0]));
      return `${entities.length} ${(domains.size === 1 && PLURAL[[...domains][0]]) || "Geräte"}`;
    }
    return [...names, ...entities.map((id) => entityName(hass, id))].join(", ");
  };

  const SERVICE_TEXT = {
    "cover.open_cover": "hoch",
    "cover.close_cover": "runter",
    "cover.stop_cover": "stopp",
    "cover.toggle": "hoch/runter",
    "media_player.media_play_pause": "Start/Pause",
    "media_player.volume_up": "lauter",
    "media_player.volume_down": "leiser",
    "media_player.media_next_track": "nächster Titel",
    "media_player.media_previous_track": "voriger Titel",
  };

  /** Eine Aktion in wenigen Worten */
  const describeStep = (hass, step) => {
    if (step.alias) return step.alias;
    const simple = parseActions([step]);
    const name = targetName(hass, step.target || { entity_id: simple?.entities });
    if (simple) {
      const { fn, v } = simple;
      if (fn === "light_toggle" || fn === "switch_toggle") return `${name} an/aus`;
      if (fn === "light_on") return v.brightness ? `${name} ${v.brightness} %` : `${name} an`;
      if (fn === "light_off") return `${name} aus`;
      if (fn === "brighter" || fn === "dim_up") return `${name} heller`;
      if (fn === "darker" || fn === "dim_down") return `${name} dunkler`;
      if (fn === "dim") return `${name} dimmen`;
      if (fn === "cover_position") return `${name} auf ${v.position} %`;
      if (fn === "scene") return `Szene ${name}`;
      if (fn === "script") return name;
    }
    const service = step.action;
    if (service) {
      if (SERVICE_TEXT[service]) return `${name} ${SERVICE_TEXT[service]}`.trim();
      const [domain, action] = service.split(".");
      if (domain === "script" && !["turn_on", "turn_off", "toggle"].includes(action))
        return entityName(hass, `script.${action}`);
      if (["toggle", "turn_on", "turn_off"].includes(action) && name)
        return `${name} ${{ toggle: "an/aus", turn_on: "an", turn_off: "aus" }[action]}`;
      const title = hass.localize?.(`component.${domain}.services.${action}.name`) || service;
      return name ? `${title}: ${name}` : title;
    }
    if (step.scene) return `Szene ${entityName(hass, step.scene)}`;
    if (step.delay !== undefined) return "warten";
    return "Ablauf";
  };

  const describeActions = (hass, actions) => {
    if (!actions.length) return "nichts";
    const main = actions.find((a) => a.action || a.if || a.choose || a.scene) || actions[0];
    const text = describeStep(hass, main);
    return actions.length > 1 ? `${text} +${actions.length - 1}` : text;
  };

  const describeConditions = (hass, conditions) => {
    const simple = parseConditions(conditions);
    if (!simple) return "mit Bedingung";
    if (simple.when === "always") return "";
    return `wenn ${targetName(hass, { entity_id: simple.entities })} ${simple.when === "on" ? "an" : "aus"}`;
  };

  const actionIcon = (actions) => {
    const simple = parseActions(actions);
    if (simple) return FUNCTIONS[simple.fn].icon;
    const domain = actions.find((a) => a.action)?.action.split(".")[0];
    return (
      { light: "mdi:lightbulb", cover: "mdi:window-shutter", scene: "mdi:palette", script: "mdi:script-text-play",
        media_player: "mdi:music", climate: "mdi:thermostat", notify: "mdi:bell" }[domain] || "mdi:play"
    );
  };

  const kelvinToRgb = (k) => {
    const t = k / 100;
    const clamp = (x) => Math.round(Math.max(0, Math.min(255, x)));
    return [
      clamp(t <= 66 ? 255 : 329.7 * (t - 60) ** -0.133),
      clamp(t <= 66 ? 99.47 * Math.log(t) - 161.1 : 288.1 * (t - 60) ** -0.0755),
      clamp(t >= 66 ? 255 : t <= 19 ? 0 : 138.5 * Math.log(t - 10) - 305),
    ];
  };

  /** Alles, was auf eine Taste gedruckt wird */
  const describeKey = (hass, key) => {
    const lines = [];
    let first = null;
    for (const kind of sortKinds(Object.keys(key.events))) {
      const info = kindInfo(kind);
      const cases = key.events[kind]?.cases || [];
      cases.forEach((c, i) => {
        first ??= c;
        const text = describeActions(hass, c.actions);
        lines.push(i ? `sonst ${text}` : info.short + text);
      });
      if (cases.length === 1) {
        const when = describeConditions(hass, cases[0].conditions);
        if (when) lines.push(when);
      }
    }
    const simple = first && parseActions(first.actions);
    const rgb = simple?.v.rgb || (simple?.v.kelvin && kelvinToRgb(simple.v.kelvin));
    return {
      assigned: lines.length > 0,
      auto: lines[0] || "",
      main: key.label || lines[0] || "Nicht belegt",
      sub: key.label ? [] : lines.slice(1),
      icon: key.icon || (first ? actionIcon(first.actions) : null),
      rgb,
    };
  };

  const entitiesIn = (value) => {
    const found = new Set();
    const walk = (value, name) => {
      if (Array.isArray(value)) value.forEach((item) => walk(item, name));
      else if (value && typeof value === "object") Object.entries(value).forEach(([k, item]) => walk(item, k));
      else if (name === "entity_id" && typeof value === "string" && /^[a-z_]+\.\w+$/.test(value)) found.add(value);
    };
    walk(value, "");
    return [...found];
  };
  const usedEntities = (key) => entitiesIn(Object.values(key.events));

  const byName = (a, b) => a.name.localeCompare(b.name, "de", { numeric: true });
  /** Bereiche aus Home Assistant für eine Auswahl, mit eigenem Text für „keiner“ */
  const areaOptions = (hass, none) =>
    [["", none], ...Object.entries(hass.areas || {}).map(([id, a]) => ({ id, name: a.name })).sort(byName).map((a) => [a.id, a.name])];
  const domainOf = (id) => id.split(".")[0];
  /** Was man in einem Bereich schalten kann, Lampen zuerst. Einstellungen von Geräten und Ausgeblendetes zählen nicht. */
  const areaEntities = (hass, area, domains) =>
    !area ? [] : Object.values(hass.entities)
      .filter((e) => domains.includes(e.entity_id.split(".")[0]) && !e.hidden && !e.entity_category &&
        hass.states[e.entity_id] && (e.area_id || hass.devices[e.device_id]?.area_id) === area)
      .map((e) => ({ id: e.entity_id, name: entityName(hass, e.entity_id) }))
      .sort((a, b) => (domainOf(b.id) === "light") - (domainOf(a.id) === "light") || byName(a, b));
  /** Gruppen enthalten Lampen, die es auch einzeln gibt */
  const isGroup = (hass, id) => {
    const a = hass.states[id].attributes;
    return Boolean(a.is_hue_group || a.entity_id);
  };

  /** Batteriestand für die Anzeige, null ohne Batteriesensor. */
  const batteryInfo = (hass, taster) => {
    const state = hass.states[taster.battery]?.state;
    if (state === undefined) return null;
    const percent = Math.round(parseFloat(state));
    if (Number.isNaN(percent)) return { icon: "mdi:battery-unknown", text: "unbekannt", low: false };
    const tens = Math.min(10, Math.max(0, Math.round(percent / 10)));
    return {
      icon: tens === 10 ? "mdi:battery" : tens === 0 ? "mdi:battery-outline" : `mdi:battery-${tens}0`,
      text: `${percent} %`,
      low: percent <= LOW_BATTERY,
    };
  };
  const timeText = (iso) =>
    new Date(iso).toLocaleTimeString("de-DE", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
  const resultText = (last) =>
    ({ unassigned: "nicht belegt", no_match: "keine Bedingung passt", busy: "läuft noch", error: last.message })[
      last.status
    ] || "";

  // ------------------------------------------------------------ Taster-Bild

  const BOARD_CSS = `
    :host { display: block; --hit: var(--warning-color, #ffa600); }
    .grid { display: grid; gap: 20px 14px; grid-template-columns: repeat(auto-fill, minmax(min(100%, var(--taster-min, 156px)), 1fr)); }
    .taster { min-width: 0; max-width: 300px; width: 100%; display: flex; flex-direction: column; }
    button { font: inherit; color: inherit; border: 0; background: none; padding: 0; text-align: left; cursor: pointer; -webkit-tap-highlight-color: transparent; }
    button:disabled { cursor: default; }
    :focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
    .name { display: flex; align-items: center; gap: 4px; width: 100%; min-height: 40px; padding: 0 4px 6px; box-sizing: border-box; }
    .name span { flex: 1; min-width: 0; font-weight: 500; font-size: 14px; line-height: 1.25; overflow-wrap: anywhere; }
    .name small { display: flex; flex-wrap: wrap; align-items: center; column-gap: 8px; font-weight: 400; font-size: 12px; color: var(--secondary-text-color); }
    .name ha-icon { --mdc-icon-size: 18px; color: var(--secondary-text-color); flex: none; }
    .name .battery { display: inline-flex; align-items: center; gap: 2px; font-weight: inherit; font-size: inherit; line-height: inherit; white-space: nowrap; }
    .battery ha-icon { --mdc-icon-size: 15px; margin-left: -2px; color: inherit; }
    .name .battery.low { color: var(--error-color, #db4437); font-weight: 500; }
    .plate { position: relative; display: grid; gap: 5px; padding: 7px; border-radius: 20px;
      background: color-mix(in srgb, var(--primary-text-color) 9%, var(--card-background-color, #fff));
      box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--primary-text-color) 10%, transparent); }
    .key { position: relative; display: grid; grid-template-columns: 24px minmax(0, 1fr); align-items: center; gap: 9px;
      min-height: 66px; width: 100%; box-sizing: border-box; padding: 8px 10px; border-radius: 14px; overflow: hidden;
      background: var(--card-background-color, #fff); color: var(--primary-text-color);
      box-shadow: 0 1px 2px rgba(0, 0, 0, .16); transition: transform .08s; }
    .key:not(:disabled):active { transform: scale(.985); }
    .key::before { content: ""; position: absolute; inset: 0; border-radius: inherit; background: var(--hit); opacity: 0;
      box-shadow: inset 0 0 0 3px var(--hit); transition: opacity .9s ease-in; pointer-events: none; }
    .key.hit::before { opacity: .5; transition-duration: .04s; }
    .key.done { --hit: var(--success-color, #43a047); }
    .key.error { --hit: var(--error-color, #db4437); }
    .key > * { position: relative; }
    .sym { width: 24px; height: 24px; color: var(--state-icon-color, #44739e); }
    .sym ha-icon { --mdc-icon-size: 24px; display: block; }
    .sym i { position: absolute; right: -4px; bottom: -4px; width: 9px; height: 9px; border-radius: 50%;
      box-shadow: 0 0 0 2px var(--card-background-color, #fff), 0 0 0 2.5px var(--divider-color); }
    .text { min-width: 0; font-size: 13px; line-height: 1.25; }
    .main { padding-right: 9px; font-weight: 500; display: -webkit-box; -webkit-line-clamp: 3; -webkit-box-orient: vertical; overflow: hidden; overflow-wrap: break-word; hyphens: auto; hyphenate-limit-chars: 11 5 4; }
    .sub { color: var(--secondary-text-color); font-size: 12px; margin-top: 2px; overflow-wrap: break-word; hyphens: auto; hyphenate-limit-chars: 11 5 4; }
    .empty .main { font-weight: 400; color: var(--secondary-text-color); }
    .empty .sym { color: var(--secondary-text-color); }
    .key > .num { position: absolute; top: 5px; right: 9px; font-size: 11px; line-height: 1.3; color: var(--secondary-text-color); }
    .num ha-icon { --mdc-icon-size: 16px; color: var(--error-color, #db4437); display: block; }
    .last { min-height: 32px; margin: 6px 4px 0; font-size: 12px; line-height: 1.3; color: var(--secondary-text-color); overflow-wrap: anywhere; }
    .bad { color: var(--error-color, #db4437); }
    .note { padding: 24px 8px; text-align: center; color: var(--secondary-text-color); line-height: 1.45; }
    .note p { margin: 0 auto 16px; max-width: 34em; }
    .primary { display: inline-block; padding: 11px 20px; border-radius: 22px; background: var(--primary-color); color: var(--text-primary-color, #fff); font-weight: 500; }
    @media (prefers-reduced-motion: reduce) { .key, .key::before { transition: none; } }
  `;

  class Board extends HTMLElement {
    constructor() {
      super();
      this.attachShadow({ mode: "open" });
      this.only = null;
      this._listener = (msg) => {
        if (msg.kind === "press") this._press(msg);
        else if (msg.kind === "state") this._render();
      };
      this._timers = new Map();
      this._levels = new Map();
    }
    connectedCallback() {
      store.listeners.add(this._listener);
      this._render();
    }
    disconnectedCallback() {
      store.listeners.delete(this._listener);
    }
    set hass(hass) {
      this._hass = hass;
      store.connect(hass);
      const signature = this._signature();
      if (signature !== this._shown) this._render();
      else this._updateBatteries();
    }
    get visible() {
      const all = store.tasters || [];
      return this.only?.length ? this.only.map((id) => all.find((t) => t.id === id)).filter(Boolean) : all;
    }
    /** Nur neu zeichnen, wenn sich etwas Sichtbares geändert hat. */
    _signature() {
      const { states } = this._hass;
      return JSON.stringify([
        this._hass.user?.is_admin,
        this.visible.map((t) =>
          t.keys.map((k) => [
            states[k.entity_id]?.state === "unavailable",
            usedEntities(k).map((id) => states[id]?.attributes.friendly_name ?? null),
          ]),
        ),
      ]);
    }
    _render() {
      if (!this._hass || !this.isConnected) return;
      this._shown = this._signature();
      const admin = this._hass.user?.is_admin;
      const root = [h("style", { textContent: BOARD_CSS })];
      if (!store.tasters) {
        root.push(h("div.note", {}, store.error ? `Keine Verbindung: ${store.error}` : "Wird geladen …"));
      } else if (!this.visible.length) {
        root.push(
          h("div.note", {},
            h("p", {}, admin
              ? "Noch kein Taster freigegeben. Taster an der Hue Bridge und in Zigbee2MQTT werden samt Automationen automatisch gefunden."
              : "Noch kein Taster freigegeben."),
            admin && h("button.primary", { onclick: () => openDialog(this, { view: "add" }) }, "Taster hinzufügen"),
          ),
        );
      } else {
        root.push(h("div.grid", {}, this.visible.map((t) => this._taster(t, admin))));
      }
      this.shadowRoot.replaceChildren(...root);
    }
    /** Nur die Kopfzeile tauschen: der Stand kommt oft mit einem Druck, und die Taste soll weiter blinken. */
    _updateBatteries() {
      for (const el of this.shadowRoot.querySelectorAll(".taster")) {
        const taster = store.get(el.dataset.id);
        if (taster && this._levels.get(taster.id) !== this._hass.states[taster.battery]?.state)
          el.querySelector(".name").replaceWith(this._name(taster, this._hass.user?.is_admin));
      }
    }
    _name(taster, admin) {
      this._levels.set(taster.id, this._hass.states[taster.battery]?.state);
      const battery = batteryInfo(this._hass, taster);
      const area = taster.area && !taster.name.includes(taster.area) && taster.area;
      return h("button.name", {
          disabled: !admin,
          "aria-label": [taster.name, battery && `Batterie ${battery.text}`, "Einstellungen"].filter(Boolean).join(", "),
          onclick: () => openDialog(this, { view: "settings", id: taster.id }),
        },
        h("span", {}, taster.name,
          (area || battery) && h("small", {}, area,
            battery && h(`span.battery${battery.low ? ".low" : ""}`, { title: "Batterie" }, icon(battery.icon), battery.text))),
        admin && icon("mdi:cog-outline"));
    }
    _taster(taster, admin) {
      const { states } = this._hass;
      const offline = taster.keys.length > 0 && taster.keys.every((k) => states[k.entity_id]?.state === "unavailable");
      return h("div.taster", { "data-id": taster.id },
        this._name(taster, admin),
        h("div.plate", {}, taster.keys.map((key) => this._key(taster, key, admin))),
        h("div.last", {}, ...this._last(taster, offline)),
      );
    }
    _key(taster, key, admin) {
      const info = describeKey(this._hass, key);
      const missing = usedEntities(key).filter((id) => !this._hass.states[id]);
      const problem = Object.values(key.errors)[0] || (missing.length && `Nicht gefunden: ${missing.join(", ")}`);
      return h(`button.key${info.assigned ? "" : ".empty"}`, {
          "data-key": key.key,
          disabled: !admin,
          title: problem || undefined,
          "aria-label": [`Taste ${key.key}`, info.main, ...info.sub, problem].filter(Boolean).join(", "),
          onclick: () => openDialog(this, { view: "key", id: taster.id, key: key.key }),
        },
        h("span.sym", {},
          info.icon ? icon(info.icon) : admin && icon("mdi:plus"),
          info.rgb && h("i", { style: `background: rgb(${info.rgb.join(",")})` })),
        h("span.text", { lang: "de" },
          h("div.main", {}, info.main),
          info.sub.slice(0, 3).map((line) => h("div.sub", {}, line)),
          info.sub.length > 3 && h("div.sub", {}, `+${info.sub.length - 3} weitere`)),
        h("span.num", {}, problem ? icon("mdi:alert-circle") : key.key),
      );
    }
    _last(taster, offline) {
      if (taster.missing) return [h("span.bad", {}, "Gerät nicht mehr da. Unter dem Zahnrad auf „Austauschen“ tippen.")];
      if (offline) return [h("span.bad", {}, "Nicht erreichbar")];
      const { last } = taster;
      if (!last) return [];
      // Bei Doppelfunktionen steht hier, welcher Fall gelaufen ist
      const ran = last.status === "done" && taster.keys.find((k) => k.key === last.key)?.events[last.event]?.cases[last.case];
      const result = ran ? describeActions(this._hass, ran.actions) : resultText(last);
      return [
        `${timeText(last.time)} Taste ${last.key}, ${kindInfo(last.event).name}`,
        ...(result ? [h("br"), h(last.status === "error" ? "span.bad" : "span", {}, result)] : []),
      ];
    }
    _press({ id, last }) {
      const el = this.shadowRoot.querySelector(`.taster[data-id="${id}"]`);
      const taster = store.get(id);
      if (!el || !taster) return;
      el.querySelector(".last").replaceChildren(...this._last(taster, false));
      const key = el.querySelector(`.key[data-key="${last.key}"]`);
      if (!key) return;
      if (last.status === "pressed" || last.status === "unassigned") {
        // Bei schnellem Tippen jeden Druck einzeln aufblitzen lassen
        key.classList.remove("hit", "done", "error");
        void key.offsetWidth;
      }
      key.classList.toggle("done", last.status === "done");
      key.classList.toggle("error", last.status === "error");
      key.classList.add("hit");
      clearTimeout(this._timers.get(key));
      this._timers.set(key, setTimeout(() => key.classList.remove("hit"), last.status === "error" ? 2500 : 700));
    }
  }
  customElements.define(BOARD, Board);

  // ----------------------------------------------------------------- Dialog

  // --------------------------------------------------- Auf Dashboards kopieren

  const NEW_SECTION = "new";
  /** Zuletzt benutztes Dashboard, damit der nächste Taster gleich dorthin kann. */
  let lastDashboard = null;
  /** Ansichten und Abschnitte, in die eine Karte passt. Automatisch erzeugte nehmen keine an. */
  const placesOf = (config) =>
    (config?.views || []).flatMap((view, index) => {
      if (view.strategy || (view.type === "panel" && view.cards?.length)) return [];
      const sections = view.type === "sections" && (view.sections || []).flatMap((section, i) => {
        if (section.strategy) return [];
        const heading = section.title || section.cards?.find((c) => c.type === "heading" && c.heading)?.heading;
        return [{ id: String(i), name: heading || `Abschnitt ${i + 1}`, tasters: !!section.cards?.some((c) => c.type === `custom:${CARD}`) }];
      });
      return [{ id: String(index), name: view.title || view.path || `Ansicht ${index + 1}`, sections }];
    });
  /** Platz, der am besten zum Raum passt, sonst dort, wo schon Taster liegen. */
  const suggestSection = (view, area) => {
    if (!view?.sections) return null;
    const hit = view.sections.find((s) => sameRoom(s.name, area)) || view.sections.find((s) => s.tasters);
    return hit ? hit.id : NEW_SECTION;
  };
  const sameRoom = (name, area) => !!area && name.toLowerCase().includes(area.toLowerCase());
  const suggestPlace = (places, area) => {
    const view = places.find((v) => sameRoom(v.name, area))
      || places.find((v) => v.sections && v.sections.some((s) => sameRoom(s.name, area)))
      || places[0];
    return view ? { view: view.id, section: suggestSection(view, area) } : null;
  };
  /** Karte in die Dashboard-Konfiguration einfügen. */
  const placeCard = (config, { view, section }, card, heading) => {
    const target = config.views[Number(view)];
    if (section === null) (target.cards ??= []).push(card);
    else if (section === NEW_SECTION) (target.sections ??= []).push({ type: "grid", cards: [{ type: "heading", heading }, card] });
    else (target.sections[Number(section)].cards ??= []).push(card);
  };

  /** Druckart, die zuletzt auf einer Taste gespeichert wurde: dort geht es beim nächsten Öffnen weiter. */
  const lastKind = new Map();
  const openDialog = (from, params) =>
    fire(from, "show-dialog", {
      dialogTag: DIALOG,
      dialogImport: () => customElements.whenDefined(DIALOG),
      dialogParams: params,
    });

  const DIALOG_CSS = `
    :host { color: var(--primary-text-color); font-family: var(--ha-font-family-body, Roboto, sans-serif); }
    dialog { width: min(560px, 100vw); max-width: none; max-height: min(860px, 92dvh); padding: 0; border: 0; border-radius: 24px; overflow: hidden;
      background: var(--ha-dialog-surface-background, var(--card-background-color, #fff)); color: inherit; }
    dialog[open] { display: flex; flex-direction: column; }
    dialog::backdrop { background: rgba(0, 0, 0, .45); }
    @media (max-width: 600px) { dialog { width: 100vw; height: 100dvh; max-height: none; margin: 0; border-radius: 0; box-sizing: border-box;
      padding-top: var(--safe-area-inset-top, env(safe-area-inset-top)); padding-bottom: var(--safe-area-inset-bottom, env(safe-area-inset-bottom)); } }
    header { display: flex; align-items: center; gap: 4px; padding: 8px 8px 8px 20px; border-bottom: 1px solid var(--divider-color); }
    header div { flex: 1; min-width: 0; }
    h1 { outline: none; font-size: 19px; font-weight: 500; margin: 0; line-height: 1.3; }
    header small { color: var(--secondary-text-color); font-size: 13px; }
    main { flex: 1; overflow-y: auto; padding: 16px 20px 24px; overscroll-behavior: contain; }
    footer { display: flex; align-items: center; gap: 8px; padding: 10px 16px; border-top: 1px solid var(--divider-color); flex-wrap: wrap; }
    footer .grow { flex: 1; }
    button { font: inherit; font-size: 14px; color: inherit; border: 0; background: none; cursor: pointer; -webkit-tap-highlight-color: transparent; }
    :focus-visible { outline: 2px solid var(--primary-color); outline-offset: 2px; }
    button:disabled { opacity: .45; cursor: default; }
    .round { width: 44px; height: 44px; border-radius: 50%; display: grid; place-items: center; color: var(--secondary-text-color); flex: none; }
    .btn { min-height: 44px; padding: 0 18px; border-radius: 22px; font-weight: 500; color: var(--primary-color); display: inline-flex; align-items: center; justify-content: center; gap: 8px; }
    .btn.filled { background: var(--primary-color); color: var(--text-primary-color, #fff); }
    .btn.tonal { background: color-mix(in srgb, var(--primary-color) 14%, transparent); }
    .btn.danger { color: var(--error-color, #db4437); }
    .btn ha-icon { --mdc-icon-size: 20px; }
    .chips { display: flex; flex-wrap: wrap; gap: 8px; }
    .chip { min-height: 40px; padding: 0 14px; border-radius: 20px; box-shadow: inset 0 0 0 1px var(--divider-color); display: inline-flex; align-items: center; gap: 8px; }
    .chip[aria-selected="true"] { background: color-mix(in srgb, var(--primary-color) 16%, transparent); box-shadow: inset 0 0 0 1.5px var(--primary-color); font-weight: 500; }
    .chip i { width: 8px; height: 8px; border-radius: 50%; background: var(--primary-color); }
    .chip span { min-width: 0; text-align: left; line-height: 1.25; }
    .chip small { display: block; max-width: 230px; font-size: 12px; font-weight: 400; color: var(--secondary-text-color); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
    .chip:has(small:not(:empty)) { padding-block: 6px; }
    .chip.hit small { color: inherit; }
    .chip.hit { background: var(--warning-color, #ffa600); color: #000; }
    .help { color: var(--secondary-text-color); font-size: 13px; line-height: 1.4; margin: 10px 0 16px; }
    .warn { display: flex; gap: 10px; align-items: flex-start; padding: 12px; border-radius: 12px; font-size: 13px; line-height: 1.4; margin: 0 0 14px;
      background: color-mix(in srgb, var(--warning-color, #ffa600) 18%, transparent); }
    .warn.bad { background: color-mix(in srgb, var(--error-color, #db4437) 16%, transparent); }
    .warn ha-icon { --mdc-icon-size: 20px; flex: none; }
    .warn div { flex: 1; min-width: 0; overflow-wrap: anywhere; }
    .warn .btn { display: flex; min-height: 40px; padding: 0; margin: 4px 0 -6px; text-align: left; }
    .tiles { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
    .tile { min-height: 52px; padding: 8px 12px; border-radius: 14px; text-align: left; display: flex; align-items: center; gap: 10px; line-height: 1.25;
      background: color-mix(in srgb, var(--primary-text-color) 6%, transparent); }
    .tile.wide { grid-column: 1 / -1; background: color-mix(in srgb, var(--primary-color) 13%, transparent); }
    .tile small { display: block; margin-top: 2px; font-size: 12px; color: var(--secondary-text-color); }
    .tile ha-icon { color: var(--state-icon-color, #44739e); flex: none; }
    .case { border-radius: 16px; padding: 14px; margin-bottom: 12px; box-shadow: inset 0 0 0 1px var(--divider-color); }
    .row { display: flex; align-items: center; gap: 10px; }
    .row > b { width: 46px; flex: none; font-weight: 500; font-size: 14px; }
    .row + .field, .field + .row, .row + .row { margin-top: 10px; }
    .do { margin-top: 16px; }
    select, input[type="text"] { font: inherit; font-size: 16px; color: inherit; min-height: 46px; width: 100%; min-width: 0; box-sizing: border-box; padding: 0 12px; border-radius: 12px;
      border: 1px solid var(--divider-color); background: var(--card-background-color, #fff); }
    .field { display: block; margin-bottom: 4px; }
    .field + .field { margin-top: 14px; }
    .field > span { display: block; font-size: 13px; color: var(--secondary-text-color); margin-bottom: 6px; }
    ha-selector { display: block; }
    .editor { margin-top: 12px; }
    label.check { display: flex; align-items: flex-start; gap: 12px; padding: 9px 0; font-size: 14px; line-height: 1.35; cursor: pointer; }
    label.check input { width: 20px; height: 20px; margin: 0; flex: none; accent-color: var(--primary-color); }
    label.check small { display: block; color: var(--secondary-text-color); font-size: 13px; margin-top: 2px; }
    .picks { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 8px; }
    .picks:empty { display: none; }
    .picks + ha-selector { display: block; margin-top: 12px; }
    .pick { display: inline-flex; align-items: center; gap: 8px; }
    .pick ha-icon { --mdc-icon-size: 18px; color: var(--secondary-text-color); }
    .pick[aria-pressed="true"] { background: color-mix(in srgb, var(--primary-color) 16%, transparent); box-shadow: inset 0 0 0 1.5px var(--primary-color); }
    .pick[aria-pressed="true"] ha-icon { color: var(--primary-color); }
    .near { margin: 0 0 4px; }
    .near > span { font-size: 13px; color: var(--secondary-text-color); white-space: nowrap; }
    .near select { flex: 1; min-width: 0; }
    .quick { margin: 0 0 18px; }
    .quick .help { margin: 8px 0 0; }
    .pick { min-height: 40px; padding: 0 14px; border-radius: 20px; box-shadow: inset 0 0 0 1px var(--divider-color); font-size: 13px; text-align: left; }
    .tools { display: flex; justify-content: flex-end; margin: 6px -8px -8px 0; }
    details { margin-top: 20px; border-top: 1px solid var(--divider-color); }
    summary { padding: 14px 0; cursor: pointer; font-weight: 500; font-size: 14px; }
    details .field { margin-bottom: 14px; }
    section { padding: 4px 0 18px; }
    section + section { border-top: 1px solid var(--divider-color); padding-top: 16px; }
    h3 { font-size: 15px; font-weight: 500; margin: 0 0 10px; }
    .device { padding: 6px 0; border-bottom: 1px solid var(--divider-color); }
    .device .check + .check { padding: 0 0 9px 32px; }
    .device .info { margin: 0 0 9px 32px; font-size: 13px; line-height: 1.35; color: var(--secondary-text-color); }
    .status { font-size: 13px; line-height: 1.35; flex: 1 1 100%; overflow-wrap: anywhere; }
    .bad-text { color: var(--error-color, #db4437); }
    .good-text { color: var(--success-color, #43a047); }
  `;

  const MODES = {
    restart: "Neuer Druck bricht laufende Aktion ab",
    single: "Neuer Druck wird ignoriert, solange etwas läuft",
    queued: "Nacheinander ausführen",
    parallel: "Gleichzeitig ausführen",
  };

  class TasterDialog extends HTMLElement {
    constructor() {
      super();
      this.attachShadow({ mode: "open" });
      this._listener = (msg) => this._message(msg);
    }
    set hass(hass) {
      this._hass = hass;
      for (const el of this.shadowRoot.querySelectorAll("ha-selector")) el.hass = hass;
    }
    get hass() {
      return this._hass;
    }

    // --- Öffnen und Schließen (Home Assistant kümmert sich um die Zurück-Taste)

    showDialog(params) {
      this._params = params;
      this._status = null;
      this._asking = false;
      this._draft = null;
      this._before = null;
      this._title = h("h1", { tabIndex: -1, autofocus: true });
      this._subtitle = h("small");
      this._main = h("main");
      this._footer = h("footer");
      this._dialog = h("dialog", {
          "aria-label": "Hue Taster",
          oncancel: (ev) => {
            // Nur der eigene Abbruch, nicht der eines HA-Dialogs darüber
            if (ev.target !== this._dialog) return;
            ev.preventDefault();
            this.closeDialog();
          },
        },
        h("header", {},
          h("div", {}, this._title, this._subtitle),
          h("button.round", { "aria-label": "Schließen", onclick: () => this.closeDialog() }, icon("mdi:close"))),
        this._main,
        this._footer,
      );
      this.shadowRoot.replaceChildren(h("style", { textContent: DIALOG_CSS }), this._dialog);
      store.listeners.add(this._listener);
      requestAnimationFrame(() => this._dialog.isConnected && !this._dialog.open && this._dialog.showModal());
      this[`_${params.view}Start`]();
    }
    closeDialog() {
      if (!this._dialog) return true;
      if (this._dirty() && !this._asking) {
        this._asking = true;
        this._foot();
        return false;
      }
      this._finish();
      return true;
    }
    _finish() {
      if (!this._dialog) return;
      store.listeners.delete(this._listener);
      this._dialog.close();
      this._dialog = null;
      this.shadowRoot.replaceChildren();
      fire(this, "dialog-closed", { dialog: DIALOG });
    }
    _dirty() {
      return this._draft !== null && JSON.stringify(this._payload()) !== this._before;
    }
    get _taster() {
      return store.get(this._params.id);
    }
    get _slot() {
      return `${this._params.id}/${this._params.key}`;
    }
    _message(msg) {
      if (msg.kind === "state" || this._params.view !== "key" || msg.id !== this._params.id) return;
      const { key, event, status } = msg.last || msg;
      if (key !== this._params.key || (status && !["pressed", "unassigned"].includes(status))) return;
      const chip = this.shadowRoot.querySelector(`.chip[data-kind="${event}"]`);
      chip?.classList.add("hit");
      setTimeout(() => chip?.classList.remove("hit"), 700);
    }
    async _call(type, data = {}) {
      return this._hass.callWS({ type: `hue_taster/${type}`, ...data });
    }
    /** Befehl ausführen, Knöpfe sperren, Fehler unten anzeigen. */
    async _run(task) {
      if (this._busy) return;
      this._busy = true;
      this._status = null;
      this._foot();
      try {
        await task();
      } catch (err) {
        this._status = { bad: true, text: message(err) };
      } finally {
        this._busy = false;
        if (this._dialog) this._foot();
      }
    }
    _foot() {
      const status = this._status &&
        h("div.status", { role: "status" }, h(this._status.bad ? "span.bad-text" : "span.good-text", {}, this._status.text));
      const buttons = this._asking
        ? [
            h("div.status", { role: "status" }, "Änderungen verwerfen?"),
            h("span.grow"),
            h("button.btn", { onclick: () => { this._asking = false; this._foot(); } }, "Weiter bearbeiten"),
            h("button.btn.danger", { onclick: () => this._finish() }, "Verwerfen"),
          ]
        : [status, ...this[`_${this._params.view}Buttons`]()];
      this._footer.replaceChildren(...buttons.filter(Boolean));
      this._footer.hidden = !this._footer.childNodes.length;
    }
    _selector(selector, value, onchange, props = {}) {
      const el = document.createElement("ha-selector");
      Object.assign(el, { hass: this._hass, selector, value, required: false, narrow: true, ...props });
      el.addEventListener("value-changed", (ev) => {
        ev.stopPropagation();
        el.value = ev.detail.value;
        onchange(ev.detail.value);
      });
      return el;
    }
    _choice(options, value, onchange, label) {
      const el = h("select", { "aria-label": label, onchange: () => onchange(el.value) },
        (Array.isArray(options) ? options : Object.entries(options)).map(([id, text]) => h("option", { value: id, selected: id === value }, text)));
      return el;
    }
    _warn(text, { bad = false, button = null } = {}) {
      return h(`div.warn${bad ? ".bad" : ""}`, {}, icon("mdi:alert-outline"), h("div", {}, text, button));
    }

    // --- Taste belegen ----------------------------------------------------

    async _keyStart() {
      const key = this._taster.keys.find((k) => k.key === this._params.key);
      const types = key.types.length ? key.types : USUAL;
      this._types = sortKinds([...new Set([...types, ...Object.keys(key.events)])]);
      this._errors = key.errors;
      this._timer = key.timer;
      this._title.textContent = `Taste ${key.key}`;
      this._subtitle.textContent = this._taster.name;
      this._draft = {
        label: key.label || "",
        icon: key.icon || "",
        interval: key.events.repeat?.interval || "",
        events: Object.fromEntries(
          this._types.map((kind) => [kind, clone(key.events[kind]?.cases || []).map((c) => this._toUi(c))])),
      };
      this._before = JSON.stringify(this._payload());
      const filled = this._types.filter((kind) => this._draft.events[kind].length);
      this._kind = filled.find((kind) => kind === lastKind.get(this._slot)) || filled[0] || this._types[0];
      this._preset = null;
      this._look = false;
      this._area = this._taster.area_id || "";
      this._main.replaceChildren(h("p.help", {}, "Wird geladen …"));
      this._foot();
      try {
        await Promise.all([loadSelectors(), this._loadTexts()]);
      } catch (err) {
        console.error("hue-taster", err);
        this._status = { bad: true, text: "Die Auswahlfelder von Home Assistant ließen sich nicht laden. Bitte Seite neu laden." };
      }
      if (!this._dialog) return;
      this._keyRender();
    }
    /** Texte der HA-Editoren, die sonst nur in den Einstellungen geladen sind */
    async _loadTexts() {
      const hass = this._hass;
      await Promise.all([
        hass.loadFragmentTranslation?.("config"),
        ...["services", "conditions", "device_automation", "selector"].map((part) => hass.loadBackendTranslation?.(part)),
      ]).catch((err) => console.warn("hue-taster", err));
    }
    _toUi(c) {
      return { ...c, when: parseConditions(c.conditions), run: c.actions.length ? parseActions(c.actions) : null };
    }
    _payload() {
      const events = {};
      for (const [kind, cases] of Object.entries(this._draft.events)) {
        if (cases.length)
          events[kind] = {
            cases: cases.map((c) => ({
              conditions: c.when ? buildConditions(c.when) : c.conditions,
              actions: c.run ? buildActions(c.run) : c.actions,
            })),
            ...(kind === "repeat" && this._draft.interval ? { interval: Number(this._draft.interval) } : {}),
          };
      }
      return { label: this._draft.label.trim() || null, icon: this._draft.icon || null, events };
    }
    _changed() {
      this._status = null;
      this._foot();
      this._preview?.();
    }
    _keyRender() {
      const top = this._main.scrollTop;
      const cases = this._draft.events[this._kind];
      const filled = (kind) => this._draft.events[kind]?.length > 0;
      const parts = [
        h("div.chips", { role: "tablist", "aria-label": "Druckart" },
          this._types.map((kind) =>
            h("button.chip", {
                role: "tab",
                "data-kind": kind,
                "aria-selected": String(kind === this._kind),
                onclick: () => { this._kind = kind; this._preset = null; this._status = null; this._foot(); this._keyRender(); },
              },
              filled(kind) && h("i"), h("span", {}, kindInfo(kind).name, h("small"))))),
        h("p.help", {}, kindInfo(this._kind).help),
      ];
      if (this._errors[this._kind]) parts.push(this._warn(`Gespeicherte Belegung läuft nicht: ${this._errors[this._kind]}`, { bad: true }));
      const gone = cases.length ? usedEntities({ events: this._payload().events }).filter((id) => !this._hass.states[id]) : [];
      if (gone.length) parts.push(this._warn(`Gibt es in Home Assistant nicht (mehr): ${gone.join(", ")}`, { bad: true }));
      if (filled("initial_press") && LONG.some(filled)) {
        const free = this._types.includes("short_release") && !filled("short_release");
        parts.push(this._warn("„Erstes Drücken“ läuft auch vor jedem langen Druck mit.", {
          button: free && h("button.btn", { onclick: () => this._moveToShort() }, "Auf „Kurzes Drücken“ umstellen"),
        }));
      }
      if (this._preset) parts.push(this._presetForm());
      else if (!cases.length) parts.push(h("h3", {}, "Noch nicht belegt. Was soll passieren?"), this._quick(), this._tiles());
      else {
        if (this._kind === "repeat") parts.push(this._intervalField());
        cases.forEach((c, i) => parts.push(this._case(c, i, cases)));
        parts.push(h("button.btn.tonal", { onclick: () => this._addCase(cases) }, icon("mdi:plus"), "Sonst-Fall für Doppelfunktion"));
      }
      parts.push(this._lookForm());
      this._main.replaceChildren(...parts);
      this._main.scrollTop = top;
      this._preview?.();
    }
    /** Wie „Intervall“ beim Auslöser „Taste gedrückt gehalten“ in Home Assistant */
    _intervalField() {
      const seconds = [0.3, 0.5, 1, 2, 5];
      const own = Number(this._draft.interval);
      if (own && !seconds.includes(own)) seconds.push(own);
      const options = [
        ["", this._timer ? "0,5 Sekunden (Standard)" : "Takt des Tasters (etwa 1 Sekunde)"],
        ...seconds.sort((a, b) => a - b).filter((s) => !(this._timer && s === 0.5))
          .map((s) => [String(s), `${s.toLocaleString("de-DE")} ${s === 1 ? "Sekunde" : "Sekunden"}`]),
      ];
      const el = h("select", { "aria-label": "Intervall", onchange: () => { this._draft.interval = el.value; this._changed(); } },
        options.map(([value, text]) => h("option", { value, selected: value === String(this._draft.interval) }, text)));
      return h("label.field", { style: "margin-bottom:14px" }, h("span", {}, "Wiederholen alle"), el);
    }
    _moveToShort() {
      this._draft.events.short_release = this._draft.events.initial_press;
      this._draft.events.initial_press = [];
      this._kind = "short_release";
      this._changed();
      this._keyRender();
    }
    /** Kurzer Druck, der beim Halten nicht mitläuft */
    get _shortKind() {
      return ["short_release", "single_press"].find((kind) => this._types.includes(kind));
    }
    /**
     * Was auf diesem Taster schon geschaltet wird, als Vorschlag für neue Funktionen:
     * zuerst diese Taste, dann die Auswahl, die auf den meisten anderen Tasten liegt.
     */
    _known(domains) {
      const found = [];
      const collect = (key, events, own) => {
        for (const c of Object.values(events).flatMap((event) => event.cases)) {
          const entities = entitiesIn(c.actions).filter((id) => domains.includes(id.split(".")[0]));
          if (!entities.length) continue;
          let hit = found.find((f) => same(f.entities, entities));
          if (!hit) found.push((hit = { entities, own, keys: new Set() }));
          if (!own) hit.keys.add(key);
        }
      };
      const { key } = this._params;
      collect(key, this._payload().events, true);
      for (const other of this._taster.keys) if (other.key !== key) collect(other.key, other.events, false);
      return found.sort((a, b) => b.own - a.own || b.keys.size - a.keys.size);
    }
    /** Lampen und Rollos sind auf einem Taster meist dieselben, Szenen und Skripte nicht. */
    _suggest(domains) {
      if (domains !== LIGHT && domains !== COVER) return [];
      const known = this._known(domains)[0]?.entities;
      if (known) return [...known];
      // Gibt es im Bereich nur eine, ist die Sache klar
      const near = areaEntities(this._hass, this._area, domains);
      return near.length === 1 ? [near[0].id] : [];
    }
    /** Aus welchem Bereich vorgeschlagen wird. Hat der Taster noch keinen, gilt die Wahl für alle seine Tasten. */
    _areaField(text) {
      const options = areaOptions(this._hass, "Bereich wählen …");
      if (options.length === 1) return null;
      const choose = (area) => {
        this._area = area;
        this._keyRender();
        if (!area || this._taster.area_id) return;
        this._run(async () => {
          await this._call("update", { taster: this._params.id, area });
          this._status = { text: `Bereich „${this._hass.areas[area].name}“ für diesen Taster gemerkt` };
        });
      };
      return h("div.row.near", {}, h("span", {}, text), this._choice(options, this._area, choose, "Vorschläge aus Bereich"));
    }
    /** Knöpfe zum An- und Abwählen, lange Listen erst auf Wunsch ganz */
    _near(items, limit, chosen, toggle) {
      const box = h("div.picks");
      let open = false;
      const draw = () => {
        const shown = open ? items : items.slice(0, limit);
        box.replaceChildren(
          ...shown.map((e) => h("button.pick", { "aria-pressed": String(chosen(e.id)), onclick: () => toggle(e.id) },
            icon(chosen(e.id) ? "mdi:check" : this._hass.states[e.id].attributes.icon || DOMAIN_ICON[e.id.split(".")[0]] || "mdi:power"), e.name)),
          ...(items.length > shown.length ? [h("button.pick", { onclick: () => { open = true; draw(); } }, `${items.length - shown.length} weitere …`)] : []));
      };
      draw();
      return { box, draw };
    }
    /** Lampen und Steckdosen aus dem Bereich: antippen belegt die Taste gleich */
    _quick() {
      const field = this._areaField("Vorschläge aus");
      if (!field) return null;
      const hold = this._kind === "repeat";
      const items = areaEntities(this._hass, this._area, hold ? LIGHT : [...LIGHT, ...SWITCH]);
      const start = (id) => {
        const light = id.startsWith("light.");
        const c = this._newCase(light ? (hold ? "dim" : "light_toggle") : "switch_toggle");
        c.run.entities = [id];
        this._draft.events[this._kind] = [c];
        if (hold) this._draft.interval ||= DIM_INTERVAL;
        this._changed();
        this._keyRender();
      };
      return h("div.quick", {}, field,
        items.length > 0 && h("p.help", {}, hold ? "Antippen, und Halten dimmt die Lampe." : "Antippen, und die Taste schaltet es an und aus."),
        items.length > 0 && this._near(items, 8, () => false, start).box,
        this._area && !items.length && h("p.help", {}, "In diesem Bereich gibt es hier nichts Passendes."));
    }
    /** Beim Halten wird stufenlos gedimmt, sonst je Druck eine Stufe. */
    _offered(current) {
      const hold = this._kind === "repeat";
      const ids = Object.keys(FUNCTIONS).filter((id) =>
        id === current || (hold ? !FUNCTIONS[id].sign : !isDim(id)));
      return hold ? [...ids.filter(isDim), ...ids.filter((id) => !isDim(id))] : ids;
    }
    /** Liegt auf dem Druck schon „Heller“ oder „Dunkler“, geht es beim Halten stufenlos weiter. */
    _holdTile() {
      if (this._kind !== "repeat") return null;
      const { events } = this._draft;
      const from = this._types.find((kind) => PRESSES.includes(kind) && events[kind].length === 1 && HOLD_FN[events[kind][0].run?.fn]);
      if (!from) return null;
      const [press] = events[from];
      const fn = HOLD_FN[press.run.fn];
      // Beim Halten soll vorher keine ganze Stufe springen
      const move = from !== this._shortKind && this._shortKind && !events[this._shortKind].length;
      const apply = () => {
        events.repeat = [{ ...clone(press), run: { ...this._newCase(fn).run, entities: [...press.run.entities] } }];
        if (move) { events[this._shortKind] = [press]; events[from] = []; }
        this._draft.interval ||= DIM_INTERVAL;
        this._changed();
        this._keyRender();
      };
      return h("button.tile.wide", { onclick: apply }, icon(FUNCTIONS[fn].icon),
        h("span", {}, `${FUNCTIONS[fn].text}, solange gehalten`,
          h("small", {}, `Kurz drücken bleibt „${describeActions(this._hass, buildActions(press.run)).trim()}“`)));
    }
    _tiles() {
      const start = (fn) => {
        this._draft.events[this._kind] = [this._newCase(fn)];
        if (isDim(fn)) this._draft.interval ||= DIM_INTERVAL;
        this._changed();
        this._keyRender();
      };
      const used = Object.values(this._draft.events).some((cases) => cases.length);
      const one = !used && this._shortKind && this._types.includes("repeat");
      return h("div.tiles", {},
        this._holdTile(),
        Object.entries(PRESETS).filter(([id]) => id !== "one" || one).map(([id, p]) =>
          h("button.tile.wide", { onclick: () => { this._preset = { id, lights: this._suggest(LIGHT), covers: this._suggest(COVER) }; this._keyRender(); } }, icon(p.icon), p.text)),
        this._offered().map((id) => h("button.tile", { onclick: () => start(id) }, icon(FUNCTIONS[id].icon), FUNCTIONS[id].text)));
    }
    _newCase(fn, when = { when: "always", entities: [] }) {
      // Beim Halten kommen viele Schritte hintereinander, also kleinere
      const step = FUNCTIONS[fn].fields?.includes("step") && this._kind === "repeat" ? { step: 10 } : {};
      return { conditions: [], actions: [], when, run: fn === "custom" ? null : { fn, entities: this._suggest(FUNCTIONS[fn].domains), v: { together: true, ...step } } };
    }
    _entities(domains, value, onchange, label, near = true) {
      const set = (entities) => { value = entities; onchange(entities); draw(); };
      const picker = this._selector({ entity: { multiple: true, filter: [{ domain: domains }] } }, value, (v) => set(list(v).filter(Boolean)));
      const pick = (text, entities) =>
        h("button.pick", { onclick: () => { picker.value = [...entities]; set([...entities]); } }, text);
      const picks = h("div.picks");
      const clear = h("div.picks");
      const items = near ? areaEntities(this._hass, this._area, domains) : [];
      // Einzelne Geräte aus dem Bereich haben schon einen eigenen Knopf
      const others = this._known(domains).filter((o) => o.entities.length > 1 || !items.some((e) => e.id === o.entities[0]));
      const single = items.filter((e) => !isGroup(this._hass, e.id)).map((e) => e.id);
      const all = (domains === LIGHT || domains === COVER) && single.length > 1;
      const toggle = (id) => {
        const next = value.includes(id) ? value.filter((e) => e !== id) : [...value, id];
        picker.value = next;
        set(next);
      };
      const nearby = this._near(items, 8, (id) => value.includes(id), toggle);
      const drawPicks = () => picks.replaceChildren(
        ...others.filter((o) => !same(o.entities, value)).slice(0, 4).map((o) =>
          pick(`${targetName(this._hass, { entity_id: o.entities })} (${o.keys.size ? `Taste ${[...o.keys].join(", ")}` : "diese Taste"})`, o.entities)),
        ...(all && !same(single, value) ? [pick(`Alle ${single.length} ${PLURAL[domains[0]]} im Bereich`, single)] : []));
      const draw = () => {
        drawPicks();
        nearby.draw();
        clear.replaceChildren(...(value.length > 1 ? [pick("Auswahl leeren", [])] : []));
      };
      draw();
      return h("div.field", {}, label && h("span", {}, label),
        near && this._areaField("Vorschläge aus"), picks, nearby.box, picker, clear);
    }
    _presetForm() {
      const preset = PRESETS[this._preset.id];
      const { lights, covers } = this._preset;
      if (this._preset.id === "one") return this._oneKeyForm(preset);
      const hold = this._kind === "repeat";
      const apply = () => {
        if (hold) this._draft.interval ||= DIM_INTERVAL;
        this._draft.events[this._kind] = [
          { ...this._newCase(hold ? preset.hold : preset.light, { when: "on", entities: [...this._preset.lights] }) },
          this._newCase(preset.cover),
        ];
        const [first, second] = this._draft.events[this._kind];
        first.run.entities = [...this._preset.lights];
        second.run.entities = [...this._preset.covers];
        this._preset = null;
        this._changed();
        this._keyRender();
      };
      const ok = h("button.btn.filled", { onclick: apply, disabled: !lights.length || !covers.length }, "Einsetzen");
      const check = () => { ok.disabled = !this._preset.lights.length || !this._preset.covers.length; };
      return h("div.case", {},
        h("h3", {}, preset.text),
        this._entities(LIGHT, lights, (v) => { this._preset.lights = v; check(); }, "Wenn dieses Licht an ist, wird es gedimmt"),
        this._entities(COVER, covers, (v) => { this._preset.covers = v; check(); }, "Sonst fährt dieses Rollo"),
        preset.help && !hold && h("p.help", {}, preset.help),
        h("div.row", {}, h("span", { style: "flex:1" }),
          h("button.btn", { onclick: () => { this._preset = null; this._keyRender(); } }, "Zurück"), ok));
    }
    /** Eine Taste für alles: kurz schaltet, halten dimmt */
    _oneKeyForm(preset) {
      const apply = () => {
        const { lights } = this._preset;
        const toggle = this._newCase("light_toggle");
        const dim = this._newCase("dim");
        toggle.run.entities = [...lights];
        dim.run.entities = [...lights];
        this._draft.events[this._shortKind] = [toggle];
        this._draft.events.repeat = [dim];
        this._draft.interval = DIM_INTERVAL;
        this._kind = this._shortKind;
        this._preset = null;
        this._changed();
        this._keyRender();
      };
      const ok = h("button.btn.filled", { onclick: apply, disabled: !this._preset.lights.length }, "Einsetzen");
      return h("div.case", {},
        h("h3", {}, preset.text),
        this._entities(LIGHT, this._preset.lights, (v) => { this._preset.lights = v; ok.disabled = !v.length; }, "Lampe"),
        h("p.help", {}, preset.help),
        h("div.row", {}, h("span", { style: "flex:1" }),
          h("button.btn", { onclick: () => { this._preset = null; this._keyRender(); } }, "Zurück"), ok));
    }
    _addCase(cases) {
      // Der bisherige Fall braucht eine Bedingung, sonst käme der neue nie dran
      const last = cases[cases.length - 1];
      if (last.when?.when === "always") {
        const lights = last.run && FUNCTIONS[last.run.fn].domains === LIGHT ? last.run.entities : [];
        last.when = { when: "on", entities: [...lights] };
      }
      cases.push(this._newCase(["darker", "dim_down"].includes(last.run?.fn) ? "cover_close" : "cover_open"));
      this._changed();
      this._keyRender();
    }
    _case(c, index, cases) {
      const change = () => this._changed();
      const redraw = () => { this._changed(); this._keyRender(); };
      const whenOptions = { always: index ? "Immer (alles andere)" : "Immer", on: "Ist an", off: "Ist aus", custom: "Eigene Bedingung" };
      const swap = (a, b) => { [cases[a], cases[b]] = [cases[b], cases[a]]; redraw(); };
      const blocked = index < cases.length - 1 && c.when?.when === "always";

      const setWhen = (value) => {
        if (value === "custom") {
          c.conditions = c.when ? buildConditions(c.when).filter((x) => x.entity_id.length) : c.conditions;
          c.when = null;
        } else {
          const lights = c.run && FUNCTIONS[c.run.fn].domains === LIGHT ? c.run.entities : this._suggest(LIGHT);
          c.when = { when: value, entities: value === "always" ? [] : c.when?.entities.length ? c.when.entities : [...lights] };
        }
        redraw();
      };
      const setRun = (fn) => {
        if (fn === "custom") {
          c.actions = c.run ? buildActions(c.run).filter(() => c.run.entities.length) : c.actions;
          c.run = null;
        } else {
          const keep = c.run && FUNCTIONS[c.run.fn].domains === FUNCTIONS[fn].domains;
          const fresh = this._newCase(fn).run;
          c.run = keep ? { fn, entities: c.run.entities.length ? c.run.entities : fresh.entities, v: { ...fresh.v, ...c.run.v } } : fresh;
          if (isDim(fn)) this._draft.interval ||= DIM_INTERVAL;
        }
        redraw();
      };

      return h("div.case", {},
        h("div.row", {}, h("b", {}, index ? "Sonst" : "Wenn"),
          this._choice(whenOptions, c.when ? c.when.when : "custom", setWhen, "Bedingung")),
        c.when && c.when.when !== "always" &&
          this._entities([...LIGHT, ...SWITCH, "binary_sensor", "group"], c.when.entities, (v) => { c.when.entities = v; change(); },
            c.when.when === "on" ? "Mindestens eines davon ist an" : "Alle davon sind aus", false),
        !c.when && h("div.editor", {}, this._selector({ condition: {} }, c.conditions, (v) => { c.conditions = list(v); change(); })),
        h("div.row.do", {}, h("b", {}, "Dann"),
          this._choice(Object.fromEntries(this._offered(c.run?.fn).map((id) => [id, FUNCTIONS[id].text])), c.run ? c.run.fn : "custom", setRun, "Funktion")),
        c.run ? this._runForm(c.run, change) : h("div.editor", {}, this._selector({ action: {} }, c.actions, (v) => { c.actions = list(v); change(); })),
        blocked && h("div", { style: "margin-top:12px" }, this._warn("Dieser Fall trifft immer zu, die folgenden kommen nie dran.")),
        h("div.tools", {},
          index > 0 && h("button.round", { "aria-label": "Fall nach oben", onclick: () => swap(index, index - 1) }, icon("mdi:arrow-up")),
          index < cases.length - 1 && h("button.round", { "aria-label": "Fall nach unten", onclick: () => swap(index, index + 1) }, icon("mdi:arrow-down")),
          h("button.round", { "aria-label": "Fall löschen", onclick: () => { cases.splice(index, 1); redraw(); } }, icon("mdi:delete-outline"))),
      );
    }
    _runForm(run, change) {
      const { fields, domains } = FUNCTIONS[run.fn];
      const { v } = run;
      const parts = [];
      const extra = h("div");
      const optional = (text, active, toggle) => {
        const box = h("input", { type: "checkbox", checked: active, onchange: () => { toggle(box.checked); drawExtra(); change(); } });
        return h("label.check", {}, box, h("span", {}, text));
      };
      const drawExtra = () => {
        const rows = [];
        if (fields.includes("together") && run.entities.length > 1) {
          const box = h("input", { type: "checkbox", checked: !!v.together, onchange: () => { v.together = box.checked; change(); } });
          rows.push(h("label.check", {}, box, h("span", {}, "Zusammen schalten",
            h("small", {}, "Ist eine Lampe an, gehen alle aus. Ohne Haken wechselt jede Lampe für sich."))));
        }
        if (fields.includes("brightness")) {
          rows.push(optional("Helligkeit festlegen", !!v.brightness, (on) => { v.brightness = on ? 100 : undefined; }));
          if (v.brightness)
            rows.push(this._selector({ number: { min: 1, max: 100, unit_of_measurement: "%", mode: "slider" } }, v.brightness, (n) => { if (n) { v.brightness = n; change(); } }));
        }
        if (fields.includes("color")) {
          const mode = v.rgb ? "rgb" : v.kelvin ? "kelvin" : "none";
          rows.push(h("label.field", { style: "margin-top:8px" }, h("span", {}, "Farbe"),
            this._choice({ none: "Unverändert lassen", kelvin: "Weißton", rgb: "Farbe" }, mode, (m) => {
              v.rgb = m === "rgb" ? [255, 120, 0] : undefined;
              v.kelvin = m === "kelvin" ? 2700 : undefined;
              drawExtra();
              change();
            }, "Farbe")));
          if (v.kelvin) rows.push(this._selector({ color_temp: { unit: "kelvin", min: 2000, max: 6500 } }, v.kelvin, (n) => { v.kelvin = n; change(); }));
          if (v.rgb) rows.push(this._selector({ color_rgb: {} }, v.rgb, (c) => { v.rgb = c; change(); }));
        }
        if (fields.includes("step")) {
          v.step ??= STEP;
          rows.push(h("label.field", {}, h("span", {}, "Je Schritt um"),
            this._selector({ number: { min: 1, max: 100, unit_of_measurement: "%", mode: "slider" } }, v.step, (n) => { if (n) { v.step = n; change(); } })));
        }
        if (fields.includes("tempo")) {
          v.tempo ??= DEFAULT_TEMPO;
          const known = TEMPO.some(([value]) => value === String(v.tempo));
          const options = known ? TEMPO : [...TEMPO, [String(v.tempo), `${v.tempo.toLocaleString("de-DE")} Sekunden`]];
          rows.push(h("label.field", { style: "margin-top:12px" }, h("span", {}, "Tempo von ganz dunkel bis ganz hell"),
            this._choice(options, String(v.tempo), (value) => { v.tempo = Number(value); change(); }, "Tempo")));
        }
        if (fields.includes("position")) {
          v.position ??= 50;
          rows.push(h("label.field", {}, h("span", {}, "Position (0 % zu, 100 % offen)"),
            this._selector({ number: { min: 0, max: 100, unit_of_measurement: "%", mode: "slider" } }, v.position, (n) => { v.position = n ?? 0; change(); })));
        }
        extra.replaceChildren(...rows);
      };
      const label = domains === COVER ? "Rollo" : domains === LIGHT ? "Lampe" : null;
      parts.push(this._entities(domains, run.entities, (value) => { run.entities = value; drawExtra(); change(); }, label));
      drawExtra();
      parts.push(extra);
      return h("div", { style: "margin-top:10px" }, parts);
    }
    _lookForm() {
      const input = h("input", { type: "text", maxLength: 60, value: this._draft.label, oninput: () => { this._draft.label = input.value; this._changed(); } });
      const chosen = customElements.get("ha-selector") &&
        this._selector({ icon: {} }, this._draft.icon, (v) => { this._draft.icon = v || ""; this._changed(); });
      this._preview = () => {
        const payload = this._payload();
        input.placeholder = describeKey(this._hass, { ...payload, label: null }).auto || "Nicht belegt";
        for (const chip of this._main.querySelectorAll(".chip"))
          chip.querySelector("small").textContent = (payload.events[chip.dataset.kind]?.cases || [])
            .map((c, i) => (i ? "sonst " : "") + describeActions(this._hass, c.actions).trim()).join(", ");
      };
      return h("details", { open: this._look, ontoggle: (ev) => { this._look = ev.target.open; } },
        h("summary", {}, "Beschriftung und Symbol"),
        h("label.field", {}, h("span", {}, "Beschriftung, leer für automatisch"), input),
        h("label.field", {}, h("span", {}, "Symbol, leer für automatisch"), chosen));
    }
    _missing() {
      for (const [kind, cases] of Object.entries(this._draft.events)) {
        for (const [i, c] of cases.entries()) {
          const text =
            c.when && c.when.when !== "always" && !c.when.entities.length ? "Bei der Bedingung fehlt noch das Gerät."
            : c.run && !c.run.entities.length ? `Bei „${FUNCTIONS[c.run.fn].text}“ fehlt noch die Auswahl.`
            : !c.when && !c.conditions.length ? "Bei „Eigene Bedingung“ fehlt noch die Bedingung."
            : !c.run && !c.actions.length && i === cases.length - 1 ? "Bei „Eigene Aktion“ fehlt noch die Aktion."
            : null;
          if (text) return { kind, text };
        }
      }
      return null;
    }
    /** Ist etwas unvollständig, dorthin springen und Bescheid geben. */
    _complete(kindOnly) {
      const missing = this._missing();
      if (!missing || (kindOnly && missing.kind !== this._kind)) return true;
      if (missing.kind !== this._kind) { this._kind = missing.kind; this._keyRender(); }
      this._status = { bad: true, text: missing.text };
      this._foot();
      return false;
    }
    _keyButtons() {
      const cases = this._draft.events[this._kind];
      return [
        h("button.btn", { disabled: this._busy || !cases.length, onclick: () => this._test() }, icon("mdi:play"), "Testen"),
        h("span.grow"),
        h("button.btn.filled", { disabled: this._busy || !this._dirty(), onclick: () => this._save() }, "Speichern"),
      ];
    }
    _test() {
      if (!this._complete(true)) return;
      this._run(async () => {
        const { cases } = this._payload().events[this._kind];
        const result = await this._call("test", { taster: this._params.id, key: this._params.key, event: this._kind, cases });
        this._status = result.status === "done"
          ? { text: `Ausgeführt: ${describeActions(this._hass, cases[result.case].actions)}` }
          : { bad: true, text: result.status === "no_match" ? "Gerade passt keine Bedingung." : resultText(result) };
      });
    }
    _save() {
      if (!this._complete(false)) return;
      this._run(async () => {
        await this._call("set_key", { taster: this._params.id, key: this._params.key, ...this._payload() });
        lastKind.set(this._slot, this._kind);
        this._finish();
      });
    }

    // --- Taster hinzufügen oder austauschen ----------------------------------

    async _addStart() {
      const { replace } = this._params;
      this._title.textContent = replace ? "Taster austauschen" : "Taster hinzufügen";
      this._subtitle.textContent = replace ? `„${store.get(replace).name}“, die Belegung bleibt` : "";
      this._found = null;
      this._picked = new Map();
      this._results = null;
      this._single = { name: "", entities: {}, from: "", area: "" };
      this._main.replaceChildren(h("p.help", {}, "Suche Taster …"));
      this._foot();
      await this._run(async () => {
        this._found = await this._call("available");
        const current = replace && store.get(replace).source;
        // Mit der Quelle anfangen, in der etwas zu holen ist
        this._source = ["z2m", "hue"].find((kind) => this._found[kind].length && kind !== current) ||
          ["hue", "z2m"].find((kind) => this._found[kind].length) || "hue";
        this._addRender();
      });
      loadSelectors().then(() => this._source === "entities" && this._addRender(), () => {});
    }
    _addRender() {
      if (!this._dialog || !this._found) return;
      const top = this._main.scrollTop;
      const choose = (kind) => { this._source = kind; this._status = null; this._addRender(); this._foot(); };
      this._main.replaceChildren(
        h("div.field", {}, h("span", {}, "Woher kommt der Taster?")),
        h("div.chips", { role: "tablist", "aria-label": "Quelle", style: "margin-bottom:16px" },
          Object.entries(SOURCES).map(([kind, text]) =>
            h("button.chip", { role: "tab", "aria-selected": String(kind === this._source), onclick: () => choose(kind) }, text))),
        ...(this._source === "entities" ? this._singleForm() : this._deviceList()));
      this._main.scrollTop = top;
    }
    /** Belegungen, deren Taster verschwunden ist, etwa beim Umzug nach Zigbee2MQTT */
    _legacies() {
      return {
        ...Object.fromEntries(store.tasters.filter((t) => t.missing).map((t) => [`t:${t.id}`, `${t.name} (bisheriger Taster)`])),
        ...Object.fromEntries(this._found.orphans.map((a) => [`a:${a.entity_id}`, `${a.name} (Automation)`])),
      };
    }
    _legacyField(value, onchange) {
      const options = this._legacies();
      if (this._params.replace || !Object.keys(options).length) return null;
      return h("label.field", { style: "margin-top:12px" }, h("span", {}, "Belegung eines Tasters übernehmen, den es nicht mehr gibt"),
        this._choice({ "": "Nein, leer anfangen", ...options }, value, onchange, "Belegung übernehmen"));
    }
    _deviceList() {
      const devices = this._found[this._source];
      if (!devices.length) {
        return [h("p.help", {}, this._source === "hue"
          ? "An der Hue Bridge ist kein freier Taster."
          : this._found.mqtt
            ? "Kein freier Taster gefunden. Er muss in Zigbee2MQTT angelernt und dort eingeschaltet sein."
            : "MQTT ist in Home Assistant nicht eingerichtet.")];
      }
      const { replace } = this._params;
      const key = (device) => JSON.stringify(device.source);
      const names = new Map([...this._found.hue, ...this._found.z2m].map((d) => [d.device_id, d.device_name]));
      const pick = (device, on) => {
        if (!on) return this._picked.delete(key(device));
        if (replace) this._picked.clear();
        const automations = device.automations.filter((a) => !a.reason && a.on).map((a) => a.entity_id);
        // Gleicher Name: sehr wahrscheinlich derselbe Taster
        const twin = automations.length || replace ? "" :
          Object.entries(this._legacies()).find(([, text]) => text.startsWith(`${device.device_name} (`))?.[0] || "";
        this._picked.set(key(device), { source: device.source, automations: new Set(automations), from: twin, area: "" });
      };
      const redraw = () => { this._addRender(); this._foot(); };

      const rows = devices.map((device) => {
        const picked = this._picked.get(key(device));
        const box = h("input", { type: replace ? "radio" : "checkbox", name: "geraet", checked: !!picked, onchange: () => { pick(device, box.checked); redraw(); } });
        const lines = replace ? [] : device.automations.map((a) => {
          if (a.reason) return h("div.info", {}, `„${a.name}“ bleibt, wie sie ist: ${a.reason}.`);
          if (!a.on) return h("div.info", {}, `„${a.name}“ ist ausgeschaltet.`);
          if (!picked) return h("div.info", {}, `Automation „${a.name}“ gefunden`);
          const others = a.devices.filter((id) => id !== device.device_id &&
            ![...this._found.hue, ...this._found.z2m].some((d) => d.device_id === id && this._picked.get(key(d))?.automations.has(a.entity_id)));
          const take = h("input", { type: "checkbox", checked: picked.automations.has(a.entity_id), onchange: () => { picked.automations[take.checked ? "add" : "delete"](a.entity_id); redraw(); } });
          return h("label.check", {}, take, h("span", {}, `Belegung aus „${a.name}“ übernehmen`,
            others.length > 0 && picked.automations.has(a.entity_id) &&
              h("small.bad-text", {}, `Gilt auch für ${others.map((id) => names.get(id) || "einen anderen Taster").join(", ")}. Bitte mit auswählen.`)));
        });
        const legacy = picked && !device.automations.some((a) => !a.reason && a.on) && this._legacyField(picked.from, (v) => { picked.from = v; });
        return h("div.device", {},
          h("label.check", {}, box, h("span", {}, device.device_name || "Taster", h("small", {}, device.area || "Ohne Bereich"))),
          lines, legacy && h("div", { style: "margin:0 0 12px 32px" }, legacy),
          picked && !replace && h("div", { style: "margin:0 0 12px 32px" },
            this._areaSelect(picked.area, device.area, (area) => { picked.area = area; })));
      });
      const all = devices.every((d) => this._picked.has(key(d)));
      const everything = h("input", { type: "checkbox", checked: all, onchange: () => { devices.forEach((d) => pick(d, everything.checked)); redraw(); } });
      return [
        !replace && h("p.help", { style: "margin-top:0" }, this._source === "hue"
          ? "Übernommene Automationen werden ausgeschaltet, nicht gelöscht. Ist ein Taster auch in der Hue App belegt, reagieren beide."
          : "Übernommene Automationen werden ausgeschaltet, nicht gelöscht."),
        !replace && devices.length > 1 && h("div.device", {}, h("label.check", {}, everything, h("span", {}, "Alle auswählen"))),
        ...rows,
      ].filter(Boolean);
    }
    /** Bereich des Tasters, leer heißt: wie das Gerät in Home Assistant */
    _areaSelect(value, device, onchange) {
      const options = areaOptions(this._hass, device ? `Wie das Gerät (${device})` : "Kein Bereich");
      return options.length > 1 && h("label.field", {}, h("span", {}, "Bereich, daraus kommen die Vorschläge"),
        this._choice(options, value || "", onchange, "Bereich"));
    }
    _singleForm() {
      if (!customElements.get("ha-selector")) return [h("p.help", {}, "Wird geladen …")];
      const { entities } = this._single;
      const chosen = (key, value) => {
        const first = !Object.values(entities).some(Boolean);
        if (value) entities[key] = value;
        else delete entities[key];
        if (first && value) this._fillSiblings(key, value);
        this._status = null;
        this._addRender();
        this._foot();
      };
      const name = h("input", { type: "text", maxLength: 60, value: this._single.name, oninput: () => { this._single.name = name.value; } });
      return [
        h("p.help", { style: "margin-top:0" }, "Für Taster, bei denen jede Taste eine eigene Event-Entität hat. Weniger als vier geht auch."),
        ...["1", "2", "3", "4"].map((key) =>
          h("label.field", {}, h("span", {}, `Taste ${key}`),
            this._selector({ entity: { filter: [{ domain: "event" }] } }, entities[key], (v) => chosen(key, v)))),
        !this._params.replace && h("label.field", {}, h("span", {}, "Name, leer für den Namen des Geräts"), name),
        !this._params.replace && this._areaSelect(this._single.area, null, (area) => { this._single.area = area; }),
        this._legacyField(this._single.from, (v) => { this._single.from = v; }),
      ].filter(Boolean);
    }
    /** Nach der ersten Wahl die übrigen Tasten desselben Geräts einsetzen. */
    _fillSiblings(key, value) {
      if (key !== "1") return;
      const device = this._hass.entities[value]?.device_id;
      if (!device) return;
      const rest = Object.values(this._hass.entities)
        .filter((e) => e.device_id === device && e.entity_id.startsWith("event.") && e.entity_id > value)
        .map((e) => e.entity_id)
        .sort((a, b) => a.localeCompare(b, "de", { numeric: true }));
      rest.slice(0, 3).forEach((id, i) => { this._single.entities[String(i + 2)] = id; });
    }
    _choices() {
      if (this._source !== "entities") return [...this._picked.values()];
      const { entities, name, from, area } = this._single;
      if (!Object.values(entities).some(Boolean)) return [];
      return [{ source: { kind: "entities", entities }, name, from, area, automations: new Set() }];
    }
    _addButtons() {
      if (this._results) return [h("span.grow"), h("button.btn.filled", { onclick: () => this._finish() }, "Fertig")];
      const n = this._found ? this._choices().length : 0;
      const text = this._params.replace ? "Austauschen" : n > 1 ? `${n} Taster hinzufügen` : "Hinzufügen";
      return [
        h("span.grow"),
        h("button.btn.filled", { disabled: this._busy || !n, onclick: () => this._add() }, this._busy && n ? "Einen Moment …" : text),
      ];
    }
    _add() {
      this._run(async () => {
        const choices = this._choices();
        const { replace } = this._params;
        if (replace) {
          await this._call("update", { taster: replace, source: choices[0].source });
          return this._finish();
        }
        const items = [];
        const failed = [];
        for (const { source, name, automations, from, area } of choices) {
          const [type, id] = [from?.slice(0, 1), from?.slice(2)];
          if (type === "t") {
            // Der bisherige Taster zieht samt Belegung auf das neue Gerät um
            await this._call("update", { taster: id, source, ...(area ? { area } : {}) });
          } else {
            items.push({ source, automations: [...automations, ...(type === "a" ? [id] : [])], ...(name ? { name } : {}), ...(area ? { area } : {}) });
          }
        }
        if (items.length) failed.push(...(await this._call("add", { items })).filter((r) => r.error));
        if (!failed.length) return this._finish();
        this._results = failed;
        this._main.replaceChildren(
          h("p.help", { style: "margin-top:0" }, "Die Taster sind da. Diese Automationen brauchen dich noch:"),
          ...failed.map((r) => this._warn([h("b", {}, r.name), h("br"), r.error])));
      });
    }

    // --- Einstellungen eines Tasters ------------------------------------------

    async _settingsStart() {
      this._title.textContent = this._taster.name;
      this._subtitle.textContent = this._taster.area || "";
      this._automations = null;
      this._removing = false;
      this._copy = null;
      this._settingsRender();
      this._foot();
      await this._run(async () => {
        const [automations, dashboards] = await Promise.all([
          this._call("automations", { taster: this._params.id }),
          this._hass.callWS({ type: "lovelace/dashboards/list" }),
        ]);
        this._automations = automations;
        // In YAML gepflegte Dashboards kann Home Assistant nicht ändern
        this._dashboards = dashboards.filter((d) => d.mode === "storage");
        const last = this._dashboards.find((d) => d.url_path === lastDashboard);
        if (last) await this._copyTo(last.url_path);
        this._settingsRender();
      });
    }

    // --- Auf ein Dashboard kopieren -------------------------------------------

    async _dashboardConfig(url_path) {
      try {
        return await this._hass.callWS({ type: "lovelace/config", url_path, force: true });
      } catch (err) {
        if (err.code === "config_not_found") return null;
        throw err;
      }
    }
    async _copyTo(dashboard) {
      const config = dashboard && (await this._dashboardConfig(dashboard));
      const places = placesOf(config);
      this._copy = dashboard ? { dashboard, places, ...suggestPlace(places, this._taster.area) } : null;
    }
    _copyNow() {
      this._run(async () => {
        const taster = this._taster;
        const copy = this._copy;
        const config = await this._dashboardConfig(copy.dashboard);
        if (JSON.stringify(placesOf(config)) !== JSON.stringify(copy.places)) {
          await this._copyTo(copy.dashboard);
          this._settingsRender();
          throw new Error("Das Dashboard wurde inzwischen geändert. Bitte den Platz nochmal prüfen.");
        }
        placeCard(config, copy, { type: `custom:${CARD}`, taster: [taster.id], frame: false }, taster.area || "Taster");
        await this._hass.callWS({ type: "lovelace/config/save", url_path: copy.dashboard, config });
        lastDashboard = copy.dashboard;
        const view = copy.places.find((v) => v.id === copy.view);
        const title = this._dashboards.find((d) => d.url_path === copy.dashboard).title;
        this._copy = { ...copy, places: placesOf(config), done: true };
        this._settingsRender();
        this._status = { text: `Liegt jetzt auf „${title}“ in „${view.name}“` };
      });
    }
    _copySection() {
      const copy = this._copy;
      const view = copy?.places.find((v) => v.id === copy.view);
      const change = (values) => { this._copy = { ...copy, ...values, done: false }; this._status = null; this._foot(); this._settingsRender(); };
      const options = [["", "Dashboard wählen …"], ...this._dashboards.map((d) => [d.url_path, d.title])];
      return h("section", {}, h("h3", {}, "Auf ein Dashboard kopieren"),
        h("p.help", { style: "margin-top:0" }, "Sieht dort genauso aus wie hier. Es bleibt derselbe Taster, Änderungen gelten überall."),
        h("label.field", {}, h("span", {}, "Dashboard"),
          this._choice(options, copy?.dashboard || "", (v) => this._run(async () => { await this._copyTo(v); this._settingsRender(); }), "Dashboard")),
        copy && !copy.places.length && this._warn("Dieses Dashboard stellt Home Assistant selbst zusammen. Öffne es, tippe auf den Stift und übernimm die Kontrolle, dann geht es auch hier."),
        view && h("label.field", {}, h("span", {}, "Ansicht"),
          this._choice(copy.places.map((v) => [v.id, v.name]), copy.view, (id) =>
            change({ view: id, section: suggestSection(copy.places.find((v) => v.id === id), this._taster.area) }), "Ansicht")),
        view?.sections && h("label.field", {}, h("span", {}, "Abschnitt"),
          this._choice([...view.sections.map((s) => [s.id, s.name]), [NEW_SECTION, `Neuer Abschnitt „${this._taster.area || "Taster"}“`]], copy.section, (section) => change({ section }), "Abschnitt")),
        view && h("div.row", { style: "margin-top:14px;justify-content:flex-end" },
          h("button.btn.tonal", { disabled: copy.done, onclick: () => this._copyNow() }, copy.done ? "Kopiert" : "Hierhin kopieren")));
    }
    _settingsRender() {
      const taster = this._taster;
      if (!taster || !this._dialog) return;
      const id = taster.id;
      const done = (text) => { this._status = { text }; };
      const name = h("input", { type: "text", maxLength: 60, value: taster.own_name || "", placeholder: taster.device_name || "Name",
        onchange: () => this._run(async () => {
          await this._call("update", { taster: id, name: name.value });
          this._title.textContent = name.value.trim() || taster.device_name;
          done("Name gespeichert");
        }) });
      const parts = [
        h("section", {},
          h("label.field", {}, h("span", {}, "Name, leer für den Namen des Geräts"), name),
          this._areaSelect(taster.own_area, taster.device_area, (area) => this._run(async () => {
            await this._call("update", { taster: id, area: area || null });
            this._subtitle.textContent = this._taster.area || "";
            this._settingsRender();
            done("Bereich gespeichert");
          })),
          h("label.field", { style: "margin-top:14px" }, h("span", {}, "Wenn noch eine Aktion läuft"),
            this._choice(MODES, taster.mode, (mode) => this._run(async () => { await this._call("update", { taster: id, mode }); done("Gespeichert"); }), "Ablauf"))),
      ];

      if (this._dashboards?.length) parts.push(this._copySection());

      parts.push(h("section", {}, h("h3", {}, "Quelle"),
        h("div.row", {},
          h("span", { style: "flex:1;font-size:14px;line-height:1.35" }, SOURCES[taster.source], taster.missing && h("div.bad-text", {}, "Gerät nicht mehr da")),
          h("button.btn.tonal", { onclick: () => this.showDialog({ view: "add", replace: id }) }, "Austauschen …"))));

      const active = (this._automations || []).filter((a) => a.on);
      if (active.length) {
        parts.push(h("section", {}, h("h3", {}, "Automationen auf diesem Taster"),
          h("p.help", { style: "margin-top:0" }, "Diese sind eingeschaltet und laufen zusätzlich zur Belegung hier."),
          active.map((a) => this._warn(a.reason ? `„${a.name}“ lässt sich nicht übernehmen: ${a.reason}.` : `„${a.name}“`, {
            button: !a.reason && a.devices.length === 1 && h("button.btn", { onclick: () => this._run(async () => {
              const [result] = await this._call("import", { taster: id, automations: [a.entity_id] });
              if (result.error) throw new Error(`„${a.name}“: ${result.error}`);
              this._automations = await this._call("automations", { taster: id });
              this._settingsRender();
              done("Übernommen und ausgeschaltet");
            }) }, "Belegung übernehmen"),
          }))));
      }

      const others = store.tasters.filter((t) => t.id !== id && t.keys.some((k) => Object.keys(k.events).length));
      if (others.length) {
        const options = { "": "Taster wählen …", ...Object.fromEntries(others.map((t) => [t.id, t.name])) };
        const go = h("button.btn.tonal", { disabled: true, onclick: () => this._run(async () => {
          await this._call("copy", { source: from.value, target: id });
          done(`Belegung von „${store.get(from.value)?.name}“ kopiert`);
        }) }, "Kopieren");
        const from = this._choice(options, "", (v) => { go.disabled = !v; }, "Belegung kopieren von");
        parts.push(h("section", {}, h("h3", {}, "Belegung kopieren von"),
          h("p.help", { style: "margin-top:0" }, "Überschreibt alle Tasten dieses Tasters."),
          h("div.row", {}, from, go)));
      }

      const restore = h("input", { type: "checkbox", checked: true });
      parts.push(h("section", {}, this._removing
        ? [h("h3", {}, "Taster aus der Integration entfernen?"),
           h("p.help", { style: "margin-top:0" }, "Die Belegung hier wird gelöscht. Der Taster selbst bleibt angelernt."),
           taster.imported.length > 0 && h("label.check", {}, restore, h("span", {}, "Alte Automation wieder einschalten",
             h("small", {}, taster.imported.map((e) => entityName(this._hass, e)).join(", ")))),
           h("div.row", {}, h("span", { style: "flex:1" }),
             h("button.btn", { onclick: () => { this._removing = false; this._settingsRender(); } }, "Abbrechen"),
             h("button.btn.danger", { onclick: () => this._run(async () => {
               await this._call("remove", { taster: id, restore: taster.imported.length > 0 && restore.checked });
               this._finish();
             }) }, "Entfernen"))]
        : h("button.btn.danger", { style: "margin-left:-18px", onclick: () => { this._removing = true; this._settingsRender(); this._main.scrollTop = 1e6; } }, "Taster entfernen")));
      this._main.replaceChildren(...parts);
    }
    _settingsButtons() {
      return [h("span.grow"), h("button.btn.filled", { onclick: () => this.closeDialog() }, "Fertig")];
    }
  }
  customElements.define(DIALOG, TasterDialog);

  // --------------------------------------------------------- Dashboard-Karte

  class TasterCard extends HTMLElement {
    static getStubConfig() {
      return {};
    }
    static getConfigForm() {
      const hass = document.querySelector("home-assistant")?.hass;
      if (hass) store.connect(hass);
      return {
        schema: [
          { name: "title", selector: { text: {} } },
          { name: "frame", default: true, selector: { boolean: {} } },
          {
            name: "taster",
            selector: {
              select: {
                multiple: true,
                mode: "list",
                options: (store.tasters || []).map((t) => ({ value: t.id, label: t.area ? `${t.name} (${t.area})` : t.name })),
              },
            },
          },
        ],
        computeLabel: (field) => ({ title: "Überschrift", frame: "Kartenrahmen", taster: "Taster" })[field.name],
        computeHelper: (field) => (field.name === "taster" ? "Ohne Auswahl werden alle angezeigt, nach Räumen sortiert." : undefined),
      };
    }
    setConfig(config) {
      if (config.taster !== undefined && !Array.isArray(config.taster)) throw new Error("„taster“ muss eine Liste sein");
      this._config = config;
      if (!this._board) {
        this.attachShadow({ mode: "open" });
        this._board = document.createElement(BOARD);
        this._title = h("div.title");
        this.shadowRoot.append(
          h("style", { textContent: `
            :host { display: block; }
            ha-card { padding: 16px; height: 100%; box-sizing: border-box; }
            :host(.plain) ha-card { padding: 0; background: none; border: 0; box-shadow: none; backdrop-filter: none; }
            .title { font-size: var(--ha-card-header-font-size, 20px); line-height: 1.3; margin: 0 4px 14px; }
            .title:empty { display: none; }` }),
          h("ha-card", {}, this._title, this._board));
      }
      this._title.textContent = config.title || "";
      this.classList.toggle("plain", config.frame === false);
      this._board.only = config.taster || null;
      if (this._hass) {
        this._board.hass = this._hass;
        this._board._render();
      }
    }
    set hass(hass) {
      this._hass = hass;
      if (this._board) this._board.hass = hass;
    }
    getCardSize() {
      return 7;
    }
    getGridOptions() {
      return { columns: this._config?.taster?.length === 1 ? 6 : 12, min_columns: 4, rows: "auto" };
    }
  }
  customElements.define(CARD, TasterCard);
  (window.customCards ??= []).push({
    type: CARD,
    name: "Hue Taster",
    description: "Taster als Bild mit Beschriftung, Antippen zum Belegen",
    preview: true,
  });

  // ------------------------------------------------------------ Seitenleiste

  class TasterPanel extends HTMLElement {
    constructor() {
      super();
      this.attachShadow({ mode: "open" });
      this._menu = document.createElement("ha-menu-button");
      this._board = document.createElement(BOARD);
      this._add = h("button", { "aria-label": "Taster hinzufügen", title: "Taster hinzufügen", onclick: () => openDialog(this, { view: "add" }) }, icon("mdi:plus"));
      this.shadowRoot.append(
        h("style", { textContent: `
          :host { display: block; min-height: 100vh; background: var(--primary-background-color); color: var(--primary-text-color); }
          header { position: sticky; top: 0; z-index: 2; display: flex; align-items: center; height: var(--header-height, 56px);
            padding: var(--safe-area-inset-top, 0px) calc(8px + var(--safe-area-content-inset-right, 0px)) 0 calc(8px + var(--safe-area-content-inset-left, 0px));
            background: var(--app-header-background-color, var(--primary-color)); color: var(--app-header-text-color, #fff); border-bottom: var(--app-header-border-bottom, none); }
          h1 { flex: 1; font-size: 20px; font-weight: 400; margin: 0 0 0 12px; }
          button { width: 48px; height: 48px; border: 0; background: none; color: inherit; cursor: pointer; border-radius: 50%; display: grid; place-items: center; }
          button:focus-visible { outline: 2px solid currentColor; outline-offset: -4px; }
          main { max-width: 1200px; margin: 0 auto; box-sizing: border-box;
            padding: 16px calc(16px + var(--safe-area-content-inset-right, 0px)) calc(32px + var(--safe-area-inset-bottom, 0px)) calc(16px + var(--safe-area-content-inset-left, 0px)); }` }),
        h("header", {}, this._menu, h("h1", {}, "Hue Taster"), this._add),
        h("main", {}, this._board));
    }
    set hass(hass) {
      this._menu.hass = hass;
      this._board.hass = hass;
      this._add.hidden = !hass.user?.is_admin;
    }
    set narrow(narrow) {
      this._menu.narrow = narrow;
    }
  }
  customElements.define(PANEL, TasterPanel);
})();
