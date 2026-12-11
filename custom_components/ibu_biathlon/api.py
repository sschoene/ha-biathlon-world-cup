"""Asynchronous client for the IBU Biathlon Sport API."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from html import unescape
from typing import Any
from urllib.parse import urljoin, urlsplit

import aiohttp

from .const import API_URL, DEFAULT_TIMEOUT, MAX_FRONTEND_SCRIPTS, SITE_URL

_LOGGER = logging.getLogger(__name__)
_SCRIPT_PATTERN = re.compile(
    r"""<script\b[^>]*\bsrc\s*=\s*["']?([^"'\s>]+)""",
    re.IGNORECASE,
)
_API_KEY_PATTERN = re.compile(r"""(?:window\.)?ApiKey\s*=\s*["']([0-9a-fA-F-]{36})["']""")
_AUTH_FAILURES = {401, 403}
_REDIRECTS = {301, 302, 303, 307, 308}


class IbuApiError(Exception):
    """Base exception for IBU API failures."""


class IbuAuthenticationError(IbuApiError):
    """The IBU frontend key could not be found or was rejected."""


class IbuConnectionError(IbuApiError):
    """The IBU service could not be reached."""


class IbuInvalidResponseError(IbuApiError):
    """The IBU service returned an unexpected response."""


class IbuBiathlonApiClient:
    """Fetch IBU data using Home Assistant's shared aiohttp session."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        *,
        timeout: int = DEFAULT_TIMEOUT,
    ) -> None:
        self._session = session
        self._timeout = aiohttp.ClientTimeout(total=timeout)
        self._api_key: str | None = None
        self._api_key_lock = asyncio.Lock()

    async def async_get_seasons(self) -> list[dict[str, Any]]:
        """Return available seasons."""
        return await self._async_list_request("Seasons")

    async def async_get_events(
        self, season_id: str, *, level: int | None = 1
    ) -> list[dict[str, Any]]:
        """Return events for a season, optionally restricted to a competition level."""
        params = {"SeasonId": season_id}
        if level is not None:
            params["Level"] = str(level)
        return await self._async_list_request("Events", params)

    async def async_get_competitions(
        self, event_id: str
    ) -> list[dict[str, Any]]:
        """Return competitions for an event."""
        return await self._async_list_request("Competitions", {"EventId": event_id})

    async def async_get_results(self, race_id: str) -> dict[str, Any]:
        """Return the result object for a race."""
        return await self._async_object_request("Results", {"RaceId": race_id})

    async def async_get_cups(self, season_id: str) -> list[dict[str, Any]]:
        """Return available cups for a season."""
        return await self._async_list_request("Cups", {"SeasonId": season_id})

    async def async_get_cup_results(self, cup_id: str) -> dict[str, Any]:
        """Return standings for a cup."""
        return await self._async_object_request("CupResults", {"CupId": cup_id})

    async def _async_list_request(
        self, endpoint: str, params: dict[str, str] | None = None
    ) -> list[dict[str, Any]]:
        data = await self._async_api_request(endpoint, params)
        if not isinstance(data, list) or any(not isinstance(row, dict) for row in data):
            raise IbuInvalidResponseError(
                f"The IBU API returned an unexpected list for {endpoint}."
            )
        return data

    async def _async_object_request(
        self, endpoint: str, params: dict[str, str]
    ) -> dict[str, Any]:
        data = await self._async_api_request(endpoint, params)
        if not isinstance(data, dict):
            raise IbuInvalidResponseError(
                f"The IBU API returned an unexpected object for {endpoint}."
            )
        return data

    async def _async_api_request(
        self, endpoint: str, params: dict[str, str] | None = None
    ) -> Any:
        if self._api_key is None:
            await self._async_discover_api_key()

        rejected_key = self._api_key
        status, body = await self._async_get_text(
            urljoin(API_URL, endpoint),
            params=params,
            headers=self._api_headers(),
        )

        if status in _AUTH_FAILURES:
            await self._async_discover_api_key(
                refresh=True, rejected_key=rejected_key
            )
            status, body = await self._async_get_text(
                urljoin(API_URL, endpoint),
                params=params,
                headers=self._api_headers(),
            )
            if status in _AUTH_FAILURES:
                raise IbuAuthenticationError(
                    "The IBU API rejected its current frontend key."
                )

        if status >= 400:
            raise IbuApiError(f"The IBU API returned HTTP {status} for {endpoint}.")
        if status in _REDIRECTS:
            raise IbuApiError(f"The IBU API redirected the {endpoint} request.")

        try:
            data = json.loads(body)
        except json.JSONDecodeError as err:
            raise IbuInvalidResponseError(
                f"The IBU API returned invalid JSON for {endpoint}."
            ) from err
        if not isinstance(data, (dict, list)):
            raise IbuInvalidResponseError(
                f"The IBU API returned an unexpected response for {endpoint}."
            )
        return data

    async def _async_discover_api_key(
        self, *, refresh: bool = False, rejected_key: str | None = None
    ) -> None:
        """Extract and cache the key embedded in the official site's app bundle."""
        async with self._api_key_lock:
            if self._api_key is not None and not refresh:
                return
            if (
                refresh
                and rejected_key is not None
                and self._api_key != rejected_key
            ):
                return

            status, page = await self._async_get_text(SITE_URL)
            if status >= 400 or status in _REDIRECTS:
                raise IbuAuthenticationError(
                    f"Could not inspect the IBU frontend (HTTP {status})."
                )

            scripts = [
                urljoin(SITE_URL, unescape(source))
                for source in _SCRIPT_PATTERN.findall(page)
            ]
            scripts = [script for script in scripts if self._is_ibu_url(script)]
            scripts.sort(
                key=lambda script: "app"
                not in urlsplit(script).path.rsplit("/", 1)[-1].lower()
            )

            for script_url in scripts[:MAX_FRONTEND_SCRIPTS]:
                status, script = await self._async_get_text(script_url)
                if status in _AUTH_FAILURES:
                    raise IbuAuthenticationError(
                        "The IBU frontend rejected a script request."
                    )
                if status == 429:
                    raise IbuApiError("The IBU frontend rate-limited a script request.")
                if status >= 400 or status in _REDIRECTS:
                    continue
                match = _API_KEY_PATTERN.search(script)
                if match:
                    self._api_key = match.group(1)
                    return

            raise IbuAuthenticationError(
                "Could not find an API key in the IBU frontend scripts."
            )

    async def _async_get_text(
        self,
        url: str,
        *,
        params: dict[str, str] | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, str]:
        if not self._is_ibu_url(url):
            raise IbuApiError("Refusing to request a URL outside biathlonresults.com.")
        try:
            async with self._session.get(
                url,
                params=params,
                headers=headers or self._site_headers(),
                timeout=self._timeout,
                allow_redirects=False,
            ) as response:
                return response.status, await response.text()
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as err:
            path = urlsplit(url).path
            _LOGGER.debug("IBU request failed for %s", path)
            raise IbuConnectionError(
                f"Could not connect to the IBU service ({path})."
            ) from err

    @staticmethod
    def _is_ibu_url(url: str) -> bool:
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

    @staticmethod
    def _site_headers() -> dict[str, str]:
        return {
            "User-Agent": "Home Assistant IBU Biathlon integration",
            "Referer": SITE_URL,
        }

    def _api_headers(self) -> dict[str, str]:
        headers = self._site_headers()
        if self._api_key is not None:
            headers["apikey"] = self._api_key
        return headers

