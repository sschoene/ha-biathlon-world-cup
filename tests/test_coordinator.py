"""Tests for coordinator season and result caching."""

import sys
import types
import unittest
from dataclasses import replace
from datetime import timedelta


try:
    import homeassistant  # noqa: F401
except ModuleNotFoundError as err:
    if err.name != "homeassistant":
        raise
    HAS_HOME_ASSISTANT = False
else:
    HAS_HOME_ASSISTANT = True


def install_home_assistant_test_doubles():
    homeassistant = types.ModuleType("homeassistant")
    homeassistant.__path__ = []
    config_entries = types.ModuleType("homeassistant.config_entries")
    config_entries.ConfigEntry = type("ConfigEntry", (), {})
    core = types.ModuleType("homeassistant.core")
    core.HomeAssistant = type("HomeAssistant", (), {})
    helpers = types.ModuleType("homeassistant.helpers")
    helpers.__path__ = []
    update_coordinator = types.ModuleType("homeassistant.helpers.update_coordinator")

    class UpdateFailed(Exception):
        pass

    class DataUpdateCoordinator:
        def __class_getitem__(cls, item):
            return cls

        def __init__(
            self, hass, logger, *, config_entry, name, update_interval, always_update
        ):
            self.hass = hass
            self.config_entry = config_entry
            self.name = name
            self.update_interval = update_interval
            self.always_update = always_update
            self.data = None
            self.listener_updates = 0

        def async_update_listeners(self):
            self.listener_updates += 1

    update_coordinator.DataUpdateCoordinator = DataUpdateCoordinator
    update_coordinator.UpdateFailed = UpdateFailed
    sys.modules.update({
        "homeassistant": homeassistant,
        "homeassistant.config_entries": config_entries,
        "homeassistant.core": core,
        "homeassistant.helpers": helpers,
        "homeassistant.helpers.update_coordinator": update_coordinator,
    })


if not HAS_HOME_ASSISTANT:
    install_home_assistant_test_doubles()

from custom_components.ibu_biathlon.coordinator import (  # noqa: E402
    BiathlonDataUpdateCoordinator,
    _race_sort_key,
)
from custom_components.ibu_biathlon.api import IbuApiError  # noqa: E402
from custom_components.ibu_biathlon.models import IbuDataFormatError  # noqa: E402
from homeassistant.helpers.update_coordinator import UpdateFailed  # noqa: E402


class FakeClient:
    def __init__(self):
        self.calls = []
        self.fail_cup_id = None
        self.seasons = [
            {"SeasonId": "2627", "IsCurrent": True, "Description": "2026/2027"},
            {"SeasonId": "2526", "Description": "2025/2026"},
            {"SeasonId": "2425", "Description": "2024/2025"},
            {"SeasonId": "2324", "Description": "2023/2024"},
            {"SeasonId": "2223", "Description": "2022/2023"},
        ]

    async def async_get_seasons(self):
        self.calls.append(("seasons",))
        return self.seasons

    async def async_get_events(self, season_id):
        self.calls.append(("events", season_id))
        return [{
            "EventId": f"{season_id}-event",
            "Organizer": "Venue",
            "StartDate": "2026-11-23T12:00:00Z",
            "EndDate": "2026-11-29T12:00:00Z",
        }]

    async def async_get_competitions(self, event_id):
        self.calls.append(("competitions", event_id))
        return [{
            "RaceId": f"{event_id}-race",
            "StartTime": "2026-11-25T13:00:00Z",
            "StatusText": "Final",
        }]

    async def async_get_cups(self, season_id):
        self.calls.append(("cups", season_id))
        return [{"CupId": f"{season_id}-cup", "DisciplineId": "TS", "Level": 1}]

    async def async_get_results(self, race_id):
        self.calls.append(("results", race_id))
        return {"Results": [{"Rank": "1", "Name": "Athlete"}]}

    async def async_get_cup_results(self, cup_id):
        self.calls.append(("cup_results", cup_id))
        if cup_id == self.fail_cup_id:
            raise IbuApiError("simulated standings failure")
        return {"Rows": [{"Rank": "1", "Name": "Athlete", "Score": "100"}]}


