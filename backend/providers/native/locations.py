# Native Locations provider: entity ref + traits -> published file, read side only.
#
# Traits: "step" (required, key "step:geo" or bare "geo"), "task" (default:
# the step's default task in tokens.json), "variant" (default "main"), "format" (extension
# without dot, optional: without it the first format found wins, like
# publish_layout.find_live_file). The folder and base name are the ones a publish of that
# entity uses: the FLUX filename is composed with flux_naming and resolved by
# publish_core.resolve_publish_path ({variant} folder holding vNNN/ and live/).
# An asset's type comes from tokens.json (name -> type), a shot's episode from its seq.

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

from core.paths import get_project_path
from core.publish_store import live_pointer as lp
from core.publish_store import publish_layout as pl
from core.publish_store.resolve import resolve_publish_path
from core.tokens_store import load_tokens
from flux_contracts import LIVE, EntityRef, Location, Traits, Version, split_key
from flux_naming import tokens as tk
from flux_naming.constants import DEFAULT_PADDING, DEFAULT_VARIANT
from flux_naming.naming import build_filename, format_token, get_base_name

from .entities import ASSET, SHOT


def _trait(traits: Traits, name: str) -> str:
    raw = traits.get(name) or ""
    value = split_key(raw)[1] if ":" in raw else raw
    return format_token(value)


class NativeLocations:
    """Locations over tokens + publish_layout + live_pointer."""

    def __init__(self, padding: int = DEFAULT_PADDING) -> None:
        self.padding = padding

    def resolve(self, ref: EntityRef, traits: Traits, version: Version = LIVE) -> Location | None:
        target = self.publish_folder(ref, traits)
        if target is None:
            return None
        folder, base = target
        fmt = _fmt(traits)
        if version.is_live:
            return self._resolve_live(ref, traits, folder, base, fmt)
        path = self._version_file(folder, base, version, fmt)
        if path is None:
            return None
        return Location(ref, traits, str(path), version)

    def list_versions(self, ref: EntityRef, traits: Traits) -> list[Version]:
        target = self.publish_folder(ref, traits)
        if target is None:
            return []
        folder, base = target
        fmt = _fmt(traits)
        found: list[Version] = []
        for number, vdir in pl.version_dirs(folder):
            if number >= 1 and _holds(vdir, base, number, fmt, self.padding):
                found.append(Version(number))
        return found

    def publish_folder(self, ref: EntityRef, traits: Traits) -> tuple[Path, str] | None:
        """({variant} folder, base name) a publish of *ref* + *traits* uses, None if unknown."""
        step = _trait(traits, "step")
        if not step:
            return None
        root = get_project_path(ref.project)
        tokens = load_tokens(root)
        entity: dict[str, Any] = {
            "project": format_token(root.name),
            "step": step,
            "variant": _trait(traits, "variant") or DEFAULT_VARIANT,
        }
        name = format_token(ref.name)
        if ref.kind == ASSET:
            type_ = tk.type_of_name(tokens, name)
            if not type_:
                return None
            entity.update(type=type_, name=name)
            is_shot = False
        elif ref.kind == SHOT and ref.parent is not None:
            seq = format_token(ref.parent.name)
            entity.update(seq=seq, shot=name, ep=tk.ep_of_seq(tokens, seq), is_shot=True)
            is_shot = True
        else:
            return None
        entity["task"] = _trait(traits, "task") or tk.default_task(tokens, step, is_shot)
        filename = build_filename(entity, "x")
        folder = resolve_publish_path(root, filename)
        if folder is None:
            return None
        return folder, get_base_name(filename)

    # ── internals ─────────────────────────────────────────────────────────────

    @staticmethod
    def _resolve_live(ref: EntityRef, traits: Traits, folder: Path, base: str, fmt: str | None) -> Location | None:
        # live/<base>_live.<ext> (pointer layer, .link or copy) records its vNNN.
        exts = [f".{fmt}"] if fmt else pl.live_extensions(folder, base)
        read_live = cast(
            "Callable[[Path, str, str], dict[str, Any] | None]",
            lp.read_live,  # pyright: ignore[reportUnknownMemberType]
        )
        for ext in exts:
            info = read_live(folder, base, ext)
            if info is not None:
                label = info.get("version")
                try:
                    version = Version.parse(label) if label else LIVE
                except ValueError:
                    version = LIVE
                return Location(ref, traits, str(info["target"]), version)
        return None

    def _version_file(self, folder: Path, base: str, version: Version, fmt: str | None) -> Path | None:
        """vNNN/<base>_vNNN.<ext> (the format asked, else the first one), else the
        version folder itself when it holds a frame sequence."""
        label = version.label(self.padding)
        path = pl.find_version_file(folder, base, label, fmt)
        if path is not None and not _is_frame(path.name, base, label):
            return path
        vdir = folder / label
        if _holds(vdir, base, cast("int", version.number), fmt, self.padding):
            return vdir
        return None


def _fmt(traits: Traits) -> str | None:
    return (traits.get("format") or "").lstrip(".").lower() or None


def _is_frame(name: str, base: str, label: str) -> bool:
    """<base>_vNNN.<frame>.<ext>: a frame of a sequence."""
    rest = name[len(f"{base}_{label}.") :].split(".")
    return len(rest) >= 2 and rest[0].isdigit()


def _holds(vdir: Path, base: str, number: int, fmt: str | None, padding: int) -> bool:
    """True when version folder *vdir* holds a published file of *base* (in *fmt*)."""
    if not vdir.is_dir():
        return False
    stem = f"{base}_v{str(number).zfill(padding)}."
    for p in vdir.iterdir():
        listed = p.is_file() and pl.is_listed(p.name) and p.name.startswith(stem)
        if listed and (fmt is None or lp.full_ext(p.name).lstrip(".").lower() == fmt):
            return True
    return False
