"""The one error of the review player, shown to the user as is."""

from __future__ import annotations


class KeyframeError(RuntimeError):
    """A failure the UI shows as is.

    *code* is the machine-readable reason: not_installed, nothing_to_open, launch_failed or api_error.
    """

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
