# bricks step 7 (2026-12-14, ADR 0101): `flux flows run` and its door direct_run.run_flow follow the
# app's Run button: active version for a real run, saved file for a dry run, TD box for a dry run or
# a forced version, interface inputs cast from typed text. flux_cli hands the line to the brick's CLI.

from __future__ import annotations

import io
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

import flux_cli
from flux_flows.infrastructure import locations, runs, store
from flux_flows.services import direct_run, rights
from flux_flows.ui import cli
from flux_flows.services.direct_run import FlowRunError
from flux_flows.core.model import parse_flow
from tests.test_flux_flows import _flow_helpers as h

setUpModule = h.setUpModule        # noqa: N816
tearDownModule = h.tearDownModule  # noqa: N816

NAME = "daily"


def _doc(recorded: dict) -> dict:
    return {"flux_flow": 2, "name": NAME, "interface": [{"id": "count", "type": "int", "default": 1}],
            "nodes": {"ev": {"type": "event.manual"}, "inp": {"type": "data.flow_input", "params": {"id": "count"}},
                      "rec": {"type": "action.t_record", **recorded}},
            "links": [{"from": "ev.then", "to": "rec.exec"}, {"from": "inp.value", "to": "rec.value"}]}


ACTIVE_DOC = _doc({})
WORKING_DOC = {**_doc({"params": {"value": "working"}}), "links": [{"from": "ev.then", "to": "rec.exec"}]}


class DirectRun(unittest.TestCase):
    def setUp(self) -> None:
        h.reset()
        self.tmp = Path(tempfile.mkdtemp(prefix="flux_direct_run_"))
        self.team = self.tmp / "flows"
        self.roots = {"shipped": locations.shipped_dir(), "team": self.team, "project": None, "perso": None}
        self.boxes: dict = {}
        self._patches = [
            mock.patch.object(locations, "roots_for", side_effect=lambda **_: dict(self.roots)),
            mock.patch.object(rights, "current_rights",
                              side_effect=lambda: rights.rights_from_data("ADAM", self.boxes)),
            mock.patch.object(runs, "runs_dir", return_value=None),
        ]
        for p in self._patches:
            p.start()

    def tearDown(self) -> None:
        for p in self._patches:
            p.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _team_flow(self, *, active: bool) -> None:
        """v1 records the `count` input; the working file after it records a literal."""
        store.increment_flow(self.roots, "team", NAME, user="ADAM", flow=parse_flow(ACTIVE_DOC))
        state = store.read_state(self.team, NAME)
        store.save_flow(self.roots, "team", parse_flow(WORKING_DOC), user="ADAM", base_revision=state["revision"])

        def activate(state: dict) -> bool:
            state.update(active=active, active_version=1 if active else None)
            return True

        store.update_state(self.team, NAME, activate)

    def test_real_run_takes_the_active_version_and_casts_inputs(self) -> None:
        self._team_flow(active=True)
        record = direct_run.run_flow(NAME, values={"count": "3"})
        self.assertEqual(record["status"], "ok", record)
        self.assertEqual(record["version"], 1)
        self.assertEqual(h.CALLS, [("rec", 3)])

    def test_flow_not_active_is_refused(self) -> None:
        self._team_flow(active=False)
        with self.assertRaisesRegex(FlowRunError, "non actif"):
            direct_run.run_flow(NAME)
        self.assertEqual(h.CALLS, [])

    def test_unknown_flow_is_refused(self) -> None:
        with self.assertRaisesRegex(FlowRunError, "introuvable"):
            direct_run.run_flow("nope_flow")

    def test_dry_run_needs_the_td_box(self) -> None:
        self._team_flow(active=False)
        with self.assertRaisesRegex(FlowRunError, "TD"):
            direct_run.run_flow(NAME, dry=True)

    def test_dry_run_simulates_the_saved_file(self) -> None:
        self._team_flow(active=False)
        self.boxes = {"flows_td": True}
        record = direct_run.run_flow(NAME, dry=True)
        self.assertEqual((record["status"], record["mode"], record["version"]), ("ok", "dry", None), record)
        self.assertEqual(h.CALLS, [])

    def test_unknown_or_badly_typed_input_is_refused(self) -> None:
        self._team_flow(active=True)
        with self.assertRaisesRegex(FlowRunError, "entree inconnue `nb`"):
            direct_run.run_flow(NAME, values={"nb": "3"})
        with self.assertRaisesRegex(FlowRunError, "entree `count`"):
            direct_run.run_flow(NAME, values={"count": "douze"})


class FlowsCommandLine(unittest.TestCase):
    def _main(self, argv: list, outcome) -> tuple:
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(cli, "run_flow", side_effect=outcome) as run_flow, \
                redirect_stdout(out), redirect_stderr(err):
            code = cli.main(argv)
        return code, run_flow, out.getvalue(), err.getvalue()

    def test_options_reach_the_door_and_exit_code_follows_the_status(self) -> None:
        code, run_flow, out, _ = self._main(["run", NAME, "--project", "PROJ", "--dry", "--set", "count=3",
                                             "--set", "tags=a,b"], lambda *a, **k: {"status": "ok"})
        self.assertEqual(code, cli.EXIT_OK)
        run_flow.assert_called_once_with(NAME, project="PROJ", values={"count": "3", "tags": "a,b"},
                                         dry=True, version=None)
        self.assertIn('"status": "ok"', out)
        self.assertEqual(self._main(["run", NAME], lambda *a, **k: {"status": "error"})[0], cli.EXIT_RUN_FAILED)
        self.assertEqual(self._main(["run", NAME], lambda *a, **k: {"status": "skipped"})[0], cli.EXIT_NOT_STARTED)

    def test_a_run_that_cannot_start_prints_why(self) -> None:
        code, _, _, err = self._main(["run", NAME], FlowRunError("flow daily non actif"))
        self.assertEqual(code, cli.EXIT_NOT_STARTED)
        self.assertIn("non actif", err)

    def test_set_without_equal_sign_is_refused(self) -> None:
        with self.assertRaises(SystemExit):
            self._main(["run", NAME, "--set", "count"], lambda *a, **k: {"status": "ok"})


class FluxEntry(unittest.TestCase):
    def test_flows_plugs_the_node_packs_then_hands_over_the_line(self) -> None:
        with mock.patch("node_packs.plug_node_packs") as plug, \
                mock.patch.object(flux_cli, "use_saved_artist") as artist, \
                mock.patch.object(cli, "main", return_value=7) as flows_main:
            self.assertEqual(flux_cli.main(["flows", "run", NAME, "--dry"]), 7)
        plug.assert_called_once_with()
        artist.assert_called_once_with()
        flows_main.assert_called_once_with(["run", NAME, "--dry"])

    def test_the_saved_artist_becomes_the_current_one(self) -> None:
        with mock.patch("core.config.get", return_value="OLD"), mock.patch("core.config.set_current_user") as use, \
                mock.patch("features.accounts.api.follow_rename", side_effect=lambda name: {"OLD": "NEW"}.get(name)):
            flux_cli.use_saved_artist()
        use.assert_called_once_with("NEW")

    def test_unknown_brick_is_refused(self) -> None:
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            flux_cli.main(["nope"])


if __name__ == "__main__":
    unittest.main()
