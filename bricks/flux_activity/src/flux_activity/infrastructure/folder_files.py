"""FeedFiles of a FLUX root folder, laid out as the FLUX backend writes them.

The backend resolves the same names through core.paths (which also reads projects still in the legacy
layout); this layout is the current one, enough for the command line.
"""

from __future__ import annotations

from pathlib import Path

CONFIG_DIR = "config"
PROJECTS_DIR = "DOSSIER_PROJETS"
USERS_DIR = "user_spec"
SETUP_DIR = "_flux_setup"
ACTIVITY_FILE = "activite.json"
MENTIONS_FILE = "chatMentions.json"
CHAT_FILE = "teamChat.json"
ARCHIVE_DIR = "archive"


class FolderFiles:
    """The feeds under one FLUX root folder."""

    def __init__(self, root: Path) -> None:
        self._root = root

    def flux_root(self) -> Path | None:
        """The root folder itself."""
        return self._root

    def activity_log(self) -> Path:
        """config/activite.json."""
        return self._root / CONFIG_DIR / ACTIVITY_FILE

    def mentions_log(self) -> Path:
        """config/chatMentions.json."""
        return self._root / CONFIG_DIR / MENTIONS_FILE

    def project_chat(self, project: str) -> Path:
        """DOSSIER_PROJETS/<project>/_flux_setup/teamChat.json."""
        return self._root / PROJECTS_DIR / project / SETUP_DIR / CHAT_FILE

    def archive_dir(self) -> Path:
        """config/archive."""
        return self._root / CONFIG_DIR / ARCHIVE_DIR

    def archive_file(self, stem: str, month: str) -> Path:
        """config/archive/<stem>_<YYYYMM>.json."""
        return self.archive_dir() / f"{stem}_{month}.json"

    def users(self) -> list[str]:
        """The artists of the root: the folders of user_spec/, sorted."""
        folder = self._root / USERS_DIR
        if not folder.is_dir():
            return []
        return sorted(entry.name for entry in folder.iterdir() if entry.is_dir())
