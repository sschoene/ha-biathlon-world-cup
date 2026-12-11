"""Offline tests for the bounded IBU research probe."""

import io
import unittest
from datetime import datetime, timezone
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from scripts import probe_ibu_api as probe


class Response(io.BytesIO):
    status = 200


class ProbeTests(unittest.TestCase):
    def test_seasons_and_selection_across_century(self):
        data = [{"SeasonId": "0001"}, {"SeasonId": "9900"}, {"SeasonId": "9899"},
                {"SeasonId": "1234"}]
        self.assertEqual(probe.season_ids(data), ["0001", "9900", "9899"])
        self.assertEqual(probe.previous_seasons(probe.season_ids(data), "0001"), ["9900", "9899"])
        self.assertEqual(probe.current_season(datetime(2026, 9, 30, tzinfo=timezone.utc)), "2526")
        self.assertEqual(probe.current_season(datetime(2026, 10, 1, tzinfo=timezone.utc)), "2627")

    def test_sample_and_byte_count(self):
        rows = [{"Rank": "1", "Name": "Öberg", "Shootings": "0+1", "Private": "ignored"}]
        expected = '{"results":[{"Rank":"1","Name":"Öberg","Shootings":"0+1"}]}'
        self.assertEqual(probe.serialized_size(rows), len(expected.encode("utf-8")))
        self.assertNotIn("Private", probe.sample(rows[0], ("Rank", "Name")))

    def test_cups_choose_diverse_world_cup_types(self):
        rows = [
            {"Level": 6, "DisciplineId": "TS", "CupId": "para"},
            *[{"Level": 1, "DisciplineId": item, "CupId": item}
              for item in ("TS", "SP", "RL", "NC")],
        ]
        self.assertEqual([x["CupId"] for x in probe.select_cups(rows)], ["TS", "SP", "RL", "NC"])

    def test_cache_and_request_limit(self):
        client = probe.Client()
        with patch.object(client.opener, "open", return_value=Response(b"ok")) as opener:
            self.assertEqual(client.get(probe.SITE), b"ok")
            self.assertEqual(client.get(probe.SITE), b"ok")
            self.assertEqual(client.count, 1)
            self.assertEqual(opener.call_count, 1)
            client.count = probe.MAX_REQUESTS
            with self.assertRaisesRegex(probe.ProbeError, "Abrufbudget"):
                client.get(probe.SITE, refresh=True)
            self.assertEqual(opener.call_count, 1)

    def test_redirect_is_counted_and_external_redirect_is_blocked(self):
        client = probe.Client()
        redirect = HTTPError(probe.SITE, 302, "redirect",
                             {"Location": "https://example.org/"}, None)
        with patch.object(client.opener, "open", side_effect=redirect) as opener:
            with self.assertRaisesRegex(probe.ProbeError, "außerhalb"):
                client.get(probe.SITE)
        self.assertEqual(client.count, 1)
        self.assertEqual(opener.call_count, 1)
        self.assertFalse(probe.allowed_url("https://biathlonresults.com:bad/"))

    def test_redirect_respects_delay_and_budget(self):
        client = probe.Client()
        redirect = HTTPError(probe.SITE, 302, "redirect", {"Location": "/next"}, None)
        with patch.object(client.opener, "open", side_effect=[redirect, Response(b"ok")]):
            with patch.object(probe.time, "monotonic", side_effect=[10.0, 10.1, 11.0]):
                with patch.object(probe.time, "sleep") as sleep:
                    self.assertEqual(client.get(probe.SITE), b"ok")
        self.assertEqual(client.count, 2)
        self.assertAlmostEqual(sleep.call_args.args[0], 0.9)
        self.assertEqual(client.requests[1]["path"], "/<frontend-script>")

    def test_rate_limit_and_transport_errors_fail_explicitly(self):
        client = probe.Client()
        with patch.object(client.opener, "open",
                          side_effect=HTTPError(probe.SITE, 429, "limited", {}, None)):
            with self.assertRaisesRegex(probe.ProbeError, "HTTP 429"):
                client.get(probe.SITE)
        self.assertEqual(client.count, 1)
        with patch.object(client.opener, "open", side_effect=URLError("failure")):
            with patch.object(probe.time, "sleep"):
                with self.assertRaisesRegex(probe.ProbeError, "Transportfehler"):
                    client.get(probe.SITE)

    def test_key_discovery_and_authentication_retry_do_not_expose_key(self):
        client = probe.Client()
        page = b'<script src="/app.js"></script>'
        script = b'window.ApiKey = "not-a-real-key";'
        with patch.object(client, "get", side_effect=[page, script]):
            client.discover_key()
        self.assertEqual(client.key, "not-a-real-key")
        client.requests.append({"status": 401})
        with patch.object(client, "get", side_effect=[probe.ProbeError("HTTP 401"), b"[]"]):
            with patch.object(client, "discover_key") as discover:
                self.assertEqual(client.api("Seasons"), [])
                discover.assert_called_once_with(refresh=True)
        self.assertNotIn(client.key, str(client.requests))

    def test_selects_final_races_and_cups_from_both_seasons(self):
        now = datetime.now(timezone.utc)
        current = probe.current_season(now)
        start = (int(current[:2]) - 1) % 100
        previous = f"{start:02d}{(start + 1) % 100:02d}"

        class FakeClient:
            def __init__(self):
                self.calls = []

            def discover_key(self):
                pass

            def api(self, endpoint, **params):
                self.calls.append((endpoint, params))
                if endpoint == "Seasons":
                    return [{"SeasonId": current}, {"SeasonId": previous}]
                if endpoint == "Events":
                    return [{"EventId": params["SeasonId"] + "-event",
                             "StartDate": "2025-01-01T00:00:00Z"}]
                if endpoint == "Cups":
                    return [{"CupId": params["SeasonId"] + discipline, "Level": 1,
                             "DisciplineId": discipline}
                            for discipline in ("TS", "SP", "RL", "NC")]
                if endpoint == "Competitions":
                    prefix = params["EventId"]
                    return [
                        {"RaceId": prefix + kind, "catId": category, "DisciplineId": discipline,
                         "StartTime": "2025-01-01T00:00:00Z", "StatusText": "Final"}
                        for kind, category, discipline in
                        (("individual", "SM", "SP"), ("relay", "SW", "RL"), ("mixed", "MX", "RL"))
                    ] + [{"RaceId": prefix + "future", "catId": "SM", "DisciplineId": "SP",
                          "StartTime": "2029-01-01T00:00:00Z", "StatusText": "Scheduled"}]
                if endpoint == "Results":
                    return {"IsResult": True, "Results": [{"Rank": "1", "Name": "Example"}]}
                if endpoint == "CupResults":
                    return {"Rows": [{"Rank": "1"}]}
                self.fail(f"Unexpected endpoint {endpoint}")

        client = FakeClient()
        report = {"responses": [], "open": []}
        probe.investigate(client, report)
        result_ids = [params["RaceId"] for endpoint, params in client.calls if endpoint == "Results"]
        self.assertEqual(len(result_ids), 6)
        self.assertTrue(all(not race_id.endswith("future") for race_id in result_ids))
        self.assertTrue(any(race_id.startswith(previous) for race_id in result_ids))
        cup_ids = [params["CupId"] for endpoint, params in client.calls if endpoint == "CupResults"]
        self.assertEqual(len(cup_ids), 8)
        self.assertTrue(any(cup_id.startswith(previous) for cup_id in cup_ids))


if __name__ == "__main__":
    unittest.main()
