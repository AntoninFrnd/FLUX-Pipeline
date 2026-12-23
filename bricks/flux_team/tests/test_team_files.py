"""Attachments copied by content, and the muted channels file of an artist."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from flux_team import TeamError, attach, attached_file, is_muted, read_mutes, write_mutes


class AttachmentTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.store = self.tmp / "team_files"

    def test_copy_by_content_and_refusals(self):
        source = self.tmp / "Ref Lighting.PNG"
        source.write_bytes(b"\x89PNG fake")
        got = attach(self.store, str(source))
        self.assertEqual((got["name"], got["image"], got["size"]), ("Ref Lighting.PNG", True, 9))
        self.assertRegex(str(got["file"]), r"^[0-9a-f]{20}\.png$")
        self.assertEqual(attach(self.store, str(source))["file"], got["file"])
        self.assertEqual(attached_file(self.store, str(got["file"])).read_bytes(), b"\x89PNG fake")

        program = self.tmp / "tool.exe"
        program.write_bytes(b"MZ")
        with self.assertRaises(TeamError):
            attach(self.store, str(program))
        with self.assertRaises(TeamError) as missing:
            attach(self.store, str(self.tmp / "missing.pdf"))
        self.assertEqual(missing.exception.status, 404)
        with self.assertRaises(TeamError) as escape:
            attached_file(self.store, "../../secret.png")
        self.assertEqual(escape.exception.status, 400)


class MutesTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.users = Path(self._tmp.name) / "user_spec"
        (self.users / "BOB").mkdir(parents=True)

    def test_mutes_file_per_artist(self):
        records = [
            {"rid": "c1", "kind": "channel", "name": "lighting", "group": "g1"},
            {"rid": "c2", "kind": "channel", "name": "comp"},
        ]
        self.assertFalse(is_muted(read_mutes(self.users, "BOB", "ALPHA"), "lighting", records))
        write_mutes(self.users, "BOB", "ALPHA", ["comp"], ["g1"])
        mine = read_mutes(self.users, "BOB", "ALPHA")
        self.assertTrue(is_muted(mine, "lighting", records))
        self.assertTrue(is_muted(mine, "comp", records))
        self.assertFalse(is_muted(mine, None, records))
        self.assertFalse(is_muted(read_mutes(self.users, "BOB", "BETA"), "comp", records))
        write_mutes(self.users, "BOB", "ALPHA", [], [])
        self.assertEqual(read_mutes(self.users, "BOB", "ALPHA"), {"channels": [], "groups": []})
        with self.assertRaises(FileNotFoundError):
            write_mutes(self.users, "NOBODY", "ALPHA", ["x"], [])


if __name__ == "__main__":
    unittest.main()
