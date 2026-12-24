"""Small assets for the tests of decors, shots and the importer: published, then assembled as FLUX does."""

from __future__ import annotations

from pathlib import Path

from core.publish_store.publish_layout import publish_into_layout
from core.tokens_store import load_tokens
from features.usd.asset_component import assemble_asset
from features.usd.component_file import asset_tokens, component_file
from flux_naming import layout
from flux_naming.naming import build_filename, get_base_name, project_token
from flux_naming.tokens import default_task, type_of_name

_IDENTITY = "((1,0,0,0), (0,1,0,0), (0,0,1,0), (0,0,0,1))"

TRIANGLE = ((0, 0, 0), (1, 0, 0), (1, 1, 0))


def _export(name: str, kind: str, content: str) -> str:
    return (
        f'#usda 1.0\n(\ndefaultPrim = "{name}"\nmetersPerUnit = 1\nupAxis = "Y"\n)\n'
        f'def {kind} "{name}" {{\n{content}\n}}\n'
    )


def model_text(name: str, points=TRIANGLE, variant_set: str = "") -> str:
    """One mesh, `geo/render/body`. *variant_set* adds a menu with the choices `a` and `b`."""
    corners = [tuple(limit(axis) for axis in zip(*points)) for limit in (min, max)]
    body = (
        f'def Scope "geo" {{\ndef Scope "render" {{\ndef Mesh "body" {{\nint[] faceVertexCounts = [{len(points)}]\n'
        f"int[] faceVertexIndices = {list(range(len(points)))}\npoint3f[] points = {list(points)}\nfloat3[] extent = {corners}\n}}\n}}\n}}"
    )
    text = _export(name, "Xform", body)
    if not variant_set:
        return text
    menu = f'variants = {{\nstring {variant_set} = "a"\n}}\nprepend variantSets = "{variant_set}"\n'
    choices = f'variantSet "{variant_set}" = {{\n"a" {{\n}}\n"b" {{\n}}\n}}\n'
    return text.replace(f'def Xform "{name}" {{\n', f'def Xform "{name}" (\n{menu}) {{\n{choices}')


def rig_text(name: str, points: int = 3) -> str:
    """The skeleton `skel/Skeleton` (Root, Root/Hip) and the weights of the mesh of `model_text`."""
    primvar = '(\ninterpolation = "vertex"\nelementSize = 1\n)'
    return _export(
        name,
        "SkelRoot",
        'def Scope "skel" {\ndef Skeleton "Skeleton" {\nuniform token[] joints = ["Root", "Root/Hip"]\n'
        f"uniform matrix4d[] bindTransforms = [{_IDENTITY}, {_IDENTITY}]\n"
        f"uniform matrix4d[] restTransforms = [{_IDENTITY}, {_IDENTITY}]\n}}\n}}\n"
        'def Scope "geo" {\ndef Scope "render" {\ndef Mesh "body" (\nprepend apiSchemas = ["SkelBindingAPI"]\n) {\n'
        f"rel skel:skeleton = </{name}/skel/Skeleton>\n"
        f"int[] primvars:skel:jointIndices = {[0] * points} {primvar}\n"
        f"float[] primvars:skel:jointWeights = {[1] * points} {primvar}\n}}\n}}\n}}",
    )


def publish_asset(project: Path, name: str, step: str, text: str) -> Path:
    """Publish *text* as the *step* of the asset *name*, assemble the asset, and answer the live file of the step."""
    tokens = load_tokens(project)
    slots = {
        "project": project_token(project),
        "type": type_of_name(tokens, name),
        "name": name,
        "step": step,
        "task": default_task(tokens, step),
        "variant": "main",
    }
    source = project.parent / "export.usda"
    source.write_text(text, encoding="utf-8")
    base = get_base_name(build_filename(slots))
    # The store copies the bytes: a text layer named .usd reads the same.
    live = publish_into_layout(source.replace(source.with_suffix(".usd")), layout.variant_dir(project, slots), base)[0]
    report = assemble_asset(project, name)
    if not report.files:
        raise AssertionError(f"{name} not assembled: {report.findings}")
    return live


def component_of(project: Path, name: str) -> Path:
    return component_file(project, asset_tokens(project, name))
