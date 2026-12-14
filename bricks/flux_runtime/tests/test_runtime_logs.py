# The "flux" logger tree of flux_runtime: child names and the UI ring buffer.

import unittest

from flux_runtime import logs


class LogsTest(unittest.TestCase):
    def setUp(self):
        logs.clear_logs()

    def test_logger_is_a_child_of_flux(self):
        self.assertEqual(logs.get_logger("unit").name, "flux.unit")

    def test_buffer_filters_by_id_and_level(self):
        log = logs.get_logger("unit")
        log.debug("quiet %s", 1)
        log.warning("loud %s", 2)
        records = logs.get_recent_logs()
        self.assertEqual([r["msg"] for r in records], ["quiet 1", "loud 2"])
        self.assertEqual([r["msg"] for r in logs.get_recent_logs(min_level="warning")], ["loud 2"])
        self.assertEqual(logs.get_recent_logs(after=records[-1]["id"]), [])


if __name__ == "__main__":
    unittest.main()
