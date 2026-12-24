"""Next version folder, with an in-memory store instead of the disk."""

from __future__ import annotations

import unittest
from dataclasses import dataclass

from flux_example.services.publishing import next_version_folder


@dataclass
class MemoryStore:
    names: list[str]

    def folder_names(self):
        return list(self.names)


class NextVersionTests(unittest.TestCase):
    def test_first_publish(self):
        self.assertEqual(next_version_folder(MemoryStore([])), "v001")

    def test_one_past_the_highest(self):
        self.assertEqual(next_version_folder(MemoryStore(["v001", "v007", "v003"])), "v008")

    def test_other_folders_are_skipped(self):
        self.assertEqual(next_version_folder(MemoryStore(["live", "_trash", "v002"])), "v003")


if __name__ == "__main__":
    unittest.main()
