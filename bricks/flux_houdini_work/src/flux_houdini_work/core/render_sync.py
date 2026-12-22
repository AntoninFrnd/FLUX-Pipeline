"""FLUX Work RENDER <-> Production Timeline (2026-10-10, ADR 0051 addendum).

The render Work holds one block per shot (flux_render_shotnnn: shot + frame range, the range edited on FLUX Render).
Each saved version keeps its blocks in its manifest (``render_blocks``): that is the common base of a three-way compare

    scene (Houdini now)   base (manifest of the loaded version)   Production (Timeline)

* scene changed, Production not          -> push    (Save writes Production)
* Production changed, scene not          -> pull    (the scene takes the Timeline)
* both changed to different values       -> conflict (the artist chooses, shot by shot)
* shot of a block unknown to Production  -> create  (Save creates it, after confirmation)
* shot of the sequence without a block   -> missing (opening adds a block)

A block without a valid range (end < start: FLUX Shot Import not resolved) never pushes. A version saved before this
existed has no base: Production wins (pull). Pure functions, no IO: the caller loads and saves production.json and
plugs in the Timeline lookups.
"""

from __future__ import annotations

from typing import cast

from flux_houdini_work.core.ports import Document, Timeline

FrameRange = tuple[int, int]


def production_ranges(timeline: Timeline, production: Document, seq: str) -> dict[str, FrameRange | None]:
    """{shot: (start, end) | None} of the sequence's shots, Timeline order."""
    seq_entry = timeline.find_sequence(production, seq)
    if seq_entry is None:
        return {}

    seq_id = seq_entry.get("id")
    shots = [shot for shot in _documents(production.get("shots")) if shot.get("seq_id") == seq_id]
    shots.sort(key=_timeline_order)

    ranges: dict[str, FrameRange | None] = {}
    for shot in shots:
        name = str(shot.get("name", "")).lower()
        ranges[name] = _range([shot.get("frame_start"), shot.get("frame_end")])
    return ranges


def plan(
    timeline: Timeline, blocks: list[Document], base_blocks: list[Document] | None, production: Document, seq: str
) -> dict[str, list[Document]]:
    """What a Save (or an opening) must do. *blocks* / *base_blocks*: [{block, shot, range}]."""
    prod = production_ranges(timeline, production, seq)
    base: dict[str, FrameRange | None] = {}
    for base_block in base_blocks or []:
        if base_block.get("shot"):
            base[str(base_block.get("shot", "")).lower()] = _range(base_block.get("range"))
    has_base = base_blocks is not None
    out: dict[str, list[Document]] = {"push": [], "pull": [], "conflicts": [], "create": [], "missing": []}
    seen: set[str] = set()

    for block in blocks:
        shot = str(block.get("shot") or "").lower()
        if not shot:
            continue
        seen.add(shot)
        name = block.get("block")
        scene = _range(block.get("range"))

        if shot not in prod:
            if scene is not None:
                out["create"].append({"block": name, "shot": shot, "range": list(scene)})
            continue

        current = prod[shot]
        if scene == current:
            continue

        if not has_base:
            if current is not None:
                out["pull"].append({"block": name, "shot": shot, "range": list(current)})
            continue

        before = base.get(shot)
        scene_changed = scene is not None and scene != before
        prod_changed = current != before
        if scene is not None and scene_changed and not prod_changed:
            out["push"].append({"block": name, "shot": shot, "range": list(scene)})
        elif prod_changed and not scene_changed:
            if current is not None:
                out["pull"].append({"block": name, "shot": shot, "range": list(current)})
        elif scene is not None and scene_changed and prod_changed:
            flux = list(current) if current else None
            out["conflicts"].append({"block": name, "shot": shot, "houdini": list(scene), "flux": flux})

    for shot, frames in prod.items():
        if shot not in seen:
            out["missing"].append({"shot": shot, "range": list(frames) if frames else None})
    return out


def apply(
    timeline: Timeline, production: Document, seq: str, push: list[Document], create: list[Document]
) -> dict[str, list[str]]:
    """Write *push* ranges and *create* shots into *production* (in place).

    Returns {"updated": [...], "created": [...], "locked": [...]}: a locked shot is never changed.
    """
    seq_entry = timeline.find_sequence(production, seq)
    if seq_entry is None:
        raise ValueError(f"Sequence inconnue dans Production : {seq}")
    seq_id = str(seq_entry["id"])
    done: dict[str, list[str]] = {"updated": [], "created": [], "locked": []}

    for item in push:
        shot = timeline.find_shot(production, seq_id, str(item["shot"]))
        frames = _range(item.get("range"))
        if shot is None or frames is None:
            continue
        if shot.get("locked") or seq_entry.get("locked"):
            done["locked"].append(str(shot["name"]))
            continue
        shot["frame_start"], shot["frame_end"] = frames
        done["updated"].append(str(shot["name"]))

    for item in create:
        frames = _range(item.get("range"))
        name = str(item.get("shot") or "").lower()
        if not name or frames is None or timeline.find_shot(production, seq_id, name) is not None:
            continue
        if seq_entry.get("locked"):
            done["locked"].append(name)
            continue
        shot = timeline.add_shot(production, seq_id, name, origin="houdini")
        shot["frame_start"], shot["frame_end"] = frames
        done["created"].append(name)
    return done


def _range(value: object) -> FrameRange | None:
    """(start, end) of a [start, end] pair, None when it is missing or end < start (unresolved)."""
    if not isinstance(value, list | tuple):
        return None
    pair = list(cast("list[object] | tuple[object, ...]", value))
    if len(pair) < 2:
        return None
    start, end = _frame(pair[0]), _frame(pair[1])
    if start is None or end is None:
        return None
    return (start, end) if end >= start else None


def _frame(value: object) -> int | None:
    """A frame number from a JSON number or numeric text, None otherwise."""
    if isinstance(value, int | float | str):
        try:
            return int(value)
        except (ValueError, OverflowError):
            return None
    return None


def _documents(value: object) -> list[Document]:
    """The JSON objects of a JSON list, other rows skipped (legacy guard)."""
    if not isinstance(value, list):
        return []
    rows = cast("list[object]", value)
    return [cast("Document", row) for row in rows if isinstance(row, dict)]


def _timeline_order(shot: Document) -> tuple[int, str]:
    order = shot.get("order", 0)
    return (order if isinstance(order, int) else 0, str(shot.get("name", "")))
