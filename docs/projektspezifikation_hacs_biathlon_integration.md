# Projektspezifikation: Home Assistant HACS Integration – IBU Biathlon

## 1. Projektziel & Vision
Entwicklung einer nativen, asynchronen Home Assistant Custom Integration (kompatibel mit **HACS**), die Daten aus dem offiziellen IBU Datacenter (`biathlonresults.com`) abruft, aufbereitet und über Sensoren sowie dazugehörige Dashboard-Widgets (Lovelace Cards) bereitstellt.

### Kernfunktionen (User Stories)
1. **Rennkalender & Zeitplan (Aktuelle Saison):** Übersicht über alle Weltcup-Stationen und einzelne Wettkämpfe der aktuellen Saison – klar getrennt in *vergangene Läufe* (inkl. Sieger/Podium) und *anstehende Läufe* (inkl. Startzeit in lokaler HA-Zeitzone und Disziplin).
2. **Aktuelle Saison-Ergebnisse & Stände:**
   - Detaillierte Ergebnisse der zuletzt beendeten Rennen (Platzierung, Athlet, Nation, Gesamtzeit/Rückstand, Schießergebnis z. B. `0+1+0+0`).
   - Aktuelle Gesamtweltcup-Stände (Damen & Herren) sowie Disziplinwertungen (Sprint, Verfolgung, Einzel, Massenstart, Staffel) und Nationencup.
3. **Historische Daten (Vergangene Saisons):** Abruf und Darstellung von Gesamtweltcup-Ständen und Rennergebnissen vergangener Saisons (z. B. `2526`, `2425`, `2324` usw.) über eine konfigurierbare Saison-Auswahl (Select-Entity oder Integration-Option).
4. **Dashboard-Widgets:** Bereitstellung von direkt nutzbaren Lovelace-Ansichten (entweder über eine mitgelieferte Custom Lovelace Card oder perfekt abgestimmte YAML-Templates für Standard-Markdown- / Flex-Table-Cards).

---

## 2. Technische Architektur & Home Assistant Standards

Damit die Integration den offiziellen **HACS-Anforderungen** und den **Home Assistant Core Quality Scale**-Richtlinien entspricht, gelten folgende Vorgaben:

* **Repository-Struktur:**
  ```text
  ha-ibu-biathlon/
  ├── custom_components/
  │   └── ibu_biathlon/
  │       ├── __init__.py          # Setup, Entry-Reload, Coordinator-Initialisierung
  │       ├── manifest.json        # Metadaten, Dependencies, IoT-Class ("cloud_polling")
  │       ├── const.py             # Konstanten, API-URLs, Saison-Logik
  │       ├── api.py               # Asynchroner API-Client für biathlonresults.com
  │       ├── coordinator.py       # DataUpdateCoordinator (Caching & Polling)
  │       ├── config_flow.py       # UI-Konfiguration (Saisons, Favoriten-Nationen, Polling)
  │       ├── sensor.py            # Sensor-Entitäten (Kalender, Ergebnisse, Weltcup-Stände)
  │       ├── select.py            # Select-Entität zum Wechseln der angezeigten Saison
  │       ├── strings.json         # UI-Übersetzungen (Englisch)
  │       └── translations/
  │           ├── de.json          # UI-Übersetzungen (Deutsch)
  │           └── en.json          # UI-Übersetzungen (Englisch)
  ├── hacs.json                    # HACS Metadaten
  ├── README.md                    # Dokumentation & Dashboard-Beispiele
  └── PROJECT_SPEC.md              # Diese Spezifikation
  ```
* **Asynchronität:** Strikt `aiohttp` (über `homeassistant.helpers.aiohttp_client.async_get_clientsession`) nutzen. Keine blockierenden `requests`-Aufrufe!
* **DataUpdateCoordinator:** Zentrale Datenabfrage zur Vermeidung von Rate-Limits und redundanten API-Calls.
  * *Dynamisches Polling-Intervall:* Standardmäßig alle **60 Minuten** (oder 6 Stunden außerhalb der Saison). Optional: Verkürztes Intervall (z. B. **5 Minuten**), wenn laut Kalender gerade ein Rennen stattfindet (`StartTime <= now <= StartTime + 2h`).
