"""Naming and token constants of the FLUX file convention (pure, stdlib only, ADR 0097)."""

from __future__ import annotations

# Filename slots, in order. Asset: {project}_{type}_{name}_{step}_{task}_{variant}_{version}.
# Shot: {project}[_ep{ep}]_sq{seq}_sh{shot}_{step}_{task}_{variant}_{version} (episode optional).
ASSET_TOKEN_KEYS: tuple[str, ...] = ("type", "name", "step", "task", "variant", "version")
SHOT_TOKEN_KEYS: tuple[str, ...] = ("ep", "seq", "shot", "step", "task", "variant", "version")

# Name of the folder next to the vNNN/ folders that holds the active version (a USD pointer layer, a copy
# under the size threshold, a .link file above it).
LIVE_LABEL: str = "live"

# Version number padding (v003).
DEFAULT_PADDING: int = 3

# Folder / slot padding of episodes, sequences and shots (shots/010/010/0020, ep010_sq010_sh0020).
EP_PADDING: int = 3
SEQ_PADDING: int = 3
SHOT_PADDING: int = 4

# Filename prefixes of the shot slots (folders carry the bare numbers).
EP_PREFIX: str = "ep"
SEQ_PREFIX: str = "sq"
SHOT_PREFIX: str = "sh"

# Default variant of every publish; the slot exists in every file name so variants can be added later.
DEFAULT_VARIANT: str = "main"

# Top folders of a project and of an asset.
ASSETS_DIR: str = "assets"
SHOTS_DIR: str = "shots"
USD_DIR: str = "usd"
# Free space of each artist at the root of a project: user/<ARTIST>. FLUX creates it and never writes in it.
ARTISTS_DIR: str = "user"
# Work scenes of an asset, shot or sequence: {entity}/work/<maya|houdini>/<step>.
# Reserved name: never a step, task or variant.
WORK_DIR: str = "work"
# Reference media of a Production step / task (images, playblasts: production/ref_media.py),
# at {entity}/{step}/ref or {entity}/{step}/{task}/ref. Reserved in the task and variant slots
# only: "ref" stays a valid asset step.
REF_DIR: str = "ref"
# Folder names a folder scan never reads as a step, task or variant.
RESERVED_DIRS: frozenset[str] = frozenset({USD_DIR, WORK_DIR, LIVE_LABEL})
# ... and the ones it never reads as a task or a variant.
RESERVED_TASK_DIRS: frozenset[str] = RESERVED_DIRS | {REF_DIR}

# Generated USD products, one folder each under {entity}/usd/ with their own vNNN/ + live/
# usd/{product}/{version}/{project}_{entity}_{product}_{version}.usda
PRODUCT_ASSEMBLY: str = "assembly"
PRODUCT_LAYOUT: str = "layout"
PRODUCT_STAGE: str = "stage"
PRODUCT_LIGHT: str = "light"
USD_PRODUCTS: tuple[str, ...] = (PRODUCT_ASSEMBLY, PRODUCT_LAYOUT, PRODUCT_STAGE, PRODUCT_LIGHT)

# The asset type of a decor: its USD is made of other assets.
DECOR_TYPE: str = "set"

# Default asset types (ex-CLASS).
DEFAULT_TYPES: tuple[str, ...] = ("char", "props", "env", DECOR_TYPE, "fxrig")

# Default steps (ex-TYPE) of an asset and of a shot, with the default task of each step:
# a task is always a real action name, never a placeholder.
DEFAULT_ASSET_TASKS: dict[str, str] = {
    "geo": "modeling",
    "anim": "animation",
    "shading": "lookdev",
    "groom": "grooming",
    "rig": "rigging",
    "cfx": "cfxrig",
    "ref": "reference",
}
DEFAULT_SHOT_TASKS: dict[str, str] = {
    "layout": "layout",
    "anim": "blocking",
    "fx": "fx",
    "cfx": "sim",
    "crowd": "crowd",
    "light": "lighting",
    "comp": "comp",
    "render": "render",
}
DEFAULT_ASSET_STEPS: tuple[str, ...] = tuple(DEFAULT_ASSET_TASKS)
DEFAULT_SHOT_STEPS: tuple[str, ...] = tuple(DEFAULT_SHOT_TASKS)
