# test_api_auth.py — S1: browser requests need the per-launch token.

from __future__ import annotations

import unittest

from fastapi.testclient import TestClient

import main
from core import api_auth

_BROWSER = {"Origin": "null", "Sec-Fetch-Site": "cross-site"}


class ApiAuthTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(main.app)

    def test_health_is_open(self):
        self.assertEqual(self.client.get("/health", headers=_BROWSER).status_code, 200)

    def test_browser_without_token_is_refused(self):
        r = self.client.post("/dcc/execute", json={"dcc": "maya", "command": "x"}, headers=_BROWSER)
        self.assertEqual(r.status_code, 403)

    def test_sec_fetch_site_alone_marks_a_browser(self):
        r = self.client.get("/logs", headers={"Sec-Fetch-Site": "same-origin"})
        self.assertEqual(r.status_code, 403)

    def test_browser_with_token_passes_the_guard(self):
        r = self.client.get("/auth/token-does-not-exist",
                            headers={**_BROWSER, "X-Flux-Token": api_auth.API_TOKEN})
        self.assertEqual(r.status_code, 404)  # reached routing, not blocked

    def test_browser_with_wrong_token_is_refused(self):
        r = self.client.get("/logs", headers={**_BROWSER, "X-Flux-Token": "nope"})
        self.assertEqual(r.status_code, 403)

    def test_non_browser_client_is_allowed(self):
        r = self.client.get("/auth/token-does-not-exist")
        self.assertEqual(r.status_code, 404)

    def test_token_endpoint_non_browser_only(self):
        self.assertEqual(self.client.get("/auth/token").json()["token"], api_auth.API_TOKEN)
        r = self.client.get("/auth/token", headers={**_BROWSER, "X-Flux-Token": api_auth.API_TOKEN})
        self.assertEqual(r.status_code, 403)

    def test_cors_preflight_is_open(self):
        r = self.client.options("/dcc/execute", headers={
            "Origin": "null", "Access-Control-Request-Method": "POST"})
        self.assertNotEqual(r.status_code, 403)

    def test_websocket_from_browser_without_token_is_closed(self):
        from starlette.websockets import WebSocketDisconnect
        with self.assertRaises(WebSocketDisconnect):
            with self.client.websocket_connect("/dcc/ws/status", headers={"Origin": "https://evil.example"}) as ws:
                ws.receive_text()


if __name__ == "__main__":
    unittest.main()


class HostCheckTests(unittest.TestCase):
    """DNS rebinding: a page on an attacker's name pointed at 127.0.0.1 sends that name as Host."""

    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(main.app)

    def _get(self, path: str, host: str):
        return self.client.get(path, headers={"Host": host})

    def test_a_foreign_host_cannot_read_the_token(self):
        self.assertEqual(self._get("/auth/token", "rebind.example.com:8765").status_code, 403)

    def test_a_foreign_host_is_refused_everywhere(self):
        for path in ("/health", "/logs", "/auth/token"):
            with self.subTest(path=path):
                self.assertEqual(self._get(path, "evil.example").status_code, 403)

    def test_a_foreign_host_is_refused_even_with_the_token(self):
        r = self.client.get("/logs", headers={"Host": "evil.example", "X-Flux-Token": api_auth.API_TOKEN})
        self.assertEqual(r.status_code, 403)

    def test_a_foreign_host_preflight_is_refused(self):
        r = self.client.options("/dcc/execute", headers={
            "Host": "evil.example", "Origin": "null", "Access-Control-Request-Method": "POST"})
        self.assertEqual(r.status_code, 403)

    def test_this_machine_passes_with_or_without_a_port(self):
        for host in ("127.0.0.1", "127.0.0.1:8765", "localhost", "localhost:5173", "[::1]", "[::1]:8765"):
            with self.subTest(host=host):
                self.assertEqual(self._get("/auth/token", host).status_code, 200)

    def test_odd_spellings_are_refused(self):
        for host in ("LOCALHOST", "Localhost:8765", "localhost.", "127.0.0.1.", "user@127.0.0.1",
                     "127.0.0.1:abc", "127.0.0.1:", "127.0.0.1:123456", "127.0.0.1:80:80", "::1",
                     "localhost.evil.example", "127.0.0.1.evil.example", "testserver", ""):
            with self.subTest(host=host):
                self.assertEqual(self._get("/health", host).status_code, 403)

    def test_several_host_headers_are_refused(self):
        self.assertFalse(api_auth.is_local_host(["127.0.0.1", "evil.example"]))
        self.assertFalse(api_auth.is_local_host(["127.0.0.1", "127.0.0.1"]))

    def test_no_host_at_all_passes(self):
        self.assertTrue(api_auth.is_local_host([]))

    def test_a_websocket_with_a_foreign_host_is_closed(self):
        from starlette.websockets import WebSocketDisconnect
        with self.assertRaises(WebSocketDisconnect):
            with self.client.websocket_connect("/dcc/ws/status", headers={"Host": "evil.example"}) as ws:
                ws.receive_text()
