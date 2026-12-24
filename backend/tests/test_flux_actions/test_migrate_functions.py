# The old function references of a saved pipe are listed, then rewritten to the door of their feature on request.

from __future__ import annotations

import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from flux_actions import migrate_functions, migrate_v1
from flux_actions.commands.call_function import resolve_function
from flux_flows.infrastructure import locations

OLD = "features.activity.activity_writer:log_event"
NEW = "features.activity.api:log_event"
GONE = "features.production.archive:never_existed"

FLOW = f"""# kept comment
flux_flow: 2
nodes:
  n1: {{type: flux.call_function, params: {{function: "{OLD}"}}}}
  n2: {{type: flux.call_function, params: {{function: core.paths:to_flux_token}}}}
"""
ACTION = f"""name: my_tool\r
steps:\r
  a:\r
    commands:\r
      log:\r
        command: call_function\r
        parameters:\r
          function: {{value: {OLD}}}\r
          other: {GONE}\r
"""


class MigrateFunctions(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory(prefix="flux_functions_")
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.flows = [
            self._save("config/extensions/flows/daily.flow.yml", FLOW),
            self._save("config/extensions/flows/daily/versions/daily_v001.flow.yml", FLOW),
            self._save("user_spec/ADAM/flows/mine.flow.yml", FLOW),
            self._save("DOSSIER_PROJETS/DEMO/_flux_setup/flows/shot.flow.yml", FLOW),
            self._save("DOSSIER_PROJETS/DEMO/_flux_setup/pages/board.page.yml", FLOW),
        ]
        self.action = self._save("config/actions/my_tool.yml", ACTION)

    def _save(self, name: str, text: str) -> Path:
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
        return path

    def _run(self, *arguments: str) -> tuple[int, str]:
        with contextlib.redirect_stdout(io.StringIO()) as out:
            code = migrate_functions.main([str(self.root), *arguments])
        return code, out.getvalue()

    def _files(self) -> dict[str, bytes]:
        return {str(p.relative_to(self.root)): p.read_bytes() for p in self.root.rglob("*") if p.is_file()}

    def test_without_the_option_nothing_is_written(self) -> None:
        before = self._files()
        code, text = self._run()
        self.assertEqual(self._files(), before)
        self.assertEqual(text.count(f"{OLD} -> {NEW}"), 6)
        self.assertIn(GONE, text)
        self.assertEqual(code, 1)

    def test_write_changes_only_the_reference_and_keeps_a_copy(self) -> None:
        self._run("--write")
        for path in self.flows:
            self.assertEqual(path.read_bytes().decode("utf-8"), FLOW.replace(OLD, NEW))
        self.assertEqual(self.action.read_bytes().decode("utf-8"), ACTION.replace(OLD, NEW))

        backup = next((self.root / "config").glob("_backup_functions_*"))
        copies = [p for p in backup.rglob("*") if p.is_file()]
        self.assertEqual(len(copies), 6)
        self.assertEqual((backup / "config/actions/my_tool.yml").read_bytes().decode("utf-8"), ACTION)

    def test_a_second_run_only_lists_what_is_left_to_do_by_hand(self) -> None:
        self._run("--write")
        after = self._files()
        code, text = self._run("--write")
        self.assertEqual(self._files(), after)
        self.assertEqual((code, OLD in text, GONE in text), (1, False, True))

    def test_a_broken_file_is_listed_and_the_others_are_done(self) -> None:
        broken = self._save("config/extensions/flows/broken.flow.yml", "nodes: [")
        _code, text = self._run("--write")
        self.assertIn("IGNORE", text)
        self.assertEqual(broken.read_text(encoding="utf-8"), "nodes: [")
        self.assertIn(NEW, self.flows[0].read_text(encoding="utf-8"))

    def test_a_folder_that_is_not_a_pipe_is_refused(self) -> None:
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(migrate_functions.main([str(self.root / "user_spec")]), 2)

    def test_an_old_reference_fails_and_names_the_command(self) -> None:
        for reference in (OLD, GONE, "features.activity.api:never_existed"):
            with self.subTest(reference), self.assertRaisesRegex(ValueError, "flux_actions.migrate_functions"):
                resolve_function(reference)

    def test_no_shipped_flow_or_action_has_an_old_reference(self) -> None:
        shipped = [*locations.shipped_dir().rglob("*.yml"), *migrate_v1.v1_config_dir().rglob("*.yml")]
        self.assertGreater(len(shipped), 5)
        for path in shipped:
            for reference in migrate_functions.REFERENCE.findall(path.read_text(encoding="utf-8")):
                self.assertEqual(migrate_functions.current_reference(reference), reference, path.name)


if __name__ == "__main__":
    unittest.main()
