"""What the window shows and asks FLUX, as plain data: no Qt, no Maya, no Houdini."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from dcc import flux_client

Entity = dict[str, str]
"""{type, name} of an asset, or {[ep,] seq, shot} of a shot."""

_ANIMATED = ("usd", "abc", "fbx", "bgeo.sc")
# Step -> USD department, for the ones that move one element of the shot.
_SHOT_DEPARTMENTS = {"anim": "anim", "cfx": "cfx"}


@dataclass(frozen=True)
class ImportLine:
    """One line of the Importer tab."""

    label: str
    format: str
    versions: dict[str, str]
    """Version -> path in the project; no version for the assembled USD, which always shows the current ones."""
    assembled: str = ""

    @property
    def shown_version(self) -> str:
        """The version imported when nothing else is picked."""
        return next(iter(self.versions), "à jour")

    def path_of(self, version: str) -> str:
        """The file of *version*, in the project."""
        return self.assembled or self.versions.get(version) or self.versions[self.shown_version]


@dataclass
class ExportChoice:
    """What the artist chose in the Exporter tab."""

    project: str
    entity: Entity
    step: str
    task: str
    format: str
    variant: str = ""
    element: str = ""
    """In a shot, the copy of the breakdown that moves: "hero01"."""
    frames: tuple[int, int] | None = None
    comment: str = ""
    reason: str = ""
    """Why the warnings of the check are accepted."""
    selection: list[str] = field(default_factory=list[str])
    usd_nodes: list[str] = field(default_factory=list[str])

    @property
    def full_entity(self) -> dict[str, str]:
        """The entity with its project, step, task and variant, as the naming route wants it."""
        slots = {"step": self.step, "task": self.task, "variant": self.variant}
        return {"project": self.project, **self.entity, **slots}


def list_entities(tokens: dict[str, Any]) -> dict[str, Entity]:
    """Every asset then every shot of the project: what is read in the menu -> its entity."""
    entities: dict[str, Entity] = {}
    names: dict[str, str] = tokens.get("name") or {}
    for name, type_ in sorted(names.items()):
        entities[f"{name}  ({type_})"] = {"type": type_, "name": name}

    for key in sorted(tokens.get("shot") or {}):
        *episode, sequence, shot = key.split("/")
        entity = {"seq": sequence, "shot": shot}
        if episode:
            entity["ep"] = episode[0]
        entities[" / ".join(key.split("/"))] = entity
    return entities


def import_lines(files: dict[str, Any], entity: Entity) -> list[ImportLine]:
    """The assembled USD first, then one line per publish and per format."""
    lines: list[ImportLine] = []
    if files["assembled"]:
        label = "Plan assemblé" if "shot" in entity else "Asset assemblé"
        lines.append(ImportLine(label, "usd", {}, files["assembled"]))

    for product in files["products"]:
        parts = [product["step"], product["task"], product["element"]]
        if product["variant"] != "main":
            parts.append(product["variant"])
        label = " · ".join(filter(None, parts))
        for format_, versions in product["formats"].items():
            lines.append(ImportLine(label, format_, versions))
    return lines


def tasks_of(tokens: dict[str, Any], entity: Entity) -> dict[str, list[str]]:
    """The tasks of each step of *entity*."""
    tasks: dict[str, dict[str, list[str]]] = tokens.get("tasks") or {}
    return tasks.get("shot" if "shot" in entity else "asset", {})


def department_of(entity: Entity, step: str, asset_steps: dict[str, str]) -> str:
    """The USD department that *step* publishes, "" when its USD is a plain file.

    *asset_steps* is the step of each department of an asset.
    """
    if "shot" in entity:
        return _SHOT_DEPARTMENTS.get(step, "")
    for department, department_step in asset_steps.items():
        if department_step == step:
            return department
    return ""


def moves_an_element(department: str) -> bool:
    """True when *department* is the motion of one element of a shot."""
    return department in _SHOT_DEPARTMENTS.values()


def can_be_animated(format_: str) -> bool:
    """True when *format_* holds a motion."""
    return format_ in _ANIMATED


def problem_of(software: str, choice: ExportChoice, department: str) -> str:
    """What the artist has to fix before publishing, "" when it can go."""
    if not choice.task:
        return "Choisis une tâche."
    if moves_an_element(department) and not choice.element:
        return "Ce plan n'a aucun élément assemblé : ajoute l'asset au breakdown du plan."
    if software == "houdini" and not choice.selection:
        return "Sélectionne le nœud à exporter."
    return ""


def publish(software: str, choice: ExportChoice, department: str, port: int) -> flux_client.Answer:
    """Publish *choice*, as a checked USD department or as a plain file. Raises FluxError."""
    filename = flux_client.publish_name(choice.full_entity)
    if department:
        return flux_client.publish_usd(software, usd_body(choice, department, filename, port))

    route, body = file_request(software, choice, filename, port)
    reply = flux_client.send(route, body)
    return flux_client.Answer(True, [f"Publié : {filename}.{choice.format}", *(reply.get("warnings") or [])])


def usd_body(choice: ExportChoice, department: str, filename: str, port: int) -> dict[str, Any]:
    """The request that publishes a department as USD, checked then assembled."""
    return {
        "project_name": choice.project,
        "filename": filename,
        "department": department,
        "element": choice.element,
        "nodes": choice.usd_nodes,
        "frame_range": list(choice.frames) if choice.element and choice.frames else None,
        "description": choice.comment,
        "override_reason": choice.reason,
        "port": port,
    }


def file_request(software: str, choice: ExportChoice, filename: str, port: int) -> tuple[str, dict[str, Any]]:
    """The route and the body that publish one plain file."""
    frames = [*choice.frames, 1] if choice.frames and can_be_animated(choice.format) else None
    if software == "maya":
        return "/dcc/maya/publish", {
            "project_name": choice.project,
            "filename": filename,
            "extension": f".{choice.format}",
            "scope": "selection" if choice.selection else "scene",
            "frame_range": frames,
            "description": choice.comment,
            "port": port,
        }
    return "/dcc/houdini/exporter/export", {
        **choice.full_entity,
        "format": choice.format,
        "source_path": choice.selection[0],
        "frame_range": frames,
        "description": choice.comment,
        "houdini_port": port,
    }


def import_request(software: str, project: str, rel_path: str, mode: str, port: int) -> tuple[str, dict[str, Any]]:
    """The route and the body that import one file in the open scene."""
    if software == "maya":
        body = {"project_name": project, "rel_path": rel_path, "mode": mode, "port": port}
        return "/dcc/maya/import", body
    return "/dcc/houdini/importer/create_node", {"project": project, "rel_path": rel_path, "houdini_port": port}
