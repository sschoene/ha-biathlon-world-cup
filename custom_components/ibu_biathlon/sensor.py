"""Sensors for IBU Biathlon schedules, results, and standings."""

from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .coordinator import (
    MAX_FAVORITE_RESULTS,
    TABLE_PAGE_SIZE,
    BiathlonDataUpdateCoordinator,
)
from .models import Cup, Race, RaceResult, RaceResults, Standing

_LOGGER = logging.getLogger(__name__)
MAX_SENSOR_ATTRIBUTE_BYTES = 16_384
_DISCIPLINES = {
    "SP": "Sprint",
    "PU": "Pursuit",
    "IN": "Individual",
    "MS": "Mass start",
    "RL": "Relay",
    "SR": "Single mixed relay",
}
_CATEGORIES = {"SM": "Men", "SW": "Women", "MX": "Mixed"}
_CANCELLED_STATUSES = {"cancelled", "canceled"}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up IBU Biathlon sensors."""
    coordinator: BiathlonDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        [
            NextRaceSensor(coordinator, entry),
            ScheduleSensor(coordinator, entry),
            LastResultSensor(coordinator, entry, "SM", "last_result_men"),
            LastResultSensor(coordinator, entry, "SW", "last_result_women"),
            SelectedEventScheduleSensor(coordinator, entry),
            SelectedRaceResultsSensor(coordinator, entry),
            SelectedStandingsSensor(coordinator, entry),
        ]
    )


class BiathlonSensor(CoordinatorEntity[BiathlonDataUpdateCoordinator], SensorEntity):
    """Common behavior for coordinator-backed biathlon sensors."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: BiathlonDataUpdateCoordinator,
        entry: ConfigEntry,
        key: str,
    ) -> None:
        """Initialize the entity."""
        super().__init__(coordinator)
        self.entity_id = f"sensor.{DOMAIN}_{key}"
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_translation_key = key


class NextRaceSensor(BiathlonSensor):
    """Expose the next scheduled race."""

    def __init__(
        self, coordinator: BiathlonDataUpdateCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator, entry, "next_race")

    @property
    def _next_race(self) -> Race | None:
        return _next_race(self.coordinator.data.current_season.races)

    @property
    def native_value(self) -> str | None:
        race = self._next_race
        if race is None:
            return None
        return _race_title(race)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        race = self._next_race
        if race is None:
            return {"available": False}
        now = dt_util.utcnow()
        start = race.start_time
        countdown = (
            max(0, round((start - now).total_seconds() / 3600, 1))
            if start
            else None
        )
        return {
            "start_time": _local_iso(start),
            "location": race.location,
            "country": race.country,
            "discipline": _DISCIPLINES.get(race.discipline_id, race.discipline_id),
            "category": _CATEGORIES.get(race.category_id, race.category_id),
            "countdown_hours": countdown,
            "status": race.status,
        }


class ScheduleSensor(BiathlonSensor):
    """Expose a bounded current-season schedule and recent podiums."""

    def __init__(
        self, coordinator: BiathlonDataUpdateCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator, entry, "schedule_current")

    @property
    def native_value(self) -> str:
        races = self.coordinator.data.current_season.races
        completed_count = sum(race.is_final for race in races)
        return f"{completed_count} / {len(races)}"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        races = self.coordinator.data.current_season.races
        now = dt_util.utcnow()
        upcoming = [
            race for race in races
            if race.start_time is not None
            and race.start_time >= now
            and not _is_cancelled(race)
        ]
        upcoming.sort(key=lambda race: race.start_time)
        recent = self.coordinator.data.recent_results[:10]
        attributes: dict[str, Any] = {
            "season": self.coordinator.data.current_season_id,
            "total_races": len(races),
            "completed_races_count": sum(race.is_final for race in races),
            "upcoming_races": [_race_summary(race) for race in upcoming[:10]],
            "completed_races": [
                _completed_race_summary(result) for result in recent
            ],
            "upcoming_races_truncated": len(upcoming) > 10,
            "completed_races_truncated": (
                sum(race.is_final for race in races) > len(recent)
            ),
        }
        return _fit_list_attributes(
            attributes, ("completed_races", "upcoming_races")
        )


