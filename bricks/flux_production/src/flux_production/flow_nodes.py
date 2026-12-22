"""Flows node pack of the production (ADR 0100 point 2): project, asset and shot readers, and Archive.

Flows loads this module when the host names it (``registry.use_packs``). The readers give a project's
folder and tokens, the Production record and folder of an asset or a shot, and the asset / shot lists;
Archive moves a project file or folder into ARCHIVE/<date>_<ARTIST>/ and never erases.

Where the plannings and token books live is the pipe's business: the host plugs a ``ProductionHost``
with ``use_production`` (the FLUX backend: its repository, token store and project folders). Alone, the
pack has none: Archive still works on the run's project, the readers say no host is plugged. This is the
only module of the brick that imports Flows: the node registry, the node contract, the path reading of
the node values and the name patterns. Node ids stay ``flux.*`` (saved flows keep working).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol

from flux_flows.nodes.common import as_path, in_project
from flux_flows.nodes.contract import NodeContext, NodeError
from flux_flows.nodes.registry import flow_node, port
from flux_flows.patterns import PatternError, mask

from flux_production.core.entity_paths import resolve_entity_rel
from flux_production.core.ports import Document, Tokens, listed
from flux_production.infrastructure.entity_folders import archive_destination, archive_folder

ERROR_INVALID = "E_PARAM_INVALID"
ERROR_OUTSIDE = "E_PATH_OUTSIDE"

Values = dict[str, Any]

_EXEC = port("exec", "exec", required=True)
_EXITS = [port("then", "exec"), port("on_error", "exec")]
_PROJECT = port("project", "str", "Projet (vide : celui du flow)", "Project (empty: the flow's one)", "DEMO")


class ProductionHost(Protocol):
    """What only the pipe knows: where its projects, plannings and token books are, and who works."""

    def project_folder(self, name: str) -> Path:
        """The folder of project *name* (it may not exist)."""
        ...

    def tokens(self, project_path: Path) -> Tokens:
        """The token book of the project at *project_path*."""
        ...

    def production(self, name: str) -> Document:
        """The planning (production.json) of project *name*."""
        ...

    def current_user(self) -> str:
        """The artist of this workstation, "" when unknown."""
        ...


_host: ProductionHost | None = None


def use_production(host: ProductionHost) -> None:
    """Plug the host's projects, plannings and token books."""
    global _host
    _host = host


# -- ProjectInfo ------------------------------------------------------------------------------------


