"""The media files on disk: which asked items can be played, and the other videos of their folders."""

from __future__ import annotations

from pathlib import Path

from flux_review.core.media import MediaItem, is_supported, is_video, without_live_copy


def split_items(items: list[MediaItem]) -> tuple[list[MediaItem], list[MediaItem]]:
    """Separate the playable items from the ones to report (missing file, format Keyframe does not play)."""
    playable: list[MediaItem] = []
    skipped: list[MediaItem] = []
    for item in items:
        raw = item.get("path") or ""
        path = Path(raw)
        if not raw or not path.is_file():
            skipped.append({**item, "reason": "introuvable"})
        elif not is_supported(path):
            skipped.append({**item, "reason": f"format non supporté ({path.suffix or 'sans extension'})"})
        else:
            playable.append({**item, "path": str(path)})

    return playable, skipped


def folder_videos(folder: Path) -> list[Path]:
    """The videos of *folder*, oldest version first, without the live.* copy of the newest one."""
    if not folder.is_dir():
        return []

    videos: list[Path] = []
    for entry in folder.iterdir():
        if entry.is_file() and is_video(entry):
            videos.append(entry)
    return without_live_copy(videos)


def sibling_videos(playable: list[MediaItem]) -> list[Path]:
    """The other videos of the folders of *playable*, each once, the asked ones left out."""
    asked: set[Path] = set()
    for item in playable:
        asked.add(Path(item["path"]).resolve())
    folders = dict.fromkeys(Path(item["path"]).parent for item in playable)

    siblings: list[Path] = []
    seen: set[Path] = set()
    for folder in folders:
        for video in folder_videos(folder):
            resolved = video.resolve()
            if resolved in asked or resolved in seen:
                continue
            seen.add(resolved)
            siblings.append(video)

    return siblings
