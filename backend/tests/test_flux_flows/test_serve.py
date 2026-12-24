# `flux flows serve`: the Flows routes without main.py. On this machine only, behind the API token, WebSockets
# included; no guard = no server. The real server runs in a subprocess on a free port, with its own FLUX_ROOT and
# user folder in a temp dir: never on 8765, never on the artist's data.

from __future__ import annotations

import http.client
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

from fastapi import FastAPI
from fastapi.testclient import TestClient
from websockets.exceptions import InvalidStatus
from websockets.sync.client import connect

from flux_flows.core import ports
from flux_flows.ui import cli, serve
from flux_flows.ui.router import router

BACKEND = Path(__file__).resolve().parents[2]
TOKEN = "token-of-the-serve-test"
BROWSER = {"Origin": "https://evil.example", "Sec-Fetch-Site": "cross-site"}


class RealServer(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = Path(tempfile.mkdtemp(prefix="flux_flows_serve_"))
        cls.addClassCleanup(shutil.rmtree, cls.tmp, ignore_errors=True)
        root = cls.tmp / "root"
        settings = root / "user_spec" / "ADAM" / "UserSettings" / "User.json"
        settings.parent.mkdir(parents=True)
        settings.write_text(json.dumps({"flows_td": True}), encoding="utf-8")
        machine = cls.tmp / "machine"
        machine.mkdir()
        saved = json.dumps({"workspace": str(root), "username": "ADAM"})
        for name in ("config.json", "prefs.json"):
            (machine / name).write_text(saved, encoding="utf-8")

        env = {**os.environ, "FLUX_USER_DIR": str(machine), "APPDATA": str(cls.tmp / "appdata"),
               "FLUX_API_TOKEN": TOKEN, "PYTHONIOENCODING": "utf-8"}
        cls.log = cls.tmp / "serve.log"
        with open(cls.log, "wb") as log:
            cls.process = subprocess.Popen([sys.executable, "flux_cli.py", "flows", "serve", "--port", "0"],
                                           cwd=BACKEND, env=env, stdout=log, stderr=log)
        cls.addClassCleanup(cls.process.wait)
        cls.addClassCleanup(cls.process.kill)
        cls.port = cls._wait_for_port()

    @classmethod
    def _wait_for_port(cls) -> int:
        port_file = cls.tmp / "appdata" / "FLUX" / "flows_port"
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline and cls.process.poll() is None:
            try:
                port = int(port_file.read_text(encoding="utf-8"))
                socket.create_connection((serve.HOST, port), timeout=1).close()
                return port
            except (OSError, ValueError):
                time.sleep(0.1)
        raise AssertionError("serve did not start:\n" + cls.log.read_text(encoding="utf-8", errors="replace"))

    def _get(self, path: str, headers: dict[str, str]) -> tuple[int, object]:
        client = http.client.HTTPConnection(serve.HOST, self.port, timeout=20)
        self.addCleanup(client.close)
        client.request("GET", path, headers=headers)
        response = client.getresponse()
        return response.status, json.loads(response.read())

    def test_browser_without_the_token_is_refused(self) -> None:
        self.assertEqual(self._get("/flows", BROWSER)[0], 403)
        self.assertEqual(self._get("/flows", {**BROWSER, "X-Flux-Token": "wrong"})[0], 403)

    def test_a_foreign_host_is_refused_even_with_the_token(self) -> None:
        # DNS rebinding: the page's own domain name arrives as Host, with no Origin on a plain GET.
        self.assertEqual(self._get("/flows", {"Host": "rebind.example.com"})[0], 403)
        self.assertEqual(self._get("/flows", {"Host": "rebind.example.com", "X-Flux-Token": TOKEN})[0], 403)
        self.assertEqual(self._get("/flows", {"Host": f"{serve.HOST}:{self.port}", "X-Flux-Token": TOKEN})[0], 200)

    def test_flows_are_listed_with_the_token(self) -> None:
        status, flows = self._get("/flows", {**BROWSER, "X-Flux-Token": TOKEN})
        self.assertEqual(status, 200)
        self.assertIn("publish_maya", [flow["name"] for flow in flows])

    def test_the_artist_of_the_workstation_and_the_packs_are_there(self) -> None:
        headers = {"X-Flux-Token": TOKEN}
        self.assertEqual(self._get("/flows/rights", headers)[1]["user"], "ADAM")
        types = [node["type"] for node in self._get("/flows/catalog", headers)[1]["nodes"]]
        self.assertIn("dispatcher.render_shot", types)
        self.assertFalse(self._get("/flows/host", headers)[1]["running"], "the scheduler is off by default")

    def test_websocket_asks_for_the_token(self) -> None:
        url = f"ws://{serve.HOST}:{self.port}/flows/ws"
        with self.assertRaises(InvalidStatus) as refused, connect(url, additional_headers=BROWSER, proxy=None):
            pass
        self.assertEqual(refused.exception.response.status_code, 403)
        with connect(url, additional_headers={**BROWSER, "X-Flux-Token": TOKEN}, proxy=None) as websocket:
            self.assertEqual(json.loads(websocket.recv(timeout=20))["type"], "hello")

    def test_only_127_0_0_1_answers(self) -> None:
        # A server on every interface would answer on any loopback address too.
        with self.assertRaises(OSError):
            socket.create_connection(("127.0.0.2", self.port), timeout=3).close()


class Port(unittest.TestCase):
    def setUp(self) -> None:
        self.taken = serve.open_listener(0)
        self.taken.listen()
        self.addCleanup(self.taken.close)
        self.port = self.taken.getsockname()[1]

    def test_asked_port_taken_is_refused(self) -> None:
        with self.assertRaises(serve.ServeError):
            serve.open_listener(self.port)
        with self.assertRaises(serve.ServeError):
            serve.open_listener(70000)

    def test_default_port_taken_gives_a_free_one(self) -> None:
        with mock.patch.object(serve, "DEFAULT_PORT", self.port):
            listener = serve.open_listener(None)
        self.addCleanup(listener.close)
        self.assertEqual(listener.getsockname()[0], "127.0.0.1")
        self.assertNotEqual(listener.getsockname()[1], self.port)

    def test_port_file_lives_as_long_as_the_server(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"APPDATA": tmp}):
            seen: list[str] = []

            def run(_server, sockets) -> None:
                seen.append(serve.port_file_path().read_text(encoding="utf-8"))
                self.assertEqual(seen[-1], str(sockets[0].getsockname()[1]))

            with mock.patch.object(serve.uvicorn.Server, "run", run), redirect_stderr(io.StringIO()):
                serve.serve(0)
            self.assertEqual(len(seen), 1)
            self.assertFalse(serve.port_file_path().exists())

            serve.port_file_path().write_text("1", encoding="utf-8")
            serve.forget_port(serve.port_file_path(), 2)
            self.assertTrue(serve.port_file_path().exists(), "the file of a later server stays")


