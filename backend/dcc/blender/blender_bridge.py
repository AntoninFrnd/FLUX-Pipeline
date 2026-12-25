"""FLUX Blender bridge: lets FLUX export, import, open and save from the running Blender.

Blender runs every script of its startup folder when it opens; FLUX copies this one there. It listens on a local
port, one JSON line per request: {"action": "ping" | "info" | "export" | "import" | "open" | "save" | "save_as" |
"new", ...}, answered by {"status": "ok" | "error", "msg", ...}. bpy is not thread safe: a Blender timer runs the work.
"""
# bpy has no types.
# ruff: noqa: ANN401
# pyright: reportMissingImports=false, reportMissingModuleSource=false, reportMissingTypeStubs=false, reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownArgumentType=false, reportAttributeAccessIssue=false

from __future__ import annotations

import contextlib
import json
import logging
import os
import queue
import socket
import threading
from collections.abc import Callable, Generator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import bpy

log = logging.getLogger("flux.blender")

HOST = "127.0.0.1"
FIRST_PORT = int(os.environ.get("FLUX_BLENDER_PORT", "7090"))
# One port per Blender open at the same time.
PORT_COUNT = 8

# The bridge looks for work this often, in seconds.
_POLL_S = 0.05
# A heavy export or a big scene takes long: FLUX waits rather than calling Blender dead.
_WORK_TIMEOUT_S = 4 * 3600.0

_USD = (".usd", ".usda", ".usdc", ".usdz")
_IMAGES = (".exr", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".tga", ".hdr", ".psd")
_FIRST_TILE = ".1001."

Answer = dict[str, Any]


@dataclass
class _Job:
    """One request waiting for Blender's main thread."""

    work: Callable[[], Answer]
    answer: Answer = field(default_factory=dict)
    done: threading.Event = field(default_factory=threading.Event)


@dataclass(frozen=True)
class _Export:
    """One file to write. *root* is the USD prim that holds the scene."""

    path: str
    selected: bool
    animated: bool
    root: str


_jobs: queue.Queue[_Job] = queue.Queue()
_server: socket.socket | None = None


def register() -> None:
    """Called by Blender when it opens."""
    global _server
    if bpy.app.background or _server is not None:
        return
    _server = _listen()
    if _server is None:
        log.error("no free port from %s: FLUX cannot reach this Blender", FIRST_PORT)
        return
    threading.Thread(target=_serve, args=(_server,), daemon=True).start()
    # Persistent: the timer survives the opening of another file.
    bpy.app.timers.register(_run_jobs, persistent=True)


def unregister() -> None:
    """Called by Blender when it closes or reloads its scripts."""
    global _server
    if _server is not None:
        _server.close()
        _server = None
    if bpy.app.timers.is_registered(_run_jobs):
        bpy.app.timers.unregister(_run_jobs)


# ── Actions, all on the main thread ───────────────────────────────────────────


def _info(request: dict[str, Any]) -> Answer:
    """The open scene and what is selected."""
    return {
        "path": bpy.data.filepath,
        "modified": bpy.data.is_dirty,
        "selection": [item.name for item in bpy.context.selected_objects],
        "frames": [bpy.context.scene.frame_start, bpy.context.scene.frame_end],
    }


def _open(request: dict[str, Any]) -> Answer:
    """Open a scene; FLUX has already asked the artist about the open one."""
    if bpy.data.is_dirty and not request.get("discard"):
        raise ValueError("La scene ouverte a des changements non sauves")
    _call(bpy.ops.wm.open_mainfile, filepath=_existing(request["path"]))
    return {"path": bpy.data.filepath}


def _save(request: dict[str, Any]) -> Answer:
    if not bpy.data.filepath:
        raise ValueError("Cette scene n'a pas encore de nom : sauve-la depuis FLUX")
    _call(bpy.ops.wm.save_mainfile)
    return {"path": bpy.data.filepath}


def _save_as(request: dict[str, Any]) -> Answer:
    _call(bpy.ops.wm.save_as_mainfile, filepath=_destination(request["path"]))
    return {"path": bpy.data.filepath}


def _new(request: dict[str, Any]) -> Answer:
    """A scene without a name yet, from the template if there is one, on the frames of the shot."""
    if request.get("template"):
        _call(bpy.ops.wm.read_homefile, filepath=_existing(request["template"]))
    else:
        _call(bpy.ops.wm.read_homefile, use_empty=True)
    scene = bpy.context.scene
    _set_fps(scene, float(request["fps"]))
    if request.get("frames"):
        scene.frame_start, scene.frame_end = request["frames"]
        scene.frame_set(scene.frame_start)
    if request.get("subject"):
        _import({"path": request["subject"]})
    return {}


