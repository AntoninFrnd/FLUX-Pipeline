"""FLUX Work served module, run without Houdini: the scene finds its task, a lost FLUX never fakes a success."""

from __future__ import annotations

import io
import json
import sys
import types
import unittest
from unittest import mock
from urllib.error import URLError
from urllib.parse import parse_qs, urlsplit

from dcc.houdini.hda import flux_work_hda
from tests.houdini_autostart.test_importer_offline import _Node

SCENE = "C:/proj/shots/001/0010/work/houdini/fx/w002.hip"
WORK = {"project": "proj", "seq": "001", "shot": "0010", "task": "fx", "version": "w002"}
LOADED = {"loaded_" + key: value for key, value in WORK.items()}


class _WorkNode(_Node):
    def path(self) -> str:
        return "/obj/geo1/flux_work"


class WorkModule(unittest.TestCase):
    def setUp(self) -> None:
        self.ns: dict = {}
        exec(flux_work_hda.MODULE_FUNCTIONS, self.ns)
        self.addCleanup(self.ns["_ask_again"])          # a closed FLUX is remembered by the session
        self.ns["set_scene_vars"] = lambda node: None
        self.ns["flux_set_job"] = lambda path: None
        self.urls: list[str] = []
        hou = types.SimpleNamespace(
            node=lambda path: path,
            hipFile=types.SimpleNamespace(path=lambda: SCENE),
            isUIAvailable=lambda: False,
        )
        self.enterContext(mock.patch.dict(sys.modules, {"hou": hou}))

    def _answer(self, request, timeout: float) -> io.BytesIO:
        url = request if isinstance(request, str) else request.full_url
        self.urls.append(url)
        return io.BytesIO(json.dumps({"ok": True, "work": WORK}).encode())

    def test_opened_scene_finds_its_task(self) -> None:
        empty = dict.fromkeys([*WORK, *LOADED, "status_msg"], "")
        node = _WorkNode(**empty, read_only=1)

        with mock.patch("urllib.request.urlopen", self._answer):
            self.ns["bind"](node)

        self.assertEqual(parse_qs(urlsplit(self.urls[0]).query), {"path": [SCENE]})
        self.assertEqual({key: node.evalParm(key) for key in LOADED}, LOADED)
        self.assertEqual(node.evalParm("read_only"), 0)

    def test_release_without_flux_keeps_the_lock(self) -> None:
        node = _WorkNode(**LOADED, read_only=0, status_msg="")

        with mock.patch("urllib.request.urlopen", side_effect=URLError("refused")):
            released = self.ns["release"](node)

        self.assertFalse(released)
        self.assertEqual(node.evalParm("read_only"), 0)
        self.assertIn("FLUX injoignable", node.evalParm("status_msg"))


if __name__ == "__main__":
    unittest.main()
