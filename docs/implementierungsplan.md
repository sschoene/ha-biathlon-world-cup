# Implementierungsplan: IBU Biathlon für Home Assistant

## Ausgangslage und Ziel

Die [Projektspezifikation](projektspezifikation_hacs_biathlon_integration.md)
beschreibt eine asynchrone Home-Assistant-Custom-Integration für HACS. Im
Repository liegt bisher nur das Konzept vor.

Ziel ist eine Integration, die Weltcup-Termine, Ergebnisse und Wertungen
der laufenden und vergangener Saisons bereitstellt und mit nativen
Home-Assistant-Dashboard-Karten nutzbar ist.

## Abgestimmter MVP

- Weltcup einschließlich Einzel-, Staffel- und Mixed-Rennen.
- Gesamt-, Disziplin-, Staffel- und Nationenwertungen.
- Alle von der API verfügbaren historischen Saisons; Abruf erst bei Auswahl.
- Auswahl von Saison, Veranstaltung und Rennen für historische Daten.
- Vollständige Ergebnis- und Wertungstabellen über eine Seitenauswahl.
- Top-Ergebnisse und Favoriten-Nationen getrennt und begrenzt darstellen;
  Begrenzungen müssen erkennbar sein.
- Stündliche Aktualisierung, außerhalb der Saison seltener; keine Zusage
  von Live-Ergebnissen.
- Dashboard-Beispiele mit nativen Home-Assistant-Karten, ohne zusätzliche
  Frontend-Abhängigkeiten.
- Öffentlichen API-Schlüssel dynamisch aus dem IBU-Frontend ermitteln;
  bei Fehlern verständlich informieren. Kein manueller Fallback im MVP.

## Risiken und offene technische Prüfungen

- Die IBU-API ist inoffiziell. Beim Prüfungslauf antworteten die Endpunkte
  `Events` und `Cups` ohne API-Schlüssel mit HTTP 401. Änderungen am
  Frontend oder an der API können die Integration beeinträchtigen.
- Die tatsächlichen Antwortformate, verfügbaren Saisons und Wertungen,
  Rennstatus sowie Staffel- und Mixed-Ergebnisse müssen anhand echter
  Antworten geprüft werden. Der Umfang des API-Filters `Level=1` darf
  nicht ungeprüft vorausgesetzt werden.
- Der Home-Assistant-Recorder speichert Attribute oberhalb von 16.384 Bytes
  nicht. Vollständige Saisons oder Tabellen dürfen deshalb nicht
  unbeschränkt in einem einzelnen Sensorattribut abgelegt werden.
- Die konkrete Entitätsstruktur und Seitensteuerung hängen von den
  verifizierten API-Daten ab. Begrenzungen dürfen nicht zu unbemerktem
  Datenverlust führen.

## Umsetzung

### 1. API und Datenumfang verifizieren

**Ziel:** Mit wenigen gezielten Abrufen einen belastbaren Überblick über
Authentifizierung, Datenformate und Abdeckung des MVP gewinnen. Nicht
beobachtete Fälle werden als offen markiert, nicht als unmöglich eingestuft.

#### Vorgehen und Abrufbudget

1. **Vorbereiten:** Die bisherigen API-Annahmen und das Referenzprojekt
   prüfen. Einen einmaligen lokalen Prüflauf ohne Home Assistant vorsehen.
   Alle Abrufe erfolgen lesend und nur gegen die IBU-Datenquelle.
2. **Authentifizierung untersuchen:** Startseite und die tatsächlich
   eingebundenen Skripte untersuchen, den öffentlichen Schlüssel nur im
   Speicher halten und einen API-Abruf damit prüfen. Keine Schlüssel oder
   vollständigen Header in Ausgaben, Berichten oder Testdaten speichern.
