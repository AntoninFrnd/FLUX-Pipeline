# Resolve layered-USD publishes off a real-shaped ADR 0097 layout. Exercises
# FluxResolver.list_layer_versions + resolve_root (latest vs locked, missing
# version -> ResolveError) and the suggestion lists.

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from core import tokens_store as tok
from core.publish_store import last_pointer as lp
from features.usd_assembler.resolve.base import ResolveError
from features.usd_assembler.resolve.flux_resolver import FluxResolver
from flux_naming import layout
from flux_naming import tokens as naming_tokens

_NAME = "utah"
_STEP = "geo"
_BASE = "proj_char_utah_geo_modeling_main"


def _touch(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#usda 1.0\n", encoding="utf-8")


def _new_project(root: Path, names: dict | None = None) -> Path:
    project = root / "proj"
    project.mkdir(parents=True, exist_ok=True)
    tokens = naming_tokens.build_default_tokens()
    tokens["name"].update(names or {_NAME: "char"})
    tok.save_tokens(project, tokens)
    return project


def _vdir(project: Path, task: str = "modeling", variant: str = "main", step: str = _STEP) -> Path:
    return layout.asset_root(project, "char", _NAME) / step / task / variant


def _layered(vdir: Path, base: str, ver: str, kinds=("model",)) -> Path:
    for kind in kinds:
        _touch(vdir / ver / f"{base}_{kind}.usd")
    _touch(vdir / ver / f"{base}.usd")
    return vdir / ver


class ResolveLayers(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.project = _new_project(Path(self._tmp.name))
        vdir = _vdir(self.project)
        _layered(vdir, _BASE, "v001", ("model", "skel"))
        _layered(vdir, _BASE, "v002", ("model",))
        self.resolver = FluxResolver(self.project)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_list_layer_versions(self) -> None:
        versions = self.resolver.list_layer_versions(_NAME, _STEP)
        self.assertEqual(set(versions), {"last", "v001", "v002"})
        self.assertEqual(versions["v001"]["base"], _BASE)
        self.assertEqual(versions["v001"]["layers"], ["model", "skel"])
        # no pointer: last = highest version
        self.assertEqual(versions["last"]["layers"], ["model"])

    def test_list_empty_when_nothing_published(self) -> None:
        tokens = tok.load_tokens(self.project)
        tokens["name"]["ghost"] = "char"
        tok.save_tokens(self.project, tokens)
        self.assertEqual(FluxResolver(self.project).list_layer_versions("ghost", _STEP), {})

    def test_missing_version_raises(self) -> None:
        with self.assertRaises(ResolveError):
            self.resolver.resolve_root(_NAME, _STEP, "v099")

    def test_unknown_asset_raises(self) -> None:
        with self.assertRaises(ResolveError):
            self.resolver.resolve_root("nope", _STEP, "latest")

    def test_resolve_root_layered_and_flat(self) -> None:
        root = self.resolver.resolve_root(_NAME, _STEP, "v001")
        self.assertEqual(root.path.name, f"{_BASE}.usd")
        flat_base = "proj_char_utah_rig_rigging_main"
        _touch(_vdir(self.project, "rigging", step="rig") / "v003" / f"{flat_base}_v003.usda")
        flat = FluxResolver(self.project).resolve_root(_NAME, "rig", "latest")
        self.assertEqual(flat.path.name, f"{flat_base}_v003.usda")
        self.assertEqual(flat.version, "v003")


class SuggestAndNarrow(unittest.TestCase):
    """Two tasks and two variants under geo, one under rig, a usd/ product folder."""

    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.project = _new_project(Path(self._tmp.name))
        _layered(_vdir(self.project), _BASE, "v001")
        _layered(_vdir(self.project, "sculpt", "crete"), "proj_char_utah_geo_sculpt_crete", "v001")
        _layered(_vdir(self.project, "sculpt", "main"), "proj_char_utah_geo_sculpt_main", "v001")
        _layered(_vdir(self.project, "rigging", step="rig"), "proj_char_utah_rig_rigging_main", "v001")
        (layout.asset_usd_dir(self.project, "char", _NAME) / "component").mkdir(parents=True)
        self.resolver = FluxResolver(self.project)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_list_steps(self) -> None:
        self.assertEqual(self.resolver.list_steps(_NAME), ["geo", "rig"])
        self.assertEqual(self.resolver.list_steps("nope"), [])

    def test_list_tasks(self) -> None:
        self.assertEqual(self.resolver.list_tasks(_NAME, "geo"), ["modeling", "sculpt"])
        self.assertEqual(self.resolver.list_tasks(_NAME), ["modeling", "rigging", "sculpt"])

    def test_list_variants(self) -> None:
        self.assertEqual(self.resolver.list_variants(_NAME, "geo", "sculpt"), ["crete", "main"])
        self.assertEqual(self.resolver.list_variants(_NAME, "geo", "modeling"), ["main"])

    def test_list_publish_bases(self) -> None:
        bases = self.resolver.list_publish_bases(_NAME, "geo")
        self.assertEqual([(b["task"], b["variant"]) for b in bases],
                         [("modeling", "main"), ("sculpt", "crete"), ("sculpt", "main")])

    def test_resolve_narrows_to_variant(self) -> None:
        r = self.resolver.resolve_root(_NAME, "geo", "latest", task="sculpt", variant="crete")
        self.assertEqual(r.path.parts[-4:-2], ("sculpt", "crete"))

    def test_resolve_wrong_variant_raises(self) -> None:
        with self.assertRaises(ResolveError):
            self.resolver.resolve_root(_NAME, "geo", "latest", task="sculpt", variant="ghost")


class ResolveLayersPointer(unittest.TestCase):
    """last/<base>_last.usd pointer layer (ADR 0017 in last/): latest follows it."""

    def test_latest_follows_pointer_and_freezes_its_version(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            project = _new_project(Path(tmp))
            vdir = _vdir(project)
            for ver in ("v001", "v002", "v003"):
                _layered(vdir, _BASE, ver)
            v2 = vdir / "v002"
            lp.write_last(vdir, _BASE, ".usd", v2, 2, lp.MODE_LAYER,
                          layer_target=f"v002/{_BASE}.usd")
            resolver = FluxResolver(project)
            resolved = resolver.resolve_root(_NAME, _STEP, "latest")
            self.assertEqual(resolved.path, v2 / f"{_BASE}.usd")
            self.assertEqual(resolved.version, "v002")


class FreezeLabel(unittest.TestCase):
    """A frozen "latest" must name a version that exists (never the next one)."""

    def test_freeze(self) -> None:
        freeze = FluxResolver._freeze_label
        self.assertEqual(freeze("last", {"last": {"version": "v002"}, "v002": {}}), "v002")
        self.assertEqual(freeze("last", {"v001": {}, "v003": {}}), "v003")
        self.assertEqual(freeze("v002", {"v002": {}}), "v002")


if __name__ == "__main__":
    unittest.main()
