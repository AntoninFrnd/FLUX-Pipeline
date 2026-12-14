"""The two errors of the team calendar, shown to the user as is (the backend maps them to HTTP 400 and 403)."""

from __future__ import annotations


class CalendarError(ValueError):
    """Invalid request: bad dates, empty title, unknown item or answer."""


class CalendarForbidden(PermissionError):  # noqa: N818 - the name callers and the router already use
    """The user may not do this on this item."""
