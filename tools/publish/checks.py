"""Checks run before anything reaches the public FLUX repository.

Shared by publish.py (one-step publication) and pre_push.py (git pre-push hook).
Stdlib only, Python 3.10+.

Rules are not stored in this public file: they are read from the maintainers' private
checkout (``PRIVATE/`` at the repo root, ignored by git):

* ``PRIVATE/publish/private_paths.txt``: fnmatch globs of paths that must never be tracked.
* ``PRIVATE/publish/allowed_authors.txt``: "Name <email>" allowed as author and committer.
* ``PRIVATE/publish/strings_source.txt``: one line, the path (relative to ``PRIVATE/``) of the
  strings file used by the history purge, in git-filter-repo ``--replace-text`` syntax (literal,
  ``regex:``, ``glob:``, optional ``==>``). The same strings must not come back in new commits.

A finding never prints the private string itself, only the rule file and line number.
"""

# ruff: noqa: T201  the findings on stdout are what the guard shows
from __future__ import annotations

import contextlib
import fnmatch
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

ZERO_SHA = "0" * 40

PRIVATE_DIR_NAME = "PRIVATE"
PATHS_FILE = Path("publish") / "private_paths.txt"
AUTHORS_FILE = Path("publish") / "allowed_authors.txt"
STRINGS_SOURCE_FILE = Path("publish") / "strings_source.txt"


class CheckError(RuntimeError):
    """A check could not run (missing tool, git failure). Always refuses the push."""


@dataclass
class Finding:
    kind: str  # "path", "content", "message", "author", "secret"
    where: str  # file path or commit
    detail: str  # rule reference, never the private string

    def __str__(self) -> str:
        return f"[{self.kind}] {self.where}: {self.detail}"


@dataclass
class ContentRule:
    source: str  # "replace_text.txt:12"
    regex: re.Pattern[bytes]


@dataclass
class Rules:
    path_globs: list[tuple[str, str]] = field(default_factory=list[tuple[str, str]])  # (glob, source)
    content: list[ContentRule] = field(default_factory=list[ContentRule])
    authors: set[str] = field(default_factory=set[str])


# --------------------------------------------------------------------------- git


def git(args: list[str], cwd: Path, *, input_bytes: bytes | None = None, check: bool = True) -> bytes:
    proc = subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        input=input_bytes,
        capture_output=True,
    )
    if check and proc.returncode != 0:
        raise CheckError(f"git {' '.join(args)} failed: {proc.stderr.decode('utf-8', 'replace').strip()}")
    return proc.stdout


def git_text(args: list[str], cwd: Path) -> str:
    return git(args, cwd).decode("utf-8", "replace").strip()