def _export(request: dict[str, Any]) -> Answer:
    """Write the scene, or the selection, to *path*; its extension gives the format."""
    path = _destination(request["path"])
    extension = Path(path).suffix.lower()
    if extension == ".blend":
        # A copy: the open scene keeps its name.
        _call(bpy.ops.wm.save_as_mainfile, filepath=path, copy=True)
        return {"path": path}

    write = _EXPORTERS.get(extension)
    if write is None:
        raise ValueError(f"Blender n'ecrit pas les fichiers {extension}")
    selected = bool(request.get("selected"))
    if selected and not bpy.context.selected_objects:
        raise ValueError("Rien n'est selectionne dans Blender")
    if not bpy.context.scene.objects:
        raise ValueError("La scene Blender est vide")

    with _object_mode(), _frame_range(request.get("frames")) as animated:
        write(_Export(path, selected, animated, str(request.get("root") or "/root")))
    return {"path": path}


def _import(request: dict[str, Any]) -> Answer:
    """Add a file to the open scene."""
    path = _existing(request["path"])
    extension = Path(path).suffix.lower()
    if extension in _IMAGES:
        _import_image(path)
        _mark_changed()
        return {}

    read = _IMPORTERS.get(extension)
    if read is None:
        raise ValueError(f"Blender ne lit pas les fichiers {extension}")
    before = set(bpy.data.objects)
    with _object_mode():
        read(path)
    if not set(bpy.data.objects) - before:
        raise ValueError("Ce fichier ne contient aucun objet que Blender sait afficher")
    _mark_changed()
    return {}


def _mark_changed() -> None:
    """An undo step: the artist can undo the import, and Blender knows that the scene is no longer saved."""
    _call(bpy.ops.ed.undo_push, message="FLUX import")


_ACTIONS: dict[str, Callable[[dict[str, Any]], Answer]] = {
    "info": _info,
    "open": _open,
    "save": _save,
    "save_as": _save_as,
    "new": _new,
    "export": _export,
    "import": _import,
}


# ── Formats ───────────────────────────────────────────────────────────────────


def _write_usd(options: _Export) -> None:
    # Y up like every other USD of the project: a stage never turns the assets it references.
    _call(
        bpy.ops.wm.usd_export,
        filepath=options.path,
        selected_objects_only=options.selected,
        export_animation=options.animated,
        root_prim_path=options.root,
        convert_orientation=True,
        export_global_forward_selection="NEGATIVE_Z",
        export_global_up_selection="Y",
        # The textures stay where the project keeps them.
        export_textures_mode="KEEP",
    )


def _write_alembic(options: _Export) -> None:
    scene = bpy.context.scene
    _call(
        bpy.ops.wm.alembic_export,
        filepath=options.path,
        selected=options.selected,
        start=scene.frame_start if options.animated else scene.frame_current,
        end=scene.frame_end if options.animated else scene.frame_current,
        as_background_job=False,
    )


def _write_fbx(options: _Export) -> None:
    _call(bpy.ops.export_scene.fbx, filepath=options.path, use_selection=options.selected, bake_anim=options.animated)


def _write_obj(options: _Export) -> None:
    _call(
        bpy.ops.wm.obj_export, filepath=options.path, export_selected_objects=options.selected, export_animation=False
    )


def _write_gltf(options: _Export) -> None:
    _call(
        bpy.ops.export_scene.gltf,
        filepath=options.path,
        export_format="GLB",
        use_selection=options.selected,
        export_animations=options.animated,
    )


_EXPORTERS: dict[str, Callable[[_Export], None]] = {
    ".usd": _write_usd,
    ".usda": _write_usd,
    ".usdc": _write_usd,
    ".abc": _write_alembic,
    ".fbx": _write_fbx,
    ".obj": _write_obj,
    ".glb": _write_gltf,
}


def _import_scene(path: str) -> None:
    """Every object of another .blend, in a collection named after it."""
    with bpy.data.libraries.load(path) as (source, wanted):
        wanted.scenes = source.scenes
    group = bpy.data.collections.new(Path(path).stem)
    bpy.context.scene.collection.children.link(group)
    for scene in wanted.scenes:
        for child in scene.collection.children:
            group.children.link(child)
        for item in scene.collection.objects:
            group.objects.link(item)
        bpy.data.scenes.remove(scene)


def _import_image(path: str) -> None:
    """In the material of the active object, ready to plug; a reference in the view when there is none."""
    image = bpy.data.images.load(path, check_existing=True)
    if _FIRST_TILE in path:
        # The whole set of UDIM tiles, as when the artist picks the first one in Blender.
        image.filepath = path.replace(_FIRST_TILE, ".<UDIM>.")
        image.source = "TILED"
    active = bpy.context.active_object
    if active is None or not hasattr(active.data, "materials"):
        reference = bpy.data.objects.new(image.name, None)
        reference.empty_display_type = "IMAGE"
        reference.data = image
        bpy.context.scene.collection.objects.link(reference)
        return

    material = active.active_material
    if material is None:
        material = bpy.data.materials.new(active.name)
        active.data.materials.append(material)
    material.use_nodes = True
    node = material.node_tree.nodes.new("ShaderNodeTexImage")
    node.image = image
    node.location = (-600, 300)


