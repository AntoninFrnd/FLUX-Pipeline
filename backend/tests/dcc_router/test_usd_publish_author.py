"""The four USD publish routes hand the author and the note of the request to the publish."""

from __future__ import annotations

import json
import re
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from fastapi import FastAPI
from fastapi.testclient import TestClient

from routers import dcc as dcc_router

GEO = "proj_char_david_geo_modeling_main"
LOOK = "proj_char_david_shading_lookdev_main"
PUBLISHED = {"ok": True, "version": "v001", "root": "r", "folder": "f", "materials": [], "bindings": 0, "warnings": []}


class UsdPublishAuthor(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.project = Path(folder.name)
        self._patch("core.paths.get_project_path", return_value=self.project)
        self._patch("routers.dcc.resolve.resolve_publish_path", return_value=self.project)
        self._patch("routers.dcc.maya_target", new=mock.AsyncMock(return_value=7999))
        self._patch("routers.dcc.maya_connection.send_command_direct", side_effect=_maya_writes_its_envelope)
        self._patch("routers.dcc.config.get_current_user", return_value="session_user")

        app = FastAPI()
        app.include_router(dcc_router.router, prefix="/dcc")
        self.client = TestClient(app)

    def test_houdini_light(self) -> None:
        self._check("houdini/export-usd", {"asset": "david", "filename": GEO},
                    "dcc.houdini.houdini_usd_light_export.run_light_export")

    def test_houdini_look(self) -> None:
        self._check("houdini/export-usd-look", {"filename": LOOK},
                    "dcc.houdini.houdini_usd_look_export.run_look_export")

    def test_maya_light(self) -> None:
        self._patch("features.usd.api.light_asset_from_dict")
        self._check("maya/export-usd", {"asset": "david", "filename": GEO}, "features.usd.api.publish_light_asset")

    def test_maya_look(self) -> None:
        self._check("maya/export-usd-look", {"filename": LOOK}, "features.usd.api.publish_look_asset")

    def _check(self, route: str, body: dict[str, Any], publish_function: str) -> None:
        publish = self._patch(publish_function, return_value=PUBLISHED)
        body = {"project_name": "proj", "description": "wet skin", **body}

        for sent, signed in (("adam", "adam"), (None, "session_user")):
            answer = self.client.post(f"/dcc/{route}", json={**body, "user": sent})

            self.assertEqual(answer.status_code, 200, answer.text)
            asked = publish.call_args.kwargs
            self.assertEqual((asked["user"], asked["description"]), (signed, "wet skin"))

    def _patch(self, target: str, **kwargs: Any) -> mock.Mock:
        patcher = mock.patch(target, **kwargs)
        self.addCleanup(patcher.stop)
        return patcher.start()


def _maya_writes_its_envelope(command: str, **_: object) -> str:
    """Stand in for Maya: the export worked, its answer is in the file named by the command."""
    result_path = re.findall(r"r'([^']+\.json)'", command)[0]
    Path(result_path).write_text(json.dumps({"ok": True, "asset": {"asset": "david"}, "usd": "look.usda"}), "utf-8")
    return "ok"


if __name__ == "__main__":
    unittest.main()
