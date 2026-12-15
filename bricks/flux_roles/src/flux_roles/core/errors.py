"""The error of the project roles, shown to the user as is (the backend maps it to HTTP 403)."""

from __future__ import annotations


class RoleError(PermissionError):
    """The user's role is too low for the action, or the role change is not allowed (readable French message)."""
