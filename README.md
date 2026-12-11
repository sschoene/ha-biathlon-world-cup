# IBU Biathlon for Home Assistant

![Preview of the native IBU Biathlon dashboard cards](docs/biathlon-dashboard-preview.svg)

Native Home Assistant sensors and selectors for the IBU Biathlon World Cup schedule, race results, and standings. The integration uses the IBU results website's data service; that API is unofficial and can change.

## Deutsch

### Installation

1. In Home Assistant, open **HACS → Integrationen → ⋮ → Benutzerdefinierte Repositories**.
2. Add `https://github.com/sschoene/ha-biathlon-world-cup` with category **Integration**.
3. Install **IBU Biathlon** and restart Home Assistant.
4. Open **Einstellungen → Geräte & Dienste → Integration hinzufügen** and choose **IBU Biathlon**.

Die Integration ermittelt den öffentlichen API-Schlüssel automatisch. Es ist kein Schlüssel in der Konfiguration erforderlich.

### Konfiguration

Unter **Einstellungen → Geräte & Dienste → IBU Biathlon → Konfigurieren** sind verfügbar:

- **Nationen-Codes:** kommagetrennte Drei-Buchstaben-Codes, zum Beispiel `NOR,SWE,GER`. Treffer erscheinen getrennt von den Top-Ergebnissen.
- **Top-Ergebnisse:** Anzahl der führenden Ergebniszeilen (1 bis 25, Standard 15).

### Entitäten und Auswahl

| Entität | Inhalt |
| --- | --- |
| Sensor **Next race** | Nächstes geplantes Rennen, lokale Startzeit und Countdown |
| Sensor **Current season schedule** | Saisonkalender, kommende Rennen und jüngste Podien |
| Sensoren **Latest men's result** / **Latest women's result** | Sieger, Top-Ergebnisse und separat aufgeführte Favoriten |
| Sensor **Selected event schedule** | Rennen der ausgewählten Veranstaltung |
| Sensor **Selected race results** | Ergebnisliste der ausgewählten Seite |
| Sensor **Selected standings** | Wertungstabelle der ausgewählten Seite |
| Selects **Season**, **Event**, **Race**, **Standings table** | Historie, Veranstaltung, Rennen und Wertung wählen |
| Selects **Results page**, **Standings page** | Tabellen mit 15 Zeilen pro Seite durchblättern |

Wähle zuerst Saison, dann Veranstaltung und Rennen beziehungsweise Wertung. Historische Daten werden erst nach Auswahl geladen. Neue Entitäten erhalten sprachunabhängige ID-Vorschläge wie `sensor.ibu_biathlon_schedule_current`; die Anzeigenamen bleiben übersetzt. Home Assistant kann bei bereits vergebenen IDs einen Suffix hinzufügen und erlaubt eigene Umbenennungen.

**Bei einer bestehenden Installation bleiben die bisherigen Entity-IDs unverändert**, damit bestehende Dashboards und Automationen weiter funktionieren. Für die Beispiele unten kannst du in **Einstellungen → Geräte & Dienste → Entitäten** die Entity-ID jeder benötigten Entität manuell auf die im Beispiel angegebene ID ändern oder die Beispiele an deine vorhandenen IDs anpassen. Eine Änderung der Entity-ID kann bestehende Verweise betreffen.

### Recorder

