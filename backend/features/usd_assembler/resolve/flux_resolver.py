# flux_resolver.py — the one bridge between pipeline identities and the real Flux
# published layout. Pure python (flux_naming layout + tokens, live_pointer, no pxr
# except to read a defaultPrim), so no stage is composed to resolve a path.
#
# Department publishes (ADR 0097):
#     assets/{type}/{name}/{step}/{task}/{variant}/vNNN/<base>_vNNN.usd        plain publish
#     assets/{type}/{name}/{step}/{task}/{variant}/vNNN/<base>.usd             layered root
#     assets/{type}/{name}/{step}/{task}/{variant}/vNNN/<base>_<layer>.usd     its layers
#     assets/{type}/{name}/{step}/{task}/{variant}/live/<base>_live.usd        pointer (ADR 0017)
# where <base> = {project}_{type}_{name}_{step}_{task}_{variant}.

from __future__ import annotations

import re
from pathlib import Path

from core.logger import get_logger
from core.tokens_store import load_tokens
from flux_naming import layout
from flux_naming.constants import LIVE_LABEL, RESERVED_DIRS, RESERVED_TASK_DIRS
from flux_naming.naming import (
    project_token,
    get_base_name, is_version_label, parse_filename, split_extension,
)
from flux_naming.tokens import type_of_name

from ..structure.naming import sanitize_token
from .base import ResolveError, ResolvedAsset

log = get_logger("usd_assembler.resolver")

_VERSION_LABEL = "v{num:03d}"
_ACTIVE = LIVE_LABEL
_USD_EXTS = (".usd", ".usda", ".usdc")

# Layer kinds a layered publish may hold (the file suffix after <base>_).
LAYER_KINDS: tuple[str, ...] = ("model", "skel", "anim", "cam", "light", "look")

_VER_DIR_RE = re.compile(r"^v\d+$")


def _default_prim(path: Path) -> str:
    """defaultPrim of a published layer (the name token since ADR 0019).

    Only a prim that really exists in the file (its sublayers included). A groom written
    by Houdini (2026-09-26) had no usable defaultPrim: the callers' fallback, a name
    made from the file name, referenced a prim that does not exist (empty groom,
    "Unresolved reference prim path"). Then the first defined root prim is taken, as
    Houdini's Reference LOP does."""
    try:
        from pxr import Sdf, Usd

        layer = Sdf.Layer.FindOrOpen(str(path))
        if layer is None:
            return ""
        layer.Reload()      # the backend lives long: read the file as it is on disk now
        stage = Usd.Stage.Open(layer, Usd.Stage.LoadNone)
        if layer.defaultPrim and stage.GetPrimAtPath("/" + layer.defaultPrim).IsValid():
            return layer.defaultPrim
        roots = list(stage.GetPseudoRoot().GetAllChildren())
        for prim in roots:
            if prim.IsDefined() and not prim.IsAbstract():
                return prim.GetName()
        return roots[0].GetName() if roots else ""
    except Exception:
        return ""


def _pointer_target(dest: Path, base: str, versions: dict) -> str | None:
    """Version the live/<base>_live pointer layer targets, None when no pointer is readable.

    A publish that changed format leaves one pointer per extension (UTAH skin look:
    .usd -> v010, .usda -> v011, 2026-09-26): the highest version wins, never the
    first extension found."""
    from core.publish_store import live_pointer as lp

    hits = []
    for ext in lp.LAYER_EXTS:
        live = lp.read_live(dest, base, ext)
        if live and live.get("version") in versions:
            hits.append(live["version"])
    return max(hits, key=lambda v: int(v[1:])) if hits else None


def _with_live(found: dict[str, dict], dest: Path, base: str) -> dict[str, dict]:
    """Map "live" to the version its pointer targets (highest vNNN when there is none)."""
    versions = {v: info for v, info in found.items() if _VER_DIR_RE.match(v)}
    if versions:
        target = _pointer_target(dest, base, versions) or max(versions, key=lambda v: int(v[1:]))
        found[_ACTIVE] = {**versions[target], "version": target}
    return found


def _subdirs(folder: Path, reserved: frozenset[str]) -> list[Path]:
    """Child folders that are neither reserved names nor version folders, sorted."""
    if not folder.is_dir():
        return []
    return sorted(p for p in folder.iterdir()
                  if p.is_dir() and p.name not in reserved and not is_version_label(p.name))


def _version_dirs(dest: Path) -> list[Path]:
    if not dest.is_dir():
        return []
    return sorted(p for p in dest.iterdir() if p.is_dir() and _VER_DIR_RE.match(p.name))


def _layered_root(folder: Path) -> tuple[str, Path] | None:
    """(base, root file) of a layered version folder: <base>.usd* with no version slot."""
    for f in sorted(folder.iterdir()):
        stem, ext = split_extension(f.name)
        if not f.is_file() or f".{ext.lower()}" not in _USD_EXTS:
            continue
        parsed = parse_filename(f.name)
        if parsed and not parsed["version"]:
            return stem, f
    return None


