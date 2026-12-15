"""The error of the team chat, shown to the user as is, with the HTTP status a backend answers."""

from __future__ import annotations


class TeamError(ValueError):
    """A team change or attachment refused (readable French message); *status* is 403, 404, 409 or 422."""

    def __init__(self, message: str, status: int = 422) -> None:
        super().__init__(message)
        self.status = status
