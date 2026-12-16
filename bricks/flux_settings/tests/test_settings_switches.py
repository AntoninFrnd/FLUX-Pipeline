"""Switch rules and the MachineSwitches service on fake prefs and a plain dict as environment."""

from __future__ import annotations

import unittest

from flux_settings import PREFS_KEY, SWITCHES, MachineSwitches, SettingError, check_value, env_text, known_switches


class FakePrefs:
    def __init__(self, stored=None):
        self.stored = stored or {}

    def get(self, key):
        return self.stored.get(key)

    def set(self, key, value):
        self.stored[key] = value


class SwitchRules(unittest.TestCase):
    def test_values_in_range_pass(self):
        self.assertIs(check_value("proxy_usd", False), False)
        self.assertEqual(check_value("publish_max_parallel", 3.0), 3)
        self.assertEqual(check_value("publish_max_mbps", 0), 0.0)
        self.assertEqual(check_value("houdini_autosave_minutes", 0), 0)
        self.assertEqual(check_value("houdini_backup_keep_days", 365), 365)
        self.assertEqual(check_value("proxy_reduction", 0.5), 0.5)
        self.assertIsNone(check_value("conform_tx", None))

    def test_bad_values_are_refused(self):
        bad = (
            ("nope", 1),
            ("proxy_usd", "yes"),
            ("proxy_reduction", 1.5),
            ("proxy_reduction", True),
            ("publish_max_parallel", 0),
            ("publish_max_parallel", 2.5),
            ("publish_max_mbps", -1),
            ("houdini_autosave_minutes", 121),
            ("houdini_backup_keep_days", -1),
        )
        for name, value in bad:
            with self.assertRaises(SettingError, msg=(name, value)):
                check_value(name, value)

    def test_setting_error_is_a_value_error(self):
        self.assertTrue(issubclass(SettingError, ValueError))

    def test_env_text(self):
        self.assertEqual(env_text("bool", True), "1")
        self.assertEqual(env_text("count", 4), "4")
        self.assertEqual(env_text("reduction", 0.75), "0.75")

    def test_known_switches_ignores_other_rows(self):
        self.assertEqual(known_switches({"proxy_usd": False, "other": 1}), {"proxy_usd": False})
        self.assertEqual(known_switches(["proxy_usd"]), {})
        self.assertEqual(known_switches(None), {})


class MachineSwitchesTests(unittest.TestCase):
    def make(self, stored=None, environment=None):
        self.prefs = FakePrefs(stored)
        self.environment = environment if environment is not None else {}
        return MachineSwitches(
            prefs=self.prefs,
            environment=self.environment,
            launch_environment={},
            effective_value=lambda name: self.environment.get(SWITCHES[name].env),
        )

    def test_save_applies_at_once_and_reads_back(self):
        switches = self.make()
        state = switches.save({"proxy_usd": False, "proxy_reduction": 0.75})
        self.assertEqual(self.environment["FLUX_PROXY_USD"], "0")
        self.assertEqual(self.environment["FLUX_PROXY_REDUCTION"], "0.75")
        self.assertEqual(state["proxy_usd"]["source"], "page")
        self.assertEqual(self.prefs.stored[PREFS_KEY], {"proxy_usd": False, "proxy_reduction": 0.75})

    def test_none_goes_back_to_the_launch_value(self):
        switches = self.make(environment={"FLUX_CONFORM_TX": "1"})
        switches.apply_saved()
        switches.save({"conform_tx": False})
        self.assertEqual(self.environment["FLUX_CONFORM_TX"], "0")
        state = switches.save({"conform_tx": None})
        self.assertEqual(self.environment["FLUX_CONFORM_TX"], "1")
        self.assertEqual(state["conform_tx"]["source"], "lancement")

    def test_none_without_launch_value_clears_the_env(self):
        switches = self.make()
        switches.save({"conform_tx": True})
        state = switches.save({"conform_tx": None})
        self.assertNotIn("FLUX_CONFORM_TX", self.environment)
        self.assertEqual(state["conform_tx"]["source"], "defaut")

    def test_a_refused_value_changes_nothing(self):
        switches = self.make()
        with self.assertRaises(SettingError):
            switches.save({"proxy_usd": True, "proxy_reduction": 2})
        self.assertEqual((self.prefs.stored, self.environment), ({}, {}))

    def test_apply_saved_skips_launch_vars_and_bad_rows(self):
        stored = {PREFS_KEY: {"proxy_usd": False, "portable_paths": False, "proxy_reduction": "x", "other": 1}}
        switches = self.make(stored, environment={"FLUX_PORTABLE_PATHS": "1"})
        self.assertEqual(switches.apply_saved(), ["proxy_usd"])
        self.assertEqual(self.environment, {"FLUX_PORTABLE_PATHS": "1", "FLUX_PROXY_USD": "0"})

    def test_prefs_entry_that_is_not_an_object(self):
        switches = self.make({PREFS_KEY: ["proxy_usd"]})
        self.assertEqual(switches.apply_saved(), [])
        self.assertIsNone(switches.read()["proxy_usd"]["saved"])


if __name__ == "__main__":
    unittest.main()