def _reader(operator: Any) -> Callable[[str], None]:
    """How to read a file with one import operator of Blender."""

    def read(path: str) -> None:
        _call(operator, filepath=path, as_background_job=False)

    return read


_IMPORTERS: dict[str, Callable[[str], None]] = {
    ".blend": _import_scene,
    ".abc": _reader(bpy.ops.wm.alembic_import),
    ".fbx": _reader(bpy.ops.import_scene.fbx),
    ".obj": _reader(bpy.ops.wm.obj_import),
    ".ply": _reader(bpy.ops.wm.ply_import),
    ".stl": _reader(bpy.ops.wm.stl_import),
    ".glb": _reader(bpy.ops.import_scene.gltf),
    ".gltf": _reader(bpy.ops.import_scene.gltf),
    ".vdb": _reader(bpy.ops.object.volume_import),
    **dict.fromkeys(_USD, _reader(bpy.ops.wm.usd_import)),
}


# ── Around an operator ────────────────────────────────────────────────────────


def _call(operator: Any, **options: Any) -> None:
    """Run an operator with the options this version of Blender knows."""
    known = operator.get_rna_type().properties
    options = {name: value for name, value in options.items() if name in known}
    # A timer has no window of its own, and most operators need one.
    with bpy.context.temp_override(window=bpy.context.window_manager.windows[0]):
        result = operator(**options)
    if "FINISHED" not in result:
        raise RuntimeError("Blender n'a pas termine l'operation")


@contextlib.contextmanager
def _object_mode() -> Generator[None]:
    """Leave the edit, sculpt or pose mode of the artist for a moment."""
    active = bpy.context.view_layer.objects.active
    mode = active.mode if active else "OBJECT"
    if mode == "OBJECT":
        yield
        return
    _call(bpy.ops.object.mode_set, mode="OBJECT")
    try:
        yield
    finally:
        bpy.context.view_layer.objects.active = active
        _call(bpy.ops.object.mode_set, mode=mode)


@contextlib.contextmanager
def _frame_range(frames: list[int] | None) -> Generator[bool]:
    """Set the frames to export on the scene, then give the artist's back. Yields whether there is an animation."""
    if not frames:
        yield False
        return
    scene = bpy.context.scene
    before = (scene.frame_start, scene.frame_end, scene.frame_current)
    scene.frame_start, scene.frame_end = frames
    try:
        yield True
    finally:
        scene.frame_start, scene.frame_end = before[:2]
        scene.frame_set(before[2])


def _set_fps(scene: Any, fps: float) -> None:
    """23.976 is written 24 / 1.001 in Blender."""
    scene.render.fps = max(1, round(fps))
    scene.render.fps_base = scene.render.fps / fps


def _existing(path: str) -> str:
    if not Path(path).is_file():
        raise ValueError(f"Fichier introuvable : {path}")
    return str(Path(path))


def _destination(path: str) -> str:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    return str(Path(path))


# ── Requests ──────────────────────────────────────────────────────────────────


def _run_jobs() -> float:
    """Blender timer: do what FLUX asked."""
    while not _jobs.empty():
        job = _jobs.get_nowait()
        try:
            job.answer = {"status": "ok", **job.work()}
        except Exception as exc:  # whatever Blender raises is told to the artist in FLUX
            log.exception("request failed")
            job.answer = {"status": "error", "msg": str(exc).strip()}
        job.done.set()
    return _POLL_S


def _answer(request: dict[str, Any]) -> Answer:
    name = str(request.get("action") or "")
    if name == "ping":
        # Without the main thread: FLUX sees Blender even while it renders.
        return {"status": "ok", "version": f"Blender {bpy.app.version_string}"}
    action = _ACTIONS.get(name)
    if action is None:
        return {"status": "error", "msg": f"action inconnue : {name}"}
    job = _Job(lambda: action(request))
    _jobs.put(job)
    if not job.done.wait(_WORK_TIMEOUT_S):
        return {"status": "error", "msg": "Blender est occupe et ne repond pas"}
    return job.answer


def _handle(connection: socket.socket) -> None:
    with connection, contextlib.suppress(OSError, ValueError), connection.makefile("rwb") as stream:
        answer = _answer(json.loads(stream.readline()))
        stream.write(json.dumps(answer).encode() + b"\n")


def _serve(server: socket.socket) -> None:
    while True:
        try:
            connection, _ = server.accept()
        except OSError:
            return
        threading.Thread(target=_handle, args=(connection,), daemon=True).start()


def _listen() -> socket.socket | None:
    """The first free port of the range, held by this Blender alone."""
    for port in range(FIRST_PORT, FIRST_PORT + PORT_COUNT):
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            # Windows lets two programs share a port otherwise, and FLUX would reach either of them.
            server.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            server.bind((HOST, port))
            server.listen()
        except OSError:
            server.close()
            continue
        return server
    return None
