# flux_nuke_menu.py — the FLUX menu shown INSIDE Nuke (V6 B1).
#
# Runs inside Nuke (GUI). Gives Nuke a visible FLUX entry point (like the Maya shelf
# / the ZBrush button / the Houdini HDA): a "FLUX" menu with Publish / Import that
# act on the selected node and talk to the running FLUX backend over HTTP
# (127.0.0.1:8765). Standalone on purpose: it imports only `nuke` + stdlib, NEVER
# the FLUX backend packages (those are not importable inside Nuke's Python).
#
# The pure helpers (format_token, entity_from_values, compose_filename, backend_url)
# are unit-testable from the backend; the menu wiring needs a live Nuke and is not unit-tested.

# ruff: noqa: ANN401  Nuke's objects have no types

# Pyright: `nuke` only exist inside the software and have no types.
# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportUnknownArgumentType=false, reportUnknownParameterType=false, reportMissingImports=false, reportMissingModuleSource=false, reportAttributeAccessIssue=false

from __future__ import annotations

import json
import re
import unicodedata
import urllib.request
from typing import Any

BACKEND_HOST = "127.0.0.1"
BACKEND_PORT = 8765

# Formats FLUX can publish from Nuke (Write formats + the comp script).
NUKE_FORMATS = [".exr", ".dpx", ".tif", ".png", ".mov", ".nk"]
DEFAULT_VARIANT = "main"
LAST_LABEL = "last"
# Panel fields of the entity: an asset (type + name) or a shot ([ep] + seq + shot).
ENTITY_FIELDS = ("type", "name", "ep", "seq", "shot", "step", "task", "variant")


def backend_url(path: str) -> str:
    """Return the full FLUX backend URL for an API *path* (pure, testable)."""
    p = path if path.startswith("/") else f"/{path}"
    return f"http://{BACKEND_HOST}:{BACKEND_PORT}{p}"


def format_token(raw: str) -> str:
    """camelCase letters and digits ("Big Rock_01" -> "bigRock01", "CHAR" -> "char").

    Same rule as flux_naming.naming.format_token, copied because this module cannot
    import the backend inside Nuke (tests/nuke checks both stay equal).
    """
    nfd = unicodedata.normalize("NFD", str(raw))
    ascii_only = "".join(c for c in nfd if unicodedata.category(c) != "Mn")
    out: list[str] = []
    for word in re.split(r"[^A-Za-z0-9]+", ascii_only):
        if not word:
            continue
        if word.isupper():
            word = word.lower()
        out.append((word[0].upper() if out else word[0].lower()) + word[1:])
    return "".join(out)


def entity_from_values(values: dict[str, Any]) -> dict[str, Any]:
    """Entity dict (ENTITY_FIELDS) from raw panel values, pure.

    Tokens normalised, variant defaulted to main. A seq makes it a shot (type / name
    cleared), otherwise an asset (ep / seq / shot cleared).
    """
    ent: dict[str, str] = {}
    for k in ENTITY_FIELDS:
        ent[k] = format_token(values.get(k) or "")
    ent["variant"] = ent["variant"] or DEFAULT_VARIANT
    for k in ("type", "name") if ent["seq"] else ("ep", "seq", "shot"):
        ent[k] = ""
    return ent


def missing_fields(entity: dict[str, Any]) -> list[str]:
    """Required slots left empty: the entity (type + name or seq + shot), step, task."""
    need = ("seq", "shot") if entity.get("seq") else ("type", "name")
    return [k for k in (*need, "step", "task") if not entity.get(k)]


def compose_filename(project: str, entity: dict[str, Any]) -> str:
    """FLUX publish name without version, pure.

    Asset: {project}_{type}_{name}_{step}_{task}_{variant}
    Shot : {project}[_ep{ep}]_sq{seq}_sh{shot}_{step}_{task}_{variant}
    """
    if entity.get("seq"):
        slots = [f"ep{entity['ep']}"] if entity.get("ep") else []
        slots += [f"sq{entity['seq']}", f"sh{entity['shot']}"]
    else:
        slots = [entity["type"], entity["name"]]
    tail = [entity["step"], entity["task"], entity.get("variant") or DEFAULT_VARIANT]
    return "_".join([format_token(project), *slots, *tail])


