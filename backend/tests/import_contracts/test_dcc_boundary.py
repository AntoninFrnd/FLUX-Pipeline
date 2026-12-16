"""DCC boundary (bricks step 5): the import-linter contract features-reach-dcc-through-api must
list every child of the dcc package except api, so a new driver cannot slip past it; and the
features never reach a driver by a module-name string (invisible to import-linter)."""

from __future__ import annotations

import configparser
import re
import unittest
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[2]
_SECTION = "importlinter:contract:features-reach-dcc-through-api"


class DccBoundaryTests(unittest.TestCase):
    def test_contract_lists_every_dcc_child(self) -> None:
        cfg = configparser.ConfigParser()
        cfg.read(_BACKEND / ".importlinter", encoding="utf-8")
        listed = {m.strip() for m in cfg[_SECTION]["forbidden_modules"].split() if m.strip()}
        children = set()
        for p in (_BACKEND / "dcc").iterdir():
            if p.name in ("__init__.py", "api.py", "__pycache__"):
                continue
            if p.suffix == ".py" or (p.is_dir() and (p / "__init__.py").is_file()):
                children.add(f"dcc.{p.stem}")
        self.assertEqual(children - listed, set(), "dcc child missing from the contract")
        self.assertNotIn("dcc.api", listed)

    def test_no_driver_lookup_by_string_in_features(self) -> None:
        pattern = re.compile(r"""["']dcc\.[a-z_]+""")
        offenders = [p.relative_to(_BACKEND).as_posix() for p in (_BACKEND / "features").rglob("*.py")
                     if pattern.search(p.read_text(encoding="utf-8", errors="replace"))]
        self.assertEqual(offenders, [])


class DccApiResolvesTests(unittest.TestCase):
    """Every name dcc.api resolves at call time exists (a typo would only fail live)."""

    def test_autostart_of_every_dcc_key(self) -> None:
        from dcc import api
        for key in ("houdini", "maya", "nuke", "zbrush", "substance_painter", "mari",
                    "substance_designer", "marvelous", "unreal"):
            mod = api.autostart(key)
            self.assertTrue(callable(getattr(mod, "install", None)), key)
            self.assertTrue(callable(getattr(mod, "uninstall", None)), key)
        for key, attrs in (("maya", ("_get_maya_app_dir", "_discover_startup_files")),
                           ("nuke", ("_nuke_home",)), ("mari", ("_INIT_NAME", "_scripts_dirs")),
                           ("zbrush", ("_find_zbrush_data_dirs",)), ("marvelous", ("pylib_dir",)),
                           ("unreal", ("engine_association",)),
                           ("houdini", ("all_user_prefs_dirs", "find_traces", "purge_prefs_dir"))):
            for attr in attrs:
                self.assertTrue(hasattr(api.autostart(key), attr), f"{key}.{attr}")
        self.assertEqual(api.startup_files("zbrush"), [])

    def test_houdini_and_presets(self) -> None:
        from dcc import api
        from features.shelf_manager.api import HDA_BUILDS
        for target, *_ in HDA_BUILDS:
            module, func = target.split(":")
            self.assertTrue(callable(api.houdini_hda_builder(module, func)), target)
        for module in ("flux_render_hda", "flux_sequence_hda", "flux_shot_switch_hda"):
            self.assertIn("__TOKEN__", api.houdini_hda_build_code(module, "__TOKEN__"))
        self.assertIsInstance(api.houdini_hda_module_functions("flux_sequence_hda"), str)
        self.assertTrue(hasattr(api.houdini_client(), "run"))
        presets = __import__("dcc.substance_painter.presets", fromlist=["x"])
        for name in ("bundled_presets", "find_installed_presets", "remove_presets"):
            self.assertTrue(callable(getattr(presets, name)), name)
        self.assertIsInstance(api.documents_dir(), Path)


if __name__ == "__main__":
    unittest.main()
