# test_nuke_bridge.py — Nuke import/publish helpers (V6 B1), no Nuke needed.
#
# The Nuke-side code is a pure string builder and the orchestration talks to the
# generic run(code) bridge, so both are testable by asserting the generated code
# and by mocking the bridge client + the publisher.

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from dcc.nuke import flux_nuke_menu, nuke_import, nuke_publish


class BuildReadNodeCode(unittest.TestCase):
    def test_single_file(self):
        code = nuke_import.build_read_node_code("C:\\proj\\CHAR_REN_HERO_null_LIVE.exr")
        self.assertIn("nuke.nodes.Read(file=", code)
        self.assertIn("C:/proj/CHAR_REN_HERO_null_LIVE.exr", code)  # backslashes normalised
        self.assertIn("'colorspace'", code)
        self.assertIn('"rendering"', code)                          # project default
        self.assertIn("result = _r.name()", code)
        self.assertNotIn("first", code)                             # no range for a still

    def test_sequence_sets_frame_range(self):
        code = nuke_import.build_read_node_code("/p/seq.%04d.exr", first=1001, last=1050)
        self.assertIn("'first'].setValue(1001)", code)
        self.assertIn("'last'].setValue(1050)", code)

    def test_custom_colorspace(self):
        code = nuke_import.build_read_node_code("/p/x.exr", colorspace="ACES - ACEScg")
        self.assertIn('"ACES - ACEScg"', code)


_ENTITY = {"type": "char", "name": "hero", "ep": "", "seq": "", "shot": "",
           "step": "comp", "task": "main", "variant": "main"}


