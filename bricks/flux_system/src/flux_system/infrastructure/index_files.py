"""The pipeline index file of a project: walk the tree, write it atomically, read it back."""

from __future__ import annotations

import json
import os
import time
import uuid
from pathlib import Path

from flux_runtime.files import retry_refused
from flux_runtime.logs import get_logger

from flux_system.core.pipeline_index import INDEX_NAME, VERSION, FileRow, IndexData, parse_index

log = get_logger(__name__)


class PipelineIndexes:
    """Reads and writes <project>/<setup folder>/pipeline_index.json."""

    def __init__(self, setup_dir: str) -> None:
        self._setup_dir = setup_dir

    def index_path(self, project: str | Path) -> Path:
        """Where the index of *project* lives."""
        return Path(project) / self._setup_dir / INDEX_NAME

    def build(self, project: str | Path, author: str) -> IndexData:
        """Walk *project* and return its index (nothing is written).

        "dirs": project-relative posix paths; "files": [relative path, size, mtime].
        """
        root = Path(project)
        started = time.time()
        dirs: list[str] = []
        files: list[FileRow] = []

        for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
            here = Path(dirpath).relative_to(root)
            dirs.extend((here / name).as_posix() for name in dirnames)

            for name in filenames:
                if here.as_posix() == self._setup_dir and name.startswith(INDEX_NAME):
                    continue  # the index and its tmp files

                try:
                    stat = os.stat(os.path.join(dirpath, name))
                except OSError:
                    continue

                files.append(((here / name).as_posix(), int(stat.st_size), float(stat.st_mtime)))

        return {
            "version": VERSION,
            "project": root.name,
            "scanned_at": started,
            "scanned_by": author,
            "dirs": dirs,
            "files": files,
        }

    def write(self, project: str | Path, index: IndexData) -> None:
        """Replace the index in one step; on failure the previous one stays (OSError raised)."""
        target = self.index_path(project)
        target.parent.mkdir(exist_ok=True)  # never creates the project itself
        temporary = target.with_name(f"{target.name}.{uuid.uuid4().hex}.tmp")

        try:
            temporary.write_text(json.dumps(index, separators=(",", ":")), encoding="utf-8")
            retry_refused(lambda: os.replace(temporary, target))
        finally:
            temporary.unlink(missing_ok=True)

    def load(self, project: str | Path) -> IndexData | None:
        """The last index of *project*, None if missing, unreadable or malformed."""
        try:
            data: object = json.loads(self.index_path(project).read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None
        except (OSError, ValueError) as exc:
            log.warning("pipeline index of %s unreadable: %s", Path(project).name, exc)
            return None

        return parse_index(data)
