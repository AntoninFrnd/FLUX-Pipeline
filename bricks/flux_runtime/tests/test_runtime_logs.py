# The "flux" logger tree of flux_runtime: child names and the UI ring buffer.

import io
import logging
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

    def test_a_narrow_stream_escapes_what_it_cannot_encode(self):
        raw = io.BytesIO()
        stream = io.TextIOWrapper(raw, encoding="cp1252")
        logs._accept_any_character(stream)
        stream.write("v001 \u2192 Maya")
        stream.flush()
        self.assertEqual(raw.getvalue(), b"v001 \\u2192 Maya")

    def test_asyncio_drops_only_client_disconnects(self):
        logs.get_logger("unit")
        log = logging.getLogger("asyncio")
        with self.assertLogs(log) as seen:
            log.error("lost", exc_info=ConnectionResetError(10054, "reset"))
            log.error("broken", exc_info=ValueError("other"))
        self.assertEqual([record.getMessage() for record in seen.records], ["broken"])


if __name__ == "__main__":
    unittest.main()
