# Hue Taster

Zeigt deine Hue Taster als Bild auf dem Dashboard, egal ob sie an der Hue Bridge oder an Zigbee2MQTT hängen, beschriftet mit dem, was auf jeder Taste liegt. Antippen öffnet die Taste zum Ändern. Beim Drücken blinkt sie auf.

![Vorschau](docs/vorschau.png)

## Einrichten

1. Integration installieren und Home Assistant neu starten.
   - **Über GitHub:** Einstellungen → Marketplace → Über Link hinzufügen, dann die Adresse dieses Repositorys.
   - **Von Hand:** Den Ordner `custom_components/hue_taster` nach `/config/custom_components/` kopieren.
2. Einstellungen → Geräte & Dienste → Integration hinzufügen → **Hue Taster**.
3. In der Seitenleiste **Hue Taster** öffnen und **Taster hinzufügen**.

Vorhandene Taster-Automationen werden dabei gefunden. Mit Haken wandert ihre Belegung auf die Tasten, und die Automation wird ausgeschaltet. Gelöscht wird nichts. Entfernst du den Taster wieder, kann die alte Automation wieder eingeschaltet werden.

Braucht Home Assistant 2026.11 oder neuer.

## Woher der Taster kommt

Beim Hinzufügen wählst du die Quelle:

| Quelle | Für |
| --- | --- |
| Hue Bridge | Taster in der Hue-Integration, ab der zweiten Bridge-Generation |
| Zigbee2MQTT | Taster, die direkt an Zigbee2MQTT angelernt sind |
| 4 einzelne Entitäten | Taster, bei denen jede Taste eine eigene Event-Entität hat |

Zigbee2MQTT legt für die Tasten normalerweise keine Entitäten an. Das ist in Ordnung: Die Integration liest die Tastendrücke direkt über MQTT, `experimental_event_entities` muss nicht eingeschaltet sein.

### Von Hue zu Zigbee2MQTT umziehen

1. Den Taster zuerst hier freigeben und die Automation übernehmen.
2. Taster aus Hue entfernen und in Zigbee2MQTT anlernen.
3. Hier auf das Zahnrad des Tasters tippen, **Austauschen …**, Zigbee2MQTT und das neue Gerät wählen. Die Belegung bleibt.

Ist der Taster schon umgezogen, füge ihn über Zigbee2MQTT hinzu und wähle dabei die Belegung seiner alten Automation aus. Die alte Automation kannst du danach löschen, Home Assistant meldet sie sonst als fehlerhaft.

## Karte

```yaml
type: custom:hue-taster-card
```

Ohne weitere Angaben zeigt sie alle Taster. Überschrift und Auswahl stellst du im Karteneditor ein.

### Einen Taster auf ein anderes Dashboard kopieren

Beim Taster auf das Zahnrad tippen, unter **Auf ein Dashboard kopieren** Dashboard, Ansicht und Abschnitt wählen, dann **Hierhin kopieren**. Passt eine Ansicht oder ein Abschnitt zum Raum des Tasters, ist er schon ausgewählt. Der Taster sieht dort genauso aus wie in der Übersicht. Es bleibt derselbe Taster: Änderungen gelten überall, und beim Drücken blinken alle Kopien. Zum Löschen die Karte im Dashboard entfernen, die Belegung bleibt.

Dashboards, die in YAML gepflegt oder von Home Assistant automatisch erzeugt werden, lassen sich so nicht ändern. In YAML geht es mit dieser Karte, ohne `frame: false` bekommt sie einen Kartenrahmen:

```yaml
type: custom:hue-taster-card
taster:
  - 0123456789ab
frame: false
```

### Batterie

Unter dem Namen steht der Batteriestand, ab 20 % und darunter rot. Er kommt aus dem Batteriesensor des Geräts in Home Assistant. Hat das Gerät keinen, bleibt die Stelle leer.

## Farben beim Drücken

| Farbe | Bedeutung |
| --- | --- |
| Grün | Angekommen und ausgeführt |
| Orange | Angekommen, aber noch nichts ausgeführt: nicht belegt, keine Bedingung passt oder erst das Loslassen löst aus |
| Rot | Aktion fehlgeschlagen, der Grund steht unter dem Taster |

Bleibt die Taste dunkel, kommt der Druck nicht in Home Assistant an.

## Belegen

Jede Taste kennt die Druckarten der Hue-Integration, auch wenn sie über Zigbee2MQTT kommt:

| Druckart | Wann |
| --- | --- |
| Erstes Drücken | sofort, auch am Anfang eines langen Drucks |
| Kurzes Drücken | beim Loslassen nach kurzem Druck |
| Langes Drücken | einmal, sobald lang gedrückt ist |
| Gedrückt halten | immer wieder, solange gehalten wird, auf Wunsch mit eigenem Intervall |
| Langes Loslassen | beim Loslassen nach langem Halten |

Jeder Taster hat einen Bereich aus Home Assistant, zum Beispiel „Küche“. Du wählst ihn beim Hinzufügen oder später über das Zahnrad, sonst gilt der Bereich des Geräts. Auf einer leeren Taste stehen dann die Lampen und Steckdosen aus diesem Raum zum Antippen, und bei jeder Funktion die passenden Geräte. Unter **Vorschläge aus** kannst du für eine Taste auch einen anderen Raum nehmen. Am Gerät in Home Assistant ändert sich dabei nichts.

Vorgeschlagen wird, was in Home Assistant diesem Bereich zugeordnet ist. Ausgeblendete Entitäten und Geräteeinstellungen wie eine Kindersicherung fehlen absichtlich.

Lampen und Rollos, die auf dem Taster schon vorkommen, sind bei einer neuen Funktion gleich ausgewählt. Liegen auf den Tasten verschiedene, stehen die anderen als Knöpfe unter der Auswahl.

### Eine Taste heller, eine dunkler

Liegt auf der Taste schon „Heller“ oder „Dunkler“, auf **Gedrückt halten** tippen und **Stufenlos heller, solange gehalten** wählen. Kurz drücken ändert dann eine Stufe, halten dimmt durchgehend. Die Druckart nur anzutippen, belegt noch nichts.

### An/aus und Dimmen auf einer Taste

Auf einer leeren Taste die Vorlage **An/aus und Dimmen auf einer Taste** antippen und die Lampe wählen. Kurz drücken schaltet an und aus, halten dimmt, bei jedem Halten andersherum.

Ist die Taste schon mit „Licht an/aus“ belegt, unter „Gedrückt halten“ **Dimmen im Wechsel** wählen. Liegt „Licht an/aus“ noch auf „Erstes Drücken“, den Hinweis antippen und auf „Kurzes Drücken“ umstellen, sonst schaltet das Licht vor jedem Dimmen um.

Beim Dimmen geht das Licht nie ganz aus. Das Tempo gilt von ganz dunkel bis ganz hell, „Wiederholen alle“ bestimmt nur, wie fein nachgestellt wird. Die Aktion heißt `hue_taster.dim` und steht auch im HA-Editor zur Verfügung.

### Mehrere Fälle

Pro Druckart gibt es einen oder mehrere Fälle. Von oben nach unten läuft der erste, dessen Bedingung passt. Damit gehen Doppelfunktionen wie „Heller, sonst Rollo hoch“, dafür gibt es fertige Vorlagen. Für alles andere öffnen „Eigene Bedingung“ und „Eigene Aktion“ die Editoren von Home Assistant.

Bei „Gedrückt halten“ bestimmt „Wiederholen alle“ den Takt, wie das Intervall beim Auslöser „Taste gedrückt gehalten“ in Home Assistant. Ohne Angabe gilt der Takt des Tasters, etwa eine Sekunde.

**Testen** führt den Entwurf einmal aus, ohne ihn zu speichern.

## Gut zu wissen

- Ist ein Taster zusätzlich in der Hue App belegt, reagieren beide.
- Beim Dunklerstellen geht das Licht irgendwann aus. Bei „Dunkler, sonst Rollo runter“ fährt erst der nächste Druck dann das Rollo: Solange du hältst, bleibt es bei der Funktion, mit der das Halten begonnen hat.
- Gespeichert wird nur, wenn du etwas änderst, nicht beim Drücken. Ausgeführte Tastendrücke stehen im Logbuch.
- Der Drehring des Tap Dial wird nicht unterstützt, seine vier Tasten schon.
- Automationen mit weiteren Auslösern, eigenen Variablen oder Auslösern über die Event-Entität lassen sich nicht übernehmen. Sie bleiben unverändert eingeschaltet.

## Tests

```shell
uv pip install pytest-homeassistant==2026.12.4
pytest
```

Die Hue Bridge, Lampen und Rollos sind dafür unter `tests/nachbau` nachgestellt, Zigbee2MQTT in `tests/test_quellen.py`.
