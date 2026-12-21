"""Readability ratchet on the [tool.flux_style] paths: dense comprehensions and decision numbers in code comments.

Two rules of the code guide (PRIVATE/docs/architecture/CODE_STYLE.md, section 4) that ruff cannot check:

* a comprehension holds one plain expression: one `for`, at most one call, no `and` / `or` / `x if y else z`;
  anything denser is an explicit loop, so a reader follows one step per line;
* a comment or a function docstring says the reason in words, never a bare decision number ("ADR 0097"); the
  number may stay in a module docstring, for whoever wants the full history.

The code written before these rules still breaks them. The counts below are what was measured when the rules came
in: they may only go down. A new violation fails the suite; fixing old ones means lowering the number here.
"""

from __future__ import annotations

import ast
import io
import re
import tokenize
import unittest
from pathlib import Path

from tests.style.test_style_gate import REPO_ROOT, gate_paths

# Measured on 2026-12-21, the day the rules came in. Lower them as the old code is rewritten (step 7b), never raise.
MAX_DENSE_COMPREHENSIONS = 99
MAX_DECISION_NUMBERS = 66

DECISION_NUMBER = re.compile(r"\bADR \d{4}\b")

# Farm scripts run under Python 2.7 and tests may stay terse: neither follows the guide.
SKIPPED_FOLDERS = {"tests", "farm_scripts"}

Comprehension = ast.ListComp | ast.SetComp | ast.GeneratorExp | ast.DictComp
DocumentedNode = ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef


def measure_readability() -> tuple[int, int]:
    """(dense comprehensions, decision numbers in comments and function docstrings) over the gate paths."""
    dense = 0
    numbers = 0
    for path in python_files():
        source = path.read_text(encoding="utf-8-sig")
        tree = ast.parse(source)
        dense += count_dense_comprehensions(tree)
        numbers += count_decision_numbers(tree, source)
    return dense, numbers


def python_files() -> list[Path]:
    """Every Python file under the gate paths, tests and farm scripts left out."""
    files: set[Path] = set()
    for relative in gate_paths():
        target = REPO_ROOT / relative
        if target.is_file():
            files.add(target)
            continue
        for path in target.rglob("*.py"):
            if not SKIPPED_FOLDERS.intersection(path.parts):
                files.add(path)
    return sorted(files)


def count_dense_comprehensions(tree: ast.AST) -> int:
    """Comprehensions with several `for`, several calls, or a boolean / conditional expression."""
    count = 0
    for node in ast.walk(tree):
        if isinstance(node, Comprehension) and is_dense(node):
            count += 1
    return count


def is_dense(node: Comprehension) -> bool:
    """True when the comprehension does more than one plain step."""
    if len(node.generators) > 1:
        return True

    parts: list[ast.expr] = [node.key, node.value] if isinstance(node, ast.DictComp) else [node.elt]
    for generator in node.generators:
        parts.extend(generator.ifs)

    for part in parts:
        calls = 0
        for child in ast.walk(part):
            if isinstance(child, ast.BoolOp | ast.IfExp):
                return True
            if isinstance(child, ast.Call):
                calls += 1
        if calls > 1:
            return True
    return False


def count_decision_numbers(tree: ast.AST, source: str) -> int:
    """Decision numbers in comments and in function / class docstrings (module docstrings may keep them)."""
    count = 0
    for node in ast.walk(tree):
        if isinstance(node, DocumentedNode):
            docstring = ast.get_docstring(node) or ""
            count += len(DECISION_NUMBER.findall(docstring))

    for token in tokenize.generate_tokens(io.StringIO(source).readline):
        if token.type == tokenize.COMMENT:
            count += len(DECISION_NUMBER.findall(token.string))
    return count


class ReadabilityRatchetTests(unittest.TestCase):
    def setUp(self) -> None:
        self.dense, self.numbers = measure_readability()

    def test_no_new_dense_comprehension(self) -> None:
        self.assertLessEqual(
            self.dense,
            MAX_DENSE_COMPREHENSIONS,
            "a comprehension does more than one plain step: write it as an explicit loop (CODE_STYLE.md section 4)",
        )

    def test_no_new_decision_number_in_comments(self) -> None:
        self.assertLessEqual(
            self.numbers,
            MAX_DECISION_NUMBERS,
            "a comment or function docstring cites a decision number: give the reason in words (CODE_STYLE.md 4)",
        )


if __name__ == "__main__":
    unittest.main()