* **Config Flow:** Vollständige Konfiguration über die Home Assistant UI (`Einstellungen -> Geräte & Dienste`):
  * Auswahl der zu überwachenden Saisons (Standard: Aktuelle Saison automatisch ermitteln + wählbare historische Saisons wie `2526`, `2425`).
  * Optionaler Nationen-Filter (z. B. `GER, AUT, SUI`), um bestimmte Athleten hervorzuheben oder eigene Nationen-Sensoren zu befüllen.
  * Anzahl der gespeicherten Top-Platzierungen pro Sensor (Standard: Top 15, um das 16-KB-Limit für HA-Sensor-Attribute nicht zu sprengen!).

---

## 3. Datenquelle: IBU Datacenter API (`biathlonresults.com`)

Die IBU betreibt eine inoffizielle, aber sehr stabile JSON-REST-API unter der Basis-URL:
`https://biathlonresults.com/modules/sportapi/api/`

### Kritische Besonderheit: Dynamischer `apikey`
Die API erwartet im HTTP-Header häufig einen gültigen `apikey` (Header: `apikey: <KEY>`). Dieser Key ist im Frontend-JavaScript von `biathlonresults.com` eingebettet und kann gelegentlich rotieren.
* **Anforderung an `api.py`:**
  1. Der Client soll beim Initialisieren (oder bei einem `401`/`403` HTTP-Fehler) die Hauptseite bzw. das eingebundene JS-Bundle von `https://biathlonresults.com` abrufen und den aktuellen `apikey` per Regex extrahieren und im Speicher cachen.
  2. Falls kein Key benötigt wird oder die Extraktion fehlschlägt, soll ein konfigurierbarer Fallback-Key genutzt werden können.
  *(Hinweis für Copilot: Als Referenz für die API-Endpunkte und Header-Struktur dient das Open-Source-Projekt `prtkv/biathlonresults` auf GitHub.)*

### Relevante API-Endpunkte & Datenstrukturen

1. **Saison-ID-Logik (`SeasonId`):**
   * Format: 4-stelliges Kürzel der Jahreszahlen, z. B. `"2627"` für die Saison 2026/2027, `"2526"` für 2025/2026.
   * Automatische Berechnung der aktuellen Saison: Wenn `Monat >= 10` (Oktober), dann `YY(YY+1)`, sonst `(YY-1)YY`.

2. **Events / Weltcup-Stationen abrufen:**
   * `GET /Events?SeasonId={season_id}&Level=1` (`Level=1` = BMW IBU World Cup; optional `Level=2` für IBU Cup / Großereignisse wie WM/Olympia).
   * Relevante Felder: `EventId` (z. B. `"BT2627SWRLCP01"`), `Organizer` (z. B. `"Kontiolahti"`), `Nat`, `StartDate`, `EndDate`, `Description`.

3. **Wettkämpfe (Rennen) pro Event abrufen:**
   * `GET /Competitions?EventId={event_id}`
   * Relevante Felder:
     * `RaceId` (z. B. `"BT2627SWRLCP01SWSP"`)
     * `km` (Distanz), `catId` (`"SW"` = Women, `"SM"` = Men, `"MX"` = Mixed)
     * `DisciplineId` (`"SP"` = Sprint, `"PU"` = Pursuit, `"IN"` = Individual, `"MS"` = Mass Start, `"RL"` = Relay, `"SR"` = Single Mixed)
     * `StartTime` (ISO-8601 UTC Timestamp -> in HA in lokale Zeitzone umwandeln!)
     * `StatusId` / `StatusText` (z. B. `"Final"`, `"Scheduled"`, `"Live"`).

