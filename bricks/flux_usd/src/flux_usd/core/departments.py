"""What each department keeps in its USD file.

A native export holds the whole selection: the look has the meshes, the rig has the materials. Every department file is
stacked with the others on the same prim paths, so anything too much would hide the work of another department.

A prim whose type is in `keeps` stays whole. Any other prim only stays as an `over`, when it carries a property of
`writes` (always) or of `writes_animated` (when it has time samples). The rest is removed.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum, auto
from types import MappingProxyType

GROUPS = frozenset({"", "Xform", "Scope"})
GEOMETRY = frozenset(
    {
        "BasisCurves",
        "Capsule",
        "Cone",
        "Cube",
        "Cylinder",
        "Mesh",
        "NurbsCurves",
        "NurbsPatch",
        "Plane",
        "PointInstancer",
        "Points",
        "Sphere",
        "TetMesh",
    }
)
CURVES = frozenset({"BasisCurves", "NurbsCurves"})
MATERIALS = frozenset({"Material", "NodeGraph", "Shader"})
VOLUMES = frozenset({"Field3DAsset", "OpenVDBAsset", "Volume"})

# The variant set of the levels of detail: only meshes have some, never the hair.
LOD_SET = "lod"
# customData of the root prim: {"retiredVariants": {"model": ["damaged"]}}
RETIRED_VARIANTS = "retiredVariants"

_MOVING_POINTS = (
    "accelerations",
    "extent",
    "normals",
    "points",
    "primvars:normals",
    "velocities",
    "visibility",
    "widths",
)


class Check(Enum):
    """A check that only makes sense for some departments. The other checks run on every file."""

    HIDDEN_PRIMS = auto()
    CURVES = auto()
    MATERIALS = auto()
    SKIN = auto()
    ANIMATION = auto()
    FRAME_RANGE = auto()
    SINGLE_CAMERA = auto()


@dataclass(frozen=True)
class Department:
    """The rules of one department. A property family is a name and everything under it (`skel` = `skel:joints`...)."""

    name: str
    root_types: tuple[str, ...]
    """Types the root prim may have, the first is given to any other. Empty: the file only writes on an asset, whose
    other departments give the type; a typed root here would hide the SkelRoot."""
    kind: str
    """Kind of the root prim, empty when the file lands on an asset that already has one."""
    keeps: frozenset[str]
    drops: tuple[str, ...] = ()
    """Property families removed everywhere, kept prims included."""
    writes: tuple[str, ...] = ()
    writes_animated: tuple[str, ...] = ()
    keeps_parent_transforms: bool = False
    """Keep the transform of the groups above a kept prim: nobody else would place it."""
    is_static: bool = False
    is_signed: bool = False
    """Other departments are made on this file: it carries what they need to know that it changed."""
    needs: frozenset[str] = frozenset()
    """The file is empty for this department without a prim of one of these types."""
    checks: tuple[Check, ...] = ()


_MODEL = Department(
    name="model",
    root_types=("Xform",),
    kind="component",
    keeps=GROUPS | GEOMETRY | {"GeomSubset"},
    drops=("material:binding", "skel", "primvars:skel"),
    keeps_parent_transforms=True,
    is_static=True,
    is_signed=True,
    needs=GEOMETRY,
    checks=(Check.HIDDEN_PRIMS,),
)

_LOOK = Department(
    name="look",
    root_types=("",),
    kind="component",
    keeps=MATERIALS,
    writes=("material:binding", "collection"),
    needs=frozenset({"Material"}),
    checks=(Check.MATERIALS,),
)

# Blendshapes are not carried from Maya to Houdini yet: a part that uses them is published as a point cache.
_RIG = Department(
    name="rig",
    root_types=("SkelRoot",),
    kind="component",
    keeps=frozenset({"Skeleton"}),
    drops=("skel:animationSource", "skel:blendShapes", "skel:blendShapeTargets"),
    writes=("skel", "primvars:skel"),
    keeps_parent_transforms=True,
    is_static=True,
    is_signed=True,
    needs=frozenset({"Skeleton"}),
    checks=(Check.SKIN,),
)

# The skin exported with the hair is the one of the model. The curves may follow the skeleton: that is used in the shots
# without a groom cache.
_GROOM = Department(
    name="groom",
    root_types=("",),
    kind="component",
    keeps=CURVES,
    drops=("material:binding", "skel:animationSource", "skel:blendShapes", "skel:blendShapeTargets"),
    keeps_parent_transforms=True,
    is_static=True,
    needs=CURVES,
    checks=(Check.HIDDEN_PRIMS, Check.CURVES),
)

# Every transform stays, still ones included: a door left open for the whole shot has no time sample.
_ANIM = Department(
    name="anim",
    root_types=("",),
    kind="",
    keeps=frozenset({"SkelAnimation"}),
    writes=("skel:animationSource", "xformOp", "xformOpOrder"),
    writes_animated=_MOVING_POINTS,
    checks=(Check.ANIMATION, Check.FRAME_RANGE),
)

# No transform: the simulation wins over the animation, and a still one in the export would stop the character.
_CFX = Department(
    name="cfx",
    root_types=("",),
    kind="",
    keeps=frozenset(),
    writes_animated=_MOVING_POINTS,
    checks=(Check.ANIMATION, Check.FRAME_RANGE),
)

# An effect is not an asset: it brings its own geometry and its own materials to the shot.
_FX = Department(
    name="fx",
    root_types=("Xform",),
    kind="component",
    keeps=GROUPS | GEOMETRY | VOLUMES | MATERIALS | {"GeomSubset"},
    drops=("skel", "primvars:skel"),
    needs=GEOMETRY | {"Volume"},
    checks=(Check.MATERIALS, Check.FRAME_RANGE),
)

_CAMERA = Department(
    name="camera",
    root_types=("Xform", "Camera"),
    kind="",
    keeps=frozenset({"Camera"}),
    keeps_parent_transforms=True,
    needs=frozenset({"Camera"}),
    checks=(Check.SINGLE_CAMERA, Check.FRAME_RANGE),
)

DEPARTMENTS: Mapping[str, Department] = MappingProxyType(
    {department.name: department for department in (_MODEL, _LOOK, _RIG, _GROOM, _ANIM, _CFX, _FX, _CAMERA)}
)


def belongs(property_name: str, families: tuple[str, ...]) -> bool:
    """True when the property is one of the *families* or sits under one."""
    return any(f"{property_name}:".startswith(f"{family}:") for family in families)
