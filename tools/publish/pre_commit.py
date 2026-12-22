"""git pre-commit and commit-msg hook body for FLUX (installed by install_hook.py).

Same rules as pre_push.py, run when the commit is made instead of when it is pushed: the pre-push
hook checks the added lines of every pushed commit, so a private string caught only at push time
means rewriting history, while caught here it is one edit before the commit.

Usage (from the hooks):
  python tools/publish/pre_commit.py            staged paths, added lines, author, secrets (gitleaks)
  python tools/publish/pre_commit.py msg <file> commit message
Without PRIVATE/ (a plain public clone) only the secret scan runs. Without gitleaks the secret scan is
skipped with a warning (the pre-push hook still refuses). Exit 0 = allow, 1 = refuse.
"""

# ruff: noqa: T201  a command line tool: print is its output
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import checks


def main(argv: list[str]) -> int:
    checks.utf8_stdout()
    mode = "msg" if argv[:1] == ["msg"] else "staged"
    try:
        repo = checks.repo_root()
        private_dir = checks.private_dir_of(repo)
        rules = checks.load_rules(private_dir) if private_dir else None
        findings: list[checks.Finding] = []
        if mode == "msg":
            if rules and len(argv) > 1:
                findings += checks.check_message(Path(argv[1]).read_bytes(), rules)
        else:
            if rules:
                findings += checks.check_staged(repo, rules)
            gitleaks = checks.find_gitleaks(private_dir)
            if gitleaks is None:
                print(f"flux hook: secret scan skipped at commit. {checks.GITLEAKS_HINT}", file=sys.stderr)
            else:
                findings += checks.run_gitleaks_staged(gitleaks, repo, checks.gitleaks_ignore_file(private_dir))
    except checks.CheckError as exc:
        print(f"flux hook: commit refused. {exc}", file=sys.stderr)
        return 1
    if findings:
        print(f"flux hook: commit refused, {len(findings)} finding(s):", file=sys.stderr)
        sys.stdout = sys.stderr
        checks.print_findings(findings)
        print("Fix them (a reviewed false secret: add a `gitleaks:allow` comment on its line).", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
