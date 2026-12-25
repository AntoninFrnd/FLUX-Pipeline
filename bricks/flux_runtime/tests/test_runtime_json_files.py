# Safe JSON / JSONL files of flux_runtime: atomic writes, torn lines, legacy arrays, read cache.

import io
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from flux_runtime import json_files


class JsonFilesTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="flux_runtime_json_"))
        json_files.invalidate_cache()

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_missing_or_broken_files_read_as_empty(self):
        broken = self.dir / "broken.json"
        broken.write_text("{not json", encoding="utf-8")
        self.assertEqual(json_files.read_json(self.dir / "missing.json"), {})
        self.assertEqual(json_files.read_json(broken), {})
        self.assertEqual(json_files.read_jsonl(self.dir / "missing.jsonl"), [])

    def test_a_broken_file_is_not_replaced_by_who_read_it_as_empty(self):
        broken = self.dir / "tokens.json"
        broken.write_text('{"name": "hero"', encoding="utf-8")

        data = json_files.cached_read_json(broken)
        self.assertFalse(json_files.write_json(broken, {**data, "added": 1}))

        self.assertEqual(broken.read_text(encoding="utf-8"), '{"name": "hero"')
        with self.assertRaises(OSError):
            json_files.read_json_for_update(broken)

    def test_a_refused_read_blocks_the_write_until_the_file_is_read(self):
        target = self.dir / "production.json"
        json_files.write_json(target, {"shots": [1, 2]})
        with mock.patch.object(json_files, "read_shared_text", side_effect=PermissionError):
            self.assertEqual(json_files.read_json(target), {})
        self.assertFalse(json_files.write_json(target, {}))

        self.assertEqual(json_files.read_json(target), {"shots": [1, 2]})
        self.assertTrue(json_files.write_json(target, {"shots": [3]}))

    def test_a_refused_log_is_not_rewritten(self):
        log = self.dir / "activity.jsonl"
        json_files.append_jsonl(log, [{"n": 1}])
        with mock.patch.object(json_files, "read_shared_text", side_effect=PermissionError):
            entries = json_files.read_jsonl(log)
        self.assertFalse(json_files.write_jsonl(log, entries))
        self.assertEqual(json_files.read_jsonl(log), [{"n": 1}])

    def test_an_empty_file_can_be_written(self):
        target = self.dir / "prefs.json"
        target.write_text("", encoding="utf-8")
        self.assertEqual(json_files.read_json(target), {})
        self.assertTrue(json_files.write_json(target, {"a": 1}))

    def test_write_json_leaves_no_temp_file(self):
        target = self.dir / "sub" / "production.json"
        self.assertTrue(json_files.write_json(target, {"name": "été"}))
        self.assertEqual(json_files.read_json(target), {"name": "été"})
        self.assertEqual([p.name for p in target.parent.iterdir()], ["production.json"])

    def test_unserialisable_data_is_a_failed_write(self):
        self.assertFalse(json_files.write_json(self.dir / "x.json", {"bad": object()}))
        self.assertFalse((self.dir / "x.json").exists())

    def test_append_skips_torn_lines(self):
        log = self.dir / "activity.jsonl"
        self.assertTrue(json_files.append_jsonl(log, [{"n": 1}]))
        with open(log, "a", encoding="utf-8") as stream:
            stream.write('{"n": 2, "torn\n')
        self.assertTrue(json_files.append_jsonl(log, [{"n": 3}]))
        self.assertEqual(json_files.read_jsonl(log), [{"n": 1}, {"n": 3}])

    def test_first_append_converts_a_legacy_array(self):
        log = self.dir / "activity.json"
        log.write_text('[{"n": 1}]', encoding="utf-8")
        self.assertTrue(json_files.append_jsonl(log, [{"n": 2}]))
        self.assertFalse(log.read_text(encoding="utf-8").lstrip().startswith("["))
        self.assertEqual(json_files.read_jsonl(log), [{"n": 1}, {"n": 2}])

    def test_cache_returns_a_copy_and_writes_invalidate_it(self):
        target = self.dir / "p.json"
        json_files.write_json(target, [1, 2])
        first = json_files.cached_read_json(target)
        first.append(99)
        self.assertEqual(json_files.cached_read_json(target), [1, 2])
        json_files.write_json(target, [3])
        self.assertEqual(json_files.cached_read_json(target), [3])

    def test_sig_token_of_a_missing_file_is_none(self):
        self.assertIsNone(json_files.file_validator(self.dir / "missing"))
        self.assertEqual(json_files.sig_token((255, 16)), "ff-10")

    def test_file_prefs_reads_and_writes_one_key_at_a_time(self):
        prefs = json_files.FilePrefs(self.dir / "prefs.json")
        self.assertIsNone(prefs.get("theme"))
        prefs.set("theme", "dark")
        prefs.set("lang", "fr")
        self.assertEqual((prefs.get("theme"), prefs.get("lang")), ("dark", "fr"))

    def test_file_prefs_set_raises_when_the_file_cannot_be_written(self):
        blocker = self.dir / "blocker"
        blocker.write_text("a file, not a folder", encoding="utf-8")
        with self.assertRaises(OSError):
            json_files.FilePrefs(blocker / "prefs.json").set("theme", "dark")


class RefusedReads(unittest.TestCase):
    """A file that cannot be read is not an empty file."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "prefs.json"
        self.path.write_text('{"theme": "dark"}', encoding="utf-8")
        json_files.invalidate_cache()
        waits = mock.patch("time.sleep")
        waits.start()
        self.addCleanup(waits.stop)

    def _refused(self):
        real_open = io.open

        def refuse(file, *args, **kwargs):
            if str(file) == str(self.path):
                raise PermissionError(13, "held")
            return real_open(file, *args, **kwargs)

        return mock.patch.multiple("io", open=refuse), mock.patch("builtins.open", refuse)

    def test_a_pref_is_not_written_over_prefs_that_cannot_be_read(self):
        in_io, in_builtins = self._refused()
        with in_io, in_builtins, self.assertRaises(OSError):
            json_files.FilePrefs(self.path).set("lang", "fr")
        self.assertEqual(json_files.read_json(self.path), {"theme": "dark"})

    def test_a_refused_read_does_not_stay_in_the_cache(self):
        in_io, in_builtins = self._refused()
        with in_io, in_builtins:
            self.assertEqual(json_files.cached_read_json(self.path), {})
        self.assertEqual(json_files.cached_read_json(self.path), {"theme": "dark"})

    def test_a_legacy_log_that_cannot_be_read_is_left_alone(self):
        self.path.write_text('[{"id": 1}]', encoding="utf-8")
        in_io, in_builtins = self._refused()
        with in_io, in_builtins:
            self.assertFalse(json_files.append_jsonl(self.path, [{"id": 2}]))
        self.assertTrue(json_files.append_jsonl(self.path, [{"id": 3}]))
        self.assertEqual(json_files.read_jsonl(self.path), [{"id": 1}, {"id": 3}])


if __name__ == "__main__":
    unittest.main()
