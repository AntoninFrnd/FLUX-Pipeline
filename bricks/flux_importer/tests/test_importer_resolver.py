"""ImportResolver over a fake publish store: folders vNNN/ and live/ in a temp project."""

from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from flux_importer import FileBrowser, ImportResolver, TtlCache, list_files_immediate, list_folders
from flux_importer.ui import cli
from flux_naming.tokens import build_default_tokens

_ASSET = {"type": "char", "name": "cecile", "step": "rig", "task": "rigging"}
_BASE = "proj_char_cecile_rig_rigging_main"


class FakeStore:
    """Publish folder = <project>/assets/<type>/<name>/<step>/<task>/<variant>; LIVE = live/<base>_live.<ext>."""

    def publish_folder(self, project_path, file_name):
        parts = file_name.split("_")
        if parts[3] == "nope":
            return None
        return project_path.joinpath("assets", parts[1], parts[2], parts[3], parts[4], parts[5])

    def live_extensions(self, folder, base):
        live = folder / "live"
        return (
            sorted(self.split_published_name(f.name)[1] for f in live.glob(f"{base}_live.*")) if live.is_dir() else []
        )

    def live_target(self, folder, base, extension):
        target = folder / "live" / f"{base}_live{extension}"
        return target if target.exists() else None

    def version_dirs(self, folder):
        if not folder.is_dir():
            return []
        return sorted((int(d.name[1:]), d) for d in folder.iterdir() if d.is_dir() and d.name[1:].isdigit())

    def split_published_name(self, name):
        stem, _, extension = name.partition(".")
        return stem, "." + extension if extension else ""

    def is_listed(self, name):
        return not name.endswith(".flux.json")


class Resolver(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.project = self.root / "proj"
        self.folder = self.project.joinpath("assets", "char", "cecile", "rig", "rigging", "main")
        self.resolver = ImportResolver(
            FakeStore(), lambda _project: build_default_tokens(), lambda: self.root, TtlCache()
        )

    def _write(self, rel, text="x"):
        file = self.folder / rel
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8")
        return file

    def test_nothing_published(self):
        self.assertEqual(self.resolver.available_versions(self.project, _ASSET), ["live"])
        self.assertIn("does not exist", self.resolver.resolve(self.project, _ASSET)["error"])
        self.assertIn("Cannot resolve", self.resolver.resolve(self.project, {**_ASSET, "step": "nope"})["error"])

    def test_versions_and_the_preferred_format(self):
        self._write(f"v001/{_BASE}_v001.abc")
        self._write(f"v002/{_BASE}_v002.usd")
        self._write(f"v002/{_BASE}_v002.ma")
        self._write(f"v002/{_BASE}_v002.json")
        self._write(f"live/{_BASE}_live.usd")
        self.assertEqual(self.resolver.available_versions(self.project, _ASSET), ["live", "v002", "v001"])

        v002 = self.resolver.resolve(self.project, _ASSET, "V002")
        self.assertEqual((v002["ok"], v002["ext"]), (True, ".usd"))
        live = self.resolver.resolve(self.project, _ASSET)
        self.assertTrue(str(live["path"]).endswith(f"{_BASE}_live.usd"))
        self.assertIn("File not found", self.resolver.resolve(self.project, _ASSET, "v009")["error"])
        self.assertIn("Invalid version", self.resolver.resolve(self.project, _ASSET, "bogus")["error"])

    def test_a_sequence_in_the_newest_version(self):
        for frame in (1001, 1002, 1003):
            self._write(f"v001/{_BASE}_v001.{frame:04d}.exr")
        result = self.resolver.resolve(self.project, _ASSET, "live")
        self.assertTrue(result["is_sequence"])
        self.assertEqual((result["first"], result["last"]), (1001, 1003))
        self.assertTrue(str(result["frame_pattern"]).endswith(f"{_BASE}_v001.%04d.exr"))

    def test_variants_default_first_reserved_left_out(self):
        for name in ("main", "damaged", "usd", ".hidden"):
            (self.folder.parent / name).mkdir(parents=True, exist_ok=True)
        self.assertEqual(self.resolver.available_variants(self.project, _ASSET), ["main", "damaged"])

    def test_projects_menus_and_path_tokens(self):
        (self.root / "other").mkdir()
        self.project.mkdir()
        self.assertEqual(self.resolver.project_list(), ["other", "proj"])
        self.assertIn("tasks", self.resolver.import_tokens(self.project))
        tokens = self.resolver.path_to_tokens(self.project, ["assets", "char", "cecile", "rig"])
        self.assertEqual(tokens["step"], "rig")

    def test_cache_keeps_a_scan_until_cleared(self):
        cache = TtlCache()
        resolver = ImportResolver(FakeStore(), lambda _project: {}, lambda: self.root, cache)
        self.assertEqual(resolver.available_versions(self.project, _ASSET), ["live"])
        self._write(f"v001/{_BASE}_v001.usd")
        self.assertEqual(resolver.available_versions(self.project, _ASSET), ["live"])
        cache.clear()
        self.assertEqual(resolver.available_versions(self.project, _ASSET), ["v001"])


class Browser(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = Path(tmp.name)
        self.file = self.project / "a" / "abc" / "x_main_v002.abc"
        self.file.parent.mkdir(parents=True)
        self.file.write_text("x", encoding="utf-8")
        (self.project / "a" / "x.json").write_text("{}", encoding="utf-8")
        (self.project / ".git").mkdir()

    def test_listing(self):
        self.assertEqual(list_folders(self.project), ["a"])
        self.assertEqual(list_folders(self.project, ".."), [])
        self.assertEqual(list_files_immediate(self.project / "a"), [])

    def test_info_reads_the_log_one_level_up_once_per_folder(self):
        reads = []
        logs = {self.file.parent.parent.resolve(): [{"name": "x_main_v002.abc", "version": "v002", "user": "adam"}]}

        def read_logs(folder):
            reads.append(folder)
            return logs.get(folder, [])

        cache = {}
        browser = FileBrowser(read_logs)
        info = browser.file_info(self.file, self.project, cache)
        browser.file_info(self.file, self.project, cache)
        self.assertEqual(
            (info["base_name"], info["version"], info["user"], info["date"]), ("x_main", "v002", "adam", "")
        )
        self.assertEqual(len(reads), 2)

    def test_info_outside_the_project_is_empty(self):
        info = FileBrowser(lambda _folder: []).file_info(self.project.parent / "y.abc", self.project)
        self.assertEqual((info["name"], info["base_name"]), ("y.abc", ""))


class CommandLine(unittest.TestCase):
    def _run(self, *argv):
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(cli.main(list(argv)), 0)
        return json.loads(out.getvalue())

    def test_path_tokens_and_stamp(self):
        tokens = self._run("path-tokens", "shots", "001", "010", "0020", "--episode", "001")
        self.assertEqual(tokens["shot"], "0020")
        self.assertEqual(self._run("stamp", "no/such/file.usd"), "")

    def test_folders(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "assets").mkdir()
            self.assertEqual(self._run("folders", tmp), ["assets"])
            self.assertEqual(self._run("files", tmp), [])


if __name__ == "__main__":
    unittest.main()
