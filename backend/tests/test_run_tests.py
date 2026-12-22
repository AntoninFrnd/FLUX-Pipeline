"""The multi-process runner (tests/run_tests.py): sharding, the sum check, failure blocks, default jobs."""

from __future__ import annotations

import unittest
from unittest import mock

from tests import run_tests

SAMPLE_LOG = """test_ok (m.A.test_ok) ... ok
test_bad (m.A.test_bad) ... FAIL
test_boom (m.B.test_boom) ... ERROR

======================================================================
ERROR: test_boom (m.B.test_boom)
----------------------------------------------------------------------
Traceback (most recent call last):
  File "m.py", line 3, in test_boom
ValueError: boom

======================================================================
FAIL: test_bad (m.A.test_bad)
----------------------------------------------------------------------
Traceback (most recent call last):
AssertionError: 1 != 2

----------------------------------------------------------------------
Ran 3 tests in 0.1s

FAILED (failures=1, errors=1)
"""


def _case(module: str, name: str) -> unittest.TestCase:
    """A test case that claims to live in *module* (what the sharding groups by)."""
    case_class = type(f"Case{name}", (unittest.TestCase,), {name: lambda self: None})
    case_class.__module__ = module
    return case_class(name)


def _verdict(share: int, discovered: int, run: int | None = None) -> dict[str, int | bool]:
    """What a shard reports: its share of the tests, the total it discovered, and how many it ran."""
    ran = share if run is None else run
    return {"success": True, "run": ran, "failures": 0, "errors": 0, "discovered": discovered, "share": share}


def _shard_with(verdict: dict[str, int | bool] | None) -> run_tests._Shard:
    shard = run_tests._Shard(0, 2, "unused", stream=False)
    shard.verdict = verdict
    return shard


class ShardSplitTests(unittest.TestCase):
    def setUp(self) -> None:
        sizes = {"mod_big": 5, "mod_mid": 3, "mod_small": 2, "mod_tiny": 1}
        self.tests = [_case(module, f"t{number}") for module, size in sizes.items() for number in range(size)]

    def test_every_test_runs_in_exactly_one_shard(self) -> None:
        shares = [run_tests._share_of_shard(self.tests, index, 3) for index in range(3)]
        everything = [test for share in shares for test in share]
        self.assertEqual(len(everything), len(self.tests))
        self.assertEqual(set(everything), set(self.tests))

    def test_a_module_is_never_split(self) -> None:
        owners: dict[str, set[int]] = {}
        for index in range(3):
            for test in run_tests._share_of_shard(self.tests, index, 3):
                owners.setdefault(type(test).__module__, set()).add(index)
        for module, shard_indexes in owners.items():
            self.assertEqual(len(shard_indexes), 1, module)

    def test_one_shard_takes_everything(self) -> None:
        self.assertEqual(len(run_tests._share_of_shard(self.tests, 0, 1)), len(self.tests))


class VerdictTests(unittest.TestCase):
    def test_shards_that_add_up_agree(self) -> None:
        self.assertTrue(run_tests._agrees([_shard_with(_verdict(6, 10)), _shard_with(_verdict(4, 10))]))

    def test_shares_that_miss_tests_are_a_failure(self) -> None:
        self.assertFalse(run_tests._agrees([_shard_with(_verdict(6, 10)), _shard_with(_verdict(3, 10))]))

    def test_a_class_skipped_in_set_up_class_is_not_a_failure(self) -> None:
        # unittest does not count the tests of a class skipped by SkipTest in setUpClass: ran < share.
        skipped = _shard_with(_verdict(4, 10, run=1))
        self.assertTrue(run_tests._agrees([_shard_with(_verdict(6, 10)), skipped]))

    def test_shards_that_disagree_on_the_total_fail(self) -> None:
        self.assertFalse(run_tests._agrees([_shard_with(_verdict(6, 10)), _shard_with(_verdict(4, 9))]))

    def test_a_shard_without_verdict_fails(self) -> None:
        self.assertFalse(run_tests._agrees([_shard_with(_verdict(10, 10)), _shard_with(None)]))


class FailureBlockTests(unittest.TestCase):
    def test_each_failure_comes_back_with_its_traceback(self) -> None:
        blocks = run_tests._failure_blocks(SAMPLE_LOG)
        self.assertEqual(len(blocks), 2)
        self.assertTrue(blocks[0].startswith("ERROR: test_boom"))
        self.assertIn("ValueError: boom", blocks[0])
        self.assertTrue(blocks[1].startswith("FAIL: test_bad"))
        self.assertIn("AssertionError: 1 != 2", blocks[1])

    def test_a_clean_log_has_no_block(self) -> None:
        self.assertEqual(run_tests._failure_blocks("test_ok (m.A.test_ok) ... ok\n\nRan 1 test in 0s\n\nOK\n"), [])


class DefaultJobsTests(unittest.TestCase):
    def test_half_the_cores_up_to_six(self) -> None:
        for cores, expected in ((1, 1), (2, 1), (8, 4), (12, 6), (64, 6)):
            with mock.patch.object(run_tests.os, "cpu_count", return_value=cores):
                self.assertEqual(run_tests._default_jobs(), expected, cores)

    def test_unknown_core_count_still_gives_one_job_at_least(self) -> None:
        with mock.patch.object(run_tests.os, "cpu_count", return_value=None):
            self.assertGreaterEqual(run_tests._default_jobs(), 1)


if __name__ == "__main__":
    unittest.main()
