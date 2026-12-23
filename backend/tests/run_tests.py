# run_tests.py — robust test entry point for the FLUX suite, spread over several processes.
#
# Why a child process: usd-core on Windows/CPython 3.13 intermittently aborts with
# STATUS_BREAKPOINT (exit code 3) from a USD worker thread during teardown. The
# tests themselves pass — only the process exit code and buffered output are
# poisoned, which would make a plain ``python -m unittest`` look red at random.
# A child runs its tests and, the moment the run finishes (stopTestRun, before the
# crashing teardown), writes the real verdict to a sentinel JSON file. The parent
# judges on that sentinel, not on the child's exit code, and retries a child only
# when an abort strikes *before* the verdict is written.
#
# Why several children: the suite takes minutes in one process. Every child discovers
# the whole suite and runs its share, whole test modules at a time (a module's
# setUpModule / setUpClass never sees two processes). The parent fails when the tests
# run do not add up to the tests discovered, so a lost or skipped shard cannot pass.
#
# Usage (from backend/):  python tests/run_tests.py [--jobs N]
#   --jobs N   processes to use; default min(6, cpu_count // 2), at least 1. --jobs 1 = one process.

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
_BACKEND = os.path.dirname(_HERE)
_SENTINEL_ENV = "USD_ASM_TEST_SENTINEL"
_SHARD_ENV = "_FLUX_TEST_SHARD"  # "<index>/<count>" in a child process
_MAX_ATTEMPTS = 4
_DEFAULT_MAX_JOBS = 6
_POLL_SECONDS = 0.5
_RULE = "=" * 70

_Tests = list[unittest.TestCase]


class _SentinelResult(unittest.TextTestResult):
    """Persist the verdict at run end, before USD's flaky teardown can abort."""

    discovered = 0  # tests found by this process, set before the run
    share = 0  # tests this process was given (a class skipped in setUpClass is not counted in testsRun)

    def stopTestRun(self) -> None:  # noqa: N802 (unittest API)
        super().stopTestRun()
        path = os.environ.get(_SENTINEL_ENV)
        if not path:
            return
        payload = {
            "success": self.wasSuccessful(),
            "run": self.testsRun,
            "failures": len(self.failures),
            "errors": len(self.errors),
            "discovered": self.discovered,
            "share": self.share,
        }
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(payload, fh)
            fh.flush()
            os.fsync(fh.fileno())


def _isolate_activity_feed() -> None:
    """Point the activity feed (and its monthly archives) at a temp dir for the whole run.

    2026-09-30: tests that publish into a temp project called log_publish, which
    wrote into the REAL team feed (config/activite.json on the shared FLUX_ROOT): 532
    fake "PROJ" publishes. Tests that pass their own path or patch these names still
    win (they patch after this).
    """
    from pathlib import Path

    from core import paths

    # The activity door reads these from core.paths at each call.
    tmp = Path(tempfile.mkdtemp(prefix="flux_tests_feed_"))
    feed = tmp / "activite.json"
    paths.get_activity_path = lambda: feed
    paths.get_archive_dir = lambda: tmp / "archive"
    paths.get_archive_path = lambda stem, yyyymm: tmp / "archive" / f"{stem}_{yyyymm}.json"


def _discover_bricks(loader: unittest.TestLoader) -> unittest.TestSuite:
    """Tests owned by each brick (<repo>/bricks/<name>/tests), brick folder on sys.path.

    Brick test files are top-level modules: keep their names unique (test_<brick>_*.py).
    """
    suite = unittest.TestSuite()
    bricks = os.path.join(os.path.dirname(_BACKEND), "bricks")
    if not os.path.isdir(bricks):
        return suite
    for name in sorted(os.listdir(bricks)):
        tests = os.path.join(bricks, name, "tests")
        if not os.path.isdir(tests):
            continue
        # A rewritten brick keeps its package under src/ (templates/brick); older ones at the brick root.
        source = os.path.join(bricks, name, "src")
        sys.path.insert(0, source if os.path.isdir(source) else os.path.join(bricks, name))
        suite.addTests(loader.discover(start_dir=tests, pattern="test_*.py", top_level_dir=tests))
    return suite