def _post(path: str, payload: dict[str, Any], timeout: float = 120.0) -> dict[str, Any]:
    """POST JSON to the FLUX backend and return the parsed response (or an error)."""
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        backend_url(path),
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception as exc:  # noqa: BLE001  any failure of the host API or COM is reported, never raised
        return {"ok": False, "error": str(exc)}


# ── menu commands (need Nuke GUI) ─────────────────────────────────────────────


def _selected_node_name() -> str | None:
    import nuke  # noqa: PLC0415  only exists inside Nuke

    sel = nuke.selectedNodes()
    return sel[0].name() if sel else None


def _entity_panel(title: str) -> Any:
    """Nuke panel with the project and the entity fields."""
    import nuke  # noqa: PLC0415  only exists inside Nuke

    p = nuke.Panel(title)
    p.addSingleLineInput("Projet", "")
    for field in ENTITY_FIELDS:
        p.addSingleLineInput(field, DEFAULT_VARIANT if field == "variant" else "")
    return p


def _read_entity(p: Any) -> tuple[str, dict[str, Any], list[str]]:
    """(project, entity, missing required fields) read from an _entity_panel."""
    project = p.value("Projet").strip()
    entity = entity_from_values({k: p.value(k) for k in ENTITY_FIELDS})
    return project, entity, ([] if project else ["Projet"]) + missing_fields(entity)


def publish_selection() -> None:
    """Ask for the FLUX entity + format, then publish the selected node via FLUX."""
    import nuke  # noqa: PLC0415  only exists inside Nuke

    node = _selected_node_name()
    if node is None:
        nuke.message("FLUX : sélectionne d'abord un node à publier.")
        return

    p = _entity_panel("FLUX — Publier la sélection")
    p.addEnumerationPulldown("Format", " ".join(NUKE_FORMATS))
    p.addSingleLineInput("Description", "")
    if not p.show():
        return

    project, entity, missing = _read_entity(p)
    if missing:
        nuke.message(f"FLUX : champs obligatoires : {', '.join(missing)}")
        return

    result = _post(
        "/dcc/nuke/publish",
        {
            "project_name": project,
            "filename": compose_filename(project, entity),
            "extension": p.value("Format").strip(),
            "node_name": node,
            "description": p.value("Description").strip(),
        },
    )
    if result.get("ok"):
        nuke.message(f"FLUX : publié\n{result.get('path', '')}")
    else:
        nuke.message(f"FLUX : échec\n{result.get('error') or result.get('detail') or 'voir logs'}")


def import_from_flux() -> None:
    """Ask for the FLUX entity + version, then create a Read node for the resolved publish."""
    import nuke  # noqa: PLC0415  only exists inside Nuke

    p = _entity_panel("FLUX — Importer")
    p.addSingleLineInput("Version (last/v001)", LAST_LABEL)
    if not p.show():
        return

    project, entity, missing = _read_entity(p)
    if missing:
        nuke.message(f"FLUX : champs obligatoires : {', '.join(missing)}")
        return

    result = _post(
        "/dcc/nuke/import",
        {
            "project_name": project,
            **entity,
            "version": p.value("Version (last/v001)").strip().lower() or LAST_LABEL,
        },
    )
    if result.get("ok"):
        nuke.message(f"FLUX : Read créé ({result.get('node', '')})")
    else:
        nuke.message(f"FLUX : échec\n{result.get('error') or result.get('detail') or 'voir logs'}")


def register() -> bool:
    """Register the FLUX menu in Nuke's menu bar. GUI only; safe to call twice."""
    try:
        import nuke  # noqa: PLC0415  only exists inside Nuke
    except Exception:  # noqa: BLE001  any failure of the host API or COM is reported, never raised
        return False
    if not getattr(nuke, "GUI", False):
        return False
    try:
        menubar = nuke.menu("Nuke")
        m = menubar.addMenu("FLUX")
        m.addCommand("Publier la sélection", publish_selection)
        m.addCommand("Importer depuis FLUX", import_from_flux)
        return True
    except Exception as exc:  # noqa: BLE001  never break Nuke startup on a menu hiccup
        print(f"[FLUX] Nuke menu registration failed: {exc}")  # noqa: T201  Nuke script editor
        return False
