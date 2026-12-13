"""Version names: round trip and refusals."""

from __future__ import annotations

import unittest

from flux_example.core.versions import VersionNameError, format_version, parse_version


class VersionNameTests(unittest.TestCase):
    def test_round_trip(self):
        self.assertEqual(parse_version(format_version(12)), 12)
        self.assertEqual(format_version(3), "v003")

    def test_refuses_other_names(self):
        for name in ("last", "v", "vx01", "012"):
            with self.subTest(name=name), self.assertRaises(VersionNameError):
                parse_version(name)

    def test_versions_start_at_one(self):
        with self.assertRaises(VersionNameError):
            format_version(0)


if __name__ == "__main__":
    unittest.main()