def _flatten(suite: unittest.TestSuite) -> _Tests:
    """Every test case of a nested suite, in discovery order."""
    tests: _Tests = []
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            tests.extend(_flatten(item))
        else:
            tests.append(item)
    return tests


def _share_of_shard(tests: _Tests, index: int, count: int) -> _Tests:
    """The tests shard *index* of *count* runs: whole modules, biggest first, onto the lightest shard."""
    by_module: dict[str, _Tests] = {}
    for test in tests:
        by_module.setdefault(type(test).__module__, []).append(test)

    loads = [0] * count
    mine: _Tests = []
    for module in sorted(by_module, key=lambda name: (-len(by_module[name]), name)):
        lightest = loads.index(min(loads))
        loads[lightest] += len(by_module[module])
        if lightest == index:
            mine.extend(by_module[module])
    return mine


def _run_child(index: int, count: int) -> None:
    """In-child: run this shard's tests, write the sentinel, hard-exit before teardown."""
    sys.path.insert(0, _BACKEND)
    _isolate_activity_feed()
    loader = unittest.TestLoader()
    suite = loader.discover(start_dir=_HERE, pattern="test_*.py")
    suite.addTests(_discover_bricks(loader))
    tests = _flatten(suite)

    _SentinelResult.discovered = len(tests)
    share = _share_of_shard(tests, index, count)
    _SentinelResult.share = len(share)
    shard = unittest.TestSuite(share)
    result = unittest.TextTestRunner(verbosity=2, resultclass=_SentinelResult).run(shard)
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0 if result.wasSuccessful() else 1)


class _Shard:
    """One child process of the run, with its sentinel, its log and its attempts."""

    def __init__(self, index: int, count: int, folder: str, stream: bool) -> None:
        self.index = index
        self.count = count
        self.folder = folder
        self.stream = stream  # one job: the child writes to the console like a plain run
        self.attempt = 0
        self.process: subprocess.Popen[bytes] | None = None
        self.verdict: dict[str, int | bool] | None = None
        self.sentinel = os.path.join(folder, f"shard{index}.json")

    @property
    def log_path(self) -> str:
        return os.path.join(self.folder, f"shard{self.index}_try{self.attempt}.log")

    def start(self) -> None:
        """Launch the child (again, after an abort before the verdict)."""
        self.attempt += 1
        if os.path.exists(self.sentinel):
            os.unlink(self.sentinel)
        env = {
            **os.environ,
            _SENTINEL_ENV: self.sentinel,
            _SHARD_ENV: f"{self.index}/{self.count}",
            # Pin stages alive for the run so a mid-run stage free can't abort a USD
            # worker thread before the verdict is written (see stage_factory).
            "USD_ASM_KEEPALIVE_STAGES": "1",
            # Phone notify hooks off: no test may queue a push in the real %APPDATA%
            # (tests/notify drives the module directly).
            "FLUX_NOTIFY": "0",
            # An empty machine config: in a checkout that has a config.json, the tests would read the real shared folder,
            # and the flow tests wrote their run logs into it.
            "FLUX_USER_DIR": os.path.join(self.folder, f"user{self.index}"),
            "PYTHONIOENCODING": "utf-8",
        }
        command = [sys.executable, "-u", __file__]
        if self.stream:
            self.process = subprocess.Popen(command, env=env)
            return
        with open(self.log_path, "wb") as log:
            self.process = subprocess.Popen(command, env=env, stdout=log, stderr=subprocess.STDOUT)

    def poll(self) -> bool:
        """True once the shard is settled: a verdict, or no attempt left."""
        if self.process is None or self.process.poll() is None:
            return False
        if os.path.exists(self.sentinel):
            with open(self.sentinel, encoding="utf-8") as fh:
                self.verdict = json.load(fh)
            return True
        print(
            f"[run_tests] shard {self.index}: flaky USD abort before verdict "
            f"(exit={self.process.returncode}); retry {self.attempt}/{_MAX_ATTEMPTS}"
        )
        if self.attempt >= _MAX_ATTEMPTS:
            return True
        self.start()
        return False


