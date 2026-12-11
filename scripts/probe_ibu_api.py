#!/usr/bin/env python3
"""Inspect a bounded sample of the public IBU API without saving responses."""

from __future__ import annotations

import json
import re
import ssl
import sys
import time
from collections import Counter
from datetime import datetime, timezone
from html.parser import HTMLParser
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

SITE = "https://biathlonresults.com/"
API = urljoin(SITE, "modules/sportapi/api/")
MAX_REQUESTS = 30
MIN_INTERVAL = 1.0
TIMEOUT = 20
MAX_BODY = 10 * 1024 * 1024
KEY_PATTERN = re.compile(r"""(?:window\.)?ApiKey\s*=\s*['"]([^'"]+)['"]""", re.I)
SEASON_PATTERN = re.compile(r"^\d{4}$")


class ProbeError(Exception):
    """A safe-to-display probe failure."""


class ScriptParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.sources: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() == "script":
            self.sources.extend(
                value for name, value in attrs if name.lower() == "src" and value
            )


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str,
                         headers: Any, newurl: str) -> None:
        return None


def allowed_url(url: str) -> bool:
    parts = urlsplit(url)
    try:
        return (
            parts.scheme == "https"
            and parts.hostname == "biathlonresults.com"
            and parts.port in (None, 443)
            and parts.username is None
            and parts.password is None
        )
    except ValueError:
        return False


def safe_path(url: str) -> str:
    path = urlsplit(url).path
    if path == "/" or path.startswith("/modules/sportapi/api/"):
        return path
    return "/<frontend-script>"


class Client:
    def __init__(self) -> None:
        self.opener = build_opener(NoRedirect)
        self.count = 0
        self.last_request: float | None = None
        self.cache: dict[tuple[str, bool], bytes] = {}
        self.requests: list[dict[str, Any]] = []
        self.key: str | None = None

    def get(self, url: str, *, authenticated: bool = False,
            refresh: bool = False) -> bytes:
        cache_key = (url, authenticated)
        if not refresh and cache_key in self.cache:
            return self.cache[cache_key]

        current = url
        for _ in range(6):
            if not allowed_url(current):
                raise ProbeError("URL oder Weiterleitung außerhalb der IBU-Domain.")
            if self.count >= MAX_REQUESTS:
                raise ProbeError("Abrufbudget von 30 HTTP-Anfragen ausgeschöpft.")
            if self.last_request is not None:
                time.sleep(max(0.0, MIN_INTERVAL - (time.monotonic() - self.last_request)))
            headers = {"User-Agent": "IBU-HA-research/1.0", "Referer": SITE}
            if authenticated and self.key:
                headers["apikey"] = self.key
            request = Request(current, headers=headers)
            self.last_request = time.monotonic()
            self.count += 1
            entry: dict[str, Any] = {
                "time_utc": datetime.now(timezone.utc).isoformat(),
                "path": safe_path(current),
            }
            self.requests.append(entry)
            try:
                with self.opener.open(request, timeout=TIMEOUT) as response:
                    entry["status"] = response.status
                    body = response.read(MAX_BODY + 1)
            except HTTPError as exc:
                entry["status"] = exc.code
                if exc.code in (301, 302, 303, 307, 308):
                    location = exc.headers.get("Location")
                    if not location:
                        raise ProbeError("Weiterleitung ohne Ziel.") from exc
                    current = urljoin(current, location)
                    continue
                raise ProbeError(f"HTTP {exc.code} bei {safe_path(current)}.") from exc
            except (URLError, TimeoutError, OSError) as exc:
                entry["status"] = "transport_error"
                if isinstance(exc, URLError) and isinstance(exc.reason, ssl.SSLCertVerificationError):
                    raise ProbeError(
                        "TLS-Zertifikatsprüfung fehlgeschlagen; Python-Zertifikatspeicher prüfen."
                    ) from exc
                raise ProbeError(f"Transportfehler bei {safe_path(current)}.") from exc
            if len(body) > MAX_BODY:
                raise ProbeError("Antwort überschreitet das Größenlimit.")
            self.cache[cache_key] = body
            return body
        raise ProbeError("Zu viele Weiterleitungen.")

    def discover_key(self, *, refresh: bool = False) -> None:
        page = self.get(SITE, refresh=refresh).decode("utf-8", errors="replace")
        parser = ScriptParser()
        parser.feed(page)
        sources = [urljoin(SITE, source) for source in parser.sources]
        sources = [source for source in sources if allowed_url(source)]
        sources.sort(key=lambda source: "app" not in urlsplit(source).path.rsplit("/", 1)[-1].lower())
        for source in sources:
            script = self.get(source, refresh=refresh).decode("utf-8", errors="replace")
            match = KEY_PATTERN.search(script)
            if match:
                self.key = match.group(1)
                return
        raise ProbeError("Kein API-Schlüssel in eingebundenen IBU-Skripten gefunden.")

    def api(self, endpoint: str, **params: str) -> Any:
        url = urljoin(API, endpoint)
        if params:
            url += "?" + urlencode(params)
        try:
            body = self.get(url, authenticated=True)
        except ProbeError:
            if not self.requests or self.requests[-1].get("status") != 401:
                raise
            self.discover_key(refresh=True)
            body = self.get(url, authenticated=True, refresh=True)
        try:
            return json.loads(body)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ProbeError(f"Ungültiges JSON bei {endpoint}.") from exc