4. **Rennergebnisse abrufen (für abgeschlossene Rennen):**
   * `GET /Results?RaceId={race_id}`
   * Relevante Felder im Array `Results`:
     * `Rank`, `Bib`, `Name`, `ShortName`, `Nat`
     * `TotalTime`, `Behind`
     * `Shootings` (z. B. `"0+1"` oder `"0+0+1+0"`), `ShootingTotal` (Gesamtfehler).

5. **Weltcup-Stände (Gesamt & Disziplinen) abrufen:**
   * Schritt A (Verfügbare Cups finden): `GET /Cups?SeasonId={season_id}`
     * Liefert `CupId`s, z. B. `BT2627SWRLCP__SMTS` (Men Total Score), `BT2627SWRLCP__SWTS` (Women Total Score), sowie Sprint-, Verfolgungs-, Einzel-, Massenstart- und Nationencups.
   * Schritt B (Tabelle laden): `GET /CupResults?CupId={cup_id}`
     * Relevante Felder im Array `Rows`: `Rank`, `Name`, `ShortName`, `Nat`, `Score`, `Diff`.

---

## 4. Entitäten-Design in Home Assistant

Um die Datenbank (Recorder) von Home Assistant nicht zu überlasten, wird pro logischer Einheit ein Sensor erstellt, dessen Hauptwert (`native_value`) eine kompakte Zusammenfassung ist und dessen Detail-Listen als strukturierte JSON-Listen in `extra_state_attributes` gespeichert werden.

### Übersicht der Sensoren (pro konfigurierter Saison)

| Entitäts-Typ / ID-Muster | State (`native_value`) | Attribute (`extra_state_attributes`) |
| :--- | :--- | :--- |
| `sensor.biathlon_next_race` | Name & Disziplin des nächsten Rennens (z. B. `"Hochfilzen - Sprint Herren"`) | `start_time` (ISO), `location`, `country`, `discipline`, `category`, `countdown_hours` |
| `sensor.biathlon_schedule_current` | Anzahl absolvierter / gesamter Rennen (z. B. `"12 / 64"`) | `upcoming_races`: Liste der nächsten 10 Rennen (Datum, Zeit, Ort, Disziplin)<br>`completed_races`: Liste der letzten 10 Rennen inkl. Podium (Platz 1–3) |
| `sensor.biathlon_last_result_men` | Sieger des letzten Herren-Rennens (z. B. `"J.T. Boe (NOR)"`) | `race_name`, `location`, `date`, `discipline`, `results`: Liste Top 15 (`rank`, `name`, `nat`, `time`, `behind`, `shootings`) + alle Athleten der favorisierten Nationen |
| `sensor.biathlon_last_result_women` | Siegerin des letzten Damen-Rennens | Analog zu Herren (`results` Top 15 + Favoriten-Nationen) |
| `sensor.biathlon_standings_men` | Führender Gesamtweltcup Herren + Punkte | `season`, `cup_name`, `standings`: Liste Top 15 (`rank`, `name`, `nat`, `score`, `diff`) + Disziplin-Führende |
| `sensor.biathlon_standings_women` | Führende Gesamtweltcup Damen + Punkte | Analog zu Herren |
| `select.biathlon_history_season` | Aktuell gewählte historische Saison (z. B. `"2025/2026"`) | `options`: Liste der verfügbaren vergangenen Saisons (z. B. letzten 5 Saisons) |
| `sensor.biathlon_history_standings_men` | Sieger der gewählten historischen Saison | `season`, `standings`: Top 15 Endstand der gewählten Saison (reagiert auf `select.biathlon_history_season`) |
| `sensor.biathlon_history_standings_women` | Siegerin der gewählten historischen Saison | Analog zu Herren |
| `sensor.biathlon_history_races` | Anzahl Rennen der gewählten historischen Saison | `season`, `races`: Komplette Liste aller Rennen der gewählten Saison mit Podium (Platz 1–3) |

*Wichtiger Hinweis zur Datengröße:* Home Assistant limitiert Sensor-Attribute in der Recorder-Datenbank auf **16.384 Bytes**. Daher müssen Listen in den Attributen konsequent auf die relevanten Felder reduziert (keine rohen API-Blobs speichern!) und auf maximal 15–25 Einträge bzw. kompakte Objekte begrenzt werden.