3. **Stichprobe wählen:** Über die Saisonliste die aktuelle und eine
   abgeschlossene Saison auswählen. Veranstaltungen und Wertungen beider
   Saisons laden; daraus gezielt möglichst je ein Einzel-, Staffel- und
   Mixed-Rennen sowie unterschiedliche Wertungstypen auswählen.
4. **Details abrufen:** Nur für die ausgewählten Veranstaltungen,
   Rennen und Wertungen Wettbewerbslisten, Ergebnisse und Tabellen laden.
   Wenn ein benötigter Fall fehlt, weitere Veranstaltungen nur innerhalb
   des Budgets prüfen; verbleibende Lücken dokumentieren.
5. **Auswerten:** Felder, Typen, fehlende Werte und Beziehungen kompakt
   zusammenfassen. Beobachtungen mit der Spezifikation vergleichen und
   Abweichungen sowie ihre Folgen für die Implementierung festhalten.

Für den ersten Lauf maximal **30 HTTP-Anfragen insgesamt**, einschließlich
Startseite, Skripten, Weiterleitungen und API-Abrufen. Anfragen sequenziell
mit mindestens einer Sekunde Abstand und Timeout ausführen; Ergebnisse
innerhalb des Laufs wiederverwenden. Bei HTTP 429, wiederholter
Authentifizierungsablehnung oder einem unerwarteten Schutzmechanismus
abbrechen und den Fehler dokumentieren. Weitere Abrufe nur gezielt nach
Auswertung der Lücken durchführen.

#### Prüfkatalog

| Bereich | Fragen und Prüfungen |
| --- | --- |
| Schlüssel und Transport | Schlüsselgewinnung und erfolgreicher Zugriff; Verhalten bei fehlendem oder ungültigem Schlüssel, Timeout und fehlerhafter Antwort. Schlüsselrotation und schwer auslösbare Fehler lokal simulieren, nicht künstlich gegenüber der API provozieren. |
| Saisons und Filter | Tatsächliche Saison-IDs und Sortierung; Übereinstimmung mit der Oktoberregel; Umfang von `Level=1` anhand von Event-Metadaten und einem gezielten Vergleich mit ungefilterten Daten prüfen. |
| Veranstaltungen und Rennen | Verknüpfung über Event- und Race-IDs; Ort, Nation, Kategorien, Disziplinen, Zeiten und Status; mindestens verfügbare geplante und beendete Rennen betrachten. Zeitzonenformat und fehlende Zeitpunkte prüfen. |
| Ergebnisse | Struktur von Einzel, Staffel und Mixed; Rang, Namen bzw. Teams, Nation, Zeiten, Rückstand und Schießen. Fehlende Werte, Gleichstände und Ausfälle erfassen, sofern in der Stichprobe vorhanden. |
| Wertungen | Verfügbare Gesamt-, Disziplin-, Staffel- und Nationencups für beide Saisons ermitteln; IDs und Metadaten statt angenommener ID-Suffixe prüfen. Tabellenstruktur und Unterschiede zwischen Personen- und Teamwertungen vergleichen. |
| Darstellung | Prüfen, welche Daten für Kalender, Podium, Favoriten und seitenweise Tabellen verfügbar sind. Umfang und UTF-8-Bytegröße repräsentativer kompakter Attribute messen; das Recorder-Limit erst nach Serialisierung bewerten. |
| Abdeckung | Fehlende Disziplinen, Wertungen, Status oder historische Formate ausdrücklich auflisten. Aus Stichproben keine Vollständigkeit aller Saisons ableiten. |

#### Prüfskript

Das lokale Skript [`scripts/probe_ibu_api.py`](../scripts/probe_ibu_api.py)
setzt den Abrufablauf und das Budget durch, speichert Antworten nur während
des Laufs im Arbeitsspeicher zwischen und gibt eine kompakte JSON-Übersicht
auf der Standardausgabe aus. Es benötigt Python 3.9 oder neuer und keine
zusätzlichen Pakete:

```sh
python3 scripts/probe_ibu_api.py > ibu-api-bericht.json
python3 -m unittest discover -s tests -v
```

