"""Coordinate current and lazily loaded historical IBU data."""

from __future__ import annotations

import asyncio
from collections import OrderedDict
from datetime import datetime, timedelta, timezone
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import IbuApiError, IbuBiathlonApiClient
from .const import CONF_FAVORITE_NATIONS, CONF_TOP_RESULTS, DOMAIN
from .data import async_load_season
from .models import (
    Cup,
    IbuData,
    IbuDataFormatError,
    Race,
    RaceResult,
    RaceResults,
    Season,
    SeasonData,
    Standing,
    is_historical_season,
    race_result_from_api,
    season_from_api,
    select_current_season,
    standing_from_api,
    update_interval_for_season,
)

_LOGGER = logging.getLogger(__name__)
_UPDATE_INTERVAL_ACTIVE = timedelta(hours=1)
_MAX_CACHED_HISTORICAL_SEASONS = 3
TABLE_PAGE_SIZE = 15
DEFAULT_TOP_RESULTS = 15
MAX_TOP_RESULTS = 25
MAX_FAVORITE_RESULTS = 25


class BiathlonDataUpdateCoordinator(DataUpdateCoordinator[IbuData]):
    """Fetch the current schedule and cache historical data on demand."""

    def __init__(
        self,
        hass: HomeAssistant,
        client: IbuBiathlonApiClient,
        config_entry: ConfigEntry,
    ) -> None:
        """Initialize the coordinator."""
        self.client = client
        self._historical_seasons: OrderedDict[str, SeasonData] = OrderedDict()
        self._race_results: dict[tuple[str, str], tuple[RaceResult, ...]] = {}
        self._cup_results: dict[tuple[str, str], tuple[Standing, ...]] = {}
        self._history_lock = asyncio.Lock()
        self._selected_season_id: str | None = None
        self._selected_event_id: str | None = None
        self._selected_race_id: str | None = None
        self._selected_cup_id: str | None = None
        self._selected_results_page = 1
        self._selected_standings_page = 1
        super().__init__(
            hass,
            _LOGGER,
            config_entry=config_entry,
            name=DOMAIN,
            update_interval=_UPDATE_INTERVAL_ACTIVE,
            always_update=False,
        )

    async def _async_update_data(self) -> IbuData:
        """Refresh available seasons and the current season's schedule."""
        now = datetime.now(timezone.utc)
        try:
            season_rows = await self.client.async_get_seasons()
            seasons = tuple(season_from_api(row) for row in season_rows)
            current = select_current_season(seasons, now)
            current_data = await async_load_season(self.client, current.season_id)

            final_races = sorted(
                (race for race in current_data.races if race.is_final),
                key=_race_sort_key,
                reverse=True,
            )
            selected_races = final_races[:10]
            for category in ("SM", "SW"):
                latest_category_race = next(
                    (race for race in final_races if race.category_id == category),
                    None,
                )
                if (
                    latest_category_race is not None
                    and latest_category_race not in selected_races
                ):
                    selected_races.append(latest_category_race)
            selected_races.sort(key=_race_sort_key, reverse=True)
        except (IbuApiError, IbuDataFormatError) as err:
            raise UpdateFailed(f"Unable to update IBU Biathlon data: {err}") from err

        async with self._history_lock:
            current_final_ids = {race.race_id for race in final_races}
            self._race_results = {
                key: value
                for key, value in self._race_results.items()
                if key[0] != current.season_id or key[1] in current_final_ids
            }
            self._cup_results = {
                key: value
                for key, value in self._cup_results.items()
                if key[0] != current.season_id
            }
            recent_results: list[RaceResults] = []
            try:
                for race in selected_races:
                    key = (current.season_id, race.race_id)
                    rows = self._race_results.get(key)
                    if rows is None:
                        response = await self.client.async_get_results(race.race_id)
                        result_rows = response.get("Results")
                        if not isinstance(result_rows, list) or any(
                            not isinstance(row, dict) for row in result_rows
                        ):
                            raise IbuDataFormatError(
                                f"IBU results for race {race.race_id} have an invalid Results list."
                            )
                        rows = tuple(
                            race_result_from_api(row) for row in result_rows
                        )
                        self._race_results[key] = rows
                    recent_results.append(RaceResults(race=race, rows=rows))

                if (
                    self._selected_season_id == current.season_id
                    and self._selected_cup_id
                    and any(
                        cup.cup_id == self._selected_cup_id
                        for cup in current_data.cups
                    )
                ):
                    response = await self.client.async_get_cup_results(
                        self._selected_cup_id
                    )
                    rows = response.get("Rows")
                    if not isinstance(rows, list) or any(
                        not isinstance(row, dict) for row in rows
                    ):
                        raise IbuDataFormatError(
                            f"IBU standings for cup {self._selected_cup_id} have an invalid Rows list."
                        )
                    self._cup_results[
                        (current.season_id, self._selected_cup_id)
                    ] = tuple(standing_from_api(row) for row in rows)
            except (IbuApiError, IbuDataFormatError) as err:
                raise UpdateFailed(
                    f"Unable to update IBU result data: {err}"
                ) from err
        self.update_interval = update_interval_for_season(current_data, now)
        return IbuData(
            seasons=seasons,
            current_season_id=current.season_id,
            current_season=current_data,
            recent_results=tuple(recent_results),
        )

    @property
    def selected_season_id(self) -> str:
        """Return the selected season, defaulting to the current season."""
        return self._selected_season_id or self.data.current_season_id

    @property
    def selected_event_id(self) -> str | None:
        """Return the selected event."""
        return self._selected_event_id

    @property
    def selected_race_id(self) -> str | None:
        """Return the selected race."""
        return self._selected_race_id

    @property
    def selected_cup_id(self) -> str | None:
        """Return the selected cup."""
        return self._selected_cup_id

    @property
    def selected_results_page(self) -> int:
        """Return the one-based selected results page."""
        return self._selected_results_page

    @property
    def selected_standings_page(self) -> int:
        """Return the one-based selected standings page."""
        return self._selected_standings_page

    @property
    def selected_season_data(self) -> SeasonData:
        """Return metadata for the selected season if it is loaded."""
        if self.selected_season_id == self.data.current_season_id:
            return self.data.current_season
        return self._historical_seasons[self.selected_season_id]

    @property
    def selected_race_results(self) -> tuple[RaceResult, ...]:
        """Return selected race rows from the result cache."""
        if self._selected_race_id is None:
            return ()
        return self._race_results.get(
            (self.selected_season_id, self._selected_race_id), ()
        )

    @property
    def selected_cup_standings(self) -> tuple[Standing, ...]:
        """Return selected standings rows from the result cache."""
        if self._selected_cup_id is None:
            return ()
        return self._cup_results.get(
            (self.selected_season_id, self._selected_cup_id), ()
        )

    @property
    def results_page_count(self) -> int:
        """Return available result pages for the selected race."""
        return max(
            1,
            (len(self.selected_race_results) + TABLE_PAGE_SIZE - 1) // TABLE_PAGE_SIZE,
        )

    @property
    def standings_page_count(self) -> int:
        """Return available standings pages for the selected cup."""
        return max(
            1,
            (len(self.selected_cup_standings) + TABLE_PAGE_SIZE - 1)
            // TABLE_PAGE_SIZE,
        )

    @property
    def favorite_nations(self) -> frozenset[str]:
        """Return normalized favorite nation codes from integration options."""
        return frozenset(
            nation.strip().upper()
            for nation in self.config_entry.options.get(
                CONF_FAVORITE_NATIONS, ""
            ).split(",")
            if nation.strip()
        )

    @property
    def top_results_limit(self) -> int:
        """Return the configured number of top result rows."""
        value = self.config_entry.options.get(
            CONF_TOP_RESULTS, DEFAULT_TOP_RESULTS
        )
        return (
            value
            if isinstance(value, int)
            and not isinstance(value, bool)
            and 1 <= value <= MAX_TOP_RESULTS
            else DEFAULT_TOP_RESULTS
        )

    @property
    def available_seasons(self) -> tuple[Season, ...]:
        """Return the current and historical seasons, excluding future seasons."""
        current = next(
            season
            for season in self.data.seasons
            if season.season_id == self.data.current_season_id
        )
        previous = [
            season
            for season in self.data.seasons
            if is_historical_season(season, current)
        ]
        return (current, *sorted(previous, key=lambda season: season.sort_order, reverse=True))

    async def async_initialize_selection(self) -> None:
        """Initialize useful defaults before the select platform is added."""
        await self.async_select_season(self.data.current_season_id, notify=False)

    async def async_select_season(
        self, season_id: str, *, notify: bool = True
    ) -> None:
        """Select a season and reset dependent event, race, cup, and page choices."""
        if not any(season.season_id == season_id for season in self.available_seasons):
            raise IbuDataFormatError(f"Season {season_id} is not available.")
        season_data = await self.async_get_season_data(season_id)
        race = _default_race(season_data.races)
        if race is not None:
            await self.async_get_race_results(season_id, race.race_id)
        cup = _default_cup(season_data.cups)
        if cup is not None:
            await self.async_get_cup_results(season_id, cup.cup_id)

        self._selected_season_id = season_id
        self._selected_event_id = (
            race.event_id
            if race is not None
            else season_data.events[-1].event_id
            if season_data.events
            else None
        )
        self._selected_race_id = race.race_id if race is not None else None
        self._selected_cup_id = cup.cup_id if cup is not None else None
        self._selected_results_page = 1
        self._selected_standings_page = 1
        if notify:
            self.async_update_listeners()

    async def async_select_event(self, event_id: str) -> None:
        """Select an event and its default race."""
        season_data = await self.async_get_season_data(self.selected_season_id)
        if not any(event.event_id == event_id for event in season_data.events):
            raise IbuDataFormatError(f"Event {event_id} is not in the selected season.")
        event_races = tuple(
            race for race in season_data.races if race.event_id == event_id
        )
        race = _default_race(event_races)
        if race is not None:
            await self.async_get_race_results(self.selected_season_id, race.race_id)
        self._selected_event_id = event_id
        self._selected_race_id = race.race_id if race else None
        self._selected_results_page = 1
        self.async_update_listeners()

    async def async_select_race(self, race_id: str) -> None:
        """Select a race and load its result rows."""
        season_data = await self.async_get_season_data(self.selected_season_id)
        race = next(
            (race for race in season_data.races if race.race_id == race_id),
            None,
        )
        if race is None:
            raise IbuDataFormatError(f"Race {race_id} is not in the selected season.")
        await self.async_get_race_results(self.selected_season_id, race_id)
        self._selected_event_id = race.event_id
        self._selected_race_id = race_id
        self._selected_results_page = 1
        self.async_update_listeners()

    async def async_select_cup(self, cup_id: str) -> None:
        """Select a cup and load its standings."""
        season_data = await self.async_get_season_data(self.selected_season_id)
        if not any(cup.cup_id == cup_id for cup in season_data.cups):
            raise IbuDataFormatError(f"Cup {cup_id} is not in the selected season.")
        await self.async_get_cup_results(self.selected_season_id, cup_id)
        self._selected_cup_id = cup_id
        self._selected_standings_page = 1
        self.async_update_listeners()

    def async_select_results_page(self, page: int) -> None:
        """Select a valid page of race results."""
        if not 1 <= page <= self.results_page_count:
            raise IbuDataFormatError("Selected race-results page is out of range.")
        self._selected_results_page = page
        self.async_update_listeners()

    def async_select_standings_page(self, page: int) -> None:
        """Select a valid page of cup standings."""
        if not 1 <= page <= self.standings_page_count:
            raise IbuDataFormatError("Selected standings page is out of range.")
        self._selected_standings_page = page
        self.async_update_listeners()

    async def async_get_season_data(self, season_id: str) -> SeasonData:
        """Return the current or lazily loaded historical season."""
        if self.data.current_season_id == season_id:
            return self.data.current_season
        current = next(
            season
            for season in self.data.seasons
            if season.season_id == self.data.current_season_id
        )
        if not any(
            season.season_id == season_id
            and is_historical_season(season, current)
            for season in self.data.seasons
        ):
            raise IbuDataFormatError(f"Season {season_id} is not available from the IBU API.")

        async with self._history_lock:
            cached = self._historical_seasons.get(season_id)
            if cached is not None:
                self._historical_seasons.move_to_end(season_id)
                return cached
            try:
                season_data = await async_load_season(self.client, season_id)
            except (IbuApiError, IbuDataFormatError) as err:
                raise UpdateFailed(
                    f"Unable to load IBU Biathlon season {season_id}: {err}"
                ) from err
            self._cache_historical_season(season_id, season_data)
            return season_data

    async def async_get_race_results(
        self, season_id: str, race_id: str
    ) -> tuple[RaceResult, ...]:
        """Return cached compact results for a race."""
        season_data = await self.async_get_season_data(season_id)
        if not any(race.race_id == race_id for race in season_data.races):
            raise IbuDataFormatError(
                f"Race {race_id} does not belong to season {season_id}."
            )
        key = (season_id, race_id)
        async with self._history_lock:
            cached = self._race_results.get(key)
            if cached is not None:
                if season_id != self.data.current_season_id:
                    self._touch_historical_season(season_id)
                return cached
            try:
                response = await self.client.async_get_results(race_id)
                rows = response.get("Results")
                if not isinstance(rows, list) or any(
                    not isinstance(row, dict) for row in rows
                ):
                    raise IbuDataFormatError(
                        f"IBU results for race {race_id} have an invalid Results list."
                    )
                results = tuple(race_result_from_api(row) for row in rows)
            except (IbuApiError, IbuDataFormatError) as err:
                raise UpdateFailed(f"Unable to load IBU race results: {err}") from err
            self._race_results[key] = results
            if season_id != self.data.current_season_id:
                self._touch_historical_season(season_id)
            return results

    async def async_get_cup_results(
        self, season_id: str, cup_id: str
    ) -> tuple[Standing, ...]:
        """Return cached compact standings for a cup."""
        season_data = await self.async_get_season_data(season_id)
        if not any(cup.cup_id == cup_id for cup in season_data.cups):
            raise IbuDataFormatError(
                f"Cup {cup_id} does not belong to season {season_id}."
            )
        key = (season_id, cup_id)
        async with self._history_lock:
            cached = self._cup_results.get(key)
            if cached is not None:
                if season_id != self.data.current_season_id:
                    self._touch_historical_season(season_id)
                return cached
            try:
                response = await self.client.async_get_cup_results(cup_id)
                rows = response.get("Rows")
                if not isinstance(rows, list) or any(
                    not isinstance(row, dict) for row in rows
                ):
                    raise IbuDataFormatError(
                        f"IBU standings for cup {cup_id} have an invalid Rows list."
                    )
                standings = tuple(standing_from_api(row) for row in rows)
            except (IbuApiError, IbuDataFormatError) as err:
                raise UpdateFailed(f"Unable to load IBU cup standings: {err}") from err
            self._cup_results[key] = standings
            if season_id != self.data.current_season_id:
                self._touch_historical_season(season_id)
            return standings

    def _cache_historical_season(
        self, season_id: str, season_data: SeasonData
    ) -> None:
        """Store a bounded set of recently selected historical seasons."""
        self._historical_seasons[season_id] = season_data
        self._historical_seasons.move_to_end(season_id)
        while len(self._historical_seasons) > _MAX_CACHED_HISTORICAL_SEASONS:
            evicted, _ = self._historical_seasons.popitem(last=False)
            self._race_results = {
                key: value for key, value in self._race_results.items()
                if key[0] != evicted
            }
            self._cup_results = {
                key: value for key, value in self._cup_results.items()
                if key[0] != evicted
            }

    def _touch_historical_season(self, season_id: str) -> None:
        if season_id in self._historical_seasons:
            self._historical_seasons.move_to_end(season_id)


def _race_sort_key(race: Race) -> tuple[bool, datetime]:
    return (
        race.start_time is not None,
        race.start_time or datetime.min.replace(tzinfo=timezone.utc),
    )


def _default_race(races: tuple[Race, ...]) -> Race | None:
    if not races:
        return None
    now = datetime.now(timezone.utc)
    completed = [
        race
        for race in races
        if race.is_final and race.start_time is not None
    ]
    if completed:
        return max(completed, key=_race_sort_key)
    upcoming = [
        race
        for race in races
        if race.start_time is not None
        and race.start_time >= now
        and race.status.casefold() not in {"cancelled", "canceled"}
    ]
    if upcoming:
        return min(upcoming, key=_race_sort_key)
    dated = [race for race in races if race.start_time is not None]
    return max(dated, key=_race_sort_key) if dated else races[0]


def _default_cup(cups: tuple[Cup, ...]) -> Cup | None:
    world_cups = tuple(cup for cup in cups if cup.level == 1)
    return next(
        (
            cup
            for cup in world_cups
            if cup.category_id == "SM" and cup.discipline_id == "TS"
        ),
        world_cups[0] if world_cups else None,
    )

