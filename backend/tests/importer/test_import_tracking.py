# X4 (ADR 0017, V9-06): the update button and the Maya side of import tracking. The tracking rules are tested
# in bricks/flux_importer (test_importer_tracking.py).

from __future__ import annotations

import unittest


class PipelineShelf(unittest.TestCase):
    def test_the_update_button_is_always_on_the_flux_shelf(self) -> None:
        from features.shelf_manager.shelf_core import build_flux_shelf_mel

        for ids in ([], ["flux_anim"], ["flux_anim", "adam_rig"]):
            mel = build_flux_shelf_mel(ids)
            self.assertEqual(mel.count("maya_update.update_imports()"), 1, ids)
            self.assertTrue(mel.rstrip().endswith("}"))

    def test_the_maya_side_module_is_importable_outside_maya(self) -> None:
        from dcc.maya import maya_update

        self.assertEqual(maya_update.TAG_ATTRS, ("flux_project", "flux_source", "flux_stamp", "flux_mode"))


if __name__ == "__main__":
    unittest.main()
