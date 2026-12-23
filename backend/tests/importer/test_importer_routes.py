# ADR 0097: the Houdini importer routes of routers/dcc.py take the entity as query params
# (type/name or [ep/]seq/shot + step/task/variant) and a version ('last' | vNNN). The route
# functions are called directly so the test does not need the whole app.

from __future__ import annotations

import asyncio
from unittest import mock

from features.importer import api as ir
from routers import dcc
from tests.importer.test_importer_resolve_layout import _BASE, _ENTITY, _ProjectCase


class _RouteCase(_ProjectCase):
    def setUp(self):
        super().setUp()
        for target, kw in (("core.paths.get_project_path", {"side_effect": lambda n: self.tmp / n}),
                           ("flux_actions.switch.portable_paths_enabled", {"return_value": False}),
                           # Never the Houdini open on this machine.
                           ("dcc.houdini.houdini_import.use_workspace", {"return_value": {"ok": True}})):
            p = mock.patch(target, **kw)
            p.start()
            self.addCleanup(p.stop)



class ImporterRoutes(_RouteCase):
    def _q(self, **extra):
        return dcc.ImporterEntityQuery(project="proj", **_ENTITY, **extra)

    def test_resolve_versions_variants(self):
        dest = self._publish(2, ext=".abc")
        res = asyncio.run(dcc.houdini_importer_resolve(self._q(), version="v001"))
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["path"], str(dest / "v001" / f"{_BASE}_v001.abc"))
        self.assertFalse(res["has_skel"])
        last = asyncio.run(dcc.houdini_importer_resolve(self._q(), version="last"))
        self.assertTrue(last["ok"], last)
        self.assertEqual(asyncio.run(dcc.houdini_importer_versions(self._q()))["versions"],
                         ["last", "v002", "v001"])
        (dest.parent / "damaged").mkdir()
        ir._CACHE.clear()
        self.assertEqual(asyncio.run(dcc.houdini_importer_variants(self._q()))["variants"],
                         ["main", "damaged"])

    def test_unknown_project_is_404(self):
        with self.assertRaises(dcc.HTTPException) as ctx:
            asyncio.run(dcc.houdini_importer_versions(dcc.ImporterEntityQuery(project="nope", **_ENTITY)))
        self.assertEqual(ctx.exception.status_code, 404)

    def test_path_to_tokens(self):
        res = asyncio.run(dcc.houdini_importer_path_to_tokens(
            "proj", "assets/char/cecile/rig/rigging/main/v003/x.abc"))
        self.assertEqual(res, {"type": "char", "name": "cecile", "ep": "", "seq": "", "shot": "",
                               "step": "rig", "task": "rigging", "variant": "main", "version": "v003"})

    def test_create_node_passes_entity_and_resolved_file(self):
        dest = self._publish(1, ext=".abc")
        req = dcc.HoudiniFluxImporterCreateRequest(project="proj", **_ENTITY, version="v001")
        with mock.patch("dcc.houdini.houdini_import.create_flux_importer_node",
                        return_value={"ok": True, "node_path": "/obj/x"}) as create:
            self.assertTrue(asyncio.run(dcc.houdini_importer_create_node(req))["ok"])
        project, entity, version, resolved = create.call_args.args
        self.assertEqual((project, version), ("proj", "v001"))
        self.assertEqual(entity, {**{k: "" for k in ir.ENTITY_KEYS}, **_ENTITY})
        self.assertEqual(resolved, str(dest / "v001" / f"{_BASE}_v001.abc"))


class ExporterRoutes(_RouteCase):
    """FLUX Export HDA: the backend builds the publish base from the entity (ADR 0097)."""

    def test_filename_asset_and_shot(self):
        from tests.importer.test_importer_resolve_layout import _SHOT, _SHOT_BASE

        q = dcc.HoudiniExporterEntity(project="proj", **_ENTITY)
        self.assertEqual(asyncio.run(dcc.houdini_exporter_filename(q)), {"ok": True, "base": _BASE})
        q = dcc.HoudiniExporterEntity(project="proj", **_SHOT)
        self.assertEqual(asyncio.run(dcc.houdini_exporter_filename(q))["base"], _SHOT_BASE)

    def test_filename_refuses_missing_or_invalid_slot(self):
        res = asyncio.run(dcc.houdini_exporter_filename(
            dcc.HoudiniExporterEntity(project="proj", type="char", name="cecile", step="rig")))
        self.assertEqual(res, {"ok": False, "error": "Choisis task"})
        res = asyncio.run(dcc.houdini_exporter_filename(
            dcc.HoudiniExporterEntity(project="proj", **{**_ENTITY, "name": "old_tree"})))
        self.assertFalse(res["ok"])
        self.assertTrue(res["error"].startswith("name : "), res)

    def test_export_publishes_the_built_base(self):
        req = dcc.HoudiniExporterRequest(project="proj", **_ENTITY, format="abc", source_path="/obj/x")
        with mock.patch.object(dcc, "houdini_publish", mock.AsyncMock(return_value={"ok": True})) as pub:
            self.assertTrue(asyncio.run(dcc.houdini_exporter_export(req))["ok"])
        sent = pub.call_args.args[0]
        self.assertEqual((sent.filename, sent.extension), (_BASE, ".abc"))
