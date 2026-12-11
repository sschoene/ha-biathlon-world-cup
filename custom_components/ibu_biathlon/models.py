"""Normalized, compact data models for the IBU API."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import re
from typing import Any


_SEASON_PATTERN = re.compile(r"^\d{4}$")


class IbuDataFormatError(ValueError):
    """The IBU API returned data that cannot be normalized safely."""


@dataclass(frozen=True)
class Season:
    """Season metadata used by selectors and coordinators."""

    season_id: str
    name: str
    is_current: bool
    has_current_results: bool
    has_current_schedule: bool
    sort_order: int


@dataclass(frozen=True)
class Event:
    """A World Cup event."""

    event_id: str
    season_id: str
    organizer: str
    country: str
    start_date: datetime | None
    end_date: datetime | None
    description: str


@dataclass(frozen=True)
class Race:
    """A scheduled or completed competition."""

    race_id: str
    event_id: str
    season_id: str
    organizer: str
    country: str
    location: str
    start_time: datetime | None
    category_id: str
    discipline_id: str
    status_id: int | None
    status: str
    description: str

    @property
    def is_final(self) -> bool:
        """Whether the API marks the race as final."""
        return self.status.casefold() == "final"


@dataclass(frozen=True)
class Cup:
    """A season standings table descriptor."""

    cup_id: str
    season_id: str
    name: str
    short_name: str
    category_id: str
    discipline_id: str
    level: int | None


@dataclass(frozen=True)
class RaceResult:
    """A compact individual or team row from a race result."""

    rank: str | None
    name: str
    short_name: str
    country: str
    total_time: str | None
    behind: str | None
    shootings: str | None
    shooting_total: str | None
    is_team: bool | None
    leg: int | None


@dataclass(frozen=True)
class RaceResults:
    """Compact results associated with a completed race."""

    race: Race
    rows: tuple[RaceResult, ...]


@dataclass(frozen=True)
class Standing:
    """A compact row from a CupResults table."""

    rank: str | None
    name: str
    short_name: str
    country: str
    score: str | None
    difference: str | None


@dataclass(frozen=True)
class SeasonData:
    """Normalized schedule and cup descriptors for one season."""

    season_id: str
    events: tuple[Event, ...]
    races: tuple[Race, ...]
    cups: tuple[Cup, ...]


@dataclass(frozen=True)
class IbuData:
    """Latest current-season data and available season metadata."""

    seasons: tuple[Season, ...]
    current_season_id: str
    current_season: SeasonData
    recent_results: tuple[RaceResults, ...]


def _required_text(data: dict[str, Any], key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value:
        raise IbuDataFormatError(f"IBU response is missing required field {key}.")
    return value


def _optional_text(data: dict[str, Any], key: str) -> str:
    value = data.get(key)
    if value is None:
        return ""
    if not isinstance(value, str):
        raise IbuDataFormatError(f"IBU response field {key} is not text.")
    return value


def _optional_number(data: dict[str, Any], key: str) -> int | None:
    value = data.get(key)
    if value is None:
        return None
    if isinstance(value, bool):
        raise IbuDataFormatError(f"IBU response field {key} is not an integer.")
    try:
        return int(value)
    except (TypeError, ValueError) as err:
        raise IbuDataFormatError(f"IBU response field {key} is not an integer.") from err


def _optional_boolean(data: dict[str, Any], key: str) -> bool:
    value = data.get(key)
    if value is None:
        return False
    if not isinstance(value, bool):
        raise IbuDataFormatError(f"IBU response field {key} is not a boolean.")
    return value


def _optional_value(data: dict[str, Any], key: str) -> str | None:
    value = data.get(key)
    if value is None:
        return None
    if isinstance(value, (str, int, float)):
        return str(value)
    raise IbuDataFormatError(f"IBU response field {key} has an unexpected type.")


def parse_utc_datetime(value: Any, *, field: str) -> datetime | None:
    """Parse an ISO timestamp into an aware UTC datetime."""
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise IbuDataFormatError(f"IBU response field {field} is not a timestamp.")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as err:
        raise IbuDataFormatError(
            f"IBU response field {field} is not a valid ISO timestamp."
        ) from err
    if parsed.tzinfo is None:
        raise IbuDataFormatError(f"IBU response field {field} has no timezone.")
    return parsed.astimezone(timezone.utc)


def season_from_api(data: dict[str, Any]) -> Season:
    """Normalize one season response row."""
    season_id = _required_text(data, "SeasonId")
    if (
        not _SEASON_PATTERN.fullmatch(season_id)
        or (int(season_id[:2]) + 1) % 100 != int(season_id[2:])
    ):
        raise IbuDataFormatError(f"IBU season ID {season_id!r} is invalid.")
    return Season(
        season_id=season_id,
        name=_optional_text(data, "Description") or season_id,
        is_current=_optional_boolean(data, "IsCurrent"),
        has_current_results=_optional_boolean(data, "IsCurrentResults"),
        has_current_schedule=_optional_boolean(data, "IsCurrentScheduled"),
        sort_order=_optional_number(data, "SortOrder") or 0,
    )


def current_season_id(now: datetime) -> str:
    """Return the season ID using the IBU October season boundary."""
    if now.tzinfo is None:
        raise ValueError("Current time must include a timezone.")
    year = now.astimezone(timezone.utc).year
    start_year = year if now.astimezone(timezone.utc).month >= 10 else year - 1
    return f"{start_year % 100:02d}{(start_year + 1) % 100:02d}"


def select_current_season(seasons: tuple[Season, ...], now: datetime) -> Season:
    """Select the IBU-marked current season, falling back to the date rule."""
    flagged = [season for season in seasons if season.is_current]
    if len(flagged) > 1:
        raise IbuDataFormatError("IBU marked more than one season as current.")
    if flagged:
        return flagged[0]
    calculated_id = current_season_id(now)
    for season in seasons:
        if season.season_id == calculated_id:
            return season
    raise IbuDataFormatError(
        f"Current season {calculated_id} is missing from the IBU season list."
    )


def is_historical_season(candidate: Season, current: Season) -> bool:
    """Return whether the API's season ordering places a season before current."""
    if candidate.season_id == current.season_id:
        return False
    if candidate.sort_order and current.sort_order:
        return candidate.sort_order < current.sort_order
    difference = (int(current.season_id[:2]) - int(candidate.season_id[:2])) % 100
    return 0 < difference < 50