@unittest.skipIf(
    HAS_HOME_ASSISTANT,
    "Coordinator tests use a lightweight DataUpdateCoordinator test double.",
)
class CoordinatorTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client = FakeClient()
        self.entry = types.SimpleNamespace(options={})
        self.coordinator = BiathlonDataUpdateCoordinator(
            object(), self.client, self.entry
        )
        self.coordinator.data = await self.coordinator._async_update_data()

    async def test_initial_update_loads_current_schedule_and_recent_results(self):
        self.assertEqual(self.coordinator.data.current_season_id, "2627")
        self.assertEqual(self.coordinator.update_interval.total_seconds(), 3600)
        self.assertEqual(
            [call[0] for call in self.client.calls],
            ["seasons", "events", "competitions", "cups", "results"],
        )
        self.assertEqual(len(self.coordinator.data.recent_results), 1)

    async def test_historical_metadata_and_tables_are_loaded_once_on_demand(self):
        first = await self.coordinator.async_get_season_data("2526")
        second = await self.coordinator.async_get_season_data("2526")
        self.assertIs(first, second)
        self.assertNotIn(("events", "2425"), self.client.calls)

        race_id = first.races[0].race_id
        cup_id = first.cups[0].cup_id
        results = await self.coordinator.async_get_race_results("2526", race_id)
        self.assertEqual(results, await self.coordinator.async_get_race_results("2526", race_id))
        standings = await self.coordinator.async_get_cup_results("2526", cup_id)
        self.assertEqual(standings, await self.coordinator.async_get_cup_results("2526", cup_id))
        self.assertEqual(
            sum(call == ("results", race_id) for call in self.client.calls), 1
        )
        self.assertEqual(
            sum(call[0] == "cup_results" for call in self.client.calls), 1
        )

    async def test_history_cache_is_bounded_and_unknown_seasons_are_rejected(self):
        for season_id in ("2526", "2425", "2324", "2223"):
            await self.coordinator.async_get_season_data(season_id)
        self.assertEqual(list(self.coordinator._historical_seasons), ["2425", "2324", "2223"])

        with self.assertRaises(IbuDataFormatError):
            await self.coordinator.async_get_season_data("9998")

    async def test_current_final_result_cache_survives_refresh(self):
        race_id = self.coordinator.data.current_season.races[0].race_id
        await self.coordinator.async_get_race_results("2627", race_id)
        await self.coordinator._async_update_data()
        await self.coordinator.async_get_race_results("2627", race_id)

        self.assertEqual(
            sum(call == ("results", race_id) for call in self.client.calls), 1
        )

    async def test_initial_selection_and_result_pagination(self):
        await self.coordinator.async_initialize_selection()
        self.assertEqual(self.coordinator.selected_season_id, "2627")
        self.assertEqual(
            self.coordinator.selected_race_id,
            self.coordinator.data.current_season.races[0].race_id,
        )
        self.assertEqual(self.coordinator.selected_results_page, 1)
        self.assertEqual(self.coordinator.selected_standings_page, 1)

        self.coordinator._race_results[
            ("2627", self.coordinator.selected_race_id)
        ] = tuple(
            self.coordinator.selected_race_results[0] for _ in range(31)
        )
        self.assertEqual(self.coordinator.results_page_count, 3)
        self.coordinator.async_select_results_page(3)
        self.assertEqual(self.coordinator.selected_results_page, 3)
        with self.assertRaises(IbuDataFormatError):
            self.coordinator.async_select_results_page(4)

    async def test_recent_race_order_keeps_undated_races_last(self):
        race = self.coordinator.data.current_season.races[0]
        older = replace(race, start_time=race.start_time - timedelta(days=1))
        newer = replace(race, start_time=race.start_time + timedelta(days=1))
        undated = replace(race, start_time=None)

        self.assertEqual(
            sorted((undated, older, newer), key=_race_sort_key, reverse=True),
            [newer, older, undated],
        )

    async def test_failed_season_change_keeps_previous_selection(self):
        await self.coordinator.async_initialize_selection()
        original_season = self.coordinator.selected_season_id
        historical = await self.coordinator.async_get_season_data("2526")
        self.client.fail_cup_id = historical.cups[0].cup_id

        with self.assertRaises(UpdateFailed):
            await self.coordinator.async_select_season("2526")

        self.assertEqual(self.coordinator.selected_season_id, original_season)

    async def test_options_are_normalized_and_bounded(self):
        self.entry.options = {
            "favorite_nations": "nor, SWE, nor",
            "top_results": 25,
        }
        self.assertEqual(
            self.coordinator.favorite_nations, frozenset({"NOR", "SWE"})
        )
        self.assertEqual(self.coordinator.top_results_limit, 25)
        self.entry.options["top_results"] = 100
        self.assertEqual(self.coordinator.top_results_limit, 15)


if __name__ == "__main__":
    unittest.main()
