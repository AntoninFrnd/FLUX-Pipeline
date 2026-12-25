"""A frame sequence published in one folder: <stem>.<frame>.<ext>, the frame padded as written on disk."""

from __future__ import annotations

import re
from pathlib import Path

from flux_importer.infrastructure.project_files import files_in

# <stem>.<frame>.<ext>, the extension compound or not (.bgeo.sc).
_FRAME = re.compile(r"(?P<stem>.+)\.(?P<frame>\d+)(?P<extension>\.[a-z][a-z0-9.]*)", re.IGNORECASE)


def sequence_of_frame(file: Path) -> dict[str, object] | None:
    """The whole sequence *file* is a frame of, None when its name holds no frame number."""
    frame = _FRAME.fullmatch(file.name)
    if frame is None:
        return None
    return sequence_from_folder(file.parent, frame["stem"], frame["extension"])


def sequence_from_folder(folder: Path, stem: str, only: str = "") -> dict[str, object] | None:
    """Resolve answer for the frames ``<stem>.<frame>.<ext>`` of *folder*, None when it holds none.

    ``frame_pattern`` is the path with a printf ``%0Nd`` frame token; ``path`` stays a real first-frame file so
    callers that only read ``path`` still get a valid file. *only* keeps one extension, for a folder that holds the
    same frames in several formats.
    """
    prefix = stem + "."
    frames: list[int] = []
    extension = ""
    padding = 0

    for file in files_in(folder):
        if not file.name.startswith(prefix):
            continue
        frame_text, dot, extension_rest = file.name[len(prefix) :].partition(".")
        if not dot or not frame_text.isdigit():
            continue
        if only and only != "." + extension_rest:
            continue
        frames.append(int(frame_text))
        extension = "." + extension_rest
        # The padding is the width of the frame token on disk (0001 -> 4).
        padding = padding or len(frame_text)

    if not frames:
        return None

    frames.sort()
    first_file = folder / f"{stem}.{frames[0]:0{padding}d}{extension}"
    return {
        "ok": True,
        "path": str(first_file),
        "ext": extension,
        "exists": True,
        "is_sequence": True,
        "first": frames[0],
        "last": frames[-1],
        "frame_pattern": str(folder / f"{stem}.%0{padding}d{extension}"),
    }