class FluxResolver:
    """Resolve pipeline identities to published USD files inside *project_path*.

    Identity: asset *name* + *step*, optionally narrowed by *task* and *variant*.
    Deterministic: "latest" is frozen to the concrete version live/ points at.
    Raises ResolveError (never silently falls back) when nothing is published.
    """

    def __init__(self, project_path: Path | str) -> None:
        self._project = Path(project_path)
        self._tokens_cache: dict | None = None

    # ── tokens / folders ──────────────────────────────────────────────────────
    def _tokens(self) -> dict:
        if self._tokens_cache is None:
            self._tokens_cache = load_tokens(self._project) or {}
        return self._tokens_cache

    def _entity(self, name: str) -> dict:
        """{project, type, name} of asset *name*; ResolveError when it has no type."""
        type_ = type_of_name(self._tokens(), name)
        if not type_:
            raise ResolveError(f"asset '{name}' has no type in project {self._project.name}")
        return {"project": project_token(self._project), "type": type_, "name": name}

    def _asset_root(self, name: str) -> Path:
        e = self._entity(name)
        return layout.asset_root(self._project, e["type"], e["name"])

    def _variant_dirs(self, name: str, step: str, task: str = "",
                      variant: str = "") -> list[tuple[str, str, Path]]:
        """(task, variant, folder) of every {variant} folder of *name*/*step*, narrowed."""
        step_dir = self._asset_root(name) / step
        out = []
        for tdir in _subdirs(step_dir, RESERVED_TASK_DIRS):
            if task and tdir.name != task:
                continue
            for vdir in _subdirs(tdir, RESERVED_TASK_DIRS):
                if variant and vdir.name != variant:
                    continue
                out.append((tdir.name, vdir.name, vdir))
        return out

    # ── layered-publish discovery (component v2) ────────────────────────────────
    @staticmethod
    def _scan_layered(vdir: Path, base_name: str = "") -> dict[str, dict]:
        """{version: {"base", "folder", "layers"}} of the layered versions of one variant folder."""
        found: dict[str, dict] = {}
        base = ""
        for folder in _version_dirs(vdir):
            hit = _layered_root(folder)
            if hit is None or (base_name and hit[0] != base_name):
                continue
            base = hit[0]
            layers = [k for k in LAYER_KINDS if next(iter(folder.glob(f"{base}_{k}.*")), None)]
            found[folder.name] = {"base": base, "folder": folder, "layers": layers}
        return _with_live(found, vdir, base) if found else found

    @staticmethod
    def _scan_flat_usd(vdir: Path, base_name: str = "") -> dict[str, dict]:
        """{version: {"base", "path"}} of the plain USD publishes vNNN/<base>_vNNN.usd*."""
        found: dict[str, dict] = {}
        base = ""
        for folder in _version_dirs(vdir):
            for f in sorted(folder.iterdir()):
                _, ext = split_extension(f.name)
                parsed = parse_filename(f.name) if f.is_file() else None
                if not parsed or f".{ext.lower()}" not in _USD_EXTS or parsed["version"] != folder.name:
                    continue
                b = get_base_name(f.name)
                if base_name and b != base_name:
                    continue
                base = b
                found.setdefault(folder.name, {"base": b, "path": f})
        return _with_live(found, vdir, base) if found else found

    def _scan(self, name: str, step: str, task: str = "", variant: str = "",
              base_name: str = "", flat: bool = False) -> dict[str, dict]:
        """Merge the scans of every matching variant folder (sorted, the last one wins)."""
        scan = self._scan_flat_usd if flat else self._scan_layered
        found: dict[str, dict] = {}
        for t, v, vdir in self._variant_dirs(name, step, task, variant):
            for ver, info in scan(vdir, base_name).items():
                found[ver] = {**info, "task": t, "variant": v}
        return found

    def list_layer_versions(self, name: str, step: str, task: str = "",
                            variant: str = "") -> dict[str, dict]:
        """``{version: {"base", "layers"}}``, version ``"live"`` or ``"vNNN"``; {} when nothing."""
        return {ver: {"base": i["base"], "layers": i["layers"]}
                for ver, i in self._scan(name, step, task, variant).items()}

    # ── contextual suggestions (feed the assembler comboboxes) ──────────────────
    def list_steps(self, name: str) -> list[str]:
        """Step folders of asset *name* (usd/, work/ never a step); [] when unknown."""
        try:
            root = self._asset_root(name)
        except ResolveError:
            return []
        return [p.name for p in _subdirs(root, RESERVED_DIRS)]

    def list_tasks(self, name: str, step: str = "") -> list[str]:
        """Task folders of *name* (under *step*, or under every step)."""
        try:
            root = self._asset_root(name)
        except ResolveError:
            return []
        steps = [root / step] if step else _subdirs(root, RESERVED_DIRS)
        return sorted({t.name for s in steps for t in _subdirs(s, RESERVED_TASK_DIRS)})

    def list_variants(self, name: str, step: str, task: str = "") -> list[str]:
        try:
            return sorted({v for _, v, _ in self._variant_dirs(name, step, task)})
        except ResolveError:
            return []

    def list_publish_bases(self, name: str, step: str, task: str = "") -> list[dict]:
        """Every published USD base of *name*/*step*: ``[{"base", "task", "variant"}]``.

        One {variant} folder holds one base; it is listed when it holds a layered
        or a plain USD version."""
        try:
            dirs = self._variant_dirs(name, step, task)
        except ResolveError:
            return []
        out = []
        for t, v, vdir in dirs:
            info = next(iter((self._scan_layered(vdir) or self._scan_flat_usd(vdir)).values()), None)
            if info:
                out.append({"base": info["base"], "task": t, "variant": v})
        return out

    def list_file_publishes(self, name: str, step: str) -> list[dict]:
        """Non-USD publishes of *name*/*step* (abc, fbx, bgeo...), one per base and format:
        ``[{"base", "task", "variant", "ext", "path", "version"}]``. *path* is what a DCC
        loads: the live/ copy (follows new publishes), or the version a ``.link`` points at.
        A component links them as files (ADR 0023 point 3: no format blocked)."""
        from core.publish_store import live_pointer as lp

        try:
            dirs = self._variant_dirs(name, step)
        except ResolveError:
            return []
        out: dict[tuple, dict] = {}
        suffix = f"_{LIVE_LABEL}"
        for t, v, vdir in dirs:
            ldir = vdir / LIVE_LABEL
            if not ldir.is_dir():
                continue
            for entry in sorted(ldir.iterdir()):
                if not entry.is_file():
                    continue
                stem, ext, role = lp.parse_published_name(entry.name)
                if role == "meta" or not ext or ext.lower() in _USD_EXTS + (".usdz",):
                    continue
                if not stem.endswith(suffix):
                    continue
                base = stem[: -len(suffix)]
                key = (t, v, ext.lower())
                if key in out:
                    continue
                live = lp.read_live(vdir, base, ext)
                if not live:
                    continue
                target = Path(live["target"]) if live.get("target") else Path(live["path"])
                if not target.exists() or str(target).lower().endswith(lp.LINK_SUFFIX):
                    continue
                try:
                    rel = target.relative_to(self._project).as_posix()
                except ValueError:
                    rel = target.as_posix()
                out[key] = {"base": base, "task": t, "variant": v, "ext": ext.lower().lstrip("."),
                            "path": rel, "version": live.get("version") or LIVE_LABEL}
        return [out[k] for k in sorted(out)]

    # ── resolution ──────────────────────────────────────────────────────────────
    def resolve_root(self, name: str, step: str, version: str = "latest", task: str = "",
                     variant: str = "", base_name: str = "") -> ResolvedAsset:
        """Freeze the ROOT file of one publish, for a department contribution (ADR 0019).

        Layered publish: the version folder's ``<base>.<usd ext>`` (all its layers
        composed). Plain publish: the ``<base>_vNNN.<usd ext>`` file itself."""
        want = _ACTIVE if version in ("latest", _ACTIVE) else version
        scanned = self._scan(name, step, task, variant, base_name)
        info = scanned.get(want)
        if info is not None:
            _, root = _layered_root(info["folder"])
            return ResolvedAsset(path=root, default_prim=_default_prim(root) or sanitize_token(name),
                                 version=self._freeze_label(want, scanned))
        flat = self._scan(name, step, task, variant, base_name, flat=True)
        flat_info = flat.get(want)
        if flat_info is not None:
            root = flat_info["path"]
            label = flat_info.get("version", want) if want == _ACTIVE else want
            return ResolvedAsset(path=root, default_prim=_default_prim(root) or sanitize_token(name),
                                 version=label)
        avail = ", ".join(sorted(set(scanned) | set(flat))) or "<none>"
        raise ResolveError(f"version '{version}' not found for '{name}' (step '{step}', task "
                           f"'{task or '*'}', variant '{variant or '*'}'); available: {avail}")

    @staticmethod
    def _freeze_label(label: str, scanned: dict[str, dict]) -> str:
        """Turn "live" into the concrete version it points at, for determinism.

        Only labels that EXIST on disk are returned, never the next version (it is not
        published yet, so a shot frozen on it would point at nothing)."""
        if label != _ACTIVE:
            return label
        if scanned.get(_ACTIVE, {}).get("version"):
            return scanned[_ACTIVE]["version"]
        nums = [int(v[1:]) for v in scanned if _VER_DIR_RE.match(v)]
        return _VERSION_LABEL.format(num=max(nums)) if nums else _ACTIVE

