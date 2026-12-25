# The objects of Photoshop come from COM, which has no types.
# ruff: noqa: ANN401
# photoshop_export.py — publish the active Photoshop document into FLUX (V6 B6).
#
# Level 2, backend-driven COM: Photoshop is scriptable from OUTSIDE via COM
# (photoshop-python-api, MIT, Windows-only), so no in-app plugin is needed. FLUX
# resolves the versioned destination (same token logic as every publish) and tells
# Photoshop to save the active document there, in the requested format.
#
# The format -> save-options mapping is pure (unit-testable). The COM save is
# isolated in save_active_document and lazy-imports the library, so the backend
# (and its tests) run fine on a machine without Photoshop or the lib.

# Pyright: photoshop-python-api and comtypes are untyped.
# pyright: reportMissingTypeStubs=false, reportMissingModuleSource=false, reportUnknownMemberType=false, reportUnknownVariableType=false, reportCallIssue=false

from __future__ import annotations

import contextlib
import json
from collections.abc import Generator
from pathlib import Path
from typing import Any

from core.constants import DEFAULT_PADDING
from flux_runtime.logs import get_logger

log = get_logger(__name__)

# ext -> (photoshop.api save-options class name, kwargs). "asCopy" keeps the
# artist's open document untouched (we export a copy to the pipeline). Formats
# Photoshop can write natively; EXR needs a third-party plugin so it is omitted.
_SAVE_OPTIONS: dict[str, tuple[str, dict[str, Any]]] = {
    ".psd": ("PhotoshopSaveOptions", {}),
    ".psb": ("PhotoshopSaveOptions", {"maximizeCompatibility": True}),
    ".png": ("PNGSaveOptions", {}),
    ".jpg": ("JPEGSaveOptions", {"quality": 12}),
    ".tif": ("TiffSaveOptions", {}),
    ".gif": ("GIFSaveOptions", {}),
    ".bmp": ("BMPSaveOptions", {}),
    ".tga": ("TargaSaveOptions", {}),
}

# These formats hold 8 bits per channel; a deeper document is reduced on a copy.
_EIGHT_BIT_ONLY = (".tga", ".bmp", ".gif")

# Values of the Photoshop constants (PsBitsPerChannelType, PsSaveOptions, PsDialogModes).
_EIGHT_BITS = 8
_CLOSE_WITHOUT_SAVING = 2
_NO_DIALOGS = 3

_SAVE_PSB = """
var format = new ActionDescriptor();
format.putBoolean(stringIDToTypeID("maximizeCompatibility"), %(compatible)s);
var save = new ActionDescriptor();
save.putObject(charIDToTypeID("As  "), stringIDToTypeID("largeDocumentFormat"), format);
save.putPath(charIDToTypeID("In  "), new File(%(path)s));
save.putBoolean(charIDToTypeID("Cpy "), true);
executeAction(charIDToTypeID("save"), save, DialogModes.NO);
"""


def _norm_ext(extension: str) -> str:
    ext = extension.strip().lower()
    return ext if ext.startswith(".") else f".{ext}"


def supported_extensions() -> list[str]:
    """Return the file types the Photoshop publish can write."""
    return sorted(_SAVE_OPTIONS)


def save_options_for_ext(extension: str, options: dict[str, Any] | None = None) -> tuple[str, dict[str, Any]]:
    """Return (save-options class name, kwargs) for *extension*, merging *options*.

    Pure and testable: no Photoshop needed. Raises ValueError for an unsupported
    extension so the caller fails clearly instead of writing a broken file.
    """
    ext = _norm_ext(extension)
    if ext not in _SAVE_OPTIONS:
        raise ValueError(f"Photoshop cannot save {ext} (supported: {', '.join(supported_extensions())})")
    cls, defaults = _SAVE_OPTIONS[ext]
    kwargs = dict(defaults)
    # Only carry through options that are real fields for this format (the caller's
    # schema is per-format, so a stray key is ignored rather than passed to COM).
    for key, value in (options or {}).items():
        if key in defaults or key in ("quality", "maximizeCompatibility"):
            kwargs[key] = value
    return cls, kwargs


@contextlib.contextmanager
def _without_dialogs(app: Any) -> Generator[None]:
    """A question of Photoshop would leave FLUX waiting for an answer nobody sees."""
    before = app.displayDialogs
    app.displayDialogs = _NO_DIALOGS
    try:
        yield
    finally:
        app.displayDialogs = before


