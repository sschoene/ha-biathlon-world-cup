"""Tests for loading and ordering compact season data."""

import unittest

from custom_components.ibu_biathlon.data import async_load_season
from custom_components.ibu_biathlon.models import IbuDataFormatError


class FakeClient:
    def __init__(self):
        self.calls = []

    async def async_get_events(self, season_id):
        self.calls.append(("events", season_id))
        return [
            {
                "EventId": "late",
                "Organizer": "Late venue",
                "StartDate": "2027-02-01T12:00:00Z",
            },
            {
                "EventId": "early",
                "Organizer": "Early venue",
                "StartDate": "2026-11-01T12:00:00Z",
            },
        ]

    async def async_get_competitions(self, event_id):
        self.calls.append(("competitions", event_id))
        return [
            {
                "RaceId": f"{event_id}-race",
                "StartTime": (
                    "2027-02-02T12:00:00Z"
                    if event_id == "late"
                    else "2026-11-02T12:00:00Z"
                ),
                "StatusText": "Scheduled",
            }
        ]

    async def async_get_cups(self, season_id):
        self.calls.append(("cups", season_id))
        return [{"CupId": "cup", "DisciplineId": "TS", "Level": 1}]


class DataLoaderTests(unittest.IsolatedAsyncioTestCase):
    async def test_loads_metadata_sequentially_and_orders_events_and_races(self):
        client = FakeClient()

        data = await async_load_season(client, "2627")

        self.assertEqual(client.calls, [
            ("events", "2627"),
            ("competitions", "late"),
            ("competitions", "early"),
            ("cups", "2627"),
        ])
        self.assertEqual([event.event_id for event in data.events], ["early", "late"])
        self.assertEqual([race.race_id for race in data.races], ["early-race", "late-race"])
        self.assertEqual(data.races[0].organizer, "Early venue")
        self.assertEqual(data.cups[0].cup_id, "cup")

    async def test_invalid_event_id_fails_instead_of_skipping_data(self):
        client = FakeClient()
        client.async_get_events = lambda season_id: _resolved(
            [{"Organizer": "event without id"}]
        )

        with self.assertRaises(IbuDataFormatError):
            await async_load_season(client, "2627")


async def _resolved(value):
    return value


if __name__ == "__main__":
    unittest.main()
