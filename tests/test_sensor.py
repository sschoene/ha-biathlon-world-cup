"""Tests for sensor attribute limits without a Home Assistant installation."""

import json
import sys
import types
import unittest


def install_sensor_test_doubles():
    homeassistant = sys.modules.get("homeassistant")
    if homeassistant is None:
        homeassistant = types.ModuleType("homeassistant")
        homeassistant.__path__ = []
        sys.modules["homeassistant"] = homeassistant

    config_entries = sys.modules.get("homeassistant.config_entries")
    if config_entries is None:
        config_entries = types.ModuleType("homeassistant.config_entries")
        config_entries.ConfigEntry = type("ConfigEntry", (), {})
        sys.modules["homeassistant.config_entries"] = config_entries
    core = sys.modules.get("homeassistant.core")
    if core is None:
        core = types.ModuleType("homeassistant.core")
        core.HomeAssistant = type("HomeAssistant", (), {})
        sys.modules["homeassistant.core"] = core
    helpers = sys.modules.get("homeassistant.helpers")
    if helpers is None:
        helpers = types.ModuleType("homeassistant.helpers")
        helpers.__path__ = []
        sys.modules["homeassistant.helpers"] = helpers

    components = types.ModuleType("homeassistant.components")
    components.__path__ = []
    sensor = types.ModuleType("homeassistant.components.sensor")
    sensor.SensorEntity = type("SensorEntity", (), {})
    select = types.ModuleType("homeassistant.components.select")
    select.SelectEntity = type("SelectEntity", (), {})

    exceptions = types.ModuleType("homeassistant.exceptions")

    class HomeAssistantError(Exception):
        pass

    exceptions.HomeAssistantError = HomeAssistantError

    entity_platform = types.ModuleType("homeassistant.helpers.entity_platform")
    entity_platform.AddEntitiesCallback = object
    update_coordinator = sys.modules.get(
        "homeassistant.helpers.update_coordinator"
    )
    if update_coordinator is None:
        update_coordinator = types.ModuleType(
            "homeassistant.helpers.update_coordinator"
        )

        class UpdateFailed(Exception):
            pass

        class DataUpdateCoordinator:
            def __class_getitem__(cls, item):
                return cls

            def __init__(
                self, hass, logger, *, config_entry, name, update_interval,
                always_update,
            ):
                self.config_entry = config_entry
                self.data = None

        update_coordinator.DataUpdateCoordinator = DataUpdateCoordinator
        update_coordinator.UpdateFailed = UpdateFailed

    class CoordinatorEntity:
        def __class_getitem__(cls, item):
            return cls

        def __init__(self, coordinator):
            self.coordinator = coordinator

    update_coordinator.CoordinatorEntity = CoordinatorEntity

    util = types.ModuleType("homeassistant.util")
    util.__path__ = []
    dt = types.ModuleType("homeassistant.util.dt")
    util.dt = dt
    sys.modules.update(
        {
            "homeassistant.components": components,
            "homeassistant.components.sensor": sensor,
            "homeassistant.components.select": select,
            "homeassistant.exceptions": exceptions,
            "homeassistant.helpers.entity_platform": entity_platform,
            "homeassistant.helpers.update_coordinator": update_coordinator,
            "homeassistant.util": util,
            "homeassistant.util.dt": dt,
        }
    )


try:
    import homeassistant.components.sensor  # noqa: F401
except ModuleNotFoundError:
    HAS_HOME_ASSISTANT = False
    install_sensor_test_doubles()
else:
    HAS_HOME_ASSISTANT = True

from custom_components.ibu_biathlon.sensor import (  # noqa: E402
    MAX_SENSOR_ATTRIBUTE_BYTES,
    _fit_list_attributes,
    async_setup_entry as setup_sensors,
)
from custom_components.ibu_biathlon.select import (  # noqa: E402
    async_setup_entry as setup_selects,
)


class SensorAttributeTests(unittest.TestCase):
    def test_large_utf8_lists_are_trimmed_with_visible_truncation(self):
        attributes = {"results": [{"name": "Björk" * 250} for _ in range(30)]}

        fitted = _fit_list_attributes(attributes, ("results",))

        serialized = json.dumps(
            fitted, ensure_ascii=False, separators=(",", ":")
        ).encode("utf-8")
        self.assertLessEqual(len(serialized), MAX_SENSOR_ATTRIBUTE_BYTES)
        self.assertLess(len(fitted["results"]), 30)
        self.assertTrue(fitted["results_truncated"])
        self.assertTrue(fitted["attribute_data_truncated"])

    def test_unshrinkable_attributes_raise_explicit_error(self):
        from homeassistant.exceptions import HomeAssistantError

        with (
            self.assertLogs(
                "custom_components.ibu_biathlon.sensor", level="ERROR"
            ),
            self.assertRaises(HomeAssistantError),
        ):
            _fit_list_attributes({"description": "x" * 20_000}, ("results",))


@unittest.skipIf(HAS_HOME_ASSISTANT, "These tests use Home Assistant test doubles.")
class EntityIdTests(unittest.IsolatedAsyncioTestCase):
    async def test_platforms_suggest_language_independent_ids(self):
        entry = types.SimpleNamespace(entry_id="entry")
        hass = types.SimpleNamespace(data={"ibu_biathlon": {"entry": object()}})
        sensors = []
        selects = []
        await setup_sensors(hass, entry, sensors.extend)
        await setup_selects(hass, entry, selects.extend)

        self.assertEqual(len(sensors), 7)
        self.assertEqual(len(selects), 6)
        for domain, entities in (("sensor", sensors), ("select", selects)):
            self.assertEqual(len({entity.entity_id for entity in entities}), len(entities))
            for entity in entities:
                self.assertEqual(
                    entity.entity_id,
                    f"{domain}.ibu_biathlon_{entity._attr_translation_key}",
                )
                self.assertEqual(
                    entity._attr_unique_id,
                    f"entry_{entity._attr_translation_key}",
                )


if __name__ == "__main__":
    unittest.main()
