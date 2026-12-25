"""The project `demo` with `hero`, `lamp`, the decor `street` and the shot 010/0020."""

from __future__ import annotations

import json
from pathlib import Path
from unittest import mock

from core import paths
from core.constants import JSON_PROJECT
from core.project_setup import setup_dir
from core.publish_store import live_pointer, publish_layout
from core.tokens_store import save_tokens
from features.production import api as production
from features.usd.asset_component import assemble_asset
from flux_naming import layout
from flux_naming.naming import build_filename, build_product_filename, get_base_name
from pxr import Sdf, Usd, UsdGeom

from tests.usd._project import UsdProjectTestCase, model

SHOT = ("010", "0020")
_HEADER = (
    '#usda 1.0\n(\ndefaultPrim = "{root}"\nmetersPerUnit = 1\nupAxis = "Y"\n'
    "framesPerSecond = 25\ntimeCodesPerSecond = 25\n{time})\n"
)


def layer(content, root, time=""):
    return _HEADER.format(root=root, time=time) + content + "\n"


def moved(path, x, specifier="over"):
    """The prim of *path* at *x*, in a department file of a shot or of a decor."""
    names = path.strip("/").split("/")
    text = f'double3 xformOp:translate = ({x}, 0, 0)\nuniform token[] xformOpOrder = ["xformOp:translate"]'
    for name in reversed(names):
        text = f'{specifier} "{name}" {{\n{text}\n}}'
    return layer(text, names[0], "startTimeCode = 1001\nendTimeCode = 1040\n")


def camera(focal):
    return layer(f'def Xform "cameras" {{\ndef Camera "main" {{\nfloat focalLength = {focal}\n}}\n}}', "cameras")


def x_of(prim):
    return prim.GetAttribute("xformOp:translate").Get()[0]


class ShotProjectTestCase(UsdProjectTestCase):
    def setUp(self):
        super().setUp()
        patch = mock.patch.object(paths, "get_projects_dir", lambda: self.root)
        patch.start()
        self.addCleanup(patch.stop)

        self.tokens["name"].update({"lamp": "props", "street": "set", "town": "set"})
        self.tokens["seq"]["010"] = None
        self.tokens["shot"]["010/0020"] = {}
        self.tokens["task_shot"]["anim"] = {"default": "blocking", "values": ["blocking", "polish"]}
        self.assertTrue(save_tokens(self.project, self.tokens))

    def add_steps(self, **places):
        """Make the shots read steps of the project's own, each one right under a department."""
        file = setup_dir(self.project) / JSON_PROJECT
        config = json.loads(file.read_text(encoding="utf-8"))
        config["usd"]["added_steps"] = places
        file.write_text(json.dumps(config), encoding="utf-8")

    def publish_asset(self, name, points=3):
        """Publish the model of *name* and assemble the asset, as the publish hook will."""
        if name == "hero":
            self.publish("model", model(points))
        else:
            slots = {"project": "demo", "type": self.tokens["name"][name], "name": name}
            slots.update(step="geo", task="modeling", variant="main")
            text = model(points).replace("hero", name)
            self.put(text, layout.variant_dir(self.project, slots), get_base_name(build_filename(slots)))
        self.assertTrue(assemble_asset(self.project, name).files)

    def publish_product(self, text, product, element="", **entity):
        """Publish a product of FLUX: the dressing of a decor, a department of a sequence or one element of it."""
        slots = {"project": "demo", **entity}
        base = get_base_name(build_product_filename(slots, product))
        return self.put(text, layout.product_dir(self.project, slots, product), base, f"_{element}.usda" if element else ".usda")

    def publish_shot(self, text, step, task, element="", variant="main"):
        """Publish the file of a department of the shot, or of one element of it."""
        slots = {"project": "demo", "ep": None, "seq": SHOT[0], "shot": SHOT[1], "is_shot": True}
        slots.update(step=step, task=task, variant=variant)
        folder = layout.variant_dir(self.project, slots)
        return self.put(text, folder, get_base_name(build_filename(slots)), f"_{element}.usd" if element else ".usd")

    def put(self, text, folder, base, ext=".usd"):
        """Give *text* to the publish store; answers its live file."""
        source = self.root / f"export{Path(ext).suffix or ext}"
        self.write(text, source)
        version_file, version = live_pointer.write_version(source, folder, base, ext, self._next_version(folder))
        live = live_pointer.write_live(folder, base, ext, version_file, version, live_pointer.MODE_LAYER)
        return live or version_file

    def _next_version(self, folder):
        """One line of versions per task, whatever the elements in each."""
        return max((number for number, _folder in publish_layout.version_dirs(folder)), default=0) + 1

    def write(self, text, file):
        source = Sdf.Layer.CreateAnonymous(file.suffix)
        self.assertTrue(source.ImportFromString(text))
        self.assertTrue(source.Export(str(file)))

    def set_planning(self, sequence_assets=(), shot_assets=(), **shot):
        """The breakdown. Assets: `type/name` or `(type/name, count)`."""
        planning = {
            "sequences": [{"id": "seq1", "name": SHOT[0], "assets": _links(sequence_assets)}],
            "shots": [
                {
                    "id": "shot1",
                    "seq_id": "seq1",
                    "name": SHOT[1],
                    "frame_start": 1001,
                    "frame_end": 1050,
                    **shot,
                    "assets": _links(shot_assets),
                }
            ],
            "assets": [],
        }
        self.assertTrue(production.save_production(self.project.name, planning))

    def codes(self, report):
        return [(finding.level.value, finding.code) for finding in report.findings]

    def open(self, file: Path):
        """The stage of *file* as another program sees it: the layers kept in memory are read again."""
        # The opened file first: a layer it no longer uses goes, before a broken one is read again.
        opened = Sdf.Layer.Find(str(file))
        if opened:
            opened.Reload(force=True)
        for loaded in Sdf.Layer.GetLoadedLayers():
            # A layer goes when the one that used it has been read again.
            if loaded and not loaded.anonymous:
                loaded.Reload(force=True)
        stage = Usd.Stage.Open(str(file))
        self.addCleanup(lambda: stage)
        self.assertEqual(stage.GetCompositionErrors(), [])
        return stage


def _links(assets):
    links = []
    for asset in assets:
        ref, count = (asset, 1) if isinstance(asset, str) else asset
        links.append({"id": "", "ref": ref, "count": count})
    return links


def point_count(asset):
    """The points of the body of *asset*, shared with other copies or not."""
    root = asset.GetPrototype() if asset.IsInstance() else asset
    return len(UsdGeom.Mesh(root.GetChild("body")).GetPointsAttr().Get())
