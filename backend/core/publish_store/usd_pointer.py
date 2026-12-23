# usd_pointer.py: the small USD layer that stands for LIVE.
#
# live/<base>_live.usd holds no scene data: it sublayers one version (../vNNN/<file>) and notes which one in
# customLayerData.flux. USD reads some metadata (defaultPrim, units, frame range, render settings) on the opened
# layer only, never through a sublayer: the pointer repeats them, or whoever opens live/ gets another scene.
#
# Text files are read here without pxr, which is slow to load in the backend. Binary files need it.
#
# pxr ships no type stubs:
# pyright: reportMissingTypeStubs=false, reportAttributeAccessIssue=false, reportUnknownMemberType=false
# pyright: reportUnknownVariableType=false, reportUnknownArgumentType=false, reportUnknownParameterType=false

from __future__ import annotations

import os
import re
from collections.abc import Generator, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from flux_runtime.files import retry_refused
from flux_runtime.logs import get_logger

if TYPE_CHECKING:
    from pxr import Sdf

log = get_logger(__name__)

TEXT_FIELDS = ("defaultPrim", "upAxis", "renderSettingsPrimPath", "colorManagementSystem")
NUMBER_FIELDS = (
    "metersPerUnit",
    "kilogramsPerUnit",
    "startTimeCode",
    "endTimeCode",
    "timeCodesPerSecond",
    "framesPerSecond",
)

# Also read on the opened layer only, but not repeated: FLUX writes none, a warning says when a file has one.
LOST_FIELDS = ("expressionVariables", "colorConfiguration")

TEXT_MAGIC = b"#usda"
_FIRST_READ_BYTES = 65536
_READ_GROWTH = 8

# One word, string, asset path, comment or bracket of a usda header. An opening quote that no other
# alternative takes belongs to a string cut by the end of the read.
_TOKEN = re.compile(
    r'"""(?:[^\\]|\\.)*?"""'
    r"|'''(?:[^\\]|\\.)*?'''"
    r'|"(?:[^"\\\n]|\\.)*"(?!")'
    r"|'(?:[^'\\\n]|\\.)*'(?!')"
    r"|@@@.*?@@@"
    r"|@[^@\n]*@(?!@)"
    r"|\#[^\n]*"
    r"|[\[\](){}=]"
    r"|[^\s\[\](){}=,;\"'@\#]+"
    r"|[\"'@]",
    re.DOTALL,
)
_CUT_STRING = frozenset("\"'@")

Entries = dict[tuple[str, ...], str]


class UnreadableUsdError(OSError):
    """The metadata of a USD file could not be read: a pointer to it would lose them."""


def read_layer_flux(path: Path) -> dict[str, str] | None:
    """What a pointer layer notes about its version (version, target, published_at, user, lock), None for another file.

    Raises PermissionError when the file stays refused: it must not pass for a pointer without notes.
    """
    if _is_text(path):
        try:
            entries = _text_metadata(path)
        except UnreadableUsdError as exc:
            log.warning("%s", exc)  # a damaged LIVE is replaced by the next publish
            return None
        flux = {
            keys[-1]: _unquote(value) for keys, value in entries.items() if keys[:-1] == ("customLayerData", "flux")
        }
        return flux or None

    layer = _open_binary(path)
    if layer is None:
        return None
    stored = cast("Mapping[str, object] | None", dict(layer.customLayerData).get("flux"))
    if not stored:
        return None
    return {key: str(value) for key, value in stored.items()}


def read_usd_root_info(path: Path) -> dict[str, Any]:
    """The metadata a pointer layer repeats, as far as they can be read (empty for an unreadable file)."""
    try:
        return _root_info(path)
    except OSError as exc:
        log.debug("%s", exc)
        return {}


def write_pointer(path: Path, version_file: Path, target: str, notes: Mapping[str, str]) -> None:
    """Write at *path* the layer that sublayers *target*, the path of *version_file* seen from live/.

    Raises UnreadableUsdError when the metadata of the version cannot be read.
    """
    text = _pointer_text(target, notes, _root_info(version_file))
    if path.suffix.lower() != ".usdc":
        path.write_text(text, encoding="utf-8", newline="\n")
        return

    try:
        from pxr import Sdf  # noqa: PLC0415 - heavy, only for a binary pointer
    except ImportError as exc:
        raise UnreadableUsdError(f"USD library missing, cannot write {path.name}") from exc
    layer = Sdf.Layer.CreateAnonymous(".usda")
    if not layer.ImportFromString(text) or not layer.Export(str(path)):
        raise OSError(f"Cannot write {path}")


# ── Reading ────────────────────────────────────────────────────────────────────


