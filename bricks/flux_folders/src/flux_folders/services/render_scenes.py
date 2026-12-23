"""The default render scene of a sequence: shots/[<ep>/]<seq>/<seq>_render.hip (.hiplc / .hipnc per licence).

ADR 0037: the scene IS the maintainer's render scene (the template, kept as it is: backdrops, test content, switch,
renderpass). FLUX only adds:
  * FLUX Sequence (settings, top of the tree, feeds STRUCTURE): the number of shot blocks; "Appliquer" copies the
    last block, shifted like the others, never deletes;
  * per shot block, the render chain crypto_shotnnn -> render_settings_shotnnn -> flux_render_shotnnn (copied from
    block 1's) and its ROP /out/render_<seq>_shotnnn (node names lowercase, ADR 0097);
  * the project frame rate, the project resolution on every Render Settings, the sequence name on the ROPs.
The shot blocks are slots (shot001, shot002...): the artist puts a FLUX Shot Import at the top of a branch to load a
shot, FLUX Render follows it. Made in an isolated hython; an existing render scene is never overwritten.
"""

from __future__ import annotations

import shutil
import tempfile
import threading
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import cast

from flux_naming.layout import seq_root
from flux_naming.tokens import ep_of_seq
from flux_runtime.logs import get_logger

from flux_folders.core.ports import HdaSource, HythonRunner, JsonObject, StageShots, TokenStore
from flux_folders.core.scene_scripts import HDA_PATH_TOKEN, SESSION_SOURCE, render_scene_script

log = get_logger(__name__)

# A scene whatever the licence that wrote it.
HIP_EXTS = (".hip", ".hiplc", ".hipnc")
# The template's own sequence (its /out ROPs render_<seq>_shotnnn), renamed to the real one.
TEMPLATE_SEQ = "001"
# Shot blocks of a new scene: the template's 3, more when the sequence already has more.
MIN_SHOT_BLOCKS = 3
# HDAs the generator places: missing ones mean the Shelf Manager rebuild was not done.
REQUIRED_TYPES = ("flux_render", "flux_sequence", "flux_shot")
# A type installed but older than the template needs: rebuilt (FLUX Shot Import "Contenu").
REQUIRED_PARMS = {"flux_shot": "content"}
# The HDA module of the pipe that builds each required type.
HDA_MODULES = {
    "flux_render": "flux_render_hda",
    "flux_sequence": "flux_sequence_hda",
    "flux_shot": "flux_shot_switch_hda",
}

# Built-in preset of the Template Editor / New Scene menu (never stored in presets.json).
BUILTIN_PREFIX = "builtin:sequence_render:"
TEMPLATE_PRESET_ID = BUILTIN_PREFIX + "__template__"

# Render scenes being built, by lowercased scene base: one build per sequence at a time, across instances.
_building: set[str] = set()
_building_lock = threading.Lock()


