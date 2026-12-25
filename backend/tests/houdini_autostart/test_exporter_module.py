"""FLUX Export: the module of the HDA defines every callback the HDA calls, once.

Regression: a bad splice left two MODULE_FUNCTIONS assignments; the second (pre ADR 0097, CLASS /
INSTANCE menus) won, so menu_step / menu_ep / _base were missing in Houdini.
"""
import ast
import re
import unittest

from dcc.houdini.hda import flux_exporter_hda as exporter


def _defs(source: str) -> list[str]:
    return [n.name for n in ast.parse(source).body if isinstance(n, ast.FunctionDef)]


class TestExporterModule(unittest.TestCase):
    def test_one_module_text(self):
        with open(exporter.__file__, encoding="utf-8") as fh:
            self.assertEqual(len(re.findall(r"^MODULE_FUNCTIONS\b", fh.read(), re.M)), 1)

    def test_no_duplicate_function(self):
        names = _defs(exporter.MODULE_FUNCTIONS)
        self.assertEqual(sorted(n for n in set(names) if names.count(n) > 1), [])

    def test_every_callback_of_the_interface_is_defined(self):
        build = exporter._build_code("x.hda", "Object")
        interface = build.split("_ptg = hou.ParmTemplateGroup()", 1)[1]
        menus = re.findall(r"'?\"(menu_[a-z]+)\"", interface)
        callbacks = re.findall(r"hou\.phm\(\)\.(\w+)\(", build.split("_CB = ", 1)[1])
        self.assertTrue(menus)
        self.assertTrue(callbacks)
        self.assertEqual(sorted(set(menus + callbacks) - set(_defs(exporter.MODULE_FUNCTIONS))), [])

    def test_a_loaded_scene_gets_its_project_back_as_job(self):
        source = exporter.MODULE_FUNCTIONS
        self.assertIn("flux_set_job(hou.hipFile.path())", source[source.index("def on_loaded(node)"):])

    def test_no_pre_0097_menu(self):
        served = set(_defs(exporter.MODULE_FUNCTIONS))
        self.assertFalse({"menu_class", "menu_instance", "_filename"} & served)
        self.assertNotIn('"CLASS"', exporter.MODULE_FUNCTIONS)

    def test_the_frame_range_is_read_whatever_houdini_names_its_two_values(self):
        served = exporter.MODULE_FUNCTIONS
        self.assertIn('evalParmTuple("frange")', served)
        self.assertNotIn('evalParm("frange', served)