class LastResultSensor(BiathlonSensor):
    """Expose the latest final individual or relay result for one category."""

    def __init__(
        self,
        coordinator: BiathlonDataUpdateCoordinator,
        entry: ConfigEntry,
        category_id: str,
        key: str,
    ) -> None:
        self._category_id = category_id
        super().__init__(coordinator, entry, key)

    @property
    def _race_results(self) -> RaceResults | None:
        return next(
            (
                item
                for item in self.coordinator.data.recent_results
                if item.race.category_id == self._category_id
            ),
            None,
        )

    @property
    def native_value(self) -> str | None:
        race_results = self._race_results
        if race_results is None:
            return None
        winner = next(
            (row for row in race_results.rows if row.rank == "1"),
            None,
        )
        return _person_label(winner) if winner else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        race_results = self._race_results
        if race_results is None:
            return {"available": False}
        race = race_results.race
        results = _sort_results(race_results.rows)
        top = results[: self.coordinator.top_results_limit]
        top_keys = {(row.name, row.country) for row in top}
        favorites = [
            row for row in results
            if row.country in self.coordinator.favorite_nations
            and (row.name, row.country) not in top_keys
        ]
        attributes: dict[str, Any] = {
            "season": race.season_id,
            "race_id": race.race_id,
            "race_name": _race_title(race),
            "location": race.location,
            "country": race.country,
            "date": _local_iso(race.start_time),
            "discipline": _DISCIPLINES.get(race.discipline_id, race.discipline_id),
            "category": _CATEGORIES.get(race.category_id, race.category_id),
            "total_results": len(results),
            "results": [_result_dict(row) for row in top],
            "favorites": [
                _result_dict(row) for row in favorites[:MAX_FAVORITE_RESULTS]
            ],
            "results_truncated": len(results) > len(top),
            "favorites_truncated": len(favorites) > MAX_FAVORITE_RESULTS,
        }
        return _fit_list_attributes(attributes, ("favorites", "results"))


class SelectedEventScheduleSensor(BiathlonSensor):
    """Expose races for the selected event."""

    def __init__(
        self, coordinator: BiathlonDataUpdateCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator, entry, "selected_event_schedule")

    @property
    def _event_races(self) -> tuple[Race, ...]:
        event_id = self.coordinator.selected_event_id
        if event_id is None:
            return ()
        return tuple(
            race
            for race in self.coordinator.selected_season_data.races
            if race.event_id == event_id
        )

    @property
    def native_value(self) -> int:
        return len(self._event_races)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        attributes = {
            "season": self.coordinator.selected_season_id,
            "event_id": self.coordinator.selected_event_id,
            "races": [_race_summary(race) for race in self._event_races],
        }
        return _fit_list_attributes(attributes, ("races",))


