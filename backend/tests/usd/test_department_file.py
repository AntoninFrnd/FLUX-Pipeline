"""A native export becomes a department file, compared with the settings of the project."""

from __future__ import annotations

import unittest

from pxr import Sdf

from tests.usd._project import UsdProjectTestCase, export, model, rig


class PrepareDepartmentTests(UsdProjectTestCase):
    def codes(self, department, text):
        findings = self.prepare(department, text)[1]
        return [(finding.level.value, finding.code) for finding in findings]

    def test_good_export_has_no_problem(self):
        self.assertEqual(self.codes("model", model()), [])

    def test_result_holds_only_what_the_department_owns(self):
        layer = Sdf.Layer.OpenAsAnonymous(str(self.prepare("rig", rig())[0]))
        self.assertEqual(layer.GetPrimAtPath("/hero/skel").typeName, "Skeleton")
        self.assertEqual(layer.GetPrimAtPath("/hero/body").specifier, Sdf.SpecifierOver)

    def test_unit_of_maya_is_reported_against_the_project(self):
        self.assertEqual(self.codes("model", model(unit=0.01)), [("warning", "metersPerUnit")])

    def test_animated_file_at_another_rate_is_blocking(self):
        # A camera: the time samples of a model are removed, and a still file takes the rate of the project.
        camera = 'def Camera "shotCam" {\nfloat focalLength.timeSamples = {\n1: 35,\n10: 50\n}\n}'
        self.assertIn(("blocking", "fps"), self.codes("camera", export(camera, fps=24)))


if __name__ == "__main__":
    unittest.main()
