"""Work scenes of the softwares behind a bridge: what each one is asked, and an error it answers is never lost."""

from __future__ import annotations

import unittest
from typing import Any
from unittest import mock

import core  # noqa: F401 - bricks on sys.path
from flux_work import SOFTWARE_EXTS, SceneSetup, SessionError, WorkRef

from dcc import bridge_sessions
from dcc.bridge_sessions import BridgeSession, NukeSession, PhotoshopSession, ZBrushSession, bridge_session

REF = WorkRef(project="PROJ", task="texture", type="char", name="utah")


class FakeBridge:
    """A bridge that remembers its actions; *error* makes every action fail."""

    def __init__(self, error: str = "") -> None:
        self.error = error
        self.sent: list[dict[str, Any]] = []

    def ping(self) -> dict[str, Any]:
        return {"ok": True, "version": "11.0"}

    def verb(self, payload: dict[str, Any], timeout: float = 600.0) -> dict[str, Any]:
        self.sent.append(payload)
        return {"ok": not self.error, "error": self.error, "path": "D:/perso/utah.spp"}


class BridgeSessions(unittest.TestCase):
    def test_a_bridge_saves_and_opens_the_version(self) -> None:
        bridge = FakeBridge()
        session = BridgeSession(bridge, ".spp")

        session.save_as("P:/w001.spp", REF, "w001")
        session.open("P:/w001.spp")

        self.assertEqual(
            bridge.sent,
            [
                {"action": "save_as", "path": "P:/w001.spp"},
                {"action": "open", "path": "P:/w001.spp", "discard": True},
            ],
        )

    def test_the_state_says_when_the_software_cannot_tell_about_unsaved_work(self) -> None:
        replacing = BridgeSession(FakeBridge(), ".spp").state()
        adding = BridgeSession(FakeBridge(), ".sbs", replaces_project=False).state()

        self.assertEqual((replacing.path, replacing.modified), ("D:/perso/utah.spp", None))
        self.assertIs(adding.modified, False)

    def test_an_error_of_the_software_is_raised(self) -> None:
        with self.assertRaisesRegex(SessionError, "no project"):
            BridgeSession(FakeBridge("no project"), ".spp").save_as("P:/w001.spp", REF, "w001")

    def test_zbrush_is_freed_even_after_a_failed_save(self) -> None:
        with mock.patch.object(bridge_sessions, "zbrush_client") as client:
            with self.assertRaises(SessionError):
                ZBrushSession(FakeBridge("refused"), ".zpr").save_as("P:/w001.zpr", REF, "w001")
        client.release.assert_called_once()

    def test_nuke_tells_its_open_script(self) -> None:
        client = mock.Mock()
        script = {"path": "P:/w001.nk", "ext": ".nk", "software_version": "15.1", "modified": True}
        client.run.return_value = {"ok": True, "result": script}

        state = NukeSession(client).state()

        self.assertEqual((state.path, state.modified), ("P:/w001.nk", True))

    def test_photoshop_saves_a_copy_of_its_document(self) -> None:
        with mock.patch.object(bridge_sessions, "save_active_document", return_value={"ok": True}) as save:
            PhotoshopSession().save_as("P:/w001.psd", REF, "w001")
        save.assert_called_once_with("P:/w001.psd", ".psd", None)

    def test_every_software_with_a_bridge_has_a_session_of_its_scene_type(self) -> None:
        for software in set(SOFTWARE_EXTS) - {"maya", "houdini", "blender", "nuke", "photoshop"}:
            session = bridge_session(software)
            assert isinstance(session, BridgeSession)
            self.assertEqual(session.ext, SOFTWARE_EXTS[software][0], software)
        with self.assertRaises(SessionError):
            bridge_session("blender")

    def test_an_empty_project_is_made_in_the_software(self) -> None:
        with self.assertRaises(SessionError):
            BridgeSession(FakeBridge(), ".spp").new(SceneSetup(fps=24))


if __name__ == "__main__":
    unittest.main()
