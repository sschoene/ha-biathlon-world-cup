"""Selectors for IBU Biathlon seasons, events, races, cups, and table pages."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import BiathlonDataUpdateCoordinator
from .models import Cup, Race

_DISCIPLINES = {
    "SP": "Sprint",
    "PU": "Pursuit",
    "IN": "Individual",
    "MS": "Mass start",
    "RL": "Relay",
    "SR": "Single mixed relay",
}
_CATEGORIES = {"SM": "Men", "SW": "Women", "MX": "Mixed"}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up IBU Biathlon selectors."""
    coordinator: BiathlonDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        [
            SeasonSelect(coordinator, entry),
            EventSelect(coordinator, entry),
            RaceSelect(coordinator, entry),
            CupSelect(coordinator, entry),
            ResultsPageSelect(coordinator, entry),
            StandingsPageSelect(coordinator, entry),
        ]
    )


class BiathlonSelect(
    CoordinatorEntity[BiathlonDataUpdateCoordinator], SelectEntity
):
    """Common behavior for coordinator-backed biathlon selectors."""

    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: BiathlonDataUpdateCoordinator,
        entry: ConfigEntry,
        key: str,
    ) -> None:
        """Initialize the entity."""
        super().__init__(coordinator)
        self.entity_id = f"select.{DOMAIN}_{key}"
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_translation_key = key

    @staticmethod
    def _require_option(option: str, options: dict[str, str]) -> str:
        try:
            return options[option]
        except KeyError as err:
            raise HomeAssistantError(f"Unknown IBU Biathlon option: {option}") from err


class SeasonSelect(BiathlonSelect):
    """Select the current or a historical season."""

    def __init__(
        self, coordinator: BiathlonDataUpdateCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator, entry, "season")

    @property
    def _season_options(self) -> dict[str, str]:
        return {
            _option_label(season.name, season.season_id): season.season_id
            for season in self.coordinator.available_seasons
        }

    @property
    def options(self) -> list[str]:
        return list(self._season_options)

    @property
    def current_option(self) -> str | None:
        return next(
            (
                label
                for label, season_id in self._season_options.items()
                if season_id == self.coordinator.selected_season_id
            ),
            None,
        )

    async def async_select_option(self, option: str) -> None:
        await self.coordinator.async_select_season(
            self._require_option(option, self._season_options)
        )


class EventSelect(BiathlonSelect):
    """Select an event from the selected season."""

    def __init__(
        self, coordinator: BiathlonDataUpdateCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator, entry, "event")

    @property
    def _event_options(self) -> dict[str, str]:
        return {
            _option_label(event.description or event.organizer, event.event_id):
            event.event_id
            for event in self.coordinator.selected_season_data.events
        }

    @property
    def options(self) -> list[str]:
        return list(self._event_options)

    @property
    def current_option(self) -> str | None:
        return next(
            (
                label
                for label, event_id in self._event_options.items()
                if event_id == self.coordinator.selected_event_id
            ),
            None,
        )

    async def async_select_option(self, option: str) -> None:
        await self.coordinator.async_select_event(
            self._require_option(option, self._event_options)
        )


class RaceSelect(BiathlonSelect):
    """Select a race from the selected event."""

    def __init__(
        self, coordinator: BiathlonDataUpdateCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator, entry, "race")

    @property
    def _race_options(self) -> dict[str, str]:
        races = tuple(
            race
            for race in self.coordinator.selected_season_data.races
            if race.event_id == self.coordinator.selected_event_id
        )
        return {
            _option_label(_race_label(race), race.race_id): race.race_id
            for race in races
        }

    @property
    def options(self) -> list[str]:
        return list(self._race_options)

    @property
    def current_option(self) -> str | None:
        return next(
            (
                label
                for label, race_id in self._race_options.items()
                if race_id == self.coordinator.selected_race_id
            ),
            None,
        )

    async def async_select_option(self, option: str) -> None:
        await self.coordinator.async_select_race(
            self._require_option(option, self._race_options)
        )


class CupSelect(BiathlonSelect):
    """Select the overall, discipline, relay, or nation standings table."""

    def __init__(
        self, coordinator: BiathlonDataUpdateCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator, entry, "cup")

    @property
    def _cup_options(self) -> dict[str, str]:
        return {
            _option_label(_cup_label(cup), cup.cup_id): cup.cup_id
            for cup in self.coordinator.selected_season_data.cups
        }

    @property
    def options(self) -> list[str]:
        return list(self._cup_options)

    @property
    def current_option(self) -> str | None:
        return next(
            (
                label
                for label, cup_id in self._cup_options.items()
                if cup_id == self.coordinator.selected_cup_id
            ),
            None,
        )

    async def async_select_option(self, option: str) -> None:
        await self.coordinator.async_select_cup(
            self._require_option(option, self._cup_options)
        )


class ResultsPageSelect(BiathlonSelect):
    """Select a page of the currently selected race results."""

    def __init__(
        self, coordinator: BiathlonDataUpdateCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator, entry, "results_page")

    @property
    def options(self) -> list[str]:
        return [
            str(page)
            for page in range(1, self.coordinator.results_page_count + 1)
        ]

    @property
    def current_option(self) -> str:
        return str(self.coordinator.selected_results_page)

    async def async_select_option(self, option: str) -> None:
        if option not in self.options:
            raise HomeAssistantError(f"Unknown IBU results page: {option}")
        self.coordinator.async_select_results_page(int(option))


class StandingsPageSelect(BiathlonSelect):
    """Select a page of the currently selected standings table."""

    def __init__(
        self, coordinator: BiathlonDataUpdateCoordinator, entry: ConfigEntry
    ) -> None:
        super().__init__(coordinator, entry, "standings_page")

    @property
    def options(self) -> list[str]:
        return [
            str(page)
            for page in range(1, self.coordinator.standings_page_count + 1)
        ]

    @property
    def current_option(self) -> str:
        return str(self.coordinator.selected_standings_page)

    async def async_select_option(self, option: str) -> None:
        if option not in self.options:
            raise HomeAssistantError(f"Unknown IBU standings page: {option}")
        self.coordinator.async_select_standings_page(int(option))


def _option_label(name: str, identifier: str) -> str:
    """Keep labels identifiable even if API descriptions are duplicated."""
    return f"{name or identifier} [{identifier}]"


def _race_label(race: Race) -> str:
    parts = (
        race.description or race.location,
        _DISCIPLINES.get(race.discipline_id, race.discipline_id),
        _CATEGORIES.get(race.category_id, race.category_id),
    )
    return " - ".join(part for part in parts if part)


def _cup_label(cup: Cup) -> str:
    parts = (
        cup.name or cup.short_name,
        _CATEGORIES.get(cup.category_id, cup.category_id),
        _DISCIPLINES.get(cup.discipline_id, cup.discipline_id),
    )
    return " - ".join(part for part in parts if part)