def objects(value: Any, array_key: str | None = None) -> list[dict[str, Any]]:
    if array_key is not None and isinstance(value, dict):
        value = value.get(array_key)
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def type_name(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, dict):
        return "object"
    if isinstance(value, list):
        return "array"
    return type(value).__name__


def schema(value: Any) -> dict[str, Any]:
    result: dict[str, Any] = {"type": type_name(value)}
    if isinstance(value, list):
        result["count"] = len(value)
        rows = objects(value)
    elif isinstance(value, dict):
        rows = [value]
    else:
        return result
    fields: dict[str, set[str]] = {}
    for row in rows:
        for key, item in row.items():
            fields.setdefault(key, set()).add(type_name(item))
    result["fields"] = {key: sorted(types) for key, types in sorted(fields.items())}
    if isinstance(value, dict):
        result["arrays"] = {
            key: schema(item) for key, item in value.items() if isinstance(item, list)
        }
    return result


def sample(row: dict[str, Any], names: tuple[str, ...]) -> dict[str, Any]:
    return {name: row[name] for name in names if name in row and not isinstance(row[name], (dict, list))}


def current_season(now: datetime) -> str:
    start = now.year if now.month >= 10 else now.year - 1
    return f"{start % 100:02d}{(start + 1) % 100:02d}"


def season_ids(data: Any) -> list[str]:
    return [
        str(row["SeasonId"]) for row in objects(data)
        if SEASON_PATTERN.fullmatch(str(row.get("SeasonId", "")))
        and (int(str(row["SeasonId"])[:2]) + 1) % 100 == int(str(row["SeasonId"])[2:])
    ]


def previous_seasons(ids: list[str], current: str) -> list[str]:
    start = int(current[:2])
    return sorted(
        (item for item in ids if 0 < (start - int(item[:2])) % 100 < 50),
        key=lambda item: (start - int(item[:2])) % 100,
    )


