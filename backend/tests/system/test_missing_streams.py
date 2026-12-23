"""The windowed backend exe started by a double click has no stdout or stderr, and still serves."""

from __future__ import annotations

import sys
import unittest
from unittest import mock

import main
from uvicorn.logging import DefaultFormatter


class MissingStreams(unittest.TestCase):
    def test_the_server_starts_without_stdout_and_stderr(self) -> None:
        # The formatter is what uvicorn builds first: it calls isatty() on the stream.
        def build_formatter(*_: object, **__: object) -> None:
            DefaultFormatter("%(message)s")

        with mock.patch.object(sys, "stdout", None), mock.patch.object(sys, "stderr", None):
            with mock.patch.object(main.uvicorn, "run", side_effect=build_formatter) as run:
                main.serve()
            for stream in (sys.stdout, sys.stderr):
                self.assertIsNotNone(stream)
                stream.close()

        run.assert_called_once()


if __name__ == "__main__":
    unittest.main()