Der Bericht enthält Abrufzeit, Endpunkt, Status, Anzahl, beobachtete
Feldnamen und Typen sowie offene Prüffälle. Die Stichprobe ist nicht
vollständig; insbesondere kann das Skript mangels passender Rennen oder
wegen des Abrufbudgets nicht alle Fälle untersuchen. HTTP- oder
Transportfehler führen zu einem von null verschiedenen Exit-Code und
einem Fehler im JSON-Bericht. Die TLS-Zertifikatsprüfung bleibt aktiv.
Die Offline-Tests simulieren Fehlerfälle und greifen nicht auf die API zu.

Für reproduzierbare Offline-Tests nur erforderliche, bereinigte
Beispielantworten aufbewahren; vor dauerhafter Ablage Nutzungsbedingungen
und Weiterverwendung der Daten prüfen. Schlüssel, Header, Cookies und
sonstige sensible Informationen gehören nicht in Testdaten oder Logs.

#### Ergebnis der ersten Stichprobe

Der Prüflauf vom 11.12.2026 endete erfolgreich nach 29 HTTP-Anfragen.
Der Frontend-Schlüssel wurde ermittelt, und die API-Anfragen waren
erfolgreich. Die API markiert `2627` als aktuelle und `2526` als
abgeschlossene Saison. Für `2627` lieferten `Events` ohne Filter 32 und
mit `Level=1` 11 Veranstaltungen.

Beobachtete Antwortformen: `Seasons`, `Events`, `Competitions` und `Cups`
liefern Objektlisten; `Results` liefert ein Objekt mit `Results`,
`IsResult` und `IsStartList`; `CupResults` liefert unter anderem `Rows`
und Tabellenmetadaten. Für beide Saisons wurden abgeschlossene Einzel-,
Staffel- und Mixed-Ergebnisse mit Ergebniszeilen beobachtet. Die
Weltcup-Cup-Metadaten enthalten Gesamt-, Sprint-, Verfolgungs-,
Einzel-, Massenstart-, Staffel- und Nationenwertungen für Damen und Herren
sowie eine Mixed-Staffelwertung.

**Abdeckung:** `CupResults` wurde nur für vier Wertungstypen und eine
Kategorie je Saison abgerufen. Die Tabellen aller Geschlechter,
Disziplinen und Nationenwertungen sind damit noch nicht einzeln validiert.
Auch die Vollständigkeit sämtlicher Saison- und Rennformate ist aus dieser
Stichprobe nicht ableitbar. Diese Punkte bleiben vor der Datenintegration
gezielt zu prüfen; der API-Client kann mit den verifizierten
Endpunktformen umgesetzt werden.

#### Ergebnis und Abschlusskriterien

- Kompakte Übersicht der geprüften Endpunkte, Parameter, Beziehungen und
  benötigten Felder, jeweils mit Quelle bzw. Abrufzeit und Status
  **beobachtet**, **abweichend** oder **offen**.
- Zuordnung der verfügbaren Wettbewerbe und Wertungen zum vereinbarten
  MVP sowie dokumentierte Grenzen der Stichprobe.
- Ergebnis zur Schlüsselgewinnung, zu möglichen Fehlern und zur
  Datenmenge; konkrete Folgerungen für Client, Caching und Pagination.
- Reproduzierbare bereinigte Testfälle, soweit Datenverwendung geklärt
  ist, und eine Liste nicht abgedeckter Fälle.

### 2. Integrationsgrundgerüst und API-Client

- HACS- und Home-Assistant-Verzeichnisstruktur sowie Integrationsmetadaten
  anlegen. **Umgesetzt:** `manifest.json`, `hacs.json`, Domain-Konstanten
  und ein erstes deutsches/englisches Config-Flow-Gerüst.
