"""The error of the accounts, shown to the user as is (the backend maps it to HTTP 400)."""

from __future__ import annotations


class AccountError(ValueError):
    """An account change refused: invalid or taken name, unknown artist (readable French message)."""
