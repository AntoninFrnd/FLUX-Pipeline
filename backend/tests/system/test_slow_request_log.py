"""A slow request is a warning, except the ping of a software, which waits for its timeout when it is closed."""

from __future__ import annotations

import asyncio
import unittest
from unittest import mock

import main
from starlette.requests import Request
from starlette.responses import Response


class SlowRequestLog(unittest.TestCase):
    def _answer(self, path: str) -> None:
        request = Request({"type": "http", "method": "GET", "path": path, "headers": [], "query_string": b""})

        async def call_next(_: Request) -> Response:
            return Response()

        with mock.patch.object(main, "_SLOW_MS", 0):
            asyncio.run(main.log_slow_requests(request, call_next))

    def test_a_slow_page_warns(self) -> None:
        with self.assertLogs("flux", level="WARNING"):
            self._answer("/production/proj")

    def test_a_slow_ping_does_not(self) -> None:
        with self.assertNoLogs("flux", level="INFO"):
            self._answer("/dcc/maya/ping")


if __name__ == "__main__":
    unittest.main()