class ImportPickedFile(unittest.TestCase):
    """What the Folder Manager sends: the file under the mouse."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.project = Path(folder.name)

    def _file(self, rel: str, text: str = "x") -> str:
        path = self.project / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return rel

    def _import(self, rel: str) -> tuple[dict, str]:
        with mock.patch("core.paths.get_project_path", return_value=self.project), \
             mock.patch.object(nuke_import.nuke_client, "run", return_value={"ok": True, "result": "n"}) as run:
            answer = nuke_import.import_path_into_nuke("proj", rel)
        return answer, run.call_args[0][0] if run.called else ""

    def test_one_frame_brings_its_whole_sequence(self):
        self._file("v001/x_v001.1001.exr")
        _answer, code = self._import(self._file("v001/x_v001.1003.exr"))
        self.assertIn("x_v001.%04d.exr", code)
        self.assertIn("'last'].setValue(1003)", code)

    def test_a_link_brings_the_sequence_it_names(self):
        self._file("v001/x_v001.1001.exr")
        link = '{"target": "../v001/", "pattern": "x_v001.%04d.exr"}'
        _answer, code = self._import(self._file("live/x_live.exr.link", link))
        self.assertIn("v001/x_v001.%04d.exr", code)

    def test_a_script_is_pasted_and_a_geometry_read(self):
        self.assertIn("nuke.nodePaste(", self._import(self._file("comp.nk"))[1])
        self.assertIn("nuke.nodes.ReadGeo2(", self._import(self._file("hero.abc"))[1])

    def test_a_missing_file_never_reaches_nuke(self):
        answer, code = self._import("gone.exr")
        self.assertFalse(answer["ok"])
        self.assertEqual(code, "")


class ImportIntoNuke(unittest.TestCase):
    def test_resolves_then_creates_read(self):
        with mock.patch("core.paths.get_project_path", return_value=Path("/proj")), \
             mock.patch(
                 "features.importer.api.resolve_import_path",
                 return_value={"ok": True, "path": "/proj/x_live.exr", "ext": ".exr"},
             ), \
             mock.patch.object(nuke_import.nuke_client, "run",
                               return_value={"ok": True, "result": "Read1"}) as run:
            out = nuke_import.import_into_nuke("proj", _ENTITY, "live")
        self.assertEqual(out, {"ok": True, "node": "Read1", "path": "/proj/x_live.exr"})
        self.assertIn("nuke.nodes.Read", run.call_args[0][0])

    def test_unresolved_path_does_not_call_nuke(self):
        with mock.patch("core.paths.get_project_path", return_value=Path("/proj")), \
             mock.patch(
                 "features.importer.api.resolve_import_path",
                 return_value={"ok": False, "error": "nope"},
             ), \
             mock.patch.object(nuke_import.nuke_client, "run") as run:
            out = nuke_import.import_into_nuke("proj", _ENTITY, "live")
        self.assertFalse(out["ok"])
        run.assert_not_called()


class BuildWriteExportCode(unittest.TestCase):
    def test_creates_write_on_selected_node_and_executes(self):
        code = nuke_publish.build_write_export_code("/p/x_LIVE.exr")
        self.assertIn("nuke.selectedNodes()", code)             # acts on the selection
        self.assertIn("nuke.nodes.Write(inputs=[_src]", code)   # creates a Write
        self.assertIn("/p/x_LIVE.exr", code)
        self.assertIn('"color_picking"', code)                  # project default colorspace
        self.assertIn("nuke.execute(_w", code)                  # renders it
        self.assertIn("nuke.delete(_w)", code)                  # cleans up the temp Write

    def test_named_node_and_options(self):
        code = nuke_publish.build_write_export_code(
            "/p/x.exr", options={"datatype": "16 bit half", "compression": "Zip (1 scanline)"},
            first=1001, last=1010, node_name="Merge1",
        )
        self.assertIn('nuke.toNode("Merge1")', code)
        self.assertIn('_w["datatype"].setValue("16 bit half")', code)
        self.assertIn("nuke.execute(_w, 1001, 1010)", code)

    def test_script_save_for_nk(self):
        code = nuke_publish.build_script_save_code("/p/comp_LIVE.nk")
        self.assertIn("nuke.scriptSaveAs(", code)
        self.assertIn("/p/comp_LIVE.nk", code)


class PublishFromNuke(unittest.TestCase):
    def test_resolves_dest_and_runs_write(self):
        with mock.patch("core.paths.get_project_path", return_value=Path("/proj")), \
             mock.patch("pathlib.Path.exists", return_value=True), \
             mock.patch.object(nuke_publish, "build_nuke_output_path",
                               return_value=(Path("/proj/dest/x_v003.exr"), 3)), \
             mock.patch("core.publish_store.resolve.resolve_publish_path",
                        return_value=Path("/proj/dest")), \
             mock.patch("pathlib.Path.mkdir"), \
             mock.patch("core.publish_store.publish_layout.finalize_rendered_version",
                        return_value=Path("/proj/dest/x_LIVE.exr")) as fin, \
             mock.patch("core.publish_store.publish_layout.rendered_problem", return_value=""), \
             mock.patch("core.publish_store.publish_layout.last_problem", return_value=""), \
             mock.patch("flux_naming.naming.get_base_name",
                        return_value="X_REN_HERO_null"), \
             mock.patch("features.activity.api.log_publish"), \
             mock.patch("core.publish_store.modif_log.append_log"), \
             mock.patch.object(nuke_publish.nuke_client, "run",
                               return_value={"ok": True, "result": "/proj/dest/x_v003.exr"}) as run:
            out = nuke_publish.publish_from_nuke("PROJ", "X_REN_HERO_null", ".exr")
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["path"], str(Path("/proj/dest/x_LIVE.exr")))
        self.assertEqual(out["version"], 3)
        self.assertIn("nuke.nodes.Write", run.call_args[0][0])   # a Write was authored
        self.assertIn("/proj/dest/x_v003.exr", run.call_args[0][0])  # renders the version
        fin.assert_called_once()

    def test_failed_render_discards_version(self):
        with mock.patch("core.paths.get_project_path", return_value=Path("/proj")), \
             mock.patch("pathlib.Path.exists", return_value=True), \
             mock.patch.object(nuke_publish, "build_nuke_output_path",
                               return_value=(Path("/proj/dest/x_v003.exr"), 3)), \
             mock.patch("core.publish_store.resolve.resolve_publish_path",
                        return_value=Path("/proj/dest")), \
             mock.patch("pathlib.Path.mkdir"), \
             mock.patch("core.publish_store.publish_layout.discard_rendered_version") as disc, \
             mock.patch("core.publish_store.publish_layout.finalize_rendered_version") as fin, \
             mock.patch.object(nuke_publish.nuke_client, "run",
                               return_value={"ok": False, "error": "boom"}):
            out = nuke_publish.publish_from_nuke("PROJ", "X_REN_HERO_null", ".exr")
        self.assertFalse(out["ok"])
        disc.assert_called_once()
        fin.assert_not_called()

    def test_unresolved_path_does_not_run(self):
        with mock.patch("core.paths.get_project_path", return_value=Path("/proj")), \
             mock.patch("pathlib.Path.exists", return_value=True), \
             mock.patch.object(nuke_publish, "build_nuke_output_path", return_value=(None, None)), \
             mock.patch.object(nuke_publish.nuke_client, "run") as run:
            out = nuke_publish.publish_from_nuke("PROJ", "bad", ".exr")
        self.assertFalse(out["ok"])
        run.assert_not_called()


class NukeMenuHelpers(unittest.TestCase):
    def test_backend_url(self):
        self.assertEqual(flux_nuke_menu.backend_url("/dcc/nuke/publish"),
                         "http://127.0.0.1:8765/dcc/nuke/publish")
        self.assertEqual(flux_nuke_menu.backend_url("dcc/nuke/import"),
                         "http://127.0.0.1:8765/dcc/nuke/import")

    def test_format_token_matches_backend(self):
        from flux_naming.naming import format_token
        for raw in ("CHAR", "Big Rock_01", "oldTree", "éclair 2", "a-b c", ""):
            self.assertEqual(flux_nuke_menu.format_token(raw), format_token(raw), raw)

    def test_entity_asset_clears_shot_slots(self):
        ent = flux_nuke_menu.entity_from_values(
            {"type": "CHAR", "name": "Hero", "seq": "", "shot": "10", "step": "comp", "task": "main"})
        self.assertEqual((ent["type"], ent["name"], ent["shot"], ent["variant"]), ("char", "hero", "", "main"))
        self.assertEqual(flux_nuke_menu.missing_fields(ent), [])

    def test_entity_shot_clears_asset_slots(self):
        ent = flux_nuke_menu.entity_from_values(
            {"type": "char", "seq": "010", "shot": "0020", "step": "comp", "task": ""})
        self.assertEqual((ent["type"], ent["seq"], ent["shot"]), ("", "010", "0020"))
        self.assertEqual(flux_nuke_menu.missing_fields(ent), ["task"])

    def test_compose_filename_parses_back(self):
        from flux_naming.naming import parse_filename
        asset = flux_nuke_menu.entity_from_values(
            {"type": "char", "name": "hero", "step": "comp", "task": "main", "variant": "red"})
        name = flux_nuke_menu.compose_filename("My Proj", asset)
        self.assertEqual(name, "myProj_char_hero_comp_main_red")
        parsed = parse_filename(name)
        self.assertEqual((parsed["type"], parsed["name"], parsed["variant"]), ("char", "hero", "red"))

        shot = flux_nuke_menu.entity_from_values(
            {"ep": "001", "seq": "010", "shot": "0020", "step": "comp", "task": "main"})
        name = flux_nuke_menu.compose_filename("proj", shot)
        self.assertEqual(name, "proj_ep001_sq010_sh0020_comp_main_main")
        parsed = parse_filename(name)
        self.assertEqual((parsed["ep"], parsed["seq"], parsed["shot"], parsed["is_shot"]),
                         ("001", "010", "0020", True))


if __name__ == "__main__":
    unittest.main()
