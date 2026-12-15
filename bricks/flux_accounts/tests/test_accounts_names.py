"""Artist identifiers from first and last name (ADR 0079, 0065)."""

from __future__ import annotations

import unittest

from flux_accounts.core.names import ascii_upper, clean_display_name, id_for_rename, make_user_id


class IdentifierTests(unittest.TestCase):
    def test_ascii_upper(self):
        self.assertEqual(ascii_upper("Élodie-Anne"), "ELODIEANNE")
        self.assertEqual(ascii_upper("Lætitia Œuvre"), "LAETITIAOEUVRE")
        self.assertEqual(ascii_upper("  "), "")

    def test_initials_of_each_last_name_word(self):
        self.assertEqual(make_user_id("Adam", "Fresne-Roux", set()), "ADAM_FR")
        self.assertEqual(make_user_id("Eva", "de la Tour", set()), "EVA_DLT")
        self.assertEqual(make_user_id("Léa", "Le Bœuf", set()), "LEA_LB")
        self.assertEqual(make_user_id("Zoé", "D\u2019Arc", set()), "ZOE_DA")
        # Initials taken: back to the shortest free prefix of the whole last name.
        self.assertEqual(make_user_id("Adam", "Fresne-Roux", {"ADAM_FR"}), "ADAM_F")
        self.assertEqual(make_user_id("Adam", "Fresne-Roux", {"ADAM_FR", "ADAM_F"}), "ADAM_FRE")

    def test_shortest_free_prefix_then_suffix(self):
        self.assertEqual(make_user_id("Adam", "Colin", set()), "ADAM_C")
        taken = {"ADAM_C"}
        self.assertEqual(make_user_id("Adam", "Camus", taken), "ADAM_CA")
        taken |= {"ADAM_CA", "ADAM_CE"}
        self.assertEqual(make_user_id("Adam", "Celan", taken), "ADAM_CEL")
        full = {"BO_L", "BO_LI", "BO_LIN"}
        self.assertEqual(make_user_id("Bo", "Lin", full), "BO_LIN_1")
        self.assertEqual(make_user_id("Bo", "Lin", full | {"BO_LIN_1"}), "BO_LIN_2")

    def test_taken_names_compare_upper_case(self):
        self.assertEqual(make_user_id("Hélène", "Éluard", {"helene_e"}), "HELENE_EL")

    def test_empty_parts_refused(self):
        with self.assertRaises(ValueError):
            make_user_id("", "Colin", set())
        with self.assertRaises(ValueError):
            make_user_id("Adam", "---", set())

    def test_rename_keeps_own_and_old_names(self):
        taken = {"BOB_LG", "BOB", "ALICE"}
        self.assertEqual(id_for_rename("Bob", "le gall", "BOB_LG", taken, set()), "BOB_LG")
        self.assertEqual(id_for_rename("Bob", "", "BOB_LG", taken, {"BOB"}), "BOB")
        self.assertEqual(id_for_rename("Alice", "", "BOB", taken, set()), "ALICE_1")
        with self.assertRaises(ValueError):
            id_for_rename("--", "", "BOB", taken, set())

    def test_display_name_is_trimmed_and_bounded(self):
        self.assertEqual(clean_display_name("  Le   Gall "), "Le Gall")
        self.assertEqual(len(clean_display_name("x" * 100)), 60)
        self.assertEqual(clean_display_name(None), "")


if __name__ == "__main__":
    unittest.main()
