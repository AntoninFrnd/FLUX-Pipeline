# The `bricks` key of a project's pipe.yaml, seen from Flows: the catalogue, the validation, a run and `flux flows run`
# leave out the nodes of an inactive brick, in that project only. No key, no file = everything, as before.

from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

import flux_cli
import yaml
from brick_table import BRICK_NAMES, REQUIRED_BRICKS
from fastapi import FastAPI
from fastapi.testclient import TestClient
from flux_flows.core.model import parse_flow
from flux_flows.infrastructure import store
from flux_flows.services import check_net, engine, validate
from flux_flows.ui.router import router
from node_packs import plug_node_packs


def setUpModule() -> None:
    plug_node_packs()


def _flow(node_type: str, params: dict | None = None):
    return parse_flow({"flux_flow": 2, "name": "daily", "label": "Daily",
                       "nodes": {"ev": {"type": "event.manual"}, "n1": {"type": node_type, "params": params or {}}},
                       "links": [{"from": "ev.then", "to": "n1.exec"}]})


NOTIFY = _flow("flux.notify", {"text": "hello", "where": "toast"})   # a node of the brick activity


class ProjectBricks(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(prefix="flux_project_bricks_", ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        for project in ("DEMO", "OTHER"):
            (self.root / "DOSSIER_PROJETS" / project).mkdir(parents=True)
        patch = mock.patch("core.paths.get_flux_root", return_value=self.root)
        patch.start()
        self.addCleanup(patch.stop)

    def _without(self, *inactive: str) -> None:
        self._write(yaml.safe_dump({"bricks": [name for name in BRICK_NAMES if name not in inactive]}))

    def _write(self, text: str) -> None:
        (self.root / "DOSSIER_PROJETS" / "DEMO" / "pipe.yaml").write_text(text, encoding="utf-8")

    def _catalog(self, project: str | None) -> set[str]:
        app = FastAPI()
        app.include_router(router, prefix="/flows")
        answer = TestClient(app).get("/flows/catalog", params={"project": project} if project else {})
        self.assertEqual(answer.status_code, 200, answer.text)
        return {node["type"] for node in answer.json()["nodes"]}

    def _refusals(self, flow, project: str | None = "DEMO") -> list[str]:
        issues = validate.validate(flow, check_net.Env(project=project))
        return [issue.message_en for issue in issues if issue.code == "E_UNKNOWN_NODE"]

    def test_catalog_leaves_out_the_nodes_of_an_inactive_brick(self) -> None:
        everything = self._catalog(None)
        self.assertEqual(self._catalog("DEMO"), everything)
        self._without("activity", "render")
        self.assertEqual(everything - self._catalog("DEMO"),
                         {"flux.notify", "flux.ping", "flux.log_activity", "flux.team_reply", "dispatcher.render_shot"})
        self.assertEqual(self._catalog("OTHER"), everything)
        self.assertEqual(self._catalog(None), everything)

    def test_shipped_flows_that_cannot_run_here_are_not_listed(self) -> None:
        everything = self._shipped("DEMO")
        shipped = Path(store.__file__).parents[1] / "shipped"
        self.assertEqual(len(everything), len(list(shipped.glob("*.flow.yml"))))
        self._without("publisher")
        self.assertIn("publish_maya", everything - self._shipped("DEMO"))
        self.assertEqual(self._shipped("OTHER"), everything)

    def _shipped(self, project: str) -> set[str]:
        app = FastAPI()
        app.include_router(router, prefix="/flows")
        answer = TestClient(app).get("/flows", params={"project": project})
        self.assertEqual(answer.status_code, 200, answer.text)
        return {flow["name"] for flow in answer.json() if flow["scope"] == "shipped"}

    def test_a_dcc_node_needs_the_bricks_of_the_nodes_inside(self) -> None:
        self._without("publisher")
        gone = self._catalog(None) - self._catalog("DEMO")
        self.assertLessEqual({"dcc.may_publish", "dcc.may_publish_core", "dcc.hou_publish"}, gone)
        self.assertEqual({node_type for node_type in gone if not node_type.startswith("dcc.")}, {"flux.publish_file"})
        self.assertIn("`publisher`", self._refusals(_flow("dcc.may_publish"))[0])

    def test_without_flows_no_node_is_left(self) -> None:
        self._without("flows")
        self.assertFalse([t for t in self._catalog("DEMO") if t.startswith(("event.", "data.value", "logic."))])
        self.assertIn("`flows`", self._refusals(_flow("operator.null"))[0])

    def test_validation_names_the_brick(self) -> None:
        self.assertEqual(self._refusals(NOTIFY), [])
        self._without("activity")
        self.assertEqual(self._refusals(NOTIFY),
                         ["Node `flux.notify` needs the brick `activity`, inactive in the project DEMO (pipe.yaml)"])
        self.assertEqual(self._refusals(NOTIFY, "OTHER"), [])
        self.assertEqual(self._refusals(NOTIFY, None), [])

    def test_validation_looks_inside_the_subnets(self) -> None:
        self._without("activity")
        flow = parse_flow({"flux_flow": 2, "name": "daily", "label": "Daily", "nodes": {
            "ev": {"type": "event.manual"},
            "box": {"type": "subnet", "nodes": {"inside": {"type": "flux.notify"}}, "links": []}}})
        self.assertEqual(len(self._refusals(flow)), 1)

    def test_a_run_is_refused_before_its_first_node(self) -> None:
        self._without("activity")
        run = engine.Run(NOTIFY, scope="team", project="DEMO", user="LEA")
        self.assertIn("activity", run.issues[0]["message_fr"])
        self.assertEqual(engine.Run(NOTIFY, scope="team", project="OTHER", user="LEA").issues, [])

    def test_unusable_file_is_said_never_guessed(self) -> None:
        self._write("bricks: [flows]\n")
        self.assertIn("accounts", self._refusals(NOTIFY)[0])
        app = FastAPI()
        app.include_router(router, prefix="/flows")
        answer = TestClient(app).get("/flows/catalog", params={"project": "DEMO"})
        self.assertEqual(answer.status_code, 503)
        self.assertIn("accounts", answer.json()["detail"]["message"])

    def test_command_line_refuses_the_flow_in_that_project(self) -> None:
        self._without("activity")
        store.save_flow({"team": self.root / "config" / "extensions" / "flows"}, "team", NOTIFY, user="LEA")
        said, answer = io.StringIO(), io.StringIO()
        with mock.patch.object(flux_cli, "use_saved_artist"), redirect_stderr(said), redirect_stdout(answer), \
                mock.patch("core.config.get_current_user", return_value="LEA"), \
                mock.patch("flux_flows.services.rights.current_rights",
                           return_value={"user": "LEA", "td": True, "team_td": True}):
            code = flux_cli.main(["flows", "run", "daily", "--project", "DEMO", "--dry"])
        self.assertNotEqual(code, 0)
        self.assertIn("activity", said.getvalue() + json.dumps(answer.getvalue()))


class RequiredBricks(unittest.TestCase):
    def test_the_list_is_the_one_decided(self) -> None:
        self.assertEqual(set(REQUIRED_BRICKS), {"accounts", "folders", "production", "roles", "settings", "system"})


if __name__ == "__main__":
    unittest.main()
