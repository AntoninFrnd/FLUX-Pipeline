"""ffmpeg, the external program that renders the auto edit to one H.264 movie.

ffmpeg is found on the machine (FLUX_FFMPEG, PATH, a winget install); it is never linked nor shipped (ADR 0007).
"""

from __future__ import annotations

import glob
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from flux_production.core.media import kind_for_ext

DEFAULT_SIZE = (1920, 1080)
_VIDEO_SIZE = re.compile(r"Video:.*?(\d{2,5})x(\d{2,5})")
_ENCODE = ["-an", "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p"]


def find_ffmpeg() -> str | None:
    """ffmpeg.exe of this machine: FLUX_FFMPEG, PATH, then a winget or a manual install."""
    configured = os.environ.get("FLUX_FFMPEG", "").strip()
    if configured and Path(configured).is_file():
        return configured

    on_path = shutil.which("ffmpeg")
    if on_path:
        return on_path

    local = os.environ.get("LOCALAPPDATA", "")
    patterns = [
        os.path.join(local, "Microsoft", "WinGet", "Packages", "*FFmpeg*", "*", "bin", "ffmpeg.exe"),
        os.path.join(local, "Microsoft", "WinGet", "Links", "ffmpeg.exe"),
        r"C:\ffmpeg\bin\ffmpeg.exe",
        r"C:\Program Files\ffmpeg\bin\ffmpeg.exe",
    ]
    for pattern in patterns:
        hits = sorted(glob.glob(pattern))
        if hits:
            return hits[-1]
    return None


def render_mov(ffmpeg: str, rows: list[dict[str, Any]], fps: float, out: Path, work: Path) -> None:
    """One H.264 .mov: each shot encoded to its exact frame count in *work*, then concatenated into *out*.

    Raises RuntimeError with ffmpeg's last line when a step fails.
    """
    width, height = _frame_size(ffmpeg, rows)
    fit = (
        f"scale={width}:{height}:force_original_aspect_ratio=decrease,"
        f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1,fps={fps},format=yuv420p"
    )

    segments: list[Path] = []
    for index, row in enumerate(rows):
        segment = work / f"seg_{index:04d}.mov"
        process = _run(_segment_command(ffmpeg, row, fps, fit, width, height) + _ENCODE + [str(segment)])
        if process.returncode != 0 or not segment.is_file():
            raise RuntimeError(f"ffmpeg a échoué sur {row['seq']} {row['shot']} : {_last_line(process)}")
        segments.append(segment)

    listing = work / "concat.txt"
    listing.write_text("".join(f"file '{segment.as_posix()}'\n" for segment in segments), encoding="utf-8")
    process = _run([ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", str(listing), "-c", "copy", str(out)])
    if process.returncode != 0 or not out.is_file():
        raise RuntimeError(f"ffmpeg n'a pas pu assembler le montage : {_last_line(process)}")


def _frame_size(ffmpeg: str, rows: list[dict[str, Any]]) -> tuple[int, int]:
    """The first video's size (playblasts), else the first image's, else 1080p; even for yuv420p."""
    with_media = [row for row in rows if row.get("file")]
    with_media.sort(key=lambda row: kind_for_ext(Path(row["file"]).suffix) != "video")

    size = None
    for row in with_media:
        size = _probe_size(ffmpeg, Path(row["file"]))
        if size:
            break

    width, height = size or DEFAULT_SIZE
    return width - width % 2, height - height % 2


def _segment_command(ffmpeg: str, row: dict[str, Any], fps: float, fit: str, width: int, height: int) -> list[str]:
    frames = str(max(1, row["frames"]))
    source = row.get("file")
    kind = kind_for_ext(Path(source).suffix) if source else ""

    if source and kind == "video":
        # Too short: hold the last frame; too long: cut at the shot duration.
        return [ffmpeg, "-y", "-i", source, "-vf", f"{fit},tpad=stop_mode=clone:stop=-1", "-frames:v", frames]
    if source and kind == "image":
        return [ffmpeg, "-y", "-loop", "1", "-framerate", str(fps), "-i", source, "-vf", fit, "-frames:v", frames]

    black = f"color=c=black:s={width}x{height}:r={fps}"
    return [ffmpeg, "-y", "-f", "lavfi", "-i", black, "-vf", "format=yuv420p", "-frames:v", frames]


def _probe_size(ffmpeg: str, path: Path) -> tuple[int, int] | None:
    """Width / height of the first video stream, read from ffmpeg's banner."""
    banner = _run([ffmpeg, "-hide_banner", "-i", str(path)]).stderr
    match = _VIDEO_SIZE.search(banner)
    return (int(match.group(1)), int(match.group(2))) if match else None


def _run(command: list[str]) -> subprocess.CompletedProcess[str]:
    no_window = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.run(command, capture_output=True, text=True, errors="replace", creationflags=no_window)


def _last_line(process: subprocess.CompletedProcess[str]) -> str:
    lines = process.stderr.strip().splitlines()
    return lines[-1] if lines else "?"
