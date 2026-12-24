# 2026-09-18: /stage gets the same FLUX Import HDA as /obj, placed on /assets/NAME.

from __future__ import annotations

import unittest


from dcc.houdini.hda import flux_importer_hda, flux_importer_lop_hda


class ImporterLop(unittest.TestCase):
    def test_the_generated_build_script_is_valid_python(self) -> None:
        code = flux_importer_lop_hda._build_code("C:/tmp/flux_importer_lop.hda")
        compile(code, "build_lop", "exec")
        self.assertIn('max_num_inputs=1', code)
        self.assertIn('chs("../prim_path")', code)

    def test_a_rebuild_keeps_the_settings_of_existing_nodes(self) -> None:
        # Live 2026-09-18: rebuilding reset every flux_importer to its defaults. The
        # snapshot must run before the new definition exists (createDigitalAsset).
        for code in (flux_importer_lop_hda._build_code("x.hda"),
                     flux_importer_hda._build_code("x.hda")):
            compile(code, "build", "exec")
            self.assertLess(code.index("_flux_keep = {}"), code.index("createDigitalAsset"))
            self.assertGreater(code.index("for _flux_path, _vals in _flux_keep.items()"),
                               code.index("installFile"))

    def test_the_lop_importer_can_show_the_full_geometry(self) -> None:
        code = flux_importer_lop_hda._build_code("x.hda")
        self.assertIn('"geo_display"', code)
        self.assertIn("/geo/proxy", code)


if __name__ == "__main__":
    unittest.main()
