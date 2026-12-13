"""Public door of houdini_work: the only module other code imports from features.houdini_work.

Houdini work files: the autosave interval and the backup cleaner, which lists the old autosave
and backup files of a project (scan) and deletes the ones the user validated (apply).
"""

from __future__ import annotations

from features.houdini_work.autosave import interval_minutes as autosave_interval_minutes
from features.houdini_work.backup_cleaner import apply as delete_backups
from features.houdini_work.backup_cleaner import keep_days as backup_keep_days
from features.houdini_work.backup_cleaner import scan as scan_backups

__all__ = ["autosave_interval_minutes", "backup_keep_days", "delete_backups", "scan_backups"]