- Asynchronen API-Client mit der von Home Assistant bereitgestellten
  `aiohttp`-Session implementieren. **Umgesetzt:** Methoden für Seasons,
  Events, Competitions, Results, Cups und CupResults.
- Timeout, explizite Transport-, HTTP-, Authentifizierungs- und
  Antwortfehlerbehandlung implementieren. Den Frontend-Schlüssel
  dynamisch aus IBU-Skripten ermitteln, im Speicher halten und nach
  401/403 einmal erneuern. **Umgesetzt:** externe URLs und automatische
  Weiterleitungen werden abgelehnt; Schlüssel werden nicht protokolliert.
- API-Client mit simulierten Antworten und Fehlern testen.
  **Validiert:** 16 Offline-Tests, Python-Kompilierung und JSON-Metadaten
  bestanden. Die Home-Assistant-Laufzeit und Hassfest sind in der lokalen
  Umgebung nicht installiert und wurden noch nicht geprüft.

### 3. Datenmodell und Aktualisierung

- Saison- und Wettkampfdaten auf kompakte, für Entitäten geeignete
  Datenstrukturen abbilden. **Umgesetzt:** `models.py` normalisiert
  Saisons, Veranstaltungen, Rennen, Cups, Rennergebnisse und Wertungen;
  unbekannte beziehungsweise fehlerhafte IDs und Zeitstempel werden
  ausdrücklich abgelehnt.
- Aktuelle Saison automatisch bestimmen; Zeitpunkte intern in UTC führen
  und für die Anzeige die Home-Assistant-Zeitzone berücksichtigen.
  **Umgesetzt:** IBU-Markierung `IsCurrent` hat Vorrang, mit
  Oktober-Saisonregel als Fallback. Zeitstempel werden als UTC gespeichert;
  lokale Anzeige folgt bei den Entitäten.
- Koordinierte Aktualisierung und Caching implementieren: stündlich,
  außerhalb der Saison seltener; historische Daten bei Bedarf laden.
  **Umgesetzt:** der Coordinator lädt beim Start den aktuellen Kalender
  und Cup-Metadaten. Historische Saisons werden erst bei Abruf geladen und
  auf die drei zuletzt genutzten Saisons begrenzt; Ergebnistabellen werden
  bei Bedarf nachgeladen und zwischengespeichert. Aktuelle Tabellen-Caches
  werden beim nächsten Coordinator-Refresh ungültig.
- Abgesagte und verschobene Rennen sowie fehlende und noch nicht
  bestätigte Ergebnisse berücksichtigen. **Umgesetzt:** Status bleibt im
  normalisierten Rennmodell erhalten; nur der API-Status `Final` gilt als
  abgeschlossen. Fehlende Zeitpunkte werden als nicht verfügbar geführt.
- **Polling-Regel:** stündlich von 45 Tagen vor dem ersten bis 30 Tage nach
  dem letzten datierten Rennen der Saison, ansonsten alle sechs Stunden.
  Wenn keine Eventdaten datiert sind, dient Oktober bis März als
  Fallback-Zeitfenster.
- **Validiert:** Die gesamte Offline-Testsuite umfasst nun 29 Tests und
  besteht; Python-Kompilierung und `git diff --check` bestehen ebenfalls.
  Ein Test gegen die echte Home-Assistant-Laufzeit bleibt mangels lokal
  installierter HA-Abhängigkeiten offen.

### 4. Konfiguration und Entitäten

- UI-Optionen für Favoriten-Nationen und Top-Ergebniszahl implementieren.
  **Umgesetzt:** Nationen-Codes werden normalisiert und validiert;
  Top-Ergebnisse sind auf 1 bis 25 begrenzt, mit Standardwert 15.
- Sensoren für nächstes Rennen, aktuellen Kalender mit kommenden Rennen
  und Podien, letzte Damen-/Herrenergebnisse, ausgewählte Veranstaltung,
  Rennergebnisse und Wertungstabellen bereitstellen.
  **Umgesetzt:** Ergebnisse und Wertungen werden kompakt normalisiert;
  Favoriten erscheinen separat von den Top-Ergebnissen.