class RenderScenes:
    """The render scenes of the sequences of a project."""

    def __init__(
        self,
        tokens: TokenStore,
        resolution: Callable[[Path], list[int]],
        fps: Callable[[Path], float],
        stage_shots: StageShots,
        hdas: HdaSource,
        run_hython: HythonRunner,
        template: Path,
    ) -> None:
        self._tokens = tokens
        self._resolution = resolution
        self._fps = fps
        self._stage_shots = stage_shots
        self._hdas = hdas
        self._run_hython = run_hython
        self.template = template

    def builtin_presets(self, project_path: Path) -> list[JsonObject]:
        """The template preset, then one read-only "Rendu <seq>" preset per sequence (Houdini, seq); launching one
        builds <seq>_render.hip when missing and opens a copy of it."""
        presets: list[JsonObject] = [
            {
                "id": TEMPLATE_PRESET_ID,
                "name": "Modele scene de rendu (FLUX)",
                "file": self.template.name,
                "task": "seq",
                "soft": "houdini",
                "builtin": True,
                "exists": self.template.is_file(),
            }
        ]
        for seq in self.project_sequences(project_path):
            current = self.find(project_path, seq)
            presets.append(
                {
                    "id": BUILTIN_PREFIX + seq,
                    "name": f"Rendu {seq}",
                    "file": current.name if current else f"{seq}_render.hip (a creer)",
                    "task": "seq",
                    "soft": "houdini",
                    "builtin": True,
                    "exists": current is not None,
                }
            )
        return presets

    def open_builtin_preset(self, project_path: Path, preset_id: str) -> JsonObject:
        """Scene to open for a built-in preset id: a copy of the template or of the sequence render scene."""
        if preset_id == TEMPLATE_PRESET_ID:
            return self.open_template_copy()
        if not preset_id.startswith(BUILTIN_PREFIX):
            return {"ok": False, "error": f"Preset FLUX inconnu : {preset_id}"}
        return self.open_scene_copy(project_path, preset_id[len(BUILTIN_PREFIX) :])

    def open_template_copy(self) -> JsonObject:
        """A throwaway copy of the template (looking at it never changes what every new sequence starts from)."""
        if not self.template.is_file():
            return {"ok": False, "error": f"Template absent : {self.template}"}
        destination = Path(tempfile.mkdtemp(prefix="flux_render_template_")) / self.template.name
        shutil.copy2(self.template, destination)
        return {"ok": True, "created": False, "path": str(destination)}

    def open_scene_copy(self, project_path: Path, seq: str) -> JsonObject:
        """A dated copy of the render scene of *seq* (built when missing), so a save never overwrites the original.

        It stays beside the original, not in a temp folder: the images go to $HIP/render, and the artist's work must
        not vanish with a temp cleanup.
        """
        built = self.create(project_path, seq)
        if not built["ok"]:
            return built

        original = Path(cast("str", built["path"]))
        copy = original.with_stem(f"{original.stem}_{datetime.now():%Y%m%d_%H%M%S}")
        try:
            shutil.copy2(original, copy)
        except OSError as exc:
            return {"ok": False, "error": f"Copie de la scene de rendu impossible : {exc}"}
        return {**built, "path": str(copy)}

    def base(self, project_path: Path, seq: str) -> Path:
        """shots/[<ep>/]<seq>/<seq>_render (no extension): the render scene alone at the root of the sequence,
        with no light rig."""
        ep = ep_of_seq(self._tokens.load(Path(project_path)) or {}, seq)
        return seq_root(Path(project_path), seq, ep) / f"{seq}_render"

    def find(self, project_path: Path, seq: str) -> Path | None:
        """The render scene of *seq*, None when not made yet."""
        return existing_hip(self.base(project_path, seq))

    def project_sequences(self, project_path: Path) -> list[str]:
        """seq tokens plus the sequences of the shot tokens (a new sequence has no shot yet but has its scene)."""
        project_path = Path(project_path)
        stored = cast("dict[str, object]", (self._tokens.load(project_path) or {}).get("seq") or {})
        seqs = {str(key) for key in stored}
        seqs |= {seq for seq, _ in self._tokens.shot_keys(project_path)}
        return sorted(seqs)

    def sequence_shots(self, project_path: Path, seq: str) -> list[JsonObject]:
        """Shots of *seq* (shot tokens), with the range / fps of their stage when it exists."""
        staged: dict[tuple[str, str], JsonObject] = {}
        for shot in self._stage_shots(project_path):
            staged[(str(shot["seq"]), str(shot["shot"]))] = shot
        names = {shot for shot_seq, shot in self._tokens.shot_keys(Path(project_path)) if shot_seq == seq}
        shots: list[JsonObject] = []
        for shot in sorted(names):
            info = staged.get((seq, shot)) or {}
            shots.append({"shot": shot, "range": info.get("range"), "fps": info.get("fps"), "has_stage": bool(info)})
        return shots

    def build_plan(self, project_path: Path, seq: str) -> JsonObject:
        """Everything the hython script needs, as plain JSON (tested without Houdini)."""
        shots = self.sequence_shots(project_path, seq)
        builders = {
            node_type: self._hdas.build_code(module, HDA_PATH_TOKEN) for node_type, module in HDA_MODULES.items()
        }
        return {
            "project": Path(project_path).name,
            "seq": seq,
            "shots": shots,
            "blocks": max(MIN_SHOT_BLOCKS, len(shots)),
            "resolution": self._resolution(project_path),
            "fps": self._fps(project_path),
            "template": str(self.template).replace("\\", "/"),
            "template_seq": TEMPLATE_SEQ,
            "required": list(REQUIRED_TYPES),
            "required_parms": REQUIRED_PARMS,
            # Built in hython into the user's otls when missing (Shelf Manager not rerun yet).
            "builders": builders,
            "sequence_module": self._hdas.module_functions("flux_sequence_hda"),
            "session": SESSION_SOURCE,
        }

    def create(self, project_path: Path, seq: str) -> JsonObject:
        """Build <seq>_render.hip from the template: N shot blocks, each with its render chain, FLUX
        Render and ROP. Never overwrites: an existing scene is returned as is ({"created": False})."""
        project_path = Path(project_path)
        current = self.find(project_path, seq)
        if current is not None:
            return {"ok": True, "created": False, "path": str(current)}

        plan = self.build_plan(project_path, seq)
        base = str(self.base(project_path, seq)).replace("\\", "/")
        result = self._run_hython(render_scene_script(plan, base))
        if not result.get("ok"):
            log.warning("Render scene NOT generated for %s: %s", seq, result.get("error"))
            return {"ok": False, "error": result.get("error") or "hython"}

        made_shots = cast("list[object]", result.get("shots", []))
        log.info("Render scene generated: %s (%d shot blocks)", result.get("path"), len(made_shots))
        without_stage = [shot["shot"] for shot in cast("list[JsonObject]", plan["shots"]) if not shot["has_stage"]]
        return {
            "ok": True,
            "created": True,
            "path": result["path"],
            "shots": made_shots,
            "without_stage": without_stage,
        }

    def create_async(self, project_path: Path, seq: str) -> bool:
        """Build the render scene of a new sequence in the background (hython takes about a minute: sequence
        creation must not wait for it). False when one is already running."""
        key = str(self.base(project_path, seq)).lower()
        with _building_lock:
            if key in _building:
                return False
            _building.add(key)

        def build() -> None:
            try:
                self.create(project_path, seq)
            except Exception as exc:  # noqa: BLE001  a background build only logs
                log.warning("Render scene build failed for %s: %s", seq, exc)
            finally:
                with _building_lock:
                    _building.discard(key)

        threading.Thread(target=build, name=f"render_scene_{seq}", daemon=True).start()
        return True


def existing_hip(base: Path) -> Path | None:
    """The scene at *base* (no extension) whatever the licence that wrote it."""
    for extension in HIP_EXTS:
        candidate = base.with_suffix(extension)
        if candidate.is_file():
            return candidate
    return None
