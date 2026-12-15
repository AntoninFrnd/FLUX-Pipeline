"""The attachment folder of a project: files COPIED from a local path the artist picked or dropped.

Bytes never go through an API (ADR 0005): the copy is made here, under a name taken from the content hash, through a
temporary file so a reader on the share never sees half a file.
"""

from __future__ import annotations

import hashlib
import secrets
import shutil
from pathlib import Path

from flux_team.core import attachments
from flux_team.core.errors import TeamError

_CHUNK_BYTES = 1 << 20
_MAX_SHOWN_NAME = 200


def attach(folder: Path, source: str) -> dict[str, object]:
    """Copy *source* into *folder*: {name, file, size, image}."""
    path = Path(source)
    extension = path.suffix.lower()
    attachments.check_extension(extension)

    try:
        size = path.stat().st_size
    except OSError as exc:
        raise TeamError(f"fichier introuvable : {source}", 404) from exc
    if not path.is_file():
        raise TeamError(f"fichier introuvable : {source}", 404)
    attachments.check_size(size)

    name = attachments.stored_name(_content_hash(path), extension)
    target = folder / name
    if not target.is_file():
        folder.mkdir(parents=True, exist_ok=True)
        temporary = target.with_name(f".flux_tmp_{secrets.token_hex(4)}{extension}")
        shutil.copyfile(path, temporary)
        temporary.replace(target)

    return {
        "name": path.name[:_MAX_SHOWN_NAME],
        "file": name,
        "size": size,
        "image": extension in attachments.IMAGE_EXTENSIONS,
    }


def attached_file(folder: Path, name: str) -> Path:
    """The stored file *name* of *folder*; TeamError 400 for a bad name, 404 when it is not there."""
    attachments.check_stored_name(name)
    path = folder / name
    if not path.is_file():
        raise TeamError("fichier introuvable", 404)
    return path


def _content_hash(path: Path) -> str:
    digest = hashlib.sha1()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(_CHUNK_BYTES), b""):
            digest.update(chunk)
    return digest.hexdigest()