@flow_node(
    "flux.project_info",
    "ProjectInfo",
    icon="FolderKanban",
    inputs=[_PROJECT],
    outputs=[
        port("name", "str", "Nom du projet", "Project name", "DEMO"),
        port("path", "dir", "Dossier du projet", "Project folder"),
        port("tokens", "dict", "Tokens du projet (tokens.json)", "Project tokens (tokens.json)"),
    ],
    shelf=44,
    aliases=["projet", "project", "tokens"],
    doc_fr="Donne le nom, le dossier et les tokens d'un projet.",
    doc_en="Gives the name, folder and tokens of a project.",
)
def project_info(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    """Name, folder and tokens of the project asked, the run's project when empty."""
    name, path = _project(ctx, inputs.get("project"))
    return {"name": name, "path": str(path), "tokens": _plugged_host().tokens(path)}


# -- AssetInfo / ShotInfo ---------------------------------------------------------------------------


@flow_node(
    "flux.asset_info",
    "AssetInfo",
    icon="Box",
    inputs=[
        _PROJECT,
        port("asset", "str", "Asset : nom ou type/nom", "Asset: name or type/name", "char/hero", required=True),
    ],
    outputs=[
        port("found", "bool", "L'asset existe dans la Production", "The asset exists in Production", True),
        port("type", "str", "Type de l'asset", "Asset type", "char"),
        port("folder", "dir", "Dossier de l'asset", "Asset folder"),
        port("record", "dict", "Fiche Production de l'asset", "Production record of the asset"),
    ],
    shelf=45,
    aliases=["asset", "fiche asset"],
    doc_fr="Lit la fiche Production d'un asset et son dossier.",
    doc_en="Reads the Production record of an asset and its folder.",
)
def asset_info(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    """The Production record and folder of an asset given as name or type/name."""
    name, path = _project(ctx, inputs.get("project"))
    asked = _required_text(inputs.get("asset"), "asset").lower().replace("\\", "/")
    asset_type, _, asset_name = asked.rpartition("/")

    hits: list[Document] = []
    for asset in _records(_plugged_host().production(name), "assets"):
        same_type = not asset_type or _field(asset, "type") == asset_type
        if _field(asset, "name") == asset_name and same_type:
            hits.append(asset)

    # A bare name shared by two types cannot be guessed: the artist writes type/name.
    if len(hits) > 1:
        types = ", ".join(sorted(_field(asset, "type") for asset in hits))
        raise NodeError(f"Asset `{asset_name}` ambigu ({types}) : ecris type/nom", code=ERROR_INVALID)
    if not hits:
        return {"found": False, "type": asset_type or None, "folder": None, "record": {}}

    record = hits[0]
    kind = _field(record, "type")
    folder = _entity_folder(path, "asset", type_=kind, name=asset_name)
    return {"found": True, "type": kind, "record": dict(record), "folder": folder}


@flow_node(
    "flux.shot_info",
    "ShotInfo",
    icon="Clapperboard",
    inputs=[
        _PROJECT,
        port("seq", "str", "Sequence (token seq)", "Sequence (seq token)", "010", required=True, tokens="seq"),
        port("shot", "str", "Plan (token shot)", "Shot (shot token)", "0010", required=True, tokens="shot"),
    ],
    outputs=[
        port("found", "bool", "Le plan existe dans la Production", "The shot exists in Production", True),
        port("folder", "dir", "Dossier du plan", "Shot folder"),
        port("record", "dict", "Fiche Production du plan", "Production record of the shot"),
    ],
    shelf=46,
    aliases=["plan", "shot", "fiche plan"],
    doc_fr="Lit la fiche Production d'un plan et son dossier.",
    doc_en="Reads the Production record of a shot and its folder.",
)
def shot_info(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    """The Production record (with its seq name) and folder of a shot."""
    name, path = _project(ctx, inputs.get("project"))
    seq = _required_text(inputs.get("seq"), "seq").lower()
    shot = _required_text(inputs.get("shot"), "shot").lower()

    production = _plugged_host().production(name)
    seq_ids = {seq_id for seq_id, seq_name in _sequence_names(production).items() if seq_name == seq}
    for record in _records(production, "shots"):
        if record.get("seq_id") in seq_ids and _field(record, "name") == shot:
            folder = _entity_folder(path, "shot", seq=seq, shot=shot)
            return {"found": True, "record": {**record, "seq": seq}, "folder": folder}

    return {"found": False, "folder": None, "record": {}}


# -- ListAssets / ListShots -------------------------------------------------------------------------


@flow_node(
    "flux.list_assets",
    "ListAssets",
    icon="Boxes",
    inputs=[_PROJECT],
    outputs=[
        port("names", "list[str]", "Noms des assets", "Asset names", ["hero", "tree"]),
        port("records", "list[dict]", "Fiches Production", "Production records"),
        port("count", "int", "Nombre d'assets", "Number of assets", 2),
    ],
    params=[
        port("type", "pattern", "Motif sur le type (vide : tous)", "Pattern on the type (empty: all)", "char props"),
    ],
    shelf=47,
    aliases=["assets", "liste assets"],
    doc_fr="Liste les assets de la Production, filtres par type.",
    doc_en="Lists the Production assets, filtered by type.",
)
def list_assets(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    """The Production assets whose type matches the pattern."""
    name, _path = _project(ctx, inputs.get("project"))
    assets = _records(_plugged_host().production(name), "assets")

    keep = _mask(params.get("type"), [_field(asset, "type") for asset in assets], "type")
    records = [dict(asset) for asset, kept in zip(assets, keep, strict=True) if kept]
    return {"names": [_field(record, "name") for record in records], "records": records, "count": len(records)}


@flow_node(
    "flux.list_shots",
    "ListShots",
    icon="Film",
    inputs=[_PROJECT],
    outputs=[
        port("names", "list[str]", "Plans seq/shot", "Shots seq/shot", ["010/0010"]),
        port("records", "list[dict]", "Fiches Production (avec seq)", "Production records (with seq)"),
        port("count", "int", "Nombre de plans", "Number of shots", 1),
    ],
    params=[
        port(
            "seq",
            "pattern",
            "Motif sur la sequence (vide : toutes)",
            "Pattern on the sequence (empty: all)",
            "01*",
        ),
    ],
    shelf=48,
    aliases=["plans", "shots", "liste plans"],
    doc_fr="Liste les plans de la Production (seq/shot), filtres par sequence.",
    doc_en="Lists the Production shots (seq/shot), filtered by sequence.",
)
def list_shots(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    """The Production shots as seq/shot, whose sequence matches the pattern."""
    name, _path = _project(ctx, inputs.get("project"))
    production = _plugged_host().production(name)
    seq_names = _sequence_names(production)
    shots: list[Document] = []
    for shot in _records(production, "shots"):
        shots.append({**shot, "seq": seq_names.get(shot.get("seq_id"), "")})

    keep = _mask(params.get("seq"), [shot["seq"] for shot in shots], "seq")
    records = [shot for shot, kept in zip(shots, keep, strict=True) if kept]
    names = [f"{record['seq']}/{_field(record, 'name')}" for record in records]
    return {"names": names, "records": records, "count": len(records)}


# -- Archive ----------------------------------------------------------------------------------------


def simulate_archive(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    """Where the path would be archived; moves nothing."""
    path = as_path(ctx, inputs.get("path"), "chemin a archiver")
    root, rel = _archive_rel(ctx, path)

    destination = archive_destination(root, rel, _artist(ctx))
    if destination is None:
        raise _refused(rel)

    lines = [_line("archive", f"archiverait {path} vers {destination}", path)]
    if not path.exists():
        lines.append(_line("warn", f"{path} n'existe pas encore", path))
    return {"lines": lines, "outputs": {"archived_to": str(destination)}}


@flow_node(
    "flux.archive",
    "Archive",
    icon="Archive",
    inputs=[
        _EXEC,
        port(
            "path",
            "path",
            "Fichier ou dossier du projet",
            "Project file or folder",
            "shots/010/0010/tmp",
            required=True,
        ),
    ],
    outputs=[*_EXITS, port("archived_to", "path", "Ou il a ete archive", "Where it was archived")],
    effect=True,
    simulate=simulate_archive,
    shelf=81,
    aliases=["archiver", "ranger", "corbeille"],
    doc_fr="Deplace un fichier ou un dossier du projet dans ARCHIVE/<date>_<ARTISTE>/. N'efface jamais.",
    doc_en="Moves a project file or folder into ARCHIVE/<date>_<ARTIST>/. Never erases.",
)
def archive(ctx: NodeContext, inputs: Values, params: Values) -> Values:
    """Move a file or folder of the run's project into its ARCHIVE."""
    path = as_path(ctx, inputs.get("path"), "chemin a archiver")
    root, rel = _archive_rel(ctx, path)
    if not path.exists():
        raise NodeError(f"Chemin introuvable : {path}")

    try:
        archived = archive_folder(root, rel, _artist(ctx))
    except ValueError as exc:
        raise _refused(rel) from exc
    except FileNotFoundError as exc:
        raise NodeError(f"Chemin introuvable : {path}") from exc
    except OSError as exc:
        raise NodeError(f"Archivage : {exc}") from exc

    destination = root / archived
    ctx.log(f"archive : {path} -> {destination}")
    return {"archived_to": str(destination)}


# -- helpers ----------------------------------------------------------------------------------------


def _plugged_host() -> ProductionHost:
    if _host is None:
        raise NodeError("Pas de Production branchee : l'hote n'a pas donne ses projets (use_production)")
    return _host


def _project(ctx: NodeContext, value: object) -> tuple[str, Path]:
    """(name, folder) of the project asked, the run's project when empty."""
    context = ctx.context or {}
    name = _text(value) or _text(context.get("project"))
    if not name:
        raise NodeError("Pas de projet : relie `project` ou lance le flow dans un projet")
    if name == context.get("project") and context.get("project_path"):
        return name, Path(context["project_path"])

    try:
        path = _plugged_host().project_folder(name)
    except NodeError:
        raise
    except Exception as exc:  # the host's own failure (no FLUX root...): said on the node
        raise NodeError(f"Projet `{name}` introuvable : {exc}") from exc
    if not path.is_dir():
        raise NodeError(f"Projet introuvable : {name} ({path})")
    return name, path


def _entity_folder(project_path: Path, kind: str, **names: str) -> str | None:
    rel = resolve_entity_rel(project_path, _plugged_host().tokens(project_path), kind, **names)
    return str(project_path / rel) if rel else None


def _records(production: Document, section: str) -> list[Document]:
    return [record for record in listed(production.get(section)) if isinstance(record, dict)]


def _sequence_names(production: Document) -> dict[object, str]:
    return {sequence.get("id"): _field(sequence, "name") for sequence in _records(production, "sequences")}


def _field(record: Document, key: str) -> str:
    return str(record.get(key) or "")


def _mask(pattern: object, names: list[str], what: str) -> list[bool]:
    """Houdini style pattern over *names*; an empty filter keeps everything (no filter, not "nothing")."""
    text = _text(pattern)
    if not text:
        return [True] * len(names)

    try:
        return mask(text, names)
    except PatternError as exc:
        raise NodeError(f"Motif `{what}` invalide : {exc.message}", code=ERROR_INVALID) from exc


def _archive_rel(ctx: NodeContext, path: Path) -> tuple[Path, str]:
    """(project root, project-relative path) of *path*; outside the run's project is refused."""
    project = (ctx.context or {}).get("project_path")
    if not project or not in_project(ctx, path):
        raise NodeError(
            f"Refus : `{path}` est hors projet (archive : seulement dans le projet du flow)", code=ERROR_OUTSIDE
        )
    root = Path(project)
    return root, path.resolve().relative_to(root.resolve()).as_posix()


def _artist(ctx: NodeContext) -> str:
    """The run's artist names the archive folder; else the workstation's, else unknown."""
    user = _text((ctx.context or {}).get("user"))
    if user:
        return user
    return _host.current_user() if _host is not None else ""


def _refused(rel: str) -> NodeError:
    return NodeError(f"Refus d'archiver `{rel}` (racine du projet ou dossier ARCHIVE)", code=ERROR_OUTSIDE)


def _line(kind: str, text: str, path: Path) -> Values:
    return {"kind": kind, "text_fr": text, "path": str(path)}


def _text(value: object) -> str:
    return "" if value is None else str(value).strip()


def _required_text(value: object, what: str) -> str:
    text = _text(value)
    if not text:
        raise NodeError(f"{what} manquant", code=ERROR_INVALID)
    return text
