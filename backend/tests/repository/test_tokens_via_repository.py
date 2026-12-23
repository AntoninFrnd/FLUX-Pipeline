# test_tokens_via_repository.py - tokens.json routes through the repository (Phase 1a).
#
# End-to-end: save_tokens / load_tokens / add_token / remove_token go through the
# process repository (tokens collection = one tokens.json per project folder).
# Proves the reroute keeps the on-disk format (a dict), the default-merge, the
# write-success bool, and the public signatures.

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from core.constants import JSON_TOKENS
from core import tokens_store as tk


# Pin the JSON backend so a dev config flipped to sqlite does not fail these tests.
from tests.repository._backend import setUpModule, tearDownModule  # noqa: E402,F401
from core.project_setup import setup_path
from flux_naming import tokens as naming_tokens


class TokensViaRepositoryTests(unittest.TestCase):
    def test_save_then_load_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            project = Path(d)
            data = naming_tokens.build_default_tokens()
            data["name"]["hero"] = "char"
            self.assertTrue(tk.save_tokens(project, data))
            loaded = tk.load_tokens(project)
            self.assertEqual(loaded["name"]["hero"], "char")

    def test_load_missing_returns_defaults(self):
        with tempfile.TemporaryDirectory() as d:
            loaded = tk.load_tokens(Path(d))
            self.assertIn("type", loaded)  # defaults merged in

    def test_missing_file_is_reported_once_per_project(self):
        with tempfile.TemporaryDirectory() as d, self.assertLogs(tk.log, "WARNING") as logs:
            tk.load_tokens(Path(d))
            tk.load_tokens(Path(d))
        self.assertEqual(len(logs.records), 1)

    def test_on_disk_format_stays_a_dict(self):
        with tempfile.TemporaryDirectory() as d:
            project = Path(d)
            tk.save_tokens(project, naming_tokens.build_default_tokens())
            raw = json.loads(setup_path(project, JSON_TOKENS).read_text(encoding="utf-8"))
            self.assertIsInstance(raw, dict)
            self.assertIn("type", raw)

    def test_add_and_remove_token(self):
        with tempfile.TemporaryDirectory() as d:
            project = Path(d)
            tk.save_tokens(project, naming_tokens.build_default_tokens())
            self.assertTrue(tk.add_token(project, "name", "propA", "props"))
            self.assertEqual(tk.load_tokens(project)["name"]["propA"], "props")
            self.assertTrue(tk.remove_token(project, "name", "propA"))
            self.assertNotIn("propA", tk.load_tokens(project)["name"])


if __name__ == "__main__":
    unittest.main()