class SelectedRaceResultsSensor(BiathlonSensor):
    """Expose one page of the selected race result table."""

    def __init__(
        self, coordinator: BiathlonDataUpdateCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator, entry, "selected_race_results")

    @property
    def _selected_race(self) -> Race | None:
        race_id = self.coordinator.selected_race_id
        if race_id is None:
            return None
        return next(
            (
                race
                for race in self.coordinator.selected_season_data.races
                if race.race_id == race_id
            ),
            None,
        )

    @property
    def native_value(self) -> str | None:
        race = self._selected_race
        if race is None:
            return None
        return (
            f"Page {self.coordinator.selected_results_page}/"
            f"{self.coordinator.results_page_count}"
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        race = self._selected_race
        rows = _sort_results(self.coordinator.selected_race_results)
        page = self.coordinator.selected_results_page
        offset = (page - 1) * TABLE_PAGE_SIZE
        attributes: dict[str, Any] = {
            "season": self.coordinator.selected_season_id,
            "race_id": race.race_id if race else None,
            "race_name": _race_title(race) if race else None,
            "page": page,
            "pages": self.coordinator.results_page_count,
            "total_results": len(rows),
            "results": [
                _result_dict(row)
                for row in rows[offset : offset + TABLE_PAGE_SIZE]
            ],
        }
        return _fit_list_attributes(attributes, ("results",))


class SelectedStandingsSensor(BiathlonSensor):
    """Expose one page of the selected standings table."""

    def __init__(
        self, coordinator: BiathlonDataUpdateCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator, entry, "selected_standings")

    @property
    def _selected_cup(self) -> Cup | None:
        cup_id = self.coordinator.selected_cup_id
        if cup_id is None:
            return None
        return next(
            (
                cup
                for cup in self.coordinator.selected_season_data.cups
                if cup.cup_id == cup_id
            ),
            None,
        )

    @property
    def native_value(self) -> str | None:
        if self._selected_cup is None:
            return None
        return (
            f"Page {self.coordinator.selected_standings_page}/"
            f"{self.coordinator.standings_page_count}"
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        cup = self._selected_cup
        rows = self.coordinator.selected_cup_standings
        page = self.coordinator.selected_standings_page
        offset = (page - 1) * TABLE_PAGE_SIZE
        attributes: dict[str, Any] = {
            "season": self.coordinator.selected_season_id,
            "cup_id": cup.cup_id if cup else None,
            "cup_name": cup.name if cup else None,
            "category": cup.category_id if cup else None,
            "discipline": cup.discipline_id if cup else None,
            "page": page,
            "pages": self.coordinator.standings_page_count,
            "total_rows": len(rows),
            "standings": [
                _standing_dict(row)
                for row in rows[offset : offset + TABLE_PAGE_SIZE]
            ],
        }
        return _fit_list_attributes(attributes, ("standings",))


def _next_race(races: tuple[Race, ...]) -> Race | None:
    now = dt_util.utcnow()
    upcoming = [
        race
        for race in races
        if race.start_time is not None
        and race.start_time >= now
        and not _is_cancelled(race)
    ]
    return min(upcoming, key=lambda race: race.start_time) if upcoming else None


def _is_cancelled(race: Race) -> bool:
    return race.status.casefold() in _CANCELLED_STATUSES


def _race_title(race: Race) -> str:
    discipline = _DISCIPLINES.get(race.discipline_id, race.discipline_id)
    category = _CATEGORIES.get(race.category_id, race.category_id)
    return " - ".join(part for part in (race.location, discipline, category) if part)


def _race_summary(race: Race) -> dict[str, Any]:
    return {
        "race_id": race.race_id,
        "start_time": _local_iso(race.start_time),
        "location": race.location,
        "country": race.country,
        "discipline": _DISCIPLINES.get(race.discipline_id, race.discipline_id),
        "category": _CATEGORIES.get(race.category_id, race.category_id),
        "status": race.status,
    }


def _completed_race_summary(race_results: RaceResults) -> dict[str, Any]:
    race = race_results.race
    team_race = race.discipline_id in {"RL", "SR"}
    podium = [
        row
        for row in _sort_results(race_results.rows)
        if row.rank in {"1", "2", "3"}
        and (row.is_team is True if team_race else row.is_team is not True)
    ]
    return {
        **_race_summary(race),
        "podium": [_result_dict(row) for row in podium],
    }


def _sort_results(rows: tuple[RaceResult, ...]) -> list[RaceResult]:
    def rank_key(row: RaceResult) -> tuple[bool, int]:
        try:
            return (False, int(row.rank)) if row.rank is not None else (True, 0)
        except ValueError:
            return (True, 0)

    return sorted(rows, key=rank_key)


def _person_label(row: RaceResult) -> str:
    return f"{row.name} ({row.country})" if row.country else row.name


def _result_dict(row: RaceResult) -> dict[str, Any]:
    return {
        "rank": row.rank,
        "name": row.name,
        "nat": row.country,
        "time": row.total_time,
        "behind": row.behind,
        "shootings": row.shootings,
        "shooting_total": row.shooting_total,
        "is_team": row.is_team,
        "leg": row.leg,
    }


def _standing_dict(row: Standing) -> dict[str, Any]:
    return {
        "rank": row.rank,
        "name": row.name,
        "nat": row.country,
        "score": row.score,
        "diff": row.difference,
    }


def _local_iso(value: datetime | None) -> str | None:
    return dt_util.as_local(value).isoformat() if value is not None else None


def _fit_list_attributes(
    attributes: dict[str, Any], list_keys: tuple[str, ...]
) -> dict[str, Any]:
    """Trim list tails if the serialized sensor attributes exceed recorder limits."""
    truncated = False
    while len(
        json.dumps(
            attributes, ensure_ascii=False, separators=(",", ":")
        ).encode("utf-8")
    ) > MAX_SENSOR_ATTRIBUTE_BYTES:
        for key in list_keys:
            values = attributes.get(key)
            if values:
                values.pop()
                attributes[f"{key}_truncated"] = True
                truncated = True
                break
        else:
            _LOGGER.error("Biathlon sensor attributes exceed the recorder size limit")
            raise HomeAssistantError(
                "Biathlon sensor attributes exceed the Home Assistant recorder limit."
            )
    if truncated:
        attributes["attribute_data_truncated"] = True
    return attributes
