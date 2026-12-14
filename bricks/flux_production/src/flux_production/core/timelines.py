"""Timelines of the auto edit: CMX 3600 EDL and OpenTimelineIO JSON, written by hand (no extra dependency).

Each row is one shot in edit order: {"seq", "shot", "frames", "label", "file"}; a row without a file is a black
gap of its duration.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

Row = dict[str, Any]

# The record side of the EDL starts at 01:00:00:00.
RECORD_START_HOURS = 1


def timecode(frames: int, fps: int) -> str:
    """HH:MM:SS:FF of *frames* at *fps*."""
    fps = max(1, fps)
    hours, rest = divmod(frames, 3600 * fps)
    minutes, rest = divmod(rest, 60 * fps)
    seconds, frame = divmod(rest, fps)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}:{frame:02d}"


def build_edl(title: str, rows: list[Row], fps: float) -> str:
    """CMX 3600 EDL; gaps are left empty (the record time keeps running)."""
    rate = max(1, round(fps))
    lines = [f"TITLE: {title}", "FCM: NON-DROP FRAME", ""]
    record = RECORD_START_HOURS * 3600 * rate
    event = 0

    for row in rows:
        frames = row["frames"]
        if row.get("file"):
            event += 1
            source = f"{timecode(0, rate)} {timecode(frames, rate)}"
            recorded = f"{timecode(record, rate)} {timecode(record + frames, rate)}"
            lines.append(f"{event:03d}  AX       V     C        {source} {recorded}")
            lines.append(f"* FROM CLIP NAME: {Path(row['file']).name}")
            lines.append(f"* COMMENT: {row['seq']} {row['shot']} {row.get('label', '')}".rstrip())
            lines.append("")
        record += frames

    return "\n".join(lines) + "\n"


def build_otio(title: str, rows: list[Row], fps: float) -> dict[str, Any]:
    """OpenTimelineIO JSON of the edit, one video track."""
    children = [_otio_item(row, fps) for row in rows]
    track: dict[str, Any] = {
        "OTIO_SCHEMA": "Track.1",
        "name": "V1",
        "kind": "Video",
        "metadata": {},
        "source_range": None,
        "effects": [],
        "markers": [],
        "enabled": True,
        "children": children,
    }
    return {
        "OTIO_SCHEMA": "Timeline.1",
        "name": title,
        "metadata": {},
        "global_start_time": None,
        "tracks": {
            "OTIO_SCHEMA": "Stack.1",
            "name": "tracks",
            "metadata": {},
            "source_range": None,
            "effects": [],
            "markers": [],
            "enabled": True,
            "children": [track],
        },
    }


def _otio_item(row: Row, fps: float) -> dict[str, Any]:
    name = f"{row['seq']} {row['shot']}"
    source_range = _time_range(row["frames"], fps)

    if not row.get("file"):
        return {
            "OTIO_SCHEMA": "Gap.1",
            "name": name,
            "metadata": {},
            "source_range": source_range,
            "effects": [],
            "markers": [],
            "enabled": True,
        }

    media = Path(row["file"])
    return {
        "OTIO_SCHEMA": "Clip.2",
        "name": name,
        "metadata": {"flux": {"department": row.get("label", "")}},
        "source_range": source_range,
        "effects": [],
        "markers": [],
        "enabled": True,
        "media_references": {
            "DEFAULT_MEDIA": {
                "OTIO_SCHEMA": "ExternalReference.1",
                "name": media.name,
                "target_url": media.resolve().as_uri(),
                "available_range": None,
                "metadata": {},
            }
        },
        "active_media_reference_key": "DEFAULT_MEDIA",
    }


def _time_range(duration: int, fps: float) -> dict[str, Any]:
    return {
        "OTIO_SCHEMA": "TimeRange.1",
        "start_time": _rational_time(0, fps),
        "duration": _rational_time(duration, fps),
    }


def _rational_time(value: float, fps: float) -> dict[str, Any]:
    return {"OTIO_SCHEMA": "RationalTime.1", "rate": float(fps), "value": float(value)}
