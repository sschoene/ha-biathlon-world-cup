"""Offline tests for the Home Assistant IBU API client."""

import asyncio
import json
import sys
import types
import unittest
from collections import deque

try:
    import aiohttp
except ModuleNotFoundError:
    aiohttp = types.ModuleType("aiohttp")
    aiohttp.ClientError = type("ClientError", (Exception,), {})
    aiohttp.ClientTimeout = lambda total: total
    sys.modules["aiohttp"] = aiohttp

from custom_components.ibu_biathlon.api import (
    IbuApiError,
    IbuAuthenticationError,
    IbuBiathlonApiClient,
    IbuInvalidResponseError,
)
from custom_components.ibu_biathlon.const import API_URL, SITE_URL


class FakeResponse:
    def __init__(self, status, body):
        self.status = status
        self._body = body

    async def text(self):
        return self._body


class FakeRequest:
    def __init__(self, response):
        self._response = response

    async def __aenter__(self):
        if isinstance(self._response, Exception):
            raise self._response
        return self._response

    async def __aexit__(self, exc_type, exc, traceback):
        return False


class FakeSession:
    def __init__(self, *responses):
        self.responses = deque(responses)
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return FakeRequest(self.responses.popleft())


def json_response(data, status=200):
    return FakeResponse(status, json.dumps(data))


class ApiClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_fetch_seasons_discovers_key_and_uses_verified_endpoint(self):
        session = FakeSession(
            FakeResponse(200, '<script src="/app.js"></script>'),
            FakeResponse(200, 'window.ApiKey = "12345678-1234-1234-1234-123456789012";'),
            json_response([{"SeasonId": "2627"}]),
        )
        client = IbuBiathlonApiClient(session)

        seasons = await client.async_get_seasons()

        self.assertEqual(seasons, [{"SeasonId": "2627"}])
        self.assertEqual(session.calls[2][0], API_URL + "Seasons")
        self.assertEqual(session.calls[2][1]["headers"]["apikey"], client._api_key)
        self.assertEqual(session.calls[2][1]["allow_redirects"], False)
        self.assertEqual(session.calls[0][0], SITE_URL)

    async def test_known_method_parameters_match_api_contract(self):
        session = FakeSession(
            json_response([{"SeasonId": "2627"}]),
            json_response([{"EventId": "event"}]),
            json_response([{"EventId": "event"}]),
            json_response([{"RaceId": "race"}]),
            json_response({"Results": []}),
            json_response([{"CupId": "cup"}]),
            json_response({"Rows": []}),
        )
        client = IbuBiathlonApiClient(session)
        client._api_key = "cached-key"

        await client.async_get_seasons()
        await client.async_get_events("2627", level=1)
        await client.async_get_events("2627", level=None)
        await client.async_get_competitions("event")
        await client.async_get_results("race")
        await client.async_get_cups("2627")
        await client.async_get_cup_results("cup")

        self.assertEqual(session.calls[1][1]["params"], {"SeasonId": "2627", "Level": "1"})
        self.assertEqual(session.calls[2][1]["params"], {"SeasonId": "2627"})
        self.assertEqual(session.calls[3][1]["params"], {"EventId": "event"})
        self.assertEqual(session.calls[4][1]["params"], {"RaceId": "race"})
        self.assertEqual(session.calls[5][1]["params"], {"SeasonId": "2627"})
        self.assertEqual(session.calls[6][1]["params"], {"CupId": "cup"})

    async def test_rejected_key_is_refreshed_once(self):
        old_key = "12345678-1234-1234-1234-123456789012"
        new_key = "87654321-4321-4321-4321-210987654321"
        session = FakeSession(
            FakeResponse(200, '<script src="/app.js"></script>'),
            FakeResponse(200, f'window.ApiKey = "{old_key}";'),
            FakeResponse(401, ""),
            FakeResponse(200, '<script src="/app.js"></script>'),
            FakeResponse(200, f'window.ApiKey = "{new_key}";'),
            json_response([{"SeasonId": "2627"}]),
        )
        client = IbuBiathlonApiClient(session)

        self.assertEqual(await client.async_get_seasons(), [{"SeasonId": "2627"}])
        self.assertEqual(client._api_key, new_key)
        self.assertEqual(session.calls[2][1]["headers"]["apikey"], old_key)
        self.assertEqual(session.calls[5][1]["headers"]["apikey"], new_key)

    async def test_repeated_auth_failure_is_explicit(self):
        client = IbuBiathlonApiClient(FakeSession())
        client._api_key = "cached-key"
        session = FakeSession(FakeResponse(401, ""), FakeResponse(401, ""))
        client._session = session
        client._async_discover_api_key = self._async_noop

        with self.assertRaises(IbuAuthenticationError):
            await client.async_get_seasons()

    async def test_api_error_invalid_json_and_wrong_shape_are_explicit(self):
        client = IbuBiathlonApiClient(FakeSession())
        client._api_key = "cached-key"
        client._session = FakeSession(FakeResponse(429, ""))
        with self.assertRaisesRegex(IbuApiError, "HTTP 429"):
            await client.async_get_seasons()

        client._session = FakeSession(FakeResponse(200, "not json"))
        with self.assertRaises(IbuInvalidResponseError):
            await client.async_get_seasons()

        client._session = FakeSession(json_response({"not": "a list"}))
        with self.assertRaises(IbuInvalidResponseError):
            await client.async_get_seasons()

    async def test_redirects_and_external_script_urls_are_not_followed(self):
        client = IbuBiathlonApiClient(
            FakeSession(FakeResponse(200, '<script src="https://example.org/app.js"></script>'))
        )
        with self.assertRaises(IbuAuthenticationError):
            await client._async_discover_api_key()
        self.assertEqual(len(client._session.calls), 1)

        client._api_key = "cached-key"
        client._session = FakeSession(FakeResponse(302, ""))
        with self.assertRaisesRegex(IbuApiError, "redirected"):
            await client.async_get_seasons()
        self.assertEqual(client._session.calls[0][1]["allow_redirects"], False)

    async def test_connection_errors_are_translated(self):
        for error in (OSError("connection failed"), asyncio.TimeoutError()):
            client = IbuBiathlonApiClient(FakeSession(error))
            client._api_key = "cached-key"

            with self.assertRaisesRegex(IbuApiError, "Could not connect"):
                await client.async_get_seasons()

    @staticmethod
    async def _async_noop(**kwargs):
        return None


if __name__ == "__main__":
    unittest.main()