def _write_copy(app: Any, dest_path: str, options: Any) -> None:
    """Write the active document to *dest_path*; the open document stays as it is."""
    document = app.activeDocument
    extension = Path(dest_path).suffix.lower()
    if extension == ".psb":
        # The save options of Photoshop only know the PSD: the large format goes through its script.
        target = json.dumps(Path(dest_path).as_posix())
        compatible = json.dumps(bool(options.maximizeCompatibility))
        app.doJavaScript(_SAVE_PSB % {"compatible": compatible, "path": target})
        return
    if extension not in _EIGHT_BIT_ONLY or document.bitsPerChannel == _EIGHT_BITS:
        document.saveAs(dest_path, options, asCopy=True)
        return
    reduced = document.duplicate()
    try:
        reduced.bitsPerChannel = _EIGHT_BITS
        reduced.saveAs(dest_path, options, asCopy=True)
    finally:
        reduced.close(_CLOSE_WITHOUT_SAVING)


def save_active_document(dest_path: str, extension: str, options: dict[str, Any] | None) -> dict[str, Any]:
    """Drive Photoshop over COM to save the active document to *dest_path*.

    Lazy-imports photoshop-python-api so the module loads without it. Returns
    {ok, version} or {ok: False, error}. Not unit-tested (needs Photoshop live)."""
    cls_name, kwargs = save_options_for_ext(extension, options)
    try:
        import photoshop.api as ps  # lazy: Windows + Photoshop only  # noqa: PLC0415  optional Windows library
    except Exception as exc:  # noqa: BLE001  any failure of the host API or COM is reported, never raised
        return {"ok": False, "error": f"photoshop-python-api indisponible: {exc}"}
    from dcc.photoshop.client import com_apartment  # noqa: PLC0415  loaded on use

    try:
        with com_apartment():  # executor thread: COM must be initialised here
            app = ps.Application()
            opts = getattr(ps, cls_name)()
            for key, value in kwargs.items():
                with contextlib.suppress(Exception):  # an unknown field never aborts the save
                    setattr(opts, key, value)
            with _without_dialogs(app):
                _write_copy(app, dest_path, opts)
            version = str(getattr(app, "version", ""))
            del opts, app
        return {"ok": True, "version": version}
    except Exception as exc:  # noqa: BLE001  any failure of the host API or COM is reported, never raised
        return {"ok": False, "error": f"Photoshop save failed: {exc}"}


def publish_photoshop(
    project: str,
    filename: str,
    extension: str,
    options: dict[str, Any] | None = None,
    description: str = "",
    user: str = "unknown",
) -> dict[str, Any]:
    """Save the active Photoshop document into the FLUX layout.

    Returns {ok, path, version, version_str} or {ok: False, error}.
    """
    from core.paths import get_project_path  # noqa: PLC0415  loaded on use
    from core.publish_store.modif_log import append_log  # noqa: PLC0415  loaded on use
    from core.publish_store.publish_layout import (  # noqa: PLC0415  loaded on use
        discard_rendered_version,
        finalize_rendered_version,
        flat_version_path,
        last_problem,
        rendered_problem,
        reserve_version,
    )
    from core.publish_store.resolve import resolve_publish_path  # noqa: PLC0415  loaded on use
    from features.activity.api import log_publish  # noqa: PLC0415  loaded on use
    from flux_naming.naming import format_version, get_base_name  # noqa: PLC0415  loaded on use

    ext = _norm_ext(extension)
    try:
        save_options_for_ext(ext, options)  # validate the format up front
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}

    project_path = get_project_path(project)
    if not project_path.exists():
        return {"ok": False, "error": f"Projet introuvable : {project}"}

    full_name = f"{filename}{ext}"
    dest_folder = resolve_publish_path(project_path, full_name)
    if dest_folder is None:
        return {"ok": False, "error": f"Chemin de publication introuvable pour : {full_name}"}
    dest_folder.mkdir(parents=True, exist_ok=True)

    base_name = get_base_name(full_name)
    # Photoshop saves the immutable version, LIVE is derived from it.
    effective_ver = reserve_version(dest_folder, base_name, ext)
    version_path = flat_version_path(dest_folder, base_name, effective_ver, ext)

    saved = save_active_document(str(version_path), ext, options)
    if not saved.get("ok"):
        discard_rendered_version(dest_folder, base_name, ext, effective_ver)
        return saved
    problem = rendered_problem(dest_folder, base_name, ext, effective_ver)
    if problem:
        return {"ok": False, "error": problem}
    dest_path = finalize_rendered_version(dest_folder, base_name, ext, effective_ver, user=user) or version_path

    ver_str = format_version(effective_ver, DEFAULT_PADDING)
    try:
        log_publish(user, f"{base_name}_{ver_str}{ext}", project, dest_folder=dest_folder, soft="photoshop")
        append_log(dest_folder, base_name, ver_str, description, user)
    except Exception as exc:  # noqa: BLE001  logging must never fail a publish
        log.warning("Photoshop publish logging failed (non-fatal): %s", exc)

    problem = last_problem(dest_folder, base_name, ext, effective_ver)
    if problem:
        return {"ok": False, "error": problem}

    return {"ok": True, "path": str(dest_path), "version": effective_ver, "version_str": ver_str}
