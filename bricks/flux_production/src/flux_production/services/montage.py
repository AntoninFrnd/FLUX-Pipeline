"""Export of the Timeline auto edit.

The renderer sends the edit it plays (shots in order, each with its duration in frames and the media picked for
it). Media are re-resolved from their project-relative location (never a client-given absolute path), then
written to <dest>/<name>_<date>/:

    media/0010_010_0020_anim.mov   the picked live files, in edit order
    <name>.otio                    timeline for Resolve / OTIO tools
    <name>.edl                     CMX 3600 timeline (Premiere, Resolve, Avid)
    <name>.mov                     one H.264 movie of the whole edit (ffmpeg)

A shot without media is a black gap of its duration in all three. Without ffmpeg the folder export still runs.
"""

from __future__ import annotations

import json
import re
import shutil
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

from flux_production.core.timelines import Row, build_edl, build_otio
from flux_production.infrastructure.ffmpeg import find_ffmpeg, render_mov
from flux_production.services.ref_media import RefMedia

DEFAULT_FPS = 24.0
_NOT_IN_A_FILE_NAME = re.compile(r"[^A-Za-z0-9_.-]+")
NO_FFMPEG = (
    "ffmpeg introuvable sur ce poste : pas de .mov. Installe-le (winget install Gyan.FFmpeg) ou renseigne FLUX_FFMPEG."
)


def safe_name(text: str) -> str:
    """*text* reduced to file-name characters, "montage" when nothing is left."""
    return _NOT_IN_A_FILE_NAME.sub("_", (text or "").strip()).strip("_") or "montage"


def export_montage(
    ref_media: RefMedia,
    project_path: Path,
    clips: list[dict[str, Any]],
    fps: float,
    dest_dir: str,
    name: str,
    mov: bool = True,
    folder: bool = True,
) -> dict[str, Any]:
    """Write the edit to <dest_dir>/<name>_<date>/ (media + .otio + .edl, and / or .mov)."""
    if not clips:
        raise ValueError("Montage vide")
    destination = Path(dest_dir or "")
    if not dest_dir or not destination.is_dir():
        raise ValueError("Dossier de destination introuvable")

    fps = float(fps) if fps and fps > 0 else DEFAULT_FPS
    title = safe_name(name)
    out_dir = destination / f"{title}_{datetime.now():%Y%m%d_%H%M%S}"
    out_dir.mkdir(parents=True)

    # Every media is resolved first; a bad one becomes a gap, reported.
    warnings: list[str] = []
    rows = [_row(ref_media, project_path, index, clip, out_dir, folder, warnings) for index, clip in enumerate(clips)]

    result: dict[str, Any] = {
        "dir": str(out_dir),
        "mov": None,
        "otio": None,
        "edl": None,
        "shots": len(rows),
        "missing": sum(1 for row in rows if not row["file"]),
        "warnings": warnings,
    }

    if folder:
        otio = out_dir / f"{title}.otio"
        otio.write_text(json.dumps(build_otio(title, rows, fps), indent=2), encoding="utf-8")
        edl = out_dir / f"{title}.edl"
        edl.write_text(build_edl(title, rows, fps), encoding="utf-8")
        result["otio"], result["edl"] = str(otio), str(edl)

    if mov:
        ffmpeg = find_ffmpeg()
        if not ffmpeg:
            warnings.append(NO_FFMPEG)
        else:
            with tempfile.TemporaryDirectory(prefix="flux_montage_") as work:
                movie = out_dir / f"{title}.mov"
                render_mov(ffmpeg, rows, fps, movie, Path(work))
                result["mov"] = str(movie)

    return result


def _row(
    ref_media: RefMedia,
    project_path: Path,
    index: int,
    clip: dict[str, Any],
    out_dir: Path,
    folder: bool,
    warnings: list[str],
) -> Row:
    """One shot of the edit; its media copied into <out_dir>/media when *folder* is set."""
    row: Row = {
        "seq": str(clip.get("seq") or ""),
        "shot": str(clip.get("shot") or ""),
        "frames": max(1, int(clip.get("frames") or 1)),
        "label": "",
        "file": None,
    }
    media = clip.get("media")
    if not media:
        return row

    try:
        source = ref_media.resolve_clip_media(project_path, media)
        row["label"] = str(media.get("label") or media.get("step") or "")
        if not folder:
            row["file"] = str(source)
            return row

        step = safe_name(str(media.get("step") or "media"))
        file_name = f"{(index + 1) * 10:04d}_{safe_name(row['seq'])}_{safe_name(row['shot'])}_{step}"
        copy = out_dir / "media" / f"{file_name}{source.suffix.lower()}"
        copy.parent.mkdir(exist_ok=True)
        shutil.copy2(source, copy)
        row["file"] = str(copy)
    except (ValueError, FileNotFoundError, OSError) as exc:
        warnings.append(f"{row['seq']} {row['shot']} : média introuvable ({exc}), plan noir")
    return row