---

## 5. Konzept für die Dashboard-Widgets (Frontend)

Für die Darstellung im Home Assistant Dashboard gibt es zwei Ausbaustufen, die nacheinander umgesetzt werden sollten:

### Stufe 1: Native Lovelace Templates (MVP – Sofort einsatzbereit)
Die Integration liefert im `README.md` (und optional über ein Blueprint/Dashboard-YAML) fertig gestaltete **Markdown-Cards** (mit Jinja2-Tabellen) und **ApexCharts / Flex-Table**-Konfigurationen mit, die direkt auf die `extra_state_attributes` zugreifen:
1. **Widget "Nächstes Rennen & Kalender":** Zeigt den Countdown zum nächsten Start, die nächsten 5 Termine und darunter die letzten 5 Ergebnisse mit Podium.
2. **Widget "Aktuelle Ergebnisse (Damen & Herren)":** Tabellarische Ansicht mit Rang, Flaggen-Emoji (aus `Nat` generiert, z. B. `GER` -> 🇩🇪), Name, Schießfehler (`0+1+0+0`) und Rückstand.
3. **Widget "Gesamtweltcup & Historie":** Kombiniert `select.biathlon_history_season` mit den Standings-Sensoren, sodass man per Dropdown direkt im Widget zwischen der laufenden Saison und vergangenen Saisons hin- und herschalten kann.

### Stufe 2: Eigene Custom Lovelace Card (`biathlon-card.js`)
Als Erweiterung kann eine eigene Web-Component (`LitElement`) im `www/`-Verzeichnis (oder direkt über die Integration registriert) gebaut werden, die:
* Echte Tab-Navigation im Widget bietet (*Kalender*, *Letzte Ergebnisse*, *Weltcup-Stand*, *Historie*).
* Nationen-Flaggen und Schießscheiben-Grafiken (schwarze/weiße Kreise für Treffer/Fehler aus dem `Shootings`-String) visuell rendert.
* Einen visuellen Card-Editor im Home Assistant UI bereitstellt.

---

## 6. Entwicklungs-Roadmap für GitHub Copilot

Empfohlene Schritt-für-Schritt-Reihenfolge für die Prompts an GitHub Copilot:

1. **Schritt 1 – Grundgerüst & API-Client (`api.py`, `const.py`):**
   * Implementierung der Klasse `IbuBiathlonApiClient` mit `aiohttp`.
   * Automatische Saison-Erkennung, dynamisches Auslesen des `apikey` von `biathlonresults.com` sowie Methoden für `get_events()`, `get_competitions()`, `get_results()` und `get_cup_results()`.
   * Lokales Test-Skript schreiben, um die API-Antworten ohne HA-Start zu verifizieren.
2. **Schritt 2 – Coordinator & Config Flow (`coordinator.py`, `config_flow.py`, `__init__.py`):**
   * Aufbau des `BiathlonDataUpdateCoordinator` mit intelligentem Caching (historische Saisons ändern sich nicht mehr und müssen nur 1x beim Start oder bei Auswahlwechsel geladen werden!).
   * UI-Config-Flow für Nationen-Favoriten und Update-Intervall.
3. **Schritt 3 – Entitäten (`sensor.py`, `select.py`):**
   * Implementierung der Sensoren für Kalender, letzte Rennen, Weltcup-Stände und historische Daten.
   * Implementierung der `SelectEntity` für den Saison-Umschalter.
4. **Schritt 4 – Dashboard-Widgets & HACS-Vorbereitung (`hacs.json`, `README.md`, Lovelace-Cards):**
   * Erstellung der Markdown-Card-Templates (inkl. Jinja-Makro für Länderflaggen-Mapping).
   * optional: Entwicklung der Custom Lovelace Card (`biathlon-card.js`).
   * Validierung mit GitHub Actions (`hassfest` und `hacs/action`).