# component_recipe.py — what a component is made of (ADR 0023). Pure python, no pxr.
#
# A component is created by hand. Its recipe groups its files ("links") in blocks
# (ADR 0024: free names, model / look / rig by default); each link names its ``step``
# (an asset step token of the project, ADR 0097) and how it is composed:
#   {"blocks": [{"name": "model", "choice": "<default variantSet choice>"}, ...],
#    "steps": ["geo", "shading", ...],                          (steps used by the links)
#    "files": [{"id", "label", "block", "step", "kind", "format",
#               "source": "publish" | "manual",
#               "base", "task", "variant", "version"         (publish: resolved by FluxResolver)
#               "path"                                       (manual: project-relative posix)
#               "arc": "reference" | "payload" | "sublayer",
#               "choice": ""  (else: one choice of the block's variantSet, exclusive),
#               "proxy": bool  (stands in for the other links of its block),
#               "prim", "targets": [id], "proxy_of": [id], "depends": [id], "active": bool}]}
# Targets are other files of the same component: a shader targets geometries, an
# animation its rig. A file is never applied to an incompatible target: normalize()
# refuses it. Warnings never change a selection; the UI shows them in a yellow panel.

from __future__ import annotations

import re

from flux_naming.constants import DEFAULT_VARIANT

KINDS: tuple[str, ...] = ("geometry", "groom", "shader", "rig", "animation", "other")
# Default nature of a file from its step; anything else is "other".
DEFAULT_KIND: dict[str, str] = {
    "geo": "geometry", "groom": "groom", "shading": "shader", "rig": "rig", "anim": "animation",
}
# What a file of that kind may target.
TARGET_KINDS: dict[str, frozenset[str]] = {
    "geometry": frozenset({"rig"}),              # a skinned mesh may name its rig
    "groom": frozenset({"geometry"}),            # the geometry it grows on
    "shader": frozenset({"geometry", "groom"}),
    "rig": frozenset({"geometry"}),
    "animation": frozenset({"rig"}),
    "other": frozenset(KINDS),
}
# A geometry / groom file can stand in as the proxy of files of these kinds.
PROXY_KINDS: dict[str, frozenset[str]] = {
    "geometry": frozenset({"geometry", "groom"}),
    "groom": frozenset({"groom"}),
}
# Kinds that are greyed when none of their targets is active (ADR 0023 point 6).
TARGET_BOUND_KINDS = frozenset({"shader", "animation"})
# Only for the preview (ADR 0023): never active by default in a component.
PREVIEW_KINDS = frozenset({"animation"})

PREFERRED_FORMATS = ("usd", "usda", "usdc")
USD_FORMATS = frozenset({"usd", "usda", "usdc", "usdz"})
# Read by USD everywhere FLUX loads a component (Houdini, Maya USD, usd-core).
PORTABLE_FORMATS = USD_FORMATS
# Houdini's USD reads these through its own file format plugins; usd-core (FLUX tools,
# checks) has no Alembic / FBX plugin, Maya USD depends on its build.
HOUDINI_READS = frozenset({"abc", "fbx", "obj", "bgeo", "bgeo.sc", "vdb"})

ARCS: tuple[str, ...] = ("reference", "payload", "sublayer")
DEFAULT_BLOCKS: tuple[str, ...] = ("model", "look", "rig")
# Default block of a link, from its step.
BLOCK_OF_STEP: dict[str, str] = {"geo": "model", "shading": "look", "rig": "rig"}

_ID_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_VERSION_RE = re.compile(r"v\d+")


def asset_steps(tokens: dict) -> list[str]:
    """Steps a component may use: the asset step tokens of the project."""
    return list(tokens.get("step") or [])


def format_of(path: str) -> str:
    """Explicit format of *path*: its extension, lowercase, without the dot ("" if none)."""
    name = str(path).replace("\\", "/").rsplit("/", 1)[-1].lower()
    if name.endswith(".bgeo.sc"):
        return "bgeo.sc"
    return name.rsplit(".", 1)[1] if "." in name else ""


def default_kind(step: str) -> str:
    return DEFAULT_KIND.get(str(step), "other")


def make_id(label: str, taken: set[str] | frozenset[str] = frozenset()) -> str:
    """USD-safe variant set name from *label*, unique among *taken*."""
    base = re.sub(r"[^A-Za-z0-9_]", "_", str(label)).strip("_") or "file"
    if not _ID_RE.fullmatch(base):
        base = f"f_{base}"
    out, n = base, 2
    while out in taken:
        out, n = f"{base}_{n}", n + 1
    return out


