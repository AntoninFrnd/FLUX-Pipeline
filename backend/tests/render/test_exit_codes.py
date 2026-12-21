# Exit codes of failed FLUX renders through the router poll: the store beside render.json, read through the door.
# The store rules themselves are tested in bricks/flux_render/tests/test_render_exit_codes.py.
from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from features.render import api as render_api


def _job(jid, errors):
    return {"jid": jid, "numError": errors, "projects": ["P"], "title": "P SH v001", "metadata": {"flux_project": "P"}}


def _inv(jid, rcode):
    return {"jid": jid, "tid": 1, "cid": 1, "rcode": rcode, "stoptime": "2026-10-23 13:00:00", "program": "husk.exe"}


class RouterHook(unittest.TestCase):
    def setUp(self):
        from routers import render

        self.render = render
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        render._codes_at.clear()
        self.addCleanup(render._codes_at.clear)
        p = mock.patch("core.paths.get_project_render_path", return_value=self.tmp / "render.json")
        p.start()
        self.addCleanup(p.stop)

    def test_poll_records_new_errors_once_a_minute(self):
        settings = {"tractor_project": "P"}
        with mock.patch.object(render_api.tractor_bridge, "exit_codes", return_value=[_inv(7, 3)]) as read:
            self.render._record_exit_codes("P", settings, "adam", [_job(7, 1)])
            self.render._record_exit_codes("P", settings, "adam", [_job(7, 2)])  # within the minute
        self.assertEqual(read.call_count, 1)
        self.assertEqual(render_api.exit_codes_path("P"), self.tmp / "render_exit_codes.json")
        codes = render_api.exit_code_log.suggestions(render_api.exit_codes_path("P"), [])
        self.assertEqual([s["code"] for s in codes], [3])

    def test_a_bridge_failure_never_breaks_the_poll(self):
        error = render_api.TractorBridgeError("down")
        with mock.patch.object(render_api.tractor_bridge, "exit_codes", side_effect=error):
            self.render._record_exit_codes("P", {"tractor_project": "P"}, "adam", [_job(7, 1)])


if __name__ == "__main__":
    unittest.main()
