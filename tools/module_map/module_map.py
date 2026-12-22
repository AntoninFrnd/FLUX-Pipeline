"""Measure the imports that cross feature boundaries in backend/features (bricks split).

Static AST scan, stdlib only, no import of the scanned code. For every import statement
(top level or lazy, inside a function) it resolves the target module, absolute or relative,
and keeps the ones that leave a feature:

- cross-feature imports: features.A.* -> features.B.* (A != B), with file:line and names;
- private names crossed: `from features.B.mod import _name` from outside B, or an import of a
  private module (`features.B._mod`);
- feature cycles: pairs and longer strongly connected groups in the feature graph;
- inbound hubs: imports of a feature from outside features/ (routers, core, utils...).

Usage (from the repo root):
    python tools/module_map/module_map.py                 # markdown report on stdout
    python tools/module_map/module_map.py --out FILE.md   # write the report to FILE.md
    python tools/module_map/module_map.py --json          # machine-readable edges
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import sys
import warnings
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from io import TextIOWrapper
from typing import Any, cast

_REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
_DEFAULT_BACKEND = os.path.join(_REPO, "backend")
_SKIP_DIRS = {"__pycache__", "tests", "dist", "build", ".venv", "venv"}


@dataclass
class Edge:
    src_module: str  # dotted, e.g. features.importer.load_target
    dst_module: str  # dotted target, e.g. features.publisher.api
    path: str  # posix path relative to backend/
    line: int
    names: list[str] = field(default_factory=list[str])  # names taken by `from x import a, b`

    @property
    def src_feature(self) -> str | None:
        return feature_of(self.src_module)

    @property
    def dst_feature(self) -> str | None:
        return feature_of(self.dst_module)

    @property
    def private_names(self) -> list[str]:
        out = [n for n in self.names if _is_private(n)]
        out += [p for p in self.dst_module.split(".")[2:] if _is_private(p)]
        return out


def _is_private(name: str) -> bool:
    return name.startswith("_") and not (name.startswith("__") and name.endswith("__"))


def feature_of(module: str) -> str | None:
    parts = module.split(".")
    if len(parts) >= 2 and parts[0] == "features":
        return parts[1]
    return None


def _module_name(rel_path: str) -> tuple[str, bool]:
    """Dotted module name of a .py file relative to backend/, and whether it is a package init."""
    parts = rel_path[:-3].split("/")
    is_pkg = parts[-1] == "__init__"
    if is_pkg:
        parts = parts[:-1]
    return ".".join(parts), is_pkg


def _resolve_relative(module: str, is_pkg: bool, level: int, target: str | None) -> str:
    base = module.split(".")
    if not is_pkg:
        base = base[:-1]
    if level > 1:
        base = base[: len(base) - (level - 1)]
    return ".".join(base + ([target] if target else []))


def _scanned(folders: list[str]) -> list[str]:
    kept: list[str] = []
    for name in folders:
        if name not in _SKIP_DIRS and not name.startswith("."):
            kept.append(name)
    return kept


def iter_py_files(backend: str) -> Iterable[str]:
    for root, dirs, files in os.walk(backend):
        dirs[:] = sorted(_scanned(dirs))
        for name in sorted(files):
            if name.endswith(".py"):
                yield os.path.relpath(os.path.join(root, name), backend).replace(os.sep, "/")


def scan_file(backend: str, rel_path: str, known_modules: set[str]) -> list[Edge]:
    module, is_pkg = _module_name(rel_path)
    with open(os.path.join(backend, rel_path), encoding="utf-8", errors="replace") as fh:
        source = fh.read()
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # SyntaxWarning of the scanned code is not ours
            tree = ast.parse(source, filename=rel_path)
    except SyntaxError:
        return []
    edges: list[Edge] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                edges.append(Edge(module, alias.name, rel_path, node.lineno))
        elif isinstance(node, ast.ImportFrom):
            target = node.module or ""
            if node.level:
                target = _resolve_relative(module, is_pkg, node.level, node.module)
            names = [a.name for a in node.names]
            # `from features.x import submodule` targets the submodule itself.
            subs = [n for n in names if f"{target}.{n}" in known_modules]
            plain = [n for n in names if n not in subs]
            for sub in subs:
                edges.append(Edge(module, f"{target}.{sub}", rel_path, node.lineno))
            if plain or not subs:
                edges.append(Edge(module, target, rel_path, node.lineno, plain))
    return edges


def scan(backend: str) -> list[Edge]:
    files = list(iter_py_files(backend))
    known = {_module_name(f)[0] for f in files}
    edges: list[Edge] = []
    for rel in files:
        edges.extend(scan_file(backend, rel, known))
    return edges


def feature_list(backend: str) -> list[str]:
    root = os.path.join(backend, "features")
    found: list[str] = []
    for name in os.listdir(root):
        folder = os.path.join(root, name)
        if os.path.isfile(os.path.join(folder, "__init__.py")) or _has_py(folder):
            found.append(name)
    return sorted(found)


def _has_py(path: str) -> bool:
    return os.path.isdir(path) and any(f.endswith(".py") for f in os.listdir(path))


def cross_feature(edges: list[Edge]) -> list[Edge]:
    crossing: list[Edge] = []
    for edge in edges:
        if not edge.src_feature or not edge.dst_feature:
            continue
        if edge.src_feature != edge.dst_feature:
            crossing.append(edge)
    return crossing


def strongly_connected(graph: dict[str, set[str]]) -> list[list[str]]:
    """Tarjan SCC, iterative; returns groups of size >= 2, sorted."""
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    stack: list[str] = []
    on_stack: set[str] = set()
    groups: list[list[str]] = []
    counter = 0
    nodes = set(graph)
    for targets in graph.values():
        nodes |= targets
    for start in sorted(nodes):
        if start in index:
            continue
        work = [(start, iter(sorted(graph.get(start, ()))))]
        index[start] = low[start] = counter
        counter += 1
        stack.append(start)
        on_stack.add(start)
        while work:
            node, children = work[-1]
            advanced = False
            for child in children:
                if child not in index:
                    index[child] = low[child] = counter
                    counter += 1
                    stack.append(child)
                    on_stack.add(child)
                    work.append((child, iter(sorted(graph.get(child, ())))))
                    advanced = True
                    break
                if child in on_stack:
                    low[node] = min(low[node], index[child])
            if advanced:
                continue
            work.pop()
            if work:
                low[work[-1][0]] = min(low[work[-1][0]], low[node])
            if low[node] == index[node]:
                group: list[str] = []
                while True:
                    member = stack.pop()
                    on_stack.discard(member)
                    group.append(member)
                    if member == node:
                        break
                if len(group) > 1:
                    groups.append(sorted(group))
    return sorted(groups)


def build_report(backend: str) -> dict[str, Any]:
    edges = scan(backend)
    features = feature_list(backend)
    cross = cross_feature(edges)
    pair_count: dict[tuple[str, str], int] = defaultdict(int)
    for e in cross:
        pair_count[(cast("str", e.src_feature), cast("str", e.dst_feature))] += 1
    graph: dict[str, set[str]] = defaultdict(set)
    for src, dst in pair_count:
        graph[src].add(dst)
    cycles_2: list[tuple[str, str]] = []
    for a, b in sorted(pair_count):
        if a < b and (b, a) in pair_count:
            cycles_2.append((a, b))
    inbound_outside: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for e in edges:
        if e.dst_feature and not e.src_feature:
            inbound_outside[e.dst_feature][e.src_module.split(".")[0]] += 1
    targets: dict[str, int] = defaultdict(int)
    for e in edges:
        if e.dst_feature and e.src_feature != e.dst_feature:
            targets[e.dst_module] += 1
    return {
        "features": features,
        "top_targets": sorted(targets.items(), key=lambda x: (-x[1], x[0])),
        "cross": cross,
        "pair_count": dict(pair_count),
        "sccs": strongly_connected(graph),
        "cycles_2": cycles_2,
        "private": [e for e in cross if e.private_names],
        "inbound_outside": {k: dict(v) for k, v in inbound_outside.items()},
    }


def _counts(items: list[tuple[str, int]]) -> str:
    return ", ".join(f"{k}:{v}" for k, v in items) or "-"


def render_markdown(report: dict[str, Any], label: str = "") -> str:
    feats = report["features"]
    cross: list[Edge] = report["cross"]
    pairs = report["pair_count"]
    out: list[str] = []
    out.append(f"# Cross-feature imports{(' - ' + label) if label else ''}")
    out.append("")
    out.append("Generated by `tools/module_map/module_map.py` (static AST scan of backend/, tests excluded,")
    out.append("lazy imports inside functions included). Do not edit by hand: rerun the script.")
    out.append("")
    out.append(f"- cross-feature import statements: {len(cross)}")
    out.append(f"- feature pairs linked: {len(pairs)}")
    out.append(f"- two-way pairs (direct cycles): {len(report['cycles_2'])}")
    out.append(f"- private names crossed: {len(report['private'])} statements")
    out.append("")

    out.append("## Per feature")
    out.append("| feature | out (imports of others) | in (imported by features) | in from outside features/ |")
    out.append("|---|---|---|---|")
    for f in feats:
        outs = sorted(((d, n) for (s, d), n in pairs.items() if s == f), key=lambda x: (-x[1], x[0]))
        ins = sorted(((s, n) for (s, d), n in pairs.items() if d == f), key=lambda x: (-x[1], x[0]))
        outside = report["inbound_outside"].get(f, {})
        out.append(
            f"| {f} | {_counts(outs)} | {_counts(ins)} | "
            f"{_counts(sorted(outside.items(), key=lambda x: (-x[1], x[0])))} |"
        )
    out.append("")

    out.append("## Most imported feature modules (from outside their feature)")
    out.append("Hidden shared libs show up here: a module many features need belongs in a core lib.")
    out.append("")
    for mod, n in report["top_targets"][:20]:
        out.append(f"- {n} `{mod}`")
    out.append("")

    out.append("## Cycles")
    if report["cycles_2"]:
        out.append("Two-way pairs: " + ", ".join(f"{a} <-> {b}" for a, b in report["cycles_2"]))
    else:
        out.append("Two-way pairs: none")
    out.append("")
    if report["sccs"]:
        out.append("Strongly connected groups (every feature reaches every other):")
        for g in report["sccs"]:
            out.append(f"- {len(g)}: {', '.join(g)}")
    else:
        out.append("Strongly connected groups: none")
    out.append("")

    out.append("## Private names crossed")
    if not report["private"]:
        out.append("none")
    for e in sorted(report["private"], key=lambda e: (e.path, e.line)):
        out.append(f"- `{e.path}:{e.line}` -> `{e.dst_module}` {', '.join(e.private_names)}")
    out.append("")

    out.append("## Cross-feature imports to cut (by source feature)")
    by_src: dict[str, list[Edge]] = defaultdict(list)
    for e in cross:
        by_src[cast("str", e.src_feature)].append(e)
    for f in sorted(by_src):
        out.append(f"### {f} ({len(by_src[f])})")
        for e in sorted(by_src[f], key=lambda e: (e.dst_feature, e.path, e.line)):
            names = f" ({', '.join(e.names)})" if e.names else ""
            out.append(f"- `{e.path}:{e.line}` -> `{e.dst_module}`{names}")
        out.append("")
    return "\n".join(out).rstrip() + "\n"


def render_json(report: dict[str, Any]) -> str:
    def edge(e: Edge) -> dict[str, Any]:
        d = asdict(e)
        d.update(src_feature=e.src_feature, dst_feature=e.dst_feature, private_names=e.private_names)
        return d

    return json.dumps(
        {
            "features": report["features"],
            "cross": [edge(e) for e in report["cross"]],
            "pair_count": [[s, d, n] for (s, d), n in sorted(report["pair_count"].items())],
            "top_targets": report["top_targets"],
            "cycles_2": report["cycles_2"],
            "sccs": report["sccs"],
            "inbound_outside": report["inbound_outside"],
        },
        indent=2,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=cast("str", __doc__).splitlines()[0])
    parser.add_argument("--backend", default=_DEFAULT_BACKEND, help="backend/ folder to scan")
    parser.add_argument("--out", help="write the report to this file instead of stdout")
    parser.add_argument("--json", action="store_true", help="JSON instead of markdown")
    parser.add_argument("--label", default="", help="text added to the markdown title (date, commit)")
    args = parser.parse_args(argv)
    report = build_report(os.path.abspath(args.backend))
    text = render_json(report) if args.json else render_markdown(report, args.label)
    if args.out:
        with open(args.out, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
    else:
        cast("TextIOWrapper", sys.stdout).reconfigure(encoding="utf-8")
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