Die Sensorattribute können umfangreich sein. Wenn du ihren Verlauf nicht benötigst, kannst du die Sensoren in der `configuration.yaml` vom [Recorder](https://www.home-assistant.io/integrations/recorder/#configure-filter) ausschließen:

```yaml
recorder:
  exclude:
    entity_globs:
      - sensor.ibu_biathlon_*
```

Ist `recorder:` bereits konfiguriert, ergänze den Eintrag dort, statt einen zweiten `recorder:`-Abschnitt anzulegen. Prüfe bei bestehenden `include`-Filtern die [Filterreihenfolge](https://www.home-assistant.io/integrations/recorder/#configure-filter), da sie den Ausschluss beeinflussen können. Ältere oder umbenannte Sensoren mit anderen Entity-IDs erfasst das Muster nicht; ergänze ihre tatsächlichen IDs gegebenenfalls unter `exclude: entities:`.

Starte Home Assistant nach der Änderung neu. Die aktuellen Sensorwerte und Dashboards bleiben verfügbar, aber neue Zustände der ausgeschlossenen Sensoren werden nicht mehr für den Verlauf aufgezeichnet. Bereits gespeicherte Daten werden dadurch nicht sofort gelöscht.

### Dashboard-Beispiele

Die Karten verwenden ausschließlich native Lovelace-Karten. Füge sie über **Dashboard bearbeiten → Karte hinzufügen → Manuell** ein.

#### Nächstes Rennen und Kalender

```yaml
type: markdown
title: Biathlon - nächstes Rennen
content: |
  {% set next = 'sensor.ibu_biathlon_next_race' %}
  {% set start = state_attr(next, 'start_time') %}
  {% if states(next) in ['unknown', 'unavailable'] %}
  Für die aktuelle Saison ist derzeit kein nächstes Rennen bekannt.
  {% else %}
  **{{ states(next) }}**

  {% if start %}
  Start: {{ as_local(as_datetime(start)).strftime('%a %d.%m.%Y %H:%M') }}
  {% endif %}

  {% set schedule = 'sensor.ibu_biathlon_schedule_current' %}
  {% set races = state_attr(schedule, 'upcoming_races') or [] %}
  {% if races %}
  **Weitere Termine**
  {% for race in races[:5] %}
  - {{ as_local(as_datetime(race.start_time)).strftime('%d.%m. %H:%M') }} — {{ race.location }} · {{ race.discipline }} {{ race.category }}
  {% endfor %}
  {% endif %}
  {% endif %}
```

#### Letzte Podien

```yaml
type: markdown
title: Letzte Rennen und Podien
content: |
  {% set schedule = 'sensor.ibu_biathlon_schedule_current' %}
  {% set races = state_attr(schedule, 'completed_races') or [] %}
  {% for race in races[:5] %}
  **{{ race.location }} — {{ race.discipline }} {{ race.category }}**
  {% for athlete in race.podium %}
  {{ athlete.rank }}. {{ athlete.name }} ({{ athlete.nat }}){% if athlete.time %} — {{ athlete.time }}{% endif %}
  {% endfor %}

  {% endfor %}
```

#### Aktuelle Herren- und Damenergebnisse

```yaml
type: markdown
title: Aktuelle Ergebnisse
content: |
  {% for entity, label in [
    ('sensor.ibu_biathlon_last_result_men', 'Herren'),
    ('sensor.ibu_biathlon_last_result_women', 'Damen')
  ] %}
  {% set rows = state_attr(entity, 'results') or [] %}
  **{{ label }} — {{ states(entity) }}**
  {% for row in rows[:5] %}
  {{ row.rank or '-' }}. {{ row.name }} ({{ row.nat }}) — {{ row.time or row.behind or '-' }}{% if row.shootings %} · {{ row.shootings }}{% endif %}
  {% endfor %}
  {% set favorites = state_attr(entity, 'favorites') or [] %}
  {% if favorites %}
  Favorisierte Nationen:
  {% for row in favorites[:5] %}
  - {{ row.name }} ({{ row.nat }}) — {{ row.rank or '-' }}
  {% endfor %}
  {% endif %}

  {% endfor %}
```

#### Historische Saison, Ergebnisse und Wertung

Die Select-Karte steuert die Ergebnis- und Wertungssensoren. Wechsle Saison, Veranstaltung, Rennen und Wertung über die Auswahllisten; für längere Tabellen wähle anschließend die gewünschte Seite.

```yaml
type: entities
title: Biathlon - Auswahl
entities:
  - entity: select.ibu_biathlon_season
  - entity: select.ibu_biathlon_event
  - entity: select.ibu_biathlon_race
  - entity: select.ibu_biathlon_results_page
  - entity: select.ibu_biathlon_cup
  - entity: select.ibu_biathlon_standings_page
```

```yaml
type: markdown
title: Ausgewählte Rennergebnisse
content: |
  {% set entity = 'sensor.ibu_biathlon_selected_race_results' %}
  **Seite {{ state_attr(entity, 'page') }} / {{ state_attr(entity, 'pages') }}**

  {% for row in state_attr(entity, 'results') or [] %}
  {{ row.rank or '-' }}. {{ row.name }} ({{ row.nat }}) — {{ row.time or row.behind or '-' }}{% if row.shootings %} · Schießen {{ row.shootings }}{% endif %}
  {% endfor %}

  {% if state_attr(entity, 'results_truncated') %}
  _Die Attributgröße hat die angezeigte Liste zusätzlich begrenzt._
  {% endif %}
```

Du kannst dieselbe Ansicht für die gewählte Wertung verwenden, indem du `sensor.ibu_biathlon_selected_race_results` durch `sensor.ibu_biathlon_selected_standings` ersetzt und im Template `standings` statt `results` sowie `name`, `nat`, `score` und `diff` verwendest.

```yaml
type: markdown
title: Gewählte Wertung
content: |
  {% set entity = 'sensor.ibu_biathlon_selected_standings' %}
  **{{ state_attr(entity, 'cup_name') }} — Seite {{ state_attr(entity, 'page') }} / {{ state_attr(entity, 'pages') }}**
  {% for row in state_attr(entity, 'standings') or [] %}
  {{ row.rank or '-' }}. {{ row.name }} ({{ row.nat }}) — {{ row.score or '-' }} Punkte{% if row.diff %} · {{ row.diff }}{% endif %}
  {% endfor %}
```

### Aktualisierung und bekannte Grenzen

- Die aktuellen Daten werden abhängig vom Saisonkalender stündlich, außerhalb des Zeitfensters alle sechs Stunden aktualisiert. Eine Live-Ergebnisanzeige wird nicht zugesichert.
- Historische Saison-Metadaten werden bei Bedarf geladen und begrenzt zwischengespeichert. Ergebnis- und Wertungstabellen werden beim Auswählen abgerufen.
- Tabellen zeigen 15 Zeilen pro Seite. Sensorattribute sind kompakt und auf maximal 16.384 UTF-8-Bytes begrenzt; wenn eine Liste weiter gekürzt werden muss, zeigen Attribute dies an.
- Die IBU-Schnittstelle ist inoffiziell. Änderungen am IBU-Webauftritt oder API-Verhalten können den Abruf vorübergehend unterbrechen.

## English

Install the integration from HACS by adding `sschoene/ha-biathlon-world-cup` as a custom repository of type **Integration**, then restart Home Assistant and add **IBU Biathlon** from **Settings → Devices & services**. The public API key is discovered automatically; no key is entered or stored in the configuration.

The options configure comma-separated three-letter favorite nation codes and the number of top result rows (1–25, default 15). Use the Season, Event, Race, and Standings table selectors to browse current or historical data. Result and standings tables are paginated in groups of 15 rows. New entities are suggested with language-independent IDs as used in the YAML examples. Existing entity IDs remain unchanged; rename them in Home Assistant or adjust the examples. Home Assistant may append a suffix when an ID is already in use.

The integration polls hourly near scheduled events and every six hours outside that window. It does not promise live results. The IBU service is unofficial and may change; sensor attributes are compacted to stay within Home Assistant's 16 KiB recorder limit.

To avoid recording the potentially large sensor attributes, optionally exclude `sensor.ibu_biathlon_*` using the Recorder configuration above. Existing or renamed entities with different IDs must be excluded separately; existing Recorder include filters may affect the result. Restart Home Assistant after changing the configuration. Current values remain available, but excluded sensor states are no longer recorded in history.

## License

GNU General Public License, version 3. See [LICENSE](LICENSE).

## Development

Run the offline test suite with:

```sh
python -m pip install probatio==0.13.0
python -m unittest discover -s tests -v
```

Probatio is needed for the options-form serialization tests; without it those tests are skipped. GitHub Actions runs the unit tests, HACS validation, and Home Assistant `hassfest` checks on pushes and pull requests.

Before submitting the repository to the HACS catalog, set a repository description, add relevant topics such as `home-assistant`, `hacs`, and `biathlon`, and make sure GitHub Issues are enabled. These repository settings are checked remotely and cannot be configured from the integration files.
