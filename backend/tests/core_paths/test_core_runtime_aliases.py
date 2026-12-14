# backend/core keeps its old module names as aliases of flux_runtime during the bricks split:
# the same module object, so imports and patches through either name act on one module.

import importlib
import unittest

ALIASES = (
    ("core.logger", "flux_runtime.logs"),
    ("core.json_manager", "flux_runtime.json_files"),
    ("core.executors", "flux_runtime.pools"),
    ("core.host_lock", "flux_runtime.host_lock"),
)


class CoreAliasesTest(unittest.TestCase):
    def test_core_names_are_the_runtime_modules(self):
        for old, new in ALIASES:
            with self.subTest(old=old):
                self.assertIs(importlib.import_module(old), importlib.import_module(new))

    def test_from_import_reaches_the_runtime_function(self):
        from core.json_manager import write_json
        from flux_runtime.json_files import write_json as runtime_write_json

        self.assertIs(write_json, runtime_write_json)


if __name__ == "__main__":
    unittest.main()
