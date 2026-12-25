"""Copy beside a publish the files that it reads outside the project, so it reads them again on any machine."""

# pxr ships no type stubs.
# pyright: reportMissingTypeStubs=false, reportUnknownMemberType=false, reportUnknownVariableType=false
# pyright: reportUnknownArgumentType=false, reportAttributeAccessIssue=false, reportUnknownParameterType=false

from __future__ import annotations

import hashlib
import shutil
import uuid
from collections.abc import Callable
from pathlib import Path

from pxr import Sdf, UsdUtils

from flux_usd.core.reports import ExternalFile, UsdFileError
from flux_usd.infrastructure.usd_files import external_files, open_copy, tiles_of, write_layer

_LAYERS = frozenset({".usd", ".usda", ".usdc"})
_BLOCK = 1024 * 1024


def embed_files(source: Path, destination: Path, store: Path, is_outside: Callable[[Path], bool]) -> list[str]:
    """Write in *destination* the USD *source*, reading copies kept in *store* of the files that are outside.

    Answers the files copied; when there is none, nothing is written. *destination* may be *source* itself. A copy is
    kept in a folder named after its content: many versions share it, and it never changes once it is there. The layers
    that *source* reads are followed too. Raises UsdFileError when a file cannot be read or copied.
    """
    embedding = _Embedding(store, is_outside)
    layer = open_copy(source)
    embedding.redirect(layer, source.parent)
    if embedding.copied:
        write_layer(layer, source.parent, destination)
    return embedding.copied


class _Embedding:
    """The copies made for one publish."""

    def __init__(self, store: Path, is_outside: Callable[[Path], bool]) -> None:
        self.copied: list[str] = []
        self._store = store
        self._is_outside = is_outside
        # Each layer met outside, and what replaces it.
        self._layers: dict[Path, Path] = {}

    def redirect(self, layer: Sdf.Layer, folder: Path) -> None:
        """Make *layer*, read from *folder*, read the copies."""
        copies: dict[str, str] = {}
        by_folder: dict[Path, list[ExternalFile]] = {}
        for external in external_files(layer, folder):
            file = Path(external.resolved)
            if not external.exists or file.is_dir() or not self._is_outside(file):
                continue
            if file.suffix.lower() in _LAYERS:
                copies[external.path] = self._copy_layer(file).as_posix()
            else:
                by_folder.setdefault(file.parent, []).append(external)

        # The images of a sequence stay together, a player reads them as one.
        for externals in by_folder.values():
            files = [Path(external.resolved) for external in externals]
            kept = self._copy_group(files)
            for external, file in zip(externals, files, strict=True):
                copies[external.path] = (kept / file.name).as_posix()

        def replace(path: str) -> str:
            return copies.get(path, path)

        if copies:
            UsdUtils.ModifyAssetPaths(layer, replace)

    def _copy_layer(self, file: Path) -> Path:
        if file in self._layers:
            return self._layers[file]
        # Two layers that read each other: the second meets the first before its copy is done, and leaves it there.
        self._layers[file] = file

        layer = open_copy(file)
        self.redirect(layer, file.parent)
        workspace = self._make_workspace()
        try:
            write_layer(layer, file.parent, workspace / file.name)
            kept = self._keep(workspace)
        finally:
            shutil.rmtree(workspace, ignore_errors=True)

        self.copied.append(str(file))
        self._layers[file] = kept / file.name
        return self._layers[file]

    def _copy_group(self, files: list[Path]) -> Path:
        """The folder of the store that holds *files*, all from one folder."""
        workspace = self._make_workspace()
        try:
            for file in files:
                for tile in tiles_of(file):
                    shutil.copy2(tile, workspace / tile.name)
            kept = self._keep(workspace)
        except OSError as exc:
            raise UsdFileError(f"{files[0].parent} cannot be copied beside the publish: {exc}") from exc
        finally:
            shutil.rmtree(workspace, ignore_errors=True)
        self.copied.extend(str(file) for file in files)
        return kept

    def _make_workspace(self) -> Path:
        """A folder at the depth of the final one: the relative paths written there are already right."""
        workspace = self._store / f"~flux_tmp_{uuid.uuid4().hex}"
        try:
            workspace.mkdir(parents=True)
        except OSError as exc:
            raise UsdFileError(f"{self._store} cannot be written: {exc}") from exc
        return workspace

    def _keep(self, workspace: Path) -> Path:
        """Give *workspace* the name of its content, or answer the folder that already holds the same."""
        kept = self._store / _content_name(workspace)
        if kept.is_dir():
            return kept
        try:
            workspace.rename(kept)
        except OSError as exc:
            # Fine when somebody else has just published the same files.
            if not kept.is_dir():
                raise UsdFileError(f"{kept} cannot be written: {exc}") from exc
        return kept


def _content_name(folder: Path) -> str:
    digest = hashlib.sha256()
    for file in sorted(folder.iterdir()):
        digest.update(file.name.encode("utf-8"))
        with file.open("rb") as stream:
            while block := stream.read(_BLOCK):
                digest.update(block)
    return digest.hexdigest()[:16]
