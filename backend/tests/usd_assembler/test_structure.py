# Unit tests for the naming convention of structure/. No pxr.

from __future__ import annotations

import unittest

from features.usd_assembler.structure.naming import sanitize_token


class Naming(unittest.TestCase):
    def test_legal_identity_preserved(self) -> None:
        self.assertEqual(sanitize_token("CHAR_hero"), "CHAR_hero")

    def test_invalid_chars_replaced(self) -> None:
        self.assertEqual(sanitize_token("env-forest.01"), "env_forest_01")

    def test_leading_digit_prefixed(self) -> None:
        self.assertEqual(sanitize_token("01_hero"), "_01_hero")

    def test_empty_rejected(self) -> None:
        with self.assertRaises(ValueError):
            sanitize_token("")


if __name__ == "__main__":
    unittest.main()
