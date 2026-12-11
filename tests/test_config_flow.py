"""Regression tests for the options form using Home Assistant's serializer."""

import importlib
import importlib.util
import sys
import types
import unittest
from unittest.mock import patch


HAS_PROBATIO = importlib.util.find_spec("probatio") is not None


@unittest.skipUnless(HAS_PROBATIO, "Probatio is required for options-form tests.")
class OptionsFlowTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        import probatio

        class ConfigFlow:
            def __init_subclass__(cls, **kwargs):
                super().__init_subclass__()

        class OptionsFlowWithReload:
            def async_show_form(self, **kwargs):
                return {"type": "form", **kwargs}

            def async_create_entry(self, **kwargs):
                return {"type": "create_entry", **kwargs}

        homeassistant = types.ModuleType("homeassistant")
        homeassistant.__path__ = []
        entries = types.ModuleType("homeassistant.config_entries")
        entries.ConfigEntry = type("ConfigEntry", (), {})
        entries.ConfigFlow = ConfigFlow
        entries.ConfigFlowResult = dict
        entries.OptionsFlowWithReload = OptionsFlowWithReload
        core = types.ModuleType("homeassistant.core")
        core.callback = lambda function: function
        helpers = types.ModuleType("homeassistant.helpers")
        helpers.__path__ = []
        aiohttp_client = types.ModuleType("homeassistant.helpers.aiohttp_client")
        aiohttp_client.async_get_clientsession = lambda hass: None
        modules = {
            "voluptuous": probatio,
            "homeassistant": homeassistant,
            "homeassistant.config_entries": entries,
            "homeassistant.core": core,
            "homeassistant.helpers": helpers,
            "homeassistant.helpers.aiohttp_client": aiohttp_client,
        }
        if "aiohttp" not in sys.modules and importlib.util.find_spec("aiohttp") is None:
            aiohttp = types.ModuleType("aiohttp")
            aiohttp.ClientError = type("ClientError", (Exception,), {})
            modules["aiohttp"] = aiohttp
        self.module_patcher = patch.dict(sys.modules, modules)
        self.module_patcher.start()
        self.addCleanup(self.module_patcher.stop)
        sys.modules.pop("custom_components.ibu_biathlon.config_flow", None)
        self.addCleanup(
            sys.modules.pop, "custom_components.ibu_biathlon.config_flow", None
        )
        self.flow_module = importlib.import_module(
            "custom_components.ibu_biathlon.config_flow"
        )
        self.flow = self.flow_module.IbuBiathlonOptionsFlow()
        self.flow.config_entry = types.SimpleNamespace(options={})

    async def test_form_serializes_with_home_assistant_serializer(self):
        import probatio

        form = await self.flow.async_step_init()
        fields = probatio.to_field_list(form["data_schema"])

        self.assertEqual(
            {field["name"] for field in fields},
            {"favorite_nations", "top_results"},
        )
        with self.assertRaises(probatio.Invalid):
            form["data_schema"]({"top_results": 26})

    async def test_normalizes_and_validates_favorites(self):
        result = await self.flow.async_step_init(
            {"favorite_nations": " nor, SWE, nor ", "top_results": 10}
        )
        self.assertEqual(result["data"]["favorite_nations"], "NOR,SWE")
        self.assertEqual(result["data"]["top_results"], 10)

        invalid = await self.flow.async_step_init(
            {"favorite_nations": "NOR,XX", "top_results": 10}
        )
        self.assertEqual(invalid["type"], "form")
        self.assertEqual(
            invalid["errors"]["favorite_nations"], "invalid_favorite_nations"
        )
        self.assertEqual(invalid["data_schema"]({})["top_results"], 10)
        self.assertEqual(
            invalid["data_schema"]({})["favorite_nations"], "NOR,XX"
        )

        empty = await self.flow.async_step_init({"top_results": 15})
        self.assertEqual(empty["data"]["favorite_nations"], "")


if __name__ == "__main__":
    unittest.main()
