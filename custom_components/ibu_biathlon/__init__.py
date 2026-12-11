"""Set up the IBU Biathlon integration."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .api import IbuBiathlonApiClient
from .const import DOMAIN

if TYPE_CHECKING:
    from homeassistant.config_entries import ConfigEntry
    from homeassistant.core import HomeAssistant


async def async_setup(hass: HomeAssistant, config: dict[str, Any]) -> bool:
    """Set up the integration."""
    hass.data.setdefault(DOMAIN, {})
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up an IBU Biathlon config entry."""
    from homeassistant.const import Platform
    from homeassistant.helpers.aiohttp_client import async_get_clientsession

    from .coordinator import BiathlonDataUpdateCoordinator

    coordinator = BiathlonDataUpdateCoordinator(
        hass,
        IbuBiathlonApiClient(async_get_clientsession(hass)),
        entry,
    )
    await coordinator.async_config_entry_first_refresh()
    await coordinator.async_initialize_selection()
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    await hass.config_entries.async_forward_entry_setups(
        entry, [Platform.SENSOR, Platform.SELECT]
    )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload an IBU Biathlon config entry."""
    from homeassistant.const import Platform

    if not await hass.config_entries.async_unload_platforms(
        entry, [Platform.SENSOR, Platform.SELECT]
    ):
        return False
    hass.data[DOMAIN].pop(entry.entry_id)
    return True