def _root_info(path: Path) -> dict[str, Any]:
    info: dict[str, Any] = {}
    if _is_text(path):
        entries = _text_metadata(path)
        for field in TEXT_FIELDS:
            if (field,) in entries:
                info[field] = _unquote(entries[field,])
        for field in NUMBER_FIELDS:
            if (field,) in entries:
                info[field] = _number(path, field, entries[field,])
        _warn_lost(path, {keys[0] for keys in entries})
        return info

    layer = _open_binary(path)
    if layer is None:
        raise UnreadableUsdError(f"Unreadable USD file, or USD library missing: {path}")
    root = layer.pseudoRoot
    for field in TEXT_FIELDS:
        if root.HasInfo(field):
            info[field] = str(root.GetInfo(field))
    for field in NUMBER_FIELDS:
        if root.HasInfo(field):
            info[field] = float(root.GetInfo(field))
    _warn_lost(path, {field for field in LOST_FIELDS if root.HasInfo(field)})
    return info


def _number(path: Path, field: str, value: str) -> float:
    try:
        return float(value)
    except ValueError as exc:
        raise UnreadableUsdError(f"{field} is not a number in {path}: {value}") from exc


def _warn_lost(path: Path, fields: set[str]) -> None:
    for field in LOST_FIELDS:
        if field in fields:
            log.warning("%s of %s is not seen through live/: USD reads it on the opened file only", field, path)


def _is_text(path: Path) -> bool:
    try:
        with retry_refused(lambda: open(path, "rb")) as stream:
            return stream.read(len(TEXT_MAGIC)) == TEXT_MAGIC
    except FileNotFoundError:
        return False


def _open_binary(path: Path) -> Sdf.Layer | None:
    try:
        from pxr import Sdf, Tf  # noqa: PLC0415 - heavy, only for a binary file
    except ImportError:
        return None
    try:
        return Sdf.Layer.OpenAsAnonymous(str(path), metadataOnly=True)
    except Tf.ErrorException as exc:
        log.debug("USD could not open %s: %s", path, exc)
        return None


def _text_metadata(path: Path) -> Entries:
    """Every `name = value` of the header of a usda file, by its path in the nested dictionaries.

    The header has no size limit (notes, long comments): the read grows until its closing parenthesis.
    """
    length = _FIRST_READ_BYTES
    while True:
        # A publish that replaces the pointer refuses it for a moment.
        with retry_refused(lambda: open(path, "rb")) as stream:
            size = os.fstat(stream.fileno()).st_size
            text = stream.read(length).decode("utf-8", errors="replace")
        entries = _parse_header(text, is_whole=length >= size)
        if entries is not None:
            return entries
        if length >= size:
            raise UnreadableUsdError(f"The header of this USD file never ends: {path}")
        length *= _READ_GROWTH


def _parse_header(text: str, *, is_whole: bool) -> Entries | None:
    """The entries of the leading `( ... )`, empty when the file has none, None when *text* stops before its end."""
    entries: Entries = {}
    scopes: list[str] = []
    name = ""
    has_value = False
    for token in _tokens(text):
        if token in _CUT_STRING:
            return None
        if not scopes and token != "(":
            return {}

        if token == "=":
            has_value = True
        elif token in "([{":
            scopes.append(name if has_value else "")
            has_value = False
        elif token in ")]}":
            scopes.pop()
            if not scopes:
                return entries
        elif has_value:
            entries[(*scopes[1:], name)] = token
            has_value = False
        else:
            name = _unquote(token)
    return {} if is_whole and not scopes else None


def _tokens(text: str) -> Generator[str, None, None]:
    for match in _TOKEN.finditer(text):
        if not match[0].startswith("#"):
            yield match[0]


def _unquote(token: str) -> str:
    for quote in ('"""', "'''", '"', "'"):
        if token.startswith(quote):
            return re.sub(r"\\(.)", r"\1", token[len(quote) : -len(quote)])
    return token


# ── Writing ────────────────────────────────────────────────────────────────────


def _pointer_text(target: str, notes: Mapping[str, str], root_info: Mapping[str, Any]) -> str:
    lines = ["#usda 1.0", "(", "    customLayerData = {", "        dictionary flux = {"]
    for key in sorted(notes):
        lines.append(f"            string {key} = {_quote(notes[key])}")
    lines += ["        }", "    }"]

    for field in TEXT_FIELDS:
        if field in root_info:
            lines.append(f"    {field} = {_quote(root_info[field])}")
    for field in NUMBER_FIELDS:
        if field in root_info:
            lines.append(f"    {field} = {root_info[field]!r}")

    lines += ["    subLayers = [", f"        @{target}@", "    ]", ")", ""]
    return "\n".join(lines)


def _quote(value: str) -> str:
    escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")
    return f'"{escaped}"'
