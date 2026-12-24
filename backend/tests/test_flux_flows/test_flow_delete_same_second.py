# A flow deleted twice in the same second (deleted, saved again, deleted again) keeps both trashed copies:
# the second delete must not overwrite the first one's working file. The clock is frozen, the test never races it.

from __future__ import annotations

import shutil
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock

from flux_flows.infrastructure import locations, store
from flux_flows.core.model import parse_flow


class _FrozenClock(datetime):
    """datetime whose now() never moves: every delete of the test falls in the same second."""

    @classmethod
    def now(cls, tz=None):
        return cls(2026, 12, 22, 12, 0, 0)


def _flow(text: str) -> dict:
    nodes = {"m": {"type": "event.manual"}, "n": {"type": "flux.notify", "params": {"text": text}}}
    return {"flux_flow": 2, "name": "daily", "nodes": nodes, "links": [{"from": "m.then", "to": "n.exec"}]}


class DeleteFlowSameSecond(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="flux_flow_trash_"))
        self.roots = {"shipped": locations.shipped_dir(), "team": self.tmp / "team",
                      "project": self.tmp / "proj", "perso": self.tmp / "me"}
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)

    def _save_and_delete(self, text: str) -> Path:
        store.save_flow(self.roots, "team", parse_flow(_flow(text)), user="ADAM")
        return Path(store.delete_flow(self.roots, "team", "daily", user="ADAM")["trash"])

    def test_two_deletes_in_one_second_keep_both_trashed_flows(self) -> None:
        with mock.patch.object(store, "datetime", _FrozenClock):
            first = self._save_and_delete("first")
            second = self._save_and_delete("second")
        self.assertNotEqual(first, second)
        self.assertIn("first", (first / f"daily{store.SUFFIX}").read_text(encoding="utf-8"))
        self.assertIn("second", (second / f"daily{store.SUFFIX}").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