def default_block(step: str) -> str:
    step = str(step)
    return BLOCK_OF_STEP.get(step) or make_id(step)


def empty_recipe(steps: list[str], blocks: list[str] | None = None) -> dict:
    names = list(blocks) if blocks is not None else list(DEFAULT_BLOCKS)
    return {"blocks": [{"name": b, "choice": ""} for b in names],
            "steps": list(steps), "files": []}


def _blocks(recipe: dict) -> list[dict]:
    """Blocks of *recipe*; without a block list, one per step used (model / look / rig names)."""
    raw = recipe.get("blocks")
    if raw is None:
        names: list[str] = []
        for step in [*(recipe.get("steps") or []),
                     *[f.get("step") or "" for f in recipe.get("files") or []]]:
            if step and default_block(step) not in names:
                names.append(default_block(step))
        return [{"name": n, "choice": ""} for n in names]
    return [{"name": b, "choice": ""} if isinstance(b, str) else dict(b) for b in raw]


def _ids(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        value = [v for v in value.split(",") if v]
    return [str(v) for v in value]


def normalize(recipe: dict, available: list[str]) -> dict:
    """Validated copy of *recipe*. Raises ValueError with a message for the artist."""
    steps: list[str] = []
    for step in recipe.get("steps") or []:
        step = str(step)
        if step not in available:
            raise ValueError(f"step inexistant dans le projet : {step}")
        if step in steps:
            raise ValueError(f"step en double : {step}")
        steps.append(step)

    blocks: list[dict] = []
    for b in _blocks(recipe):
        bname = str(b.get("name") or "").strip()
        if not _ID_RE.fullmatch(bname):
            raise ValueError(f"nom de block invalide : {bname!r} (lettres, chiffres, _)")
        if bname.lower() in {x["name"].lower() for x in blocks}:
            raise ValueError(f"block en double : {bname}")
        # deferred (ADR 0031): the block is heavy and loads apart (its links as payloads).
        blocks.append({"name": bname, "choice": str(b.get("choice") or ""),
                       "deferred": bool(b.get("deferred"))})
    block_names = {b["name"] for b in blocks}

    files: list[dict] = []
    seen: set[str] = set()
    for raw in recipe.get("files") or []:
        fid = str(raw.get("id") or "")
        if not _ID_RE.fullmatch(fid):
            raise ValueError(f"identifiant de fichier invalide : {fid!r}")
        if fid in seen:
            raise ValueError(f"identifiant de fichier en double : {fid}")
        seen.add(fid)
        step = str(raw.get("step") or "")
        if step not in available:
            raise ValueError(f"{fid} : step {step or '?'} inexistant dans le projet")
        if step not in steps:
            steps.append(step)                   # the steps used come from the links
        block = str(raw.get("block") or default_block(step))
        if block not in block_names:
            if raw.get("block"):
                raise ValueError(f"{fid} : block {block} absent du component")
            blocks.append({"name": block, "choice": "", "deferred": False})
            block_names.add(block)
        kind = str(raw.get("kind") or default_kind(step))
        if kind not in KINDS:
            raise ValueError(f"{fid} : type inconnu {kind!r}")
        arc = str(raw.get("arc") or "reference")
        if arc not in ARCS:
            raise ValueError(f"{fid} : arc inconnu {arc!r}")
        choice = str(raw.get("choice") or "").strip()
        if choice and not _ID_RE.fullmatch(choice):
            raise ValueError(f"{fid} : nom de variante invalide {choice!r} (lettres, chiffres, _)")
        source = str(raw.get("source") or "")
        f: dict = {"id": fid, "label": str(raw.get("label") or fid), "block": block,
                   "step": step, "kind": kind, "source": source, "arc": arc,
                   "choice": choice, "prim": str(raw.get("prim") or "")}
        if source == "publish":
            if not raw.get("base"):
                raise ValueError(f"{fid} : publish sans base")
            version = str(raw.get("version") or "latest")
            if version not in ("latest", "live") and not _VERSION_RE.fullmatch(version):
                raise ValueError(f"{fid} : version invalide {version!r}")
            f.update(base=str(raw["base"]), task=str(raw.get("task") or ""),
                     variant=str(raw.get("variant") or ""),
                     version="latest" if version == "live" else version)
            fmt = str(raw.get("format") or "usd").lower()
        elif source == "manual":
            path = str(raw.get("path") or "").replace("\\", "/")
            if not path:
                raise ValueError(f"{fid} : chemin vide")
            f["path"] = path
            fmt = format_of(path)
        else:
            raise ValueError(f"{fid} : source inconnue {source!r}")
        if not fmt:
            raise ValueError(f"{fid} : format non identifiable (fichier sans extension)")
        f["format"] = fmt
        f["targets"] = _ids(raw.get("targets"))
        f["proxy_of"] = _ids(raw.get("proxy_of"))
        f["depends"] = _ids(raw.get("depends"))
        f["proxy"] = bool(raw["proxy"]) if "proxy" in raw else bool(f["proxy_of"])
        if f["proxy"] and kind not in PROXY_KINDS:
            raise ValueError(f"{f['label']} : un proxy doit etre une geometrie ou un groom")
        if arc == "sublayer" and (f["proxy"] or choice):
            raise ValueError(f"{f['label']} : un sublayer ne peut etre ni proxy ni variante")
        f["active"] = bool(raw.get("active", kind not in PREVIEW_KINDS)) and kind not in PREVIEW_KINDS
        files.append(f)

    # Arc (ADR 0031): no longer chosen per link. A link of a "deferred" block is a payload
    # (loads apart), any other a reference inside the step layer; an older recipe's
    # payload link makes its block deferred, its sublayer links stay as they were.
    deferred = {b["name"] for b in blocks if b["deferred"]}
    deferred |= {f["block"] for f in files if f["arc"] == "payload"}
    for b in blocks:
        b["deferred"] = b["name"] in deferred
    for f in files:
        if f["arc"] != "sublayer":
            f["arc"] = "payload" if f["block"] in deferred else "reference"

    # Proxy checkbox (ADR 0024): the link stands in for the other links of its block,
    # unless the artist picked the file it is the proxy of (menu beside the checkbox,
    # 2026-09-26: any geometry / groom of the component, whatever its block).
    for f, raw in zip(files, recipe.get("files") or []):
        if not f["proxy"]:
            f["proxy_of"] = []
        elif "proxy" in raw and not f["proxy_of"]:
            f["proxy_of"] = [o["id"] for o in files if o["block"] == f["block"] and o["id"] != f["id"]
                             and not o["proxy"] and o["kind"] in PROXY_KINDS[f["kind"]]]
    # Exclusive variants: one variantSet per block (named after it), one choice active.
    for b in blocks:
        names = choice_names(files, b["name"])
        if not names:
            b["choice"] = ""
            continue
        if b["name"] in seen:
            raise ValueError(f"block {b['name']} : meme nom qu'un fichier, renommer l'un des deux")
        if b["choice"] not in names:
            b["choice"] = names[0]
        for f in files:
            if f["block"] == b["name"] and f["choice"]:
                f["active"] = f["choice"] == b["choice"] and f["kind"] not in PREVIEW_KINDS

    by_id = {f["id"]: f for f in files}
    for f in files:
        for field, allowed in (("targets", TARGET_KINDS[f["kind"]]),
                               ("proxy_of", PROXY_KINDS.get(f["kind"], frozenset()))):
            for tid in f[field]:
                target = by_id.get(tid)
                if target is None:
                    raise ValueError(f"{f['id']} : cible inconnue {tid}")
                if tid == f["id"]:
                    raise ValueError(f"{f['id']} : un fichier ne peut pas se cibler lui-meme")
                if target["kind"] not in allowed:
                    what = "proxy" if field == "proxy_of" else "cible"
                    raise ValueError(f"{f['label']} ({f['kind']}) : {what} incompatible "
                                     f"{target['label']} ({target['kind']})")
        for tid in f["depends"]:
            if tid not in by_id or tid == f["id"]:
                raise ValueError(f"{f['id']} : dependance inconnue {tid}")
    return {"blocks": blocks, "steps": steps, "files": files}


def choice_names(files: list[dict], block: str) -> list[str]:
    """variantSet choices of *block*, in link order (several links may share one)."""
    out: list[str] = []
    for f in files:
        if f.get("block") == block and f.get("choice") and f["choice"] not in out:
            out.append(f["choice"])
    return out


def toggled(f: dict) -> bool:
    """A link with its own on / off variantSet (not a sublayer, not a variantSet choice)."""
    return f.get("arc", "reference") != "sublayer" and not f.get("choice")


def active_map(recipe: dict, active: dict[str, bool] | None = None) -> dict[str, bool]:
    """Toggle state of every file: *active* (the importer's current choices) over the recipe."""
    out = {f["id"]: bool(f.get("active")) for f in recipe.get("files") or []}
    for fid, on in (active or {}).items():
        if fid in out:
            out[fid] = bool(on)
    return out


SURFACE_KINDS = frozenset({"geometry", "groom"})


def name_key(f: dict) -> str:
    """Name a file shares with its geometry: the publish task (+ variant when not the
    default), else the label without its step prefix ("geo_body" / "shading_body" -> "body")."""
    if f.get("source") == "publish" and f.get("task"):
        variant = f.get("variant") or ""
        key = f["task"] + (f"_{variant}" if variant and variant != DEFAULT_VARIANT else "")
    else:
        key = str(f.get("label") or f.get("id") or "")
        step = str(f.get("step") or "")
        for prefix in {step, *DEFAULT_KIND, "lookdev", "look", "shader"}:
            if prefix and key.lower().startswith(prefix + "_"):
                key = key[len(prefix) + 1:]
                break
    return key.lower()


def default_targets(f: dict, files: list[dict]) -> list[str]:
    """Targets of a new shader: the geometries / grooms of the same name, else all of them."""
    surfaces = [o for o in files if o["kind"] in SURFACE_KINDS and o["id"] != f.get("id")]
    key = name_key(f)
    same = [o["id"] for o in surfaces if key and name_key(o) == key]
    return same or [o["id"] for o in surfaces]


def claims(f: dict, files: list[dict]) -> list[str]:
    """Geometries a shader really holds in the importer ("one lookdev per geo").

    A shader targeting every geometry of a component that has several is the "add"
    default, not a choice (2026-09-26: several lookdevs must live together, one per
    geo): it holds the geometry of its own name, or none. Explicit targets hold as is."""
    if f["kind"] != "shader":
        return list(f.get("targets") or [])
    surfaces = [o for o in files if o["kind"] in SURFACE_KINDS]
    if len(surfaces) < 2 or set(f.get("targets") or []) != {o["id"] for o in surfaces}:
        return list(f.get("targets") or [])
    key = name_key(f)
    return [o["id"] for o in surfaces if key and name_key(o) == key]


def exclusive_by_target(recipe: dict, active: dict[str, bool] | None = None,
                        previous: dict[str, bool] | None = None) -> dict[str, bool]:
    """One shader per geometry, one animation per rig (importer, 2026-09-25).

    Among the files of one target-bound kind, a target (a geometry for a shader, a rig
    for an animation) is claimed by one active file only. The file just switched on
    (on in *active*, off in *previous*) wins, then the recipe order. Files sharing a
    claimed target are switched off; files on other targets are untouched
    (checking the body shader leaves the beak's own shader alone). A shader left on
    "every geometry" claims only the one of its name (see claims()). Returns the toggles.
    """
    state = active_map(recipe, active)
    before = active_map(recipe, previous) if previous is not None else state
    files = recipe.get("files") or []
    for kind in sorted(TARGET_BOUND_KINDS):
        held = {f["id"]: claims(f, files) for f in files if f["kind"] == kind}
        group = [f for f in files if f["kind"] == kind and held[f["id"]]]
        fresh = [f for f in group if state.get(f["id"]) and not before.get(f["id"])]
        order = fresh + [f for f in group if f not in fresh]
        claimed: set[str] = set()
        for f in order:
            if not state.get(f["id"]):
                continue
            if claimed.intersection(held[f["id"]]):
                state[f["id"]] = False
                continue
            claimed.update(held[f["id"]])
    return state


def greyed(recipe: dict, active: dict[str, bool] | None = None) -> set[str]:
    """Files bound to targets (shaders, animations) with no active target: greyed.
    Their own toggle is kept (memorized) and applies again once a target is back."""
    state = active_map(recipe, active)
    return {f["id"] for f in recipe.get("files") or []
            if f["kind"] in TARGET_BOUND_KINDS and not any(state.get(t) for t in f["targets"])}


def effective(recipe: dict, active: dict[str, bool] | None = None) -> dict[str, bool]:
    """What is really applied: toggled on and not greyed."""
    state = active_map(recipe, active)
    grey = greyed(recipe, active)
    return {fid: on and fid not in grey for fid, on in state.items()}


_IMAGE_FORMATS = frozenset({"tx", "png", "jpg", "jpeg", "exr", "tif", "tiff", "tga", "hdr", "rat"})


def format_warning(fmt: str) -> str | None:
    if fmt in PORTABLE_FORMATS:
        return None
    if fmt == "abc":
        return "format .abc : lu par Houdini, pas par les outils FLUX (usd-core sans plugin Alembic)"
    if fmt in HOUDINI_READS:
        return f"format .{fmt} : lu par Houdini seulement (Maya USD et usd-core ne le lisent pas)"
    return f"format .{fmt} : lecture USD non garantie dans les logiciels"


def warnings(recipe: dict, active: dict[str, bool] | None = None) -> list[str]:
    """Situations to show in the yellow panel. Nothing is ever unselected."""
    files = recipe.get("files") or []
    by_id = {f["id"]: f for f in files}
    state = active_map(recipe, active)
    grey = greyed(recipe, active)
    out: list[str] = []

    rigs_by_anim: dict[str, list[str]] = {}
    for f in files:
        if f["kind"] == "animation":
            if not f["targets"]:
                out.append(f"ATTENTION : l'animation {f['label']} ne cible aucun rig : elle ne sera jamais appliquee.")
            elif state.get(f["id"]) and f["id"] not in grey:
                for rig in f["targets"]:
                    if state.get(rig):
                        rigs_by_anim.setdefault(rig, []).append(f["label"])
        elif f["kind"] == "shader" and not f["targets"]:
            out.append(f"ATTENTION : le shader {f['label']} ne cible aucune geometrie.")
    for rig, anims in rigs_by_anim.items():
        if len(anims) > 1:
            out.append(f"ATTENTION : plusieurs animations ciblent le meme rig "
                       f"({by_id[rig]['label']}) : {', '.join(anims)}. La plus forte l'emporte.")

    loose = [f["label"] for f in files if f["kind"] == "shader" and state.get(f["id"])
             and f["id"] not in grey and f["targets"] and not claims(f, files)]
    if len(loose) > 1:
        out.append(f"ATTENTION : plusieurs lookdevs actifs ciblent toutes les geos ({', '.join(loose)}) : "
                   "choisir leurs Cibles dans l'assembleur USD pour savoir lequel va sur quelle geo.")

    active_rigs = [f["label"] for f in files if f["kind"] == "rig" and state.get(f["id"])]
    if len(active_rigs) > 1:
        out.append(f"ATTENTION : plusieurs rigs actifs ({', '.join(active_rigs)}) : "
                   "leurs squelettes peuvent se superposer.")

    proxied: dict[str, list[str]] = {}
    for f in files:
        if state.get(f["id"]):
            for tid in f["proxy_of"]:
                proxied.setdefault(tid, []).append(f["label"])
    for tid, proxies in proxied.items():
        if len(proxies) > 1:
            out.append(f"ATTENTION : plusieurs proxies actifs pour {by_id[tid]['label']} : {', '.join(proxies)}.")

    chosen: dict[str, set[str]] = {}
    for f in files:
        if f.get("choice") and state.get(f["id"]):
            chosen.setdefault(f.get("block", ""), set()).add(f["choice"])
    for block, names in chosen.items():
        if len(names) > 1:
            out.append(f"ATTENTION : plusieurs variantes actives dans le block {block} "
                       f"({', '.join(sorted(names))}) : une seule est appliquee.")

    for f in files:
        if f.get("arc") == "sublayer" and f["kind"] == "animation":
            out.append(f"{f['label']} : animation en sublayer, jamais liee a un rig.")
        if f["kind"] in ("shader", "animation") and f["targets"] and f["id"] in grey and state.get(f["id"]):
            out.append(f"{f['label']} est grise : aucune de ses cibles n'est active.")
        msg = format_warning(f["format"]) if state.get(f["id"]) else None
        if msg and f["kind"] == "shader" and f["format"] in _IMAGE_FORMATS:
            # component_auto makes a simple preview material from it (2026-09-26).
            msg = ("texture seule dans look : FLUX en fait un materiau simple (UsdPreviewSurface). "
                   "Pour le vrai shader, publie le look (shading en USD) et lie-le ici")
        if msg:
            out.append(f"{f['label']} : {msg}.")
    return out
