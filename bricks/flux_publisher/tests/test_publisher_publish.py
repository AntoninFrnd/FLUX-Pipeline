"""Publisher: resolve then copy, the note, the journal and the hooks on the immutable version; names of a publish."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from flux_publisher.core.errors import PublishError
from flux_publisher.core.publish_names import file_extension, publish_filename, published_base_and_version
from flux_publisher.services.publisher import Publisher

NAME = "proj_char_chair_geo_modeling_main.ma"
BASE = "proj_char_chair_geo_modeling_main"


class FakeStore:
    """Writes vNNN/<base>_vNNN.ext and live/<base>_live.ext under the folder; notes kept in memory."""

    def __init__(self, folder, fail=False):
        self.folder = folder
        self.fail = fail
        self.notes = []
        self.finalized = []
        self.refusal = ""
        self.live_behind = ""

    def source_problem(self, source, folder):
        return self.refusal

    def last_problem(self, folder, base, extension, version):
        return self.live_behind

    def resolve_folder(self, project_path, filename):
        return self.folder

    def write_version(self, source, folder, base, user, element):
        if self.fail:
            raise OSError("disk full")
        version = len(list(folder.glob("v*"))) + 1
        extension = file_extension(source.name)
        version_file = self.version_file(folder, base, version, extension)
        version_file.parent.mkdir(parents=True)
        version_file.write_bytes(source.read_bytes())
        live = folder / "live" / f"{base}_live{extension}"
        live.parent.mkdir(exist_ok=True)
        live.write_bytes(source.read_bytes())
        return live, version

    def finalize_rendered(self, folder, base, extension, version, is_sequence, pattern, user):
        self.finalized.append((version, is_sequence, pattern))
        return folder / "live" / f"{base}_live{extension}"

    def version_file(self, folder, base, version, extension):
        return folder / f"v{version:03d}" / f"{base}_v{version:03d}{extension}"

    def append_note(self, folder, base, version_label, description, user):
        self.notes.append((base, version_label, description, user))


class PublisherTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        self.source = self.root / NAME
        self.source.write_text("//Maya ASCII\n")
        self.folder = self.root / "project" / "publish"
        self.journal = []
        self.hooks = []

    def _publisher(self, store):
        return Publisher(store, lambda *entry: self.journal.append(entry), lambda *call: self.hooks.append(call))

    def test_publish_writes_version_note_journal_and_hook(self):
        store = FakeStore(self.folder)
        active = self._publisher(store).publish_file(self.source, self.root / "project", "first", "ADAM")

        self.assertEqual(active, self.folder / "live" / f"{BASE}_live.ma")
        self.assertEqual(store.notes, [(BASE, "v001", "first", "ADAM")])
        self.assertEqual(self.journal, [("ADAM", f"{BASE}_v001.ma", "project", self.folder / "live", "")])
        version_file = self.folder / "v001" / f"{BASE}_v001.ma"
        self.assertEqual(self.hooks, [(self.folder, BASE, ".ma", version_file, "ADAM")])

    def test_second_publish_is_v002(self):
        publisher = self._publisher(FakeStore(self.folder))
        publisher.publish_file(self.source, self.root / "project", "a", "ADAM", project_name="PROJ")
        publisher.publish_file(self.source, self.root / "project", "b", "ADAM", project_name="PROJ")
        self.assertEqual(self.journal[-1][1:3], (f"{BASE}_v002.ma", "PROJ"))

    def test_unparseable_or_unresolved_name_publishes_nothing(self):
        odd = self.root / "Capture.png"
        odd.write_bytes(b"x")
        self.assertIsNone(self._publisher(FakeStore(self.folder)).publish_file(odd, self.root, "", "ADAM"))
        self.assertIsNone(self._publisher(FakeStore(None)).publish_file(self.source, self.root, "", "ADAM"))
        self.assertEqual(self.journal, [])

    def test_failed_copy_says_why_without_note(self):
        store = FakeStore(self.folder, fail=True)
        with self.assertRaisesRegex(PublishError, "disk full"):
            self._publisher(store).publish_file(self.source, self.root, "", "ADAM")
        self.assertEqual((store.notes, self.journal, self.hooks), ([], [], []))

    def test_refused_source_writes_nothing(self):
        store = FakeStore(self.folder)
        store.refusal = "empty file"
        with self.assertRaisesRegex(PublishError, "empty file"):
            self._publisher(store).publish_file(self.source, self.root, "", "ADAM")
        self.assertFalse(self.folder.exists())

    def test_live_behind_is_said_once_the_publish_is_complete(self):
        store = FakeStore(self.folder)
        store.live_behind = "live is open"
        with self.assertRaisesRegex(PublishError, "live is open"):
            self._publisher(store).publish_file(self.source, self.root, "", "ADAM")
        self.assertEqual((len(store.notes), len(self.journal), len(self.hooks)), (1, 1, 1))

    def test_target_name_names_a_local_file(self):
        odd = self.root / "Capture.png"
        odd.write_bytes(b"x")
        store = FakeStore(self.folder)
        self._publisher(store).publish_file(
            odd, self.root, "", "ADAM", target_name="proj_char_chair_ref_reference_main"
        )
        self.assertEqual(store.notes[0][0], "proj_char_chair_ref_reference_main")

    def test_finalize_runs_hooks_on_single_files_only(self):
        store = FakeStore(self.folder)
        publisher = self._publisher(store)
        publisher.finalize_publish(self.folder, BASE, ".usd", 3, user="ADAM")
        publisher.finalize_publish(self.folder, BASE, ".exr", 4, is_sequence=True, pattern="x.####.exr")
        self.assertEqual(store.finalized, [(3, False, None), (4, True, "x.####.exr")])
        self.assertEqual(len(self.hooks), 1)


class PublishNameTests(unittest.TestCase):
    def test_publish_filename(self):
        self.assertEqual(publish_filename(Path("a/x.ma")), "x.ma")
        self.assertEqual(publish_filename(Path("Capture.png"), "proj_t"), "proj_t.png")
        self.assertEqual(publish_filename(Path("Capture.png"), "proj_t.jpg"), "proj_t.jpg")

    def test_compound_extension(self):
        self.assertEqual(file_extension("a_v001.bgeo.sc"), ".bgeo.sc")
        self.assertEqual(file_extension("a.ma"), ".ma")
        self.assertEqual(file_extension("noext"), "")

    def test_published_names(self):
        base = "proj_char_dingo_geo_modeling_main"
        self.assertEqual(published_base_and_version(f"{base}_live.bgeo.sc.link", "live"), (base, None))
        self.assertEqual(published_base_and_version(f"{base}_live.abc.flux.json", "live"), (base, None))
        self.assertEqual(published_base_and_version(f"{base}_v012.abc", "v012"), (base, "v012"))
        self.assertEqual(published_base_and_version(f"{base}_v003.1001.exr", "v003"), (base, "v003"))
