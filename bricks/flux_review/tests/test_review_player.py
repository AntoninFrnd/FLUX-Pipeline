"""KeyframePlayer: the external API client and its fallbacks (retake 09).

A fake server speaks the real wire format (10-character length header + JSON) observed on Keyframe Pro
2026-10-08; nothing launches the real application and the real API port is never used.
"""

from __future__ import annotations

import json
import socket
import tempfile
import threading
import unittest
from pathlib import Path

from flux_review import KeyframeError, KeyframePlayer


class _FakeKeyframe(threading.Thread):
    def __init__(self, licensed=True):
        super().__init__(daemon=True)
        self.licensed = licensed
        self.calls = []
        self.srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(5)
        self.port = self.srv.getsockname()[1]
        self._next = 0

    def _id(self):
        self._next += 1
        return f"id{self._next}"

    def reply(self, cmd):
        name = cmd["cmd"]
        if name == "initialize":
            return {
                "cmd": name,
                "success": self.licensed,
                "result": 0 if self.licensed else 1,
                "msg": "" if self.licensed else "Keyframe Pro is not licensed",
            }
        out = {"cmd": name, "success": True, "msg": ""}
        if name == "add_timeline":
            out["timeline"] = {"id": self._id(), "name": cmd["name"]}
        elif name == "add_folder":
            out["folder"] = {"id": self._id(), "name": cmd["name"]}
        elif name == "import_file":
            out["source"] = {"id": self._id(), "name": cmd["name"]}
        return out

    def run(self):
        while True:
            try:
                conn, _ = self.srv.accept()
            except OSError:
                return
            with conn:
                while True:
                    try:
                        head = conn.recv(10)
                    except OSError:
                        break
                    if not head:
                        break
                    size = int(head.decode())
                    body = b""
                    while len(body) < size:
                        body += conn.recv(size - len(body))
                    cmd = json.loads(body)
                    self.calls.append(cmd)
                    data = json.dumps(self.reply(cmd)).encode()
                    conn.sendall(f"{len(data):10d}".encode() + data)

    def stop(self):
        self.srv.close()


def _closed_port():
    """A port nobody listens on."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class KeyframePlayerTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name) / "anim" / "ref"
        self.dir.mkdir(parents=True)
        for name in ("v001.mp4", "v002.mp4", "LIVE.mp4", "notes.txt"):
            (self.dir / name).write_bytes(b"x")
        self.exe = Path(self._tmp.name) / "KeyframePro.exe"
        self.exe.write_bytes(b"")
        self.started = []
        self.configured = None
        # No install root: only the configured exe can be found.
        self.environment = {"ProgramFiles": "", "ProgramFiles(x86)": "", "LOCALAPPDATA": ""}

    def _start(self, exe, file):
        self.started.append((exe, file))

    def _player(self, port, start=None):
        return KeyframePlayer(
            lambda: self.configured, start or self._start, self.environment, api_port=port, launch_wait=0
        )

    def _serve(self, licensed):
        srv = _FakeKeyframe(licensed)
        srv.start()
        self.addCleanup(srv.stop)
        return srv

    def test_licensed_api_builds_the_edit_in_order(self):
        srv = self._serve(True)
        res = self._player(srv.port).open_media(
            [
                {"path": str(self.dir / "v002.mp4"), "label": "SHOT020 · ANIM · v002"},
                {"path": str(self.dir / "v001.mp4"), "label": "SHOT010 · ANIM · v001"},
            ],
            "SEQ010",
        )
        self.assertEqual(res["mode"], "api")
        self.assertEqual(res["siblings"], 0)  # both videos of the folder already asked
        self.assertEqual(srv.calls[0]["cmd"], "initialize")
        imports = [c for c in srv.calls if c["cmd"] == "import_file"]
        self.assertEqual([c["name"] for c in imports], ["SHOT020 · ANIM · v002", "SHOT010 · ANIM · v001"])
        self.assertEqual(len([c for c in srv.calls if c["cmd"] == "insert_element_in_timeline"]), 2)
        self.assertIn("set_active_in_viewer", [c["cmd"] for c in srv.calls])
        self.assertEqual(self.started, [])

    def test_single_video_brings_its_folder(self):
        srv = self._serve(True)
        res = self._player(srv.port).open_media([{"path": str(self.dir / "v002.mp4")}])
        self.assertEqual(res["siblings"], 1)
        folder_imports = [c for c in srv.calls if c["cmd"] == "import_file" and c["parent_id"]]
        self.assertEqual(Path(folder_imports[0]["file_path"]).name, "v001.mp4")
        # The sibling is available in the project, not in the timeline.
        self.assertEqual(len([c for c in srv.calls if c["cmd"] == "insert_element_in_timeline"]), 1)

    def test_demo_mode_falls_back_to_command_line(self):
        srv = self._serve(False)
        self.configured = str(self.exe)
        res = self._player(srv.port).open_media([{"path": str(self.dir / "v002.mp4")}])
        self.assertEqual(res["mode"], "cli")
        self.assertEqual(res["api"], "not_licensed")
        self.assertEqual(self.started, [(self.exe, str(self.dir / "v002.mp4"))])
        self.assertIn("première vidéo", res["message"])

    def test_not_running_starts_once_on_first_file(self):
        self.configured = str(self.exe)
        res = self._player(_closed_port()).open_media([{"path": str(self.dir / "v002.mp4")}], with_siblings=False)
        self.assertEqual((res["mode"], res["api"]), ("cli", "not_running"))
        self.assertEqual(len(self.started), 1)
        self.assertNotIn("première vidéo", res["message"])

    def test_status_reports_demo(self):
        srv = self._serve(False)
        st = self._player(srv.port).status()
        self.assertEqual((st["installed"], st["api"]), (False, "not_licensed"))

    def test_status_configured_exe(self):
        self.configured = str(self.exe)
        st = self._player(_closed_port()).status()
        self.assertEqual((st["exe"], st["flavor"], st["api"]), (str(self.exe), "pro", "not_running"))

    def test_not_installed(self):
        with self.assertRaises(KeyframeError) as ctx:
            self._player(_closed_port()).open_media([{"path": str(self.dir / "v002.mp4")}])
        self.assertEqual(ctx.exception.code, "not_installed")

    def test_launch_error(self):
        self.configured = str(self.exe)

        def refuse(exe, file):
            raise OSError("denied")

        with self.assertRaises(KeyframeError) as ctx:
            self._player(_closed_port(), refuse).open_media([{"path": str(self.dir / "v002.mp4")}])
        self.assertEqual(ctx.exception.code, "launch_failed")

    def test_nothing_openable(self):
        with self.assertRaises(KeyframeError) as ctx:
            self._player(_closed_port()).open_media([{"path": str(self.dir / "notes.txt")}])
        self.assertEqual(ctx.exception.code, "nothing_to_open")


if __name__ == "__main__":
    unittest.main()
