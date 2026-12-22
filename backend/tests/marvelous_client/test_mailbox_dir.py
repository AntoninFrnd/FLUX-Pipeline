# P6a refactor (2026-10-23): the Marvelous mailbox protocol works on any folder
# (bridge.file_mailbox_call, extension bridges); default = flux_marvelous_bridge.

from __future__ import annotations

import contextlib
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from dcc.marvelous import client
from flux_runtime.files import read_shared_text, replace_text


def _beat(box: Path) -> None:
    tmp = box / "alive.json.tmp"
    tmp.write_text(json.dumps({"time": time.time(), "pid": os.getpid()}), encoding="utf-8")
    # Atomic, and a beat refused because the client is reading is skipped: both like the real bridge.
    with contextlib.suppress(PermissionError):
        os.replace(tmp, box / "alive.json")


def _serve_once(box: Path, answer: dict) -> threading.Thread:
    """A fake bridge: beats, answers the first request of *box*. As the real one, it claims the request by a rename
    (refused while the client is still writing it: the next turn takes it) and answers by a rename."""
    _beat(box)

    def run():
        end = time.monotonic() + 5
        while time.monotonic() < end:
            _beat(box)
            for req in box.glob("*.req"):
                work = req.with_suffix(".work")
                with contextlib.suppress(PermissionError):
                    os.replace(req, work)
                    payload = json.loads(read_shared_text(work))
                    replace_text(req.with_suffix(".resp"), json.dumps({**answer, "echo": payload}))
                    return
            time.sleep(0.02)

    t = threading.Thread(target=run, daemon=True)
    t.start()
    return t


class MailboxDir(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="flux_mailbox_"))

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_default_name_and_root(self) -> None:
        with mock.patch.dict(os.environ, {"FLUX_MD_MAILBOX_ROOT": str(self.tmp)}):
            self.assertEqual(client.mailbox_dir(), self.tmp / "flux_marvelous_bridge")
            self.assertEqual(client.mailbox_dir("flux_max_bridge"), self.tmp / "flux_max_bridge")

    def test_call_on_another_box(self) -> None:
        box = self.tmp / "other"
        box.mkdir()
        t = _serve_once(box, {"status": "ok"})
        resp = client.call({"action": "ping"}, timeout=5, box=box)
        t.join()
        self.assertEqual((resp["ok"], resp["echo"]), (True, {"action": "ping"}))

    def test_no_heartbeat_is_not_running(self) -> None:
        resp = client.call({"action": "ping"}, timeout=1, box=self.tmp)
        self.assertFalse(resp["ok"])
        self.assertIn(client.NOT_RUNNING, resp["error"])

    def test_a_heartbeat_being_replaced_is_read_again(self) -> None:
        beat = json.dumps({"time": time.time(), "pid": 7})
        with mock.patch.object(Path, "read_text", side_effect=[PermissionError(13, "being replaced"), beat]):
            self.assertEqual((client.heartbeat(self.tmp) or {}).get("pid"), 7)

    def test_a_heartbeat_never_readable_is_not_running(self) -> None:
        with mock.patch.object(Path, "read_text", side_effect=PermissionError(13, "denied")):
            self.assertIsNone(client.heartbeat(self.tmp))


if __name__ == "__main__":
    unittest.main()