def _failure_blocks(log_text: str) -> list[str]:
    """The FAIL: / ERROR: blocks of a unittest log, each with its traceback."""
    blocks: list[str] = []
    current: list[str] = []
    for line in log_text.splitlines():
        if line.startswith(("FAIL: ", "ERROR: ")):
            current = [line]
            continue
        if not current:
            continue
        if line.startswith(_RULE) or line.startswith("Ran "):
            blocks.append("\n".join(current).rstrip("-\n"))
            current = []
            continue
        current.append(line)
    return blocks


def _print_failures(shards: list[_Shard]) -> None:
    """The failures of every shard, read back from the logs of their last attempt."""
    for shard in shards:
        if shard.stream or not os.path.exists(shard.log_path):
            continue
        with open(shard.log_path, encoding="utf-8", errors="replace") as fh:
            blocks = _failure_blocks(fh.read())
        for block in blocks:
            print(f"{_RULE}\n{block}")


def _total_of(shards: list[_Shard], key: str) -> int:
    """Sum of one counter of the verdicts."""
    total = 0
    for shard in shards:
        if shard.verdict:
            total += int(shard.verdict[key])
    return total


def _agrees(shards: list[_Shard]) -> bool:
    """True when every shard has a verdict, all counted the same discovered total, and the shares add up to it."""
    discovered: set[int] = set()
    for shard in shards:
        if shard.verdict is None:
            return False
        discovered.add(int(shard.verdict["discovered"]))
    return len(discovered) == 1 and _total_of(shards, "share") == discovered.pop()


def _default_jobs() -> int:
    """Half the cores (the machine stays usable), six at most, one at least."""
    return max(1, min(_DEFAULT_MAX_JOBS, (os.cpu_count() or 2) // 2))


def _run_parent(jobs: int) -> int:
    """Spawn the shards, wait for every verdict, print the one-line summary."""
    started = time.time()
    folder = tempfile.mkdtemp(prefix="flux_tests_")
    shards = [_Shard(index, jobs, folder, stream=jobs == 1) for index in range(jobs)]
    for shard in shards:
        shard.start()

    waiting = list(shards)
    while waiting:
        time.sleep(_POLL_SECONDS)
        waiting = [shard for shard in waiting if not shard.poll()]

    if any(shard.verdict is None for shard in shards):
        print(f"[run_tests] gave up: no verdict after retries (logs in {folder})")
        return 2

    ok = _agrees(shards) and all(shard.verdict and shard.verdict["success"] for shard in shards)
    if not ok:
        _print_failures(shards)
    exits = [shard.process.returncode for shard in shards if shard.process]
    print(f"\n[run_tests] {jobs} process(es), {time.time() - started:.0f} s")
    if ok:
        shutil.rmtree(folder, ignore_errors=True)
    else:
        print(f"[run_tests] logs kept in {folder}")
    # The verdict stays the last line: CONTRIBUTING says a run must end with it.
    print(
        f"[run_tests] verdict: {'PASS' if ok else 'FAIL'} "
        f"(ran={_total_of(shards, 'run')} failures={_total_of(shards, 'failures')} "
        f"errors={_total_of(shards, 'errors')}; child_exit={max(exits, default=0)})"
    )
    return 0 if ok else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the FLUX test suite.")
    parser.add_argument("--jobs", type=int, default=_default_jobs(), help="processes to use (1 = a single process)")
    return _run_parent(max(1, parser.parse_args().jobs))


if __name__ == "__main__":
    if _SHARD_ENV in os.environ:
        shard_index, shard_count = os.environ[_SHARD_ENV].split("/")
        _run_child(int(shard_index), int(shard_count))
    else:
        raise SystemExit(main())
