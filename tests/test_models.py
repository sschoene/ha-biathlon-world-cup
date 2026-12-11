"""Tests for IBU data normalization and seasonal refresh timing."""

import unittest
from datetime import datetime, timedelta, timezone

from custom_components.ibu_biathlon.models import (
    Event,
    IbuDataFormatError,
    Season,
    SeasonData,
    cup_from_api,
    current_season_id,
    event_from_api,
    parse_utc_datetime,
    race_from_api,
    race_result_from_api,
    season_from_api,
    select_current_season,
    standing_from_api,
    update_interval_for_season,
)


class ModelTests(unittest.TestCase):
    def test_season_id_follows_october_boundary_in_utc(self):
        self.assertEqual(
            current_season_id(datetime(2026, 9, 30, 23, 30, tzinfo=timezone.utc)),
            "2526",
        )
        self.assertEqual(
            current_season_id(datetime(2026, 10, 1, tzinfo=timezone.utc)),
            "2627",
        )
        self.assertEqual(
            current_season_id(datetime(2026, 9, 30, 23, 30, tzinfo=timezone(timedelta(hours=2)))),
            "2526",
        )

    def test_season_selection_prefers_ibu_flag_and_falls_back_to_date(self):
        seasons = (
            season_from_api({"SeasonId": "2627", "IsCurrent": True}),
            season_from_api({"SeasonId": "2526"}),
        )
        self.assertEqual(
            select_current_season(
                seasons, datetime(2026, 9, 1, tzinfo=timezone.utc)
            ).season_id,
            "2627",
        )
        self.assertEqual(
            select_current_season(
                (season_from_api({"SeasonId": "2526"}),),
                datetime(2026, 9, 1, tzinfo=timezone.utc),
            ).season_id,
            "2526",
        )

    def test_invalid_or_ambiguous_season_data_fails_explicitly(self):
        with self.assertRaises(IbuDataFormatError):
            season_from_api({"SeasonId": "2026"})
        with self.assertRaises(IbuDataFormatError):
            select_current_season(
                (
                    season_from_api({"SeasonId": "2627", "IsCurrent": True}),
                    season_from_api({"SeasonId": "2526", "IsCurrent": True}),
                ),
                datetime(2026, 12, 1, tzinfo=timezone.utc),
            )
        with self.assertRaises(IbuDataFormatError):
            select_current_season(
                (season_from_api({"SeasonId": "2425"}),),
                datetime(2026, 12, 1, tzinfo=timezone.utc),
            )

    def test_api_timestamps_are_normalized_to_utc_and_reject_naive_values(self):
        parsed = parse_utc_datetime("2026-12-07T13:00:00+01:00", field="StartTime")
        self.assertEqual(parsed, datetime(2026, 12, 7, 12, tzinfo=timezone.utc))
        self.assertIsNone(parse_utc_datetime(None, field="StartTime"))
        with self.assertRaises(IbuDataFormatError):
            parse_utc_datetime("2026-12-07T13:00:00", field="StartTime")
        with self.assertRaises(IbuDataFormatError):
            parse_utc_datetime("not a date", field="StartTime")

    def test_event_race_cup_and_result_rows_are_compact(self):
        event = event_from_api(
            {
                "EventId": "event-1",
                "Organizer": "Kontiolahti",
                "Nat": "FIN",
                "StartDate": "2026-11-23T12:00:00Z",
                "EndDate": "2026-11-29T12:00:00Z",
                "Description": "World Cup",
            },
            "2627",
        )
        race = race_from_api(
            {
                "RaceId": "race-1",
                "Location": "Kontiolahti",
                "catId": "SW",
                "DisciplineId": "SP",
                "StartTime": "2026-11-25T13:30:00Z",
                "StatusId": "11",
                "StatusText": "Final",
            },
            event,
        )
        cup = cup_from_api(
            {
                "CupId": "cup-1",
                "Description": "Women's Sprint",
                "CatId": "SW",
                "DisciplineId": "SP",
                "Level": 1,
            },
            "2627",
        )
        result = race_result_from_api(
            {
                "Rank": "1",
                "Name": "Athlete Example",
                "Nat": "FIN",
                "TotalTime": "20:00.0",
                "Behind": None,
                "Shootings": "0+1",
                "IsTeam": False,
            }
        )
        standing = standing_from_api(
            {"Rank": "1", "Name": "Athlete Example", "Score": "100", "Diff": None}
        )

        self.assertEqual(event.event_id, race.event_id)
        self.assertEqual(race.start_time.tzinfo, timezone.utc)
        self.assertTrue(race.is_final)
        self.assertFalse(result.is_team)
        self.assertIsNone(result.behind)
        self.assertEqual(cup.discipline_id, "SP")
        self.assertEqual(standing.score, "100")
        self.assertIsNone(standing.difference)

    def test_team_flag_must_be_boolean_when_present(self):
        with self.assertRaises(IbuDataFormatError):
            race_result_from_api({"IsTeam": "false"})
        self.assertIsNone(race_result_from_api({}).is_team)
        self.assertTrue(race_result_from_api({"IsTeam": True}).is_team)
        with self.assertRaises(IbuDataFormatError):
            season_from_api({"SeasonId": "2627", "IsCurrent": "yes"})
        with self.assertRaises(IbuDataFormatError):
            event_from_api({"EventId": "event", "Nat": 123}, "2627")

    def test_poll_interval_uses_schedule_window(self):
        events = (
            Event(
                event_id="e1",
                season_id="2627",
                organizer="",
                country="",
                start_date=datetime(2026, 11, 23, tzinfo=timezone.utc),
                end_date=datetime(2026, 11, 29, tzinfo=timezone.utc),
                description="",
            ),
            Event(
                event_id="e2",
                season_id="2627",
                organizer="",
                country="",
                start_date=datetime(2027, 3, 15, tzinfo=timezone.utc),
                end_date=datetime(2027, 3, 21, tzinfo=timezone.utc),
                description="",
            ),
        )
        season = SeasonData("2627", events, (), ())

        self.assertEqual(
            update_interval_for_season(
                season, datetime(2026, 10, 10, tzinfo=timezone.utc)
            ),
            timedelta(hours=1),
        )
        self.assertEqual(
            update_interval_for_season(
                season, datetime(2026, 6, 1, tzinfo=timezone.utc)
            ),
            timedelta(hours=6),
        )
        self.assertEqual(
            update_interval_for_season(
                SeasonData("2627", (), (), ()),
                datetime(2026, 6, 1, tzinfo=timezone.utc),
            ),
            timedelta(hours=6),
        )
        with self.assertRaises(ValueError):
            update_interval_for_season(SeasonData("2627", (), (), ()), datetime(2026, 6, 1))


if __name__ == "__main__":
    unittest.main()