def event_from_api(data: dict[str, Any], season_id: str) -> Event:
    """Normalize one event response row."""
    return Event(
        event_id=_required_text(data, "EventId"),
        season_id=season_id,
        organizer=_optional_text(data, "Organizer"),
        country=_optional_text(data, "Nat"),
        start_date=parse_utc_datetime(data.get("StartDate"), field="StartDate"),
        end_date=parse_utc_datetime(data.get("EndDate"), field="EndDate"),
        description=_optional_text(data, "Description"),
    )


def race_from_api(data: dict[str, Any], event: Event) -> Race:
    """Normalize one competition and its parent event."""
    return Race(
        race_id=_required_text(data, "RaceId"),
        event_id=event.event_id,
        season_id=event.season_id,
        organizer=event.organizer,
        country=event.country,
        location=_optional_text(data, "Location") or event.organizer,
        start_time=parse_utc_datetime(data.get("StartTime"), field="StartTime"),
        category_id=_optional_text(data, "catId"),
        discipline_id=_optional_text(data, "DisciplineId"),
        status_id=_optional_number(data, "StatusId"),
        status=_optional_text(data, "StatusText"),
        description=_optional_text(data, "Description")
        or _optional_text(data, "ShortDescription"),
    )


def cup_from_api(data: dict[str, Any], season_id: str) -> Cup:
    """Normalize one cup descriptor."""
    return Cup(
        cup_id=_required_text(data, "CupId"),
        season_id=season_id,
        name=_optional_text(data, "Description"),
        short_name=_optional_text(data, "ShortDescription"),
        category_id=_optional_text(data, "CatId"),
        discipline_id=_optional_text(data, "DisciplineId"),
        level=_optional_number(data, "Level"),
    )


def race_result_from_api(data: dict[str, Any]) -> RaceResult:
    """Normalize one race result row."""
    leg = _optional_number(data, "Leg")
    is_team = data.get("IsTeam")
    if is_team is not None and not isinstance(is_team, bool):
        raise IbuDataFormatError("IBU response field IsTeam is not a boolean.")
    return RaceResult(
        rank=_optional_value(data, "Rank"),
        name=_optional_text(data, "Name"),
        short_name=_optional_text(data, "ShortName"),
        country=_optional_text(data, "Nat"),
        total_time=_optional_value(data, "TotalTime"),
        behind=_optional_value(data, "Behind"),
        shootings=_optional_value(data, "Shootings"),
        shooting_total=_optional_value(data, "ShootingTotal"),
        is_team=is_team,
        leg=leg,
    )


def standing_from_api(data: dict[str, Any]) -> Standing:
    """Normalize one standings row."""
    return Standing(
        rank=_optional_value(data, "Rank"),
        name=_optional_text(data, "Name"),
        short_name=_optional_text(data, "ShortName"),
        country=_optional_text(data, "Nat"),
        score=_optional_value(data, "Score"),
        difference=_optional_value(data, "Diff"),
    )


def update_interval_for_season(
    season: SeasonData, now: datetime
) -> timedelta:
    """Poll hourly near the season schedule, otherwise every six hours."""
    if now.tzinfo is None:
        raise ValueError("Current time must include a timezone.")
    dated_events = [
        event for event in season.events
        if event.start_date is not None or event.end_date is not None
    ]
    if dated_events:
        starts = [
            event.start_date for event in dated_events if event.start_date is not None
        ]
        ends = [
            event.end_date for event in dated_events if event.end_date is not None
        ]
        first_event = min(starts) if starts else min(ends)
        last_event = max(ends) if ends else max(starts)
        now_utc = now.astimezone(timezone.utc)
        if (
            first_event - timedelta(days=45)
            <= now_utc
            <= last_event + timedelta(days=30)
        ):
            return timedelta(hours=1)
        return timedelta(hours=6)

    month = now.astimezone(timezone.utc).month
    return timedelta(hours=1 if month >= 10 or month <= 3 else 6)