def sha_exists(sha: str, repo: Path) -> bool:
    proc = subprocess.run(
        ["git", "cat-file", "-e", f"{sha}^{{commit}}"],
        cwd=str(repo),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    return proc.returncode == 0


def range_args(local_sha: str, remote_sha: str, repo: Path, remote: str = "origin") -> list[str]:
    """rev-list arguments selecting the commits a push of local_sha would send.

    Commits already on any branch of ``remote`` are public already (a README edited on
    GitHub, then merged into dev): they are not checked again, whatever the pushed branch."""
    args = [local_sha]
    if remote_sha and remote_sha != ZERO_SHA and sha_exists(remote_sha, repo):
        args.append(f"^{remote_sha}")
    return [*args, "--not", f"--remotes={remote}"]


def commits_in(rev_args: list[str], repo: Path) -> list[str]:
    out = git_text(["rev-list", *rev_args], repo)
    return out.split() if out else []


# --------------------------------------------------------------------------- rules


def _read_lines(path: Path) -> list[tuple[int, bytes]]:
    rows: list[tuple[int, bytes]] = []
    for number, raw in enumerate(path.read_bytes().splitlines(), start=1):
        rows.append((number, raw.rstrip(b"\r")))
    return rows


def parse_replace_text(path: Path) -> list[ContentRule]:
    """Left side of each git-filter-repo --replace-text line, compiled to a bytes regex."""
    rules: list[ContentRule] = []
    for number, line in _read_lines(path):
        if not line:
            continue
        old = line.rsplit(b"==>", 1)[0] if b"==>" in line else line
        if not old:
            continue
        if old.startswith(b"regex:"):
            pattern = old[len(b"regex:") :]
        elif old.startswith(b"glob:"):
            pattern = re.escape(old[len(b"glob:") :]).replace(rb"\*", b".*").replace(rb"\?", b".")
        else:
            pattern = re.escape(old)
        try:
            regex = re.compile(pattern)
        except re.error as exc:
            raise CheckError(f"{path.name}:{number}: invalid regex ({exc})") from exc
        rules.append(ContentRule(source=f"{path.name}:{number}", regex=regex))
    return rules


def load_rules(private_dir: Path) -> Rules:
    rules = Rules()
    paths_file = private_dir / PATHS_FILE
    authors_file = private_dir / AUTHORS_FILE
    source_file = private_dir / STRINGS_SOURCE_FILE
    for required in (paths_file, authors_file, source_file):
        if not required.is_file():
            raise CheckError(f"rule file missing: {required}")
    strings_file = private_dir / source_file.read_text(encoding="utf-8").strip()
    if not strings_file.is_file():
        raise CheckError(f"strings file missing: {strings_file}")
    for number, line in _read_lines(paths_file):
        text = line.decode("utf-8").strip()
        if text and not text.startswith("#"):
            rules.path_globs.append((text, f"{paths_file.name}:{number}"))
    for _number, line in _read_lines(authors_file):
        text = line.decode("utf-8").strip()
        if text and not text.startswith("#"):
            rules.authors.add(text)
    rules.content = parse_replace_text(strings_file)
    return rules


# --------------------------------------------------------------------------- checks


def check_paths(tip: str, repo: Path, rules: Rules) -> list[Finding]:
    """Every file tracked at `tip` against the private path globs."""
    findings: list[Finding] = []
    names = git(["ls-tree", "-r", "-z", "--name-only", tip], repo).split(b"\0")
    for raw in names:
        if raw:
            finding = _path_finding(raw.decode("utf-8", "replace"), rules)
            if finding:
                findings.append(finding)
    return findings


def _first_rule(data: bytes, rules: Rules) -> ContentRule | None:
    for rule in rules.content:
        if rule.regex.search(data):
            return rule
    return None


def check_commits(commits: list[str], repo: Path, rules: Rules) -> list[Finding]:
    """Authors, committers, messages and added lines of the given commits."""
    findings: list[Finding] = []
    if not commits:
        return findings
    stdin = ("\n".join(commits) + "\n").encode()

    # Identities and messages (merges included).
    sep = "\x1e"
    log = git(
        ["log", "--no-walk=unsorted", "--stdin", f"--format=%H%x1f%an <%ae>%x1f%cn <%ce>%x1f%B{sep}"],
        repo,
        input_bytes=stdin,
    )
    for record in log.split(sep.encode()):
        record = record.strip(b"\n")
        if not record:
            continue
        sha, author, committer, message = record.split(b"\x1f", 3)
        short = sha.decode()[:9]
        for role, ident in (("author", author), ("committer", committer)):
            if ident.decode("utf-8", "replace") not in rules.authors:
                findings.append(Finding("author", short, f"{role} not in allowed_authors.txt"))
        rule = _first_rule(message, rules)
        if rule:
            findings.append(Finding("message", short, f"private string ({rule.source})"))

    # Added lines (merge commits skipped: their content comes from the merged commits).
    diff = git(
        [
            "log",
            "--no-walk=unsorted",
            "--stdin",
            "--no-merges",
            "-p",
            "-U0",
            "--no-color",
            "--no-ext-diff",
            "--no-textconv",
            "--format=\x1fCOMMIT %H",
        ],
        repo,
        input_bytes=stdin,
    )
    findings += _added_line_findings(diff, rules)
    return findings


def _added_line_findings(diff: bytes, rules: Rules, sha: str = "") -> list[Finding]:
    """Private strings in the '+' lines of a unified diff (one finding per commit, file and rule)."""
    findings: list[Finding] = []
    path = ""
    seen: set[tuple[str, str, str]] = set()
    for line in diff.split(b"\n"):
        if line.startswith(b"\x1fCOMMIT "):
            sha = line[8:].decode()[:9]
            path = ""
        elif line.startswith(b"+++ "):
            target = line[4:].decode("utf-8", "replace")
            path = target[2:] if target.startswith("b/") else target
        elif line.startswith(b"+") and path:
            rule = _first_rule(line[1:], rules)
            if rule and (sha, path, rule.source) not in seen:
                seen.add((sha, path, rule.source))
                findings.append(Finding("content", f"{sha} {path}", f"private string ({rule.source})"))
    return findings


def _path_finding(name: str, rules: Rules) -> Finding | None:
    low = name.lower()
    for glob, source in rules.path_globs:
        if fnmatch.fnmatchcase(low, glob.lower()):
            return Finding("path", name, f"private path ({source})")
    return None


def check_staged(repo: Path, rules: Rules) -> list[Finding]:
    """Index before a commit: staged paths, added lines and the author identity (pre-commit hook)."""
    findings: list[Finding] = []
    names = git(["diff", "--cached", "--name-only", "-z", "--diff-filter=ACR"], repo).split(b"\0")
    for raw in names:
        if raw:
            finding = _path_finding(raw.decode("utf-8", "replace"), rules)
            if finding:
                findings.append(finding)
    diff = git(["diff", "--cached", "-U0", "--no-color", "--no-ext-diff", "--no-textconv"], repo)
    findings += _added_line_findings(diff, rules, sha="staged")
    ident = git_text(["var", "GIT_AUTHOR_IDENT"], repo)
    author = ident[: ident.rfind(">") + 1] if ">" in ident else ident
    if author not in rules.authors:
        findings.append(Finding("author", "staged", "author not in allowed_authors.txt"))
    return findings


def check_message(message: bytes, rules: Rules) -> list[Finding]:
    """Commit message before the commit exists (commit-msg hook); '#' comment lines are ignored."""
    kept = b"\n".join(line for line in message.splitlines() if not line.startswith(b"#"))
    rule = _first_rule(kept, rules)
    return [Finding("message", "commit message", f"private string ({rule.source})")] if rule else []


# --------------------------------------------------------------------------- gitleaks


def find_gitleaks(private_dir: Path | None) -> Path | None:
    found = shutil.which("gitleaks")
    if found:
        return Path(found)
    if private_dir:
        for name in ("gitleaks.exe", "gitleaks"):
            candidate = private_dir / "bin" / name
            if candidate.is_file():
                return candidate
    return None


GITLEAKS_HINT = (
    "gitleaks not found (PATH, then PRIVATE/bin/). Get the release from "
    "https://github.com/gitleaks/gitleaks/releases, check its SHA256 against the release "
    "checksums.txt, and put gitleaks.exe in PRIVATE/bin/."
)


def gitleaks_ignore_file(private_dir: Path | None) -> Path | None:
    """Reviewed false positives, one gitleaks fingerprint (commit:file:rule:line) per line."""
    if private_dir:
        candidate = private_dir / "publish" / "gitleaksignore"
        if candidate.is_file():
            return candidate
    return None


def run_gitleaks(exe: Path, rev_args: list[str], repo: Path, ignore_file: Path | None = None) -> list[Finding]:
    """Scan the commits selected by rev_args. Exit 2 = leaks, other non-zero = error."""
    return _gitleaks(exe, repo, ["--log-opts", " ".join(rev_args)], ignore_file)


def run_gitleaks_staged(exe: Path, repo: Path, ignore_file: Path | None = None) -> list[Finding]:
    """Scan the staged changes (pre-commit hook). A reviewed line can carry a `gitleaks:allow` comment."""
    return _gitleaks(exe, repo, ["--pre-commit", "--staged"], ignore_file)


def _gitleaks(exe: Path, repo: Path, mode_args: list[str], ignore_file: Path | None) -> list[Finding]:
    with tempfile.TemporaryDirectory() as tmp:
        report = Path(tmp) / "report.json"
        cmd = [
            str(exe),
            "git",
            str(repo),
            *mode_args,
            "--redact",
            "--no-banner",
            "--exit-code",
            "2",
            "--report-format",
            "json",
            "--report-path",
            str(report),
        ]
        if ignore_file:
            cmd += ["--gitleaks-ignore-path", str(ignore_file)]
        proc = subprocess.run(cmd, capture_output=True)
        if proc.returncode == 0:
            return []
        if proc.returncode != 2:
            err = proc.stderr.decode("utf-8", "replace").strip()[-500:]
            raise CheckError(f"gitleaks failed (exit {proc.returncode}): {err}")
        leaks = json.loads(report.read_text(encoding="utf-8") or "[]")
    findings: list[Finding] = []
    for leak in leaks:
        where = f"{leak.get('Commit', '')[:9]} {leak.get('File', '')}:{leak.get('StartLine', '')}"
        detail = f"gitleaks rule {leak.get('RuleID', '?')}, fingerprint {leak.get('Fingerprint', '?')}"
        findings.append(Finding("secret", where, detail))
    return findings


# --------------------------------------------------------------------------- helpers


def repo_root(start: Path | None = None) -> Path:
    return Path(git_text(["rev-parse", "--show-toplevel"], start or Path.cwd()))


def private_dir_of(repo: Path) -> Path | None:
    candidate = repo / PRIVATE_DIR_NAME
    return candidate if candidate.is_dir() else None


def print_findings(findings: list[Finding], limit: int = 50) -> None:
    for finding in findings[:limit]:
        print(f"  {finding}")
    if len(findings) > limit:
        print(f"  ... {len(findings) - limit} more")


def utf8_stdout() -> None:
    for stream in ("stdout", "stderr"):
        with contextlib.suppress(AttributeError, ValueError):
            getattr(sys, stream).reconfigure(encoding="utf-8", errors="replace")
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
