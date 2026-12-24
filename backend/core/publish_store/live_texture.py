# live_texture.py: the .tx made from a published texture stays with it.
#
# The conversion writes it beside its image, in the vNNN/ folder. It is part of that version and never a format of the
# task: its LIVE goes where the LIVE of the image goes, and disappears when that version of the image has no .tx (a
# missing .tx is seen, the .tx of another version is not). A .tx published alone, without its image, is a format like
# any other.

from __future__ import annotations

from collections.abc import Collection
from pathlib import Path

from flux_naming.naming import is_version_label

from core.publish_store import live_pointer as lp

TX_EXT = ".tx"
# The images the conversion reads (flux_publisher, which this layer cannot import).
TEXTURE_EXTS = frozenset({".exr", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".tga", ".hdr", ".bmp"})


def follow_texture(dest: Path, base: str, ext: str, *, user: str = "") -> None:
    """Put the LIVE .tx of the texture *ext* on the version its image is live on, or remove it when there is none.

    To call once the conversion of a publish has ended, whatever it gave. Raises OSError when LIVE is held.
    """
    lock = lp.read_lock(dest)

    def choose() -> list[lp.VersionFile]:
        live = lp.read_live(dest, base, ext)
        # Somebody locked or unlocked meanwhile: that already moved the .tx.
        if lp.read_lock(dest) != lock or live is None or live["origin"] is None:
            return []
        image = lp.VersionFile(ext, live["version"] or "", live["origin"])
        moves: list[lp.VersionFile] = []
        for tx in tx_of(dest, base, [image]):
            current = lp.read_live(dest, base, tx.ext)
            if current is None or current["version"] != tx.version:
                moves.append(tx)
        return moves

    lp.move_lives(dest, base, choose, lock, user)


def tx_of(dest: Path, base: str, images: list[lp.VersionFile]) -> list[lp.VersionFile]:
    """Where the LIVE .tx go when LIVE goes to these *images*; without a path when it has to disappear."""
    found: dict[str, lp.VersionFile] = {}
    for image in images:
        element, dot, extension = image.ext.rpartition(".")
        if f"{dot}{extension}".lower() not in TEXTURE_EXTS or image.path is None:
            continue
        ext = f"{element}{TX_EXT}"
        path = image.path.with_suffix(TX_EXT)
        # The tiles of a UDIM map are read in the version folder: they have no LIVE of their own.
        has_tx = image.path.is_file() and path.is_file()
        if has_tx or ext not in found:
            found[ext] = lp.VersionFile(ext, image.version, path if has_tx else None)

    moves: list[lp.VersionFile] = []
    for tx in found.values():
        live = lp.read_live(dest, base, tx.ext)
        if live is None and tx.path is None:
            continue
        if live is None or _is_made_from_an_image(live):
            moves.append(tx)
    return moves


def is_derived(ext: str, exts: Collection[str]) -> bool:
    """True for a .tx whose image is among the *exts* of the same version."""
    if not ext.endswith(TX_EXT):
        return False
    element = ext.removesuffix(TX_EXT)
    return any(f"{element}{image}" in exts for image in TEXTURE_EXTS)


def numbered_with(ext: str) -> frozenset[str]:
    """The extensions whose versions take a number from *ext*, itself included."""
    ext = ext.lower()
    if ext in TEXTURE_EXTS:
        return frozenset({ext, TX_EXT})
    return TEXTURE_EXTS | {TX_EXT} if ext == TX_EXT else frozenset({ext})


def version_of(published: Path) -> tuple[Path, str, Path] | None:
    """(publish folder, base, version file) of a published texture, given its LIVE or its version; None elsewhere."""
    label = published.parent.name
    base = published.stem.removesuffix(f"_{label}")
    if not is_version_label(label) or base == published.stem:
        return None

    dest = published.parent.parent
    if published.parent != lp.live_dir(dest):
        return dest, base, published
    live = lp.read_live(dest, base, published.suffix)
    if live is None or live["origin"] is None:
        return None
    return dest, base, live["origin"]


def _is_made_from_an_image(live: lp.LiveInfo) -> bool:
    """False for a .tx published alone. One without notes was written beside LIVE by a conversion."""
    origin = live["origin"]
    if origin is None:
        return True
    images = {origin.with_suffix(ext) for ext in TEXTURE_EXTS}
    return any(image.exists() for image in images)
