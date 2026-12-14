"""The Dispatcher with the local backend: real subprocesses of this Python, declared as program "py"."""

from __future__ import annotations

import contextlib
import io
import json
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path

from flux_dispatcher import (
    FINAL_STATES,
    Dispatcher,
    DispatchError,
    DispatchJob,
    DispatchTask,
    LocalBackend,
    SettingsFiles,
)
from flux_dispatcher.ui.cli import main as cli_main


def python_job(*codes: str) -> DispatchJob:
    tasks = [DispatchTask(f"t{index}", "py", ["-c", code]) for index, code in enumerate(codes)]
    return DispatchJob(title="t", user="ADAM", project="", tasks=tasks)


class LocalDispatchTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.pipe = self.tmp / "dispatcher.json"
        self.pipe.write_text(
            json.dumps(
                {"backend": "local", "local": {"max_parallel": 2}, "programs": {"py": {"local": sys.executable}}}
            ),
            encoding="utf-8",
        )
        files = SettingsFiles(pipe=self.pipe)
        self.dispatcher = Dispatcher({"local": LocalBackend()}, lambda _project_path: files)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmp, ignore_errors=True)

    def wait_final(self, job_id: str, limit: float = 20.0) -> dict:
        start = time.monotonic()
        while time.monotonic() - start < limit:
            report = self.dispatcher.status(job_id)
            if report["state"] in FINAL_STATES:
                return report
            time.sleep(0.05)
        self.fail(f"{job_id} not finished")

    def test_tasks_run_and_job_is_done(self) -> None:
        out = self.tmp / "out"
        out.mkdir()
        job = python_job(*[f"open(r'{out / str(index)}', 'w').write('x')" for index in range(3)])

        report = self.dispatcher.submit(job, None)

        self.assertEqual((report["backend"], report["tasks"]), ("local", 3))
        self.assertTrue(report["job_id"].startswith("local:"))
        final = self.wait_final(report["job_id"])
        self.assertEqual((final["state"], final["done"], final["total"], final["errors"]), ("done", 3, 3, 0))
        self.assertEqual(sorted(path.name for path in out.iterdir()), ["0", "1", "2"])

    def test_failing_task_makes_the_job_error(self) -> None:
        report = self.dispatcher.submit(python_job("print('ok')", "import sys; print('boom'); sys.exit(3)"), None)
        final = self.wait_final(report["job_id"])
        self.assertEqual((final["state"], final["errors"]), ("error", 1))
        failed = next(task for task in final["tasks"] if task["state"] == "error")
        self.assertEqual(failed["returncode"], 3)
        self.assertIn("boom", failed["log"])

    def test_cancel_stops_running_and_waiting_tasks(self) -> None:
        report = self.dispatcher.submit(python_job(*["import time; time.sleep(30)"] * 4), None)
        time.sleep(0.5)
        self.dispatcher.cancel(report["job_id"])
        final = self.wait_final(report["job_id"])
        self.assertEqual(final["state"], "cancelled")
        self.assertTrue(all(task["state"] == "cancelled" for task in final["tasks"]))

    def test_refusals(self) -> None:
        undeclared = DispatchJob(title="t", user="ADAM", project="", tasks=[DispatchTask("x", "bash", ["-c", "rm"])])
        with self.assertRaises(DispatchError):
            self.dispatcher.submit(undeclared, None)
        with self.assertRaises(DispatchError):
            self.dispatcher.submit(DispatchJob(title="t", user="ADAM", project=""), None)  # no task
        with self.assertRaises(DispatchError):
            self.dispatcher.status("nobackend")
        with self.assertRaises(DispatchError):
            self.dispatcher.status("local:unknown")
        with self.assertRaises(DispatchError):
            self.dispatcher.status("tractor:12")  # not plugged in here

    def test_cli_run_waits_and_returns_the_task_result(self) -> None:
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(cli_main(["--pipe", str(self.pipe), "run", "py", "-c", "print('ok')"]), 0)
            self.assertEqual(cli_main(["--pipe", str(self.pipe), "run", "py", "-c", "import sys; sys.exit(4)"]), 1)
            self.assertEqual(cli_main(["--pipe", str(self.pipe), "run", "bash"]), 2)
        self.assertIn('"state": "done"', output.getvalue())


if __name__ == "__main__":
    unittest.main()
