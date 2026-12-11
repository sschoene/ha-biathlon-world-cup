"""Load normalized season metadata from the IBU API."""

from __future__ import annotations

from datetime import datetime, timezone

from .api import IbuBiathlonApiClient
from .models import (
    Cup,
    Event,
    Race,
    SeasonData,
    cup_from_api,
    event_from_api,
    race_from_api,
)


async def async_load_season(
    client: IbuBiathlonApiClient, season_id: str
) -> SeasonData:
    """Fetch one season's event schedule and cup descriptors."""
    event_rows = await client.async_get_events(season_id)
    events = tuple(event_from_api(row, season_id) for row in event_rows)
    races: list[Race] = []
    for event in events:
        competitions = await client.async_get_competitions(event.event_id)
        races.extend(race_from_api(row, event) for row in competitions)
    cups: tuple[Cup, ...] = tuple(
        cup_from_api(row, season_id)
        for row in await client.async_get_cups(season_id)
    )
    return SeasonData(
        season_id=season_id,
        events=tuple(sorted(events, key=_event_sort_key)),
        races=tuple(sorted(races, key=_race_sort_key)),
        cups=cups,
    )


def _event_sort_key(event: Event) -> tuple[bool, datetime]:
    return (
        event.start_date is None,
        event.start_date or datetime.max.replace(tzinfo=timezone.utc),
    )


def _race_sort_key(race: Race) -> tuple[bool, datetime]:
    return (
        race.start_time is None,
        race.start_time or datetime.max.replace(tzinfo=timezone.utc),
    )

