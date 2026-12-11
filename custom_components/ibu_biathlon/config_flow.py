"""Config flow for the IBU Biathlon integration."""

import re
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.core import callback

from .api import IbuApiError, IbuBiathlonApiClient
from .const import CONF_FAVORITE_NATIONS, CONF_TOP_RESULTS, DOMAIN

_NATION_PATTERN = re.compile(r"^[A-Z]{3}$")


def _normalize_favorite_nations(value: str) -> str:
    nations = list(dict.fromkeys(
        nation.strip().upper() for nation in value.split(",") if nation.strip()
    ))
    if any(not _NATION_PATTERN.fullmatch(nation) for nation in nations):
        raise vol.Invalid("Enter comma-separated three-letter nation codes.")
    return ",".join(nations)


class IbuBiathlonConfigFlow(ConfigFlow, domain=DOMAIN):
    """Configure the IBU Biathlon integration."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(
        _config_entry: ConfigEntry,
    ) -> OptionsFlowWithReload:
        """Create an options flow for an existing entry."""
        return IbuBiathlonOptionsFlow()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Validate API access and create the integration entry."""
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()

        errors: dict[str, str] = {}
        if user_input is not None:
            client = IbuBiathlonApiClient(async_get_clientsession(self.hass))
            try:
                await client.async_get_seasons()
            except IbuApiError:
                errors["base"] = "cannot_connect"
            else:
                return self.async_create_entry(title="IBU Biathlon", data={})

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({}),
            errors=errors,
        )


class IbuBiathlonOptionsFlow(OptionsFlowWithReload):
    """Configure result display limits and favorite nations."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Save integration display options."""
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        schema = vol.Schema(
            {
                vol.Optional(
                    CONF_FAVORITE_NATIONS,
                    default=self.config_entry.options.get(
                        CONF_FAVORITE_NATIONS, ""
                    ),
                ): vol.All(str, _normalize_favorite_nations),
                vol.Optional(
                    CONF_TOP_RESULTS,
                    default=self.config_entry.options.get(CONF_TOP_RESULTS, 15),
                ): vol.All(vol.Coerce(int), vol.Range(min=1, max=25)),
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)