- Auswahlen für Saison, Veranstaltung, Rennen, Wertung und Ergebnisseiten
  beziehungsweise Wertungsseiten implementieren.
  **Umgesetzt:** historische Saison- und Tabellendaten werden bei Auswahl
  nachgeladen; abhängige Auswahlzustände und Seitennummern werden
  zurückgesetzt.
- Sensorattribute auf das Recorder-Limit begrenzen und Abschneidungen
  sichtbar machen. **Umgesetzt:** serialisierte UTF-8-Attribute werden auf
  maximal 16.384 Bytes geprüft; zu große Listen werden gekürzt, nicht
  verkleinerbare Attribute führen zu einem expliziten Fehler.
- Plattformen, Einrichtungsoptionen und deutsche/englische Übersetzungen
  integrieren. **Umgesetzt:** Sensor- und Select-Plattformen werden beim
  Setup geladen und beim Unload entfernt; Optionsänderungen lösen einen
  Reload aus.
- **Validiert:** 35 Offline-Tests, Python-Kompilierung,
  Übersetzungs-JSON und `git diff --check` bestehen. Home Assistant ist
  lokal nicht installiert; Integration-Laufzeittests und Hassfest bleiben
  offen.

### 5. Dashboard, Dokumentation und HACS

- Native Dashboard-Karten für Kalender, Ergebnisse, Wertungen und
  Historienauswahl als Beispiele dokumentieren. **Umgesetzt:** `README.md`
  enthält Markdown-Karten sowie Select- und Tabellenvorlagen; Entity-IDs
  sind als sprachabhängige Vorschläge markiert.
- Installations- und Konfigurationsanleitung auf Deutsch und Englisch
  ergänzen. **Umgesetzt:** HACS-Installation, API-Schlüssel-Ermittlung,
  Optionen und Entitäten sind beschrieben.
- API-Abhängigkeit, Aktualisierungsverhalten, Pagination und bekannte
  Einschränkungen dokumentieren. **Umgesetzt:** außerdem gibt es eine
  Dashboard-Vorschau unter `docs/biathlon-dashboard-preview.svg`.
- HACS-Metadaten und automatisierte HACS-/Home-Assistant-Validierung
  einrichten. **Umgesetzt:** Issue-Tracker-Metadatum, Marken-Icons und
  `.github/workflows/validate.yaml` mit Offline-Tests, HACS Action und
  Hassfest.
- **Zu beachten:** GitHub-Beschreibung, Topics und aktivierte Issues sind
  Repository-Einstellungen außerhalb des Workspaces. Die HACS-Prüfung
  weist darauf hin, falls diese Einstellungen noch fehlen.
- **Validiert:** Workflow-YAML, Manifest-JSON, SVG und PNG werden lokal
  geprüft; der eigentliche HACS-/Hassfest-Lauf findet über GitHub Actions
  statt und wurde hier nicht ausgeführt.

### 6. Prüfung und Abnahme

- Tests für Saisonwechsel, Zeitzonen, Pagination und tatsächliche
  serialisierte Attributgröße durchführen.
- Abgesagte oder verschobene Rennen, fehlende Daten, Schlüsselrotation
  und API-Ausfälle abdecken.
- Einrichten, Aktualisieren, Saisonwechsel und Dashboard-Beispiele in
  Home Assistant prüfen.
- Vor Veröffentlichung HACS- und Home-Assistant-Validierung ausführen und
  dokumentierte Einschränkungen überprüfen.

## Referenzen

- [HACS-Anforderungen für Integrationen](https://hacs.xyz/docs/publish/integration/)
- [Home Assistant Integration Quality Scale](https://contributors.home-assistant.io/core/quality-scale/)
- [IBU-API-Referenzprojekt](https://github.com/prtkv/biathlonresults)