def parse_time(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.astimezone(timezone.utc) if parsed.tzinfo else None


def event_distance(row: dict[str, Any], now: datetime) -> float:
    timestamp = parse_time(row.get("StartDate"))
    return abs((timestamp - now).total_seconds()) if timestamp else float("inf")


def select_cups(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    selected: list[dict[str, Any]] = []
    for discipline in ("TS", "SP", "RL", "NC"):
        for row in rows:
            if str(row.get("Level")) == "1" and row.get("DisciplineId") == discipline:
                selected.append(row)
                break
    return selected


def race_kind(row: dict[str, Any]) -> str:
    category = str(row.get("catId", row.get("CatId", ""))).upper()
    discipline = str(row.get("DisciplineId", "")).upper()
    if category.startswith("MX") or discipline in ("SR", "MR"):
        return "mixed"
    if discipline == "RL":
        return "relay"
    if category in ("SM", "SW") and discipline:
        return "individual"
    return "unknown"


def serialized_size(rows: list[dict[str, Any]], *, standings: bool = False) -> int:
    names = (("Rank", "Name", "ShortName", "Nat", "Score", "Diff") if standings else
             ("Rank", "Name", "ShortName", "Nat", "TotalTime", "Behind", "Shootings"))
    attributes = {"standings" if standings else "results": [
        sample(row, names)
        for row in rows[:15]
    ]}
    return len(json.dumps(attributes, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def record(report: dict[str, Any], label: str, data: Any,
           params: dict[str, str] | None = None) -> None:
    report["responses"].append({
        "endpoint": label, "parameters": params or {}, "schema": schema(data),
    })


def investigate(client: Client, report: dict[str, Any]) -> None:
    client.discover_key()
    report["authentication"] = "Schlüssel im Frontend gefunden; API-Zugriff wird geprüft."
    seasons = client.api("Seasons")
    record(report, "Seasons", seasons)
    ids = season_ids(seasons)
    if not ids:
        raise ProbeError("Keine auswertbaren Saison-IDs in Seasons gefunden.")
    current = current_season(datetime.now(timezone.utc))
    previous = previous_seasons(ids, current)
    if not previous:
        raise ProbeError("Keine abgeschlossene Saison in Seasons gefunden.")
    selected = [current, previous[0]] if current in ids else [previous[0]]
    report["seasons"] = {
        "available": ids, "calculated_current": current, "selected": selected,
    }
    if current not in ids:
        report["open"].append("Berechnete aktuelle Saison fehlt in der Saisonliste.")

    all_races: list[dict[str, Any]] = []
    races_by_season: dict[str, list[dict[str, Any]]] = {}
    cups_by_season: dict[str, list[dict[str, Any]]] = {}
    now = datetime.now(timezone.utc)
    for season in selected:
        params = {"SeasonId": season, "Level": "1"}
        events = client.api("Events", **params)
        record(report, "Events", events, params)
        event_rows = objects(events)
        if not event_rows:
            report["open"].append(f"Keine Level-1-Veranstaltungen für {season} beobachtet.")
        if season == selected[0]:
            unfiltered = client.api("Events", SeasonId=season)
            record(report, "Events", unfiltered, {"SeasonId": season})
            all_ids = {str(row.get("EventId")) for row in objects(unfiltered) if row.get("EventId")}
            filtered_ids = {str(row.get("EventId")) for row in event_rows if row.get("EventId")}
            report["level_comparison"] = {
                "season": season, "unfiltered": len(all_ids), "level_1": len(filtered_ids),
                "outside_level_1": len(all_ids - filtered_ids),
                "filtered_not_in_unfiltered": len(filtered_ids - all_ids),
                "note": "Zahlen allein belegen nicht, welche Wettbewerbe zum Weltcup gehören.",
            }
        cups = client.api("Cups", SeasonId=season)
        record(report, "Cups", cups, {"SeasonId": season})
        cup_rows = objects(cups)
        cups_by_season[season] = cup_rows
        report.setdefault("cup_metadata", {})[season] = [
            sample(row, ("CupId", "Name", "Description", "ShortDescription", "CatId",
                         "catId", "DisciplineId", "CupType", "Level"))
            for row in cup_rows
        ]
        event_rows.sort(key=lambda row: event_distance(row, now))
        races_by_season[season] = []
        for event in event_rows[:3]:
            event_id = event.get("EventId")
            if not isinstance(event_id, str) or not event_id:
                continue
            competitions = client.api("Competitions", EventId=event_id)
            record(report, "Competitions", competitions, {"EventId": event_id})
            for row in objects(competitions):
                all_races.append(row)
                races_by_season[season].append(row)
        report.setdefault("event_metadata", {})[season] = [
            sample(row, ("EventId", "Organizer", "Nat", "StartDate", "EndDate",
                         "Description", "Level", "EventType"))
            for row in event_rows
        ]

    report["race_sample"] = [
        sample(row, ("RaceId", "catId", "CatId", "DisciplineId", "StartTime",
                     "StatusId", "StatusText"))
        for row in all_races
    ]
    report["race_kinds"] = dict(Counter(race_kind(row) for row in all_races))
    for season, races in races_by_season.items():
        report.setdefault("results", {})[season] = {}
        for kind in ("individual", "relay", "mixed"):
            candidates = [
                row for row in races
                if race_kind(row) == kind and row.get("RaceId")
                and str(row.get("StatusText", "")).lower() == "final"
            ]
            if not candidates:
                report["open"].append(f"Kein bestätigtes {kind}-Ergebnis für {season} in der Stichprobe.")
                continue
            candidates.sort(key=lambda row: str(row.get("StartTime", "")), reverse=True)
            race_id = str(candidates[0]["RaceId"])
            result = client.api("Results", RaceId=race_id)
            record(report, "Results", result, {"RaceId": race_id})
            result_rows = objects(result, "Results")
            report["results"][season][kind] = {
                "race_id": race_id, "rows": len(result_rows),
                "is_team_values": dict(Counter(str(row.get("IsTeam")) for row in result_rows)),
                "compact_first_15_utf8_bytes": serialized_size(result_rows),
                "status": sample(result, ("IsResult", "IsStartList")) if isinstance(result, dict) else {},
            }
            if not result_rows:
                report["open"].append(f"Keine Ergebniszeilen für {kind} ({race_id}) beobachtet.")

    for season, cups in cups_by_season.items():
        selected_cups = select_cups(cups)
        if len(selected_cups) < 4:
            report["open"].append(f"Nicht alle vier Wertungstypen für {season} gefunden.")
        for cup in selected_cups:
            cup_id = cup.get("CupId")
            if not isinstance(cup_id, str) or not cup_id:
                report["open"].append(f"Ausgewählte Wertung ohne CupId in {season}.")
                continue
            standings = client.api("CupResults", CupId=cup_id)
            record(report, "CupResults", standings, {"CupId": cup_id})
            rows = objects(standings, "Rows")
            report.setdefault("standings", []).append({
                "season": season, "cup_id": cup_id,
                "discipline": cup.get("DisciplineId"), "rows": len(rows),
                "compact_first_15_utf8_bytes": serialized_size(rows, standings=True),
            })
    report["open"].append(
        "Wertungstypen, Rennstatus, historische Formate und Vollständigkeit "
        "müssen anhand der Stichprobe noch fachlich geprüft werden."
    )
    report["authentication"] = "Schlüssel im Frontend gefunden; API-Zugriff erfolgreich."


def main() -> int:
    client = Client()
    report: dict[str, Any] = {
        "started_utc": datetime.now(timezone.utc).isoformat(),
        "status": "incomplete", "responses": [], "open": [],
    }
    code = 0
    try:
        investigate(client, report)
        report["status"] = "sample_complete_with_open_questions"
    except ProbeError as exc:
        report["error"] = str(exc)
        code = 1
    report["request_count"] = client.count
    report["requests"] = client.requests
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return code


if __name__ == "__main__":
    sys.exit(main())