class NoHost(unittest.TestCase):
    def _refusal(self, plugged: object) -> str:
        said = io.StringIO()
        with mock.patch.object(ports, "_plugged", plugged), redirect_stderr(said), \
                mock.patch.object(serve, "open_listener") as opened:
            self.assertEqual(cli.main(["serve"]), 2)
        opened.assert_not_called()
        return said.getvalue()

    def test_serve_refuses_to_start_without_a_guard(self) -> None:
        self.assertIn("no host", self._refusal(None))
        self.assertIn("no API guard", self._refusal(mock.Mock(guard=None)))

    def test_routes_without_a_host_answer_503(self) -> None:
        app = FastAPI()
        app.include_router(router, prefix="/flows")
        with mock.patch.object(ports, "_plugged", None):
            for path in ("/flows", "/flows/rights", "/flows/pages?project=DEMO"):
                with self.subTest(path):
                    answer = TestClient(app).get(path)
                    self.assertEqual(answer.status_code, 503)
                    self.assertIn("no host", answer.json()["detail"]["message"])

    def test_serve_without_the_web_server_says_what_to_install(self) -> None:
        said = io.StringIO()
        with mock.patch.dict(sys.modules, {"flux_flows.ui.serve": None}), redirect_stderr(said):
            self.assertEqual(cli.main(["serve"]), 2)
        self.assertIn("flux-flows[serve]", said.getvalue())


if __name__ == "__main__":
    unittest.main()
