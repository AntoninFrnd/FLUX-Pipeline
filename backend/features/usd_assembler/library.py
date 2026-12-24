"""What is assembled in a project: its assets, its decors, what each holds and waits for, and which uses which.

An assembled file says it of itself, so nothing is opened but these files: a large project lists quickly.
"""

# pyright: reportMissingTypeStubs=false

from __future__ import annotations

from pathlib import Path
from typing import Any

from core.tokens_store import load_tokens
from flux_naming import layout
from flux_naming.constants import DECOR_TYPE, LIVE_LABEL
from flux_naming.tokens import names_of_type, type_of_name

from features.usd.asset_assembly import assembly_state, dressing_line
from features.usd.asset_component import component_state
from features.usd.component_file import asset_tokens, find_component
from features.usd.decor_edit import asset_choices

Entry = dict[str, Any]

_UNREADABLE = "unreadable: publier un departement refait ce fichier"


def build_library(project: Path) -> Entry:
    """{"components", "assemblies", "token_keys"}: the last are the categories the page can sort and filter by."""
    components: list[Entry] = []
    for name in sorted(load_tokens(project)["name"]):
        component = _component(project, name)
        if component is not None:
            components.append(component)

    decors = _decors(project)
    for component in components:
        component["used_by"] = _users(component["name"], decors)
    return {"components": components, "assemblies": decors, "token_keys": token_keys(components + decors)}


def asset_usd(project: Path, name: str) -> Entry:
    """The assembled USD of one asset, as a component or as a decor, and the decors that hold it."""
    decors = _decors(project)
    component = _component(project, name)
    used_by = _users(name, decors)
    if component is not None:
        component["used_by"] = used_by
    decor = next((decor for decor in decors if decor["name"] == name), None)
    return {
        "name": name,
        "type": type_of_name(load_tokens(project), name),
        "component": component,
        # The panels of Production ask for its versions: a decor has none, it follows live.
        "assembly": {**decor, "version": LIVE_LABEL, "versions": []} if decor else None,
        "used_by": used_by,
    }


def token_keys(entries: list[Entry]) -> list[str]:
    """Categories present on at least one entry, type first then alphabetical."""
    keys: set[str] = set()
    for entry in entries:
        keys.update(entry.get("tokens") or {})
    return sorted(keys, key=lambda key: (key != "type", key))


def _component(project: Path, name: str) -> Entry | None:
    """None for an asset that is not assembled, and for a decor."""
    asset_type = type_of_name(load_tokens(project), name)
    if asset_type in (None, DECOR_TYPE):
        return None
    file = find_component(project, name)
    if file is None:
        return None

    state = component_state(project, name)
    versions = state.versions if state else {}
    waiting = state.waiting if state else [_UNREADABLE]
    return {
        "name": name,
        "type": asset_type,
        "tokens": {"type": asset_type},
        "state": "waiting" if waiting else "ok",
        "departments": [{"department": key, "version": version} for key, version in versions.items()],
        "waiting": waiting,
        "variant_sets": asset_choices(project, name),
        "dir": str(file.parent),
        "live": str(file),
        "used_by": [],
    }


def _decors(project: Path) -> list[Entry]:
    decors: list[Entry] = []
    for name in names_of_type(load_tokens(project), DECOR_TYPE):
        decor = _decor(project, name)
        if decor is not None:
            decors.append(decor)
    return decors


def _decor(project: Path, name: str) -> Entry | None:
    state = assembly_state(project, name)
    if state is None:
        return None
    file = layout.usd_entry_file(project, asset_tokens(project, name))

    instances: list[Entry] = []
    for copy in state.copies:
        asset_type = asset_tokens(project, copy.asset)["type"]
        instances.append(
            {
                "prim": f"/{name}/{asset_type}/{copy.name}",
                "component": copy.asset,
                "broken": copy.name in state.waiting,
                "choices": dict(copy.variants),
            }
        )
    dressing = dressing_line(project, name).live()
    return {
        "name": name,
        "type": DECOR_TYPE,
        "tokens": {"type": DECOR_TYPE},
        "file": str(file),
        "dir": str(file.parent),
        "layout": str(dressing.file) if dressing else None,
        "layout_version": dressing.version if dressing else None,
        "waiting": list(state.waiting.values()),
        "instances": instances,
        "broken": sum(instance["broken"] for instance in instances),
    }


def _users(name: str, decors: list[Entry]) -> list[str]:
    """The decors that hold a copy of the asset *name*."""
    users: list[str] = []
    for decor in decors:
        held = {instance["component"] for instance in decor["instances"]}
        if name in held:
            users.append(decor["name"])
    return users
