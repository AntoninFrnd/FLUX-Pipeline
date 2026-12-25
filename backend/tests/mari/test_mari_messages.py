"""What the artist reads when Mari gives no map."""

import unittest

from dcc.mari.mari_export import _nothing_to_publish


class NothingToPublish(unittest.TestCase):
    def test_a_file_without_tile_number_means_the_object_has_no_uvs(self):
        self.assertIn("n'a pas d'UV", _nothing_to_publish({"files": ["C:/x/Ptex.$UDIM.tif"]}))

    def test_no_file_means_no_channel(self):
        self.assertIn("aucun channel", _nothing_to_publish({"files": []}))


if __name__ == "__main__":
    unittest.main()
