"""A temporary FLUX project where a test publishes small USD files, exported as Maya or Houdini would."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from core import repository_factory
from core.constants import JSON_PROJECT
from core.project_setup import setup_dir
from core.publish_store.publish_layout import publish_into_layout
from core.tokens_store import save_tokens
from features.usd.department_file import prepare_department
from flux_naming import layout
from flux_naming.naming import build_filename, get_base_name
from flux_naming.tokens import build_default_tokens, default_task

STEPS = {"model": "geo", "rig": "rig", "look": "shading"}

_IDENTITY = "((1,0,0,0), (0,1,0,0), (0,0,1,0), (0,0,0,1))"


def export(content, kind="Xform", unit=1.0, fps=25):
    return (
        f'#usda 1.0\n(\ndefaultPrim = "hero"\nmetersPerUnit = {unit}\nupAxis = "Y"\n'
        f'framesPerSecond = {fps}\ntimeCodesPerSecond = {fps}\n)\ndef {kind} "hero" {{\n{content}\n}}\n'
    )


def model(points=3, **header):
    """The body of the hero, with as many *points* as asked: the rig must then have as many weights."""
    corners = ", ".join(f"({index}, {index % 2}, 0)" for index in range(points))
    return export(
        f'def Mesh "body" {{\nint[] faceVertexCounts = [{points}]\nint[] faceVertexIndices = {list(range(points))}\n'
        f"point3f[] points = [{corners}]\n}}",
        **header,
    )


def rig(points=3, **header):
    primvar = '(\ninterpolation = "vertex"\nelementSize = 1\n)'
    return export(
        f'def Skeleton "skel" {{\nuniform token[] joints = ["root"]\n'
        f"uniform matrix4d[] bindTransforms = [{_IDENTITY}]\nuniform matrix4d[] restTransforms = [{_IDENTITY}]\n}}\n"
        f'def Mesh "body" (\nprepend apiSchemas = ["SkelBindingAPI"]\n) {{\nrel skel:skeleton = </hero/skel>\n'
        f"int[] primvars:skel:jointIndices = {[0] * points} {primvar}\n"
        f"float[] primvars:skel:jointWeights = {[1] * points} {primvar}\n}}",
        "SkelRoot",
        **header,
    )


def look(**header):
    return export(
        'def Scope "mtl" {\ndef Material "skin" {\n'
        "token outputs:surface.connect = </hero/mtl/skin/preview.outputs:surface>\n"
        'def Shader "preview" {\nuniform token info:id = "UsdPreviewSurface"\ntoken outputs:surface\n}\n}\n}\n'
        'def Mesh "body" (\nprepend apiSchemas = ["MaterialBindingAPI"]\n) {\n'
        "rel material:binding = </hero/mtl/skin>\n}",
        **header,
    )


class UsdProjectTestCase(unittest.TestCase):
    """The project `demo` at 25 frames per second, 1 m per unit, with the character `hero`."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.project = self.root / "demo"

        # Always the JSON files, whatever the config of this machine says.
        repository = repository_factory.JsonFileRepository(repository_factory._locate)
        patch = mock.patch.object(repository_factory, "_repository", repository)
        patch.start()
        self.addCleanup(patch.stop)

        setup_dir(self.project).mkdir(parents=True)
        config = {"fps": 25, "usd": {"meters_per_unit": 1.0, "up_axis": "Y"}}
        (setup_dir(self.project) / JSON_PROJECT).write_text(json.dumps(config), encoding="utf-8")
        self.tokens = build_default_tokens()
        self.tokens["name"]["hero"] = "char"
        self.assertTrue(save_tokens(self.project, self.tokens))

    def prepare(self, department, text):
        """The cleaned file of an export, and its problems."""
        source = self.root / "export.usda"
        source.write_text(text, encoding="utf-8")
        result = self.root / f"{department}.usd"
        return result, prepare_department(self.project, department, "hero", source, result)

    def publish(self, department, text):
        """Prepare *text* and give it to the publish store; answers the live file."""
        step = STEPS[department]
        slots = {"project": "demo", "type": "char", "name": "hero", "step": step, "variant": "main"}
        slots["task"] = default_task(self.tokens, step)
        result, _findings = self.prepare(department, text)
        base = get_base_name(build_filename(slots))
        return publish_into_layout(result, layout.variant_dir(self.project, slots), base)[0]
