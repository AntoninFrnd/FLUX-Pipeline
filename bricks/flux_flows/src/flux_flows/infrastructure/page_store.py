"""page_store.py — TOOL pages by scope (04_PAGES_TOOL §2, A16).

Layout of a pages folder P (locations.page_roots):
  P/<id>.yml                       the page (one file, no numbered versions)
  P/_history/<id>_<stamp>.yml      the previous file, copied before each overwrite (last 20)
  P/_trash/<id>_<stamp>.yml        deleted pages
  P/_trash/<id>_<stamp>_data/      their shared data (pages_data/<id>/ of that base),
                                   put back together with the page by restore_page
shipped/pages/ holds the read-only templates (menu "Modele"), never listed in TOOL.

rev = hash of the file text. A save sends the rev it loaded: another write since
then = 409 "page modifiee par <artiste>". No rev = a new page: 409 if the id exists.
Writes: append_lock on the page file (safe across machines), temp file + os.replace.
The scope history.jsonl (the one of the flows) gets a page_save / page_delete line.
Rights are checked by the router (rights.ADMIN), never here.
"""

from __future__ import annotations

import hashlib
import shutil
import socket
from collections.abc import Callable, Generator, Mapping
from contextlib import contextmanager, suppress
from datetime import datetime
from pathlib import Path
from typing import Any, TypedDict

from flux_runtime.files import read_shared_text, replace_text
from flux_runtime.json_files import append_jsonl, append_lock, read_jsonl

from flux_flows.core.model import NAME_RE
from flux_flows.core.page_checks import FlowInfo
from flux_flows.core.page_text import dump_page
from flux_flows.core.pages import SCOPES, Page, PageSchemaError, load_page_text
from flux_flows.infrastructure import store
from flux_flows.infrastructure.store import FlowStoreError, free_stamp

SUFFIX = ".yml"
RESOLVE_ORDER = ("project", "team")  # project > team (04 §2)
HISTORY_KEEP = 20


def _root(roots: Mapping[str, Path | None], scope: str) -> Path:
    if scope not in (*SCOPES, "shipped"):
        raise FlowStoreError(f"portee de page inconnue '{scope}' (team ou project)")
    root = roots.get(scope)
    if root is None:
        raise FlowStoreError(f"portee {scope} indisponible (pas de projet ouvert)")
    return Path(root)


def _check_id(page_id: str) -> str:
    if not NAME_RE.match(page_id or ""):
        raise FlowStoreError(f"id de page invalide '{page_id}'")
    return page_id


def page_file(root: Path, page_id: str) -> Path:
    path = Path(root) / f"{_check_id(page_id)}{SUFFIX}"
    resolved, base = path.resolve(), Path(root).resolve()
    if base not in resolved.parents:
        raise FlowStoreError("chemin hors du dossier des pages", 400)
    return path


def rev_of(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:16]


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _history_path(roots: Mapping[str, Path | None], scope: str) -> Path | None:
    # Same file as the flows of the scope: config/extensions/history.jsonl, _flux_setup/flows/history.jsonl.
    root = roots.get(scope)
    if root is None or scope not in SCOPES:
        return None
    return Path(root).parent / "history.jsonl" if scope == "team" else Path(root).parent / "flows" / "history.jsonl"


def _history(roots: Mapping[str, Path | None], scope: str, kind: str, page_id: str, user: str, **extra: str) -> None:
    path = _history_path(roots, scope)
    if path is None:
        return
    append_jsonl(
        path,
        [
            {
                "at": _now(),
                "user": user,
                "host": socket.gethostname(),
                "kind": kind,
                "scope": scope,
                "page": page_id,
                **extra,
            }
        ],
    )


def last_writer(roots: Mapping[str, Path | None], scope: str, page_id: str) -> dict[str, Any]:
    """{by, at} of the last page_save of *page_id* (the 409 message)."""
    path = _history_path(roots, scope)
    if path is None or not path.is_file():
        return {"by": None, "at": None}
    for line in reversed(read_jsonl(path)):
        if line.get("page") == page_id and str(line.get("kind", "")).startswith("page_"):
            return {"by": line.get("user"), "at": line.get("at")}
    return {"by": None, "at": None}


@contextmanager
def _lock(root: Path, page_id: str) -> Generator[None]:
    root.mkdir(parents=True, exist_ok=True)
    with append_lock(page_file(root, page_id)):
        yield


# -- read ---------------------------------------------------------------------


class _Read(TypedDict):
    page: Page | None
    rev: str | None
    error: str | None


def _read(path: Path) -> _Read:
    text = read_shared_text(path)
    try:
        page: Page | None = load_page_text(text)
        error = None
    except PageSchemaError as exc:  # listed with its error so a TD can fix the file
        page, error = None, str(exc)
    return {"page": page, "rev": rev_of(text), "error": error}


def resolve(roots: Mapping[str, Path | None], page_id: str) -> str | None:
    """Scope that wins for *page_id*: project > team."""
    _check_id(page_id)
    for scope in RESOLVE_ORDER:
        root = roots.get(scope)
        if root is not None and page_file(Path(root), page_id).is_file():
            return scope
    return None


def _entry(scope: str, path: Path) -> dict[str, Any]:
    try:
        got = _read(path)
    except OSError as exc:  # one refused file must not empty the whole list
        got = _Read(page=None, rev=None, error=str(exc))
    page = got["page"]
    return {
        "id": path.stem,
        "scope": scope,
        "rev": got["rev"],
        "error": got["error"],
        "label": page.label if page else path.stem,
        "icon": page.icon if page else "wrench",
        "description": page.description if page else "",
        "access": page.access.model_dump() if page and page.access and not page.access.is_everyone() else None,
    }


def _files(root: Path | None) -> list[Path]:
    if root is None or not Path(root).is_dir():
        return []
    found: list[Path] = []
    for path in Path(root).iterdir():
        if path.is_file() and path.suffix == SUFFIX and NAME_RE.match(path.stem):
            found.append(path)
    return sorted(found)


def list_pages(roots: Mapping[str, Path | None]) -> list[dict[str, Any]]:
    """Pages of team and project; a team page hidden by a project page of the same id
    is kept with ``shadowed`` (the editor shows it tagged)."""
    out: list[dict[str, Any]] = []
    winners: set[str] = set()
    for scope in RESOLVE_ORDER:
        for path in _files(roots.get(scope)):
            entry = _entry(scope, path)
            entry["shadowed"] = path.stem in winners
            winners.add(path.stem)
            out.append(entry)
    return out


def list_templates(roots: Mapping[str, Path | None]) -> list[dict[str, Any]]:
    return [_entry("shipped", p) for p in _files(roots.get("shipped"))]


def read_page(roots: Mapping[str, Path | None], scope: str, page_id: str) -> dict[str, Any]:
    """{page, rev, error} of one page; 404 when it is missing, 422 when its file cannot be read."""
    """{page, rev, error} of one page; 404 when it is missing, 422 when its file cannot be read."""
    path = page_file(_root(roots, scope), page_id)
    if not path.is_file():
        raise FlowStoreError(f"page {page_id} introuvable ({scope})", 404)
    got = _read(path)
    if got["page"] is None:
        raise FlowStoreError(f"page {page_id} illisible : {got['error']}", 422, {"rev": got["rev"]})
    return dict(got)


# -- write --------------------------------------------------------------------


def _require_writable(scope: str) -> None:
    if scope not in SCOPES:
        raise FlowStoreError("les modeles livres sont en lecture seule : cree une page depuis le modele", 403)


def _history_files(folder: Path, page_id: str) -> list[Path]:
    # <id>_<stamp>: the stamp starts with a digit, so "team" never takes "team_board_...".
    if not folder.is_dir():
        return []
    found: list[Path] = []
    for path in folder.glob(f"{page_id}_*{SUFFIX}"):
        if path.stem[len(page_id) + 1 :][:1].isdigit():
            found.append(path)
    return sorted(found)


def _keep_history(root: Path, page_id: str, path: Path) -> None:
    folder = root / "_history"
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    replace_text(folder / f"{page_id}_{stamp}{SUFFIX}", read_shared_text(path), newline="\n")
    old = _history_files(folder, page_id)
    for extra in old[:-HISTORY_KEEP]:
        with suppress(OSError):
            extra.unlink()


def save_page(
    roots: Mapping[str, Path | None],
    scope: str,
    page: Page,
    *,
    user: str,
    base_rev: str | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Write *page*; returns {rev, changed}. 409 on a conflicting rev (unless force)."""
    _require_writable(scope)
    root = _root(roots, scope)
    text = dump_page(page, scope=scope)
    with _lock(root, page.id):
        path = page_file(root, page.id)
        exists = path.is_file()
        if exists and not force:
            current = rev_of(read_shared_text(path))
            if base_rev is None:
                raise FlowStoreError(f"la page {page.id} existe deja ({scope})", 409, {"rev": current, "exists": True})
            if base_rev != current:
                who = last_writer(roots, scope, page.id)
                raise FlowStoreError(f"page modifiee par {who['by'] or 'un autre poste'}", 409, {"rev": current, **who})
        if exists:
            old = read_shared_text(path)
            if old == text:
                return {"rev": rev_of(text), "changed": False}
            _keep_history(root, page.id, path)
        replace_text(path, text, newline="\n")
    _history(roots, scope, "page_save", page.id, user, rev=rev_of(text))
    return {"rev": rev_of(text), "changed": True}


def _collections(page: Page | None, per: str | None = None) -> set[str] | None:
    """Collection ids a page declares (None = unreadable page: claims everything)."""
    if page is None:
        return None
    return {d.id for d in page.data if per in (None, d.per)}


def _data_moves(
    roots: Mapping[str, Path | None], scope: str, page_id: str, page: Page | None
) -> list[tuple[Path, str | None, Path]]:
    """(folder, collection, pages folder whose trash takes it) for the shared data of a page being deleted.

    Data lives in <base>/pages_data/<id>/ (page_data.data_base): a project page uses the
    project base, a team page the team base (`per: team`) and the open project's base
    (`per: project`). A project page and a team page with the same id share the project
    folder: then only the collections the other page does not declare are moved."""
    targets = ["project"] if scope == "project" else ["team", "project"]
    other_scope = "team" if scope == "project" else "project"
    moves: list[tuple[Path, str | None, Path]] = []
    for target in targets:
        root = roots.get(target)
        if root is None:
            continue
        folder = Path(root).parent / "pages_data" / page_id
        if not folder.is_dir():
            continue
        other = roots.get(other_scope) if target == "project" else None
        other_file = page_file(Path(other), page_id) if other is not None else None
        if other_file is None or not other_file.is_file():
            moves.append((folder, None, root))
            continue
        kept = _collections(_read(other_file)["page"], "project" if other_scope == "team" else None)
        mine = _collections(page, "project" if scope == "team" else None)
        if kept is None or mine is None:
            continue  # unreadable: keep the shared data as is
        for sub in sorted(mine - kept):
            if (folder / sub).is_dir():
                moves.append((folder / sub, sub, root))
    return moves


def _free(path: Path) -> Path:
    n, out = 1, path
    while out.exists():
        n += 1
        out = path.with_name(f"{path.name}_{n}")
    return out


def _free_stamp(roots: Mapping[str, Path | None], page_id: str) -> str:
    """The trash stamp of a page being deleted: no deleted page of this id has it in any base.

    A page and its data are found back by "<id>_<stamp>" in the trash of every base, so two deleted pages
    (a team and a project page of the same id, or one page deleted, recreated and deleted again) must never
    share a stamp: restoring one would take the other's data, or the second delete would overwrite the first.
    """
    return free_stamp(lambda stamp: _stamp_taken(roots, f"{page_id}_{stamp}"))


def _stamp_taken(roots: Mapping[str, Path | None], stem: str) -> bool:
    """True when a deleted page or its data folder named *stem* sits in the trash of any base."""
    for root in roots.values():
        if root is None:
            continue
        trash = Path(root) / "_trash"
        if (trash / f"{stem}{SUFFIX}").exists() or (trash / f"{stem}_data").exists():
            return True
    return False


def delete_page(roots: Mapping[str, Path | None], scope: str, page_id: str, *, user: str) -> dict[str, Any]:
    """Move the page to <scope>/_trash/<id>_<stamp>.yml and its shared data (board, chat,
    tables) to <pages>/_trash/<id>_<stamp>_data/ of each base it used: a page recreated
    with the same id starts empty, nothing is erased."""
    _require_writable(scope)
    root = _root(roots, scope)
    with _lock(root, page_id):
        path = page_file(root, page_id)
        if not path.is_file():
            raise FlowStoreError(f"page {page_id} introuvable ({scope})", 404)
        stamp = _free_stamp(roots, page_id)
        moved: list[tuple[Path, Path]] = []
        try:
            for source, sub, base in _data_moves(roots, scope, page_id, _read(path)["page"]):
                dest = base / "_trash" / f"{page_id}_{stamp}_data"
                dest = _free(dest / sub if sub else dest)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(source), str(dest))
                moved.append((dest, source))
        except OSError as exc:  # a file still open: undo, keep the page
            for dest, source in reversed(moved):
                shutil.move(str(dest), str(source))
            raise FlowStoreError(f"donnees de la page {page_id} occupees, reessaie ({exc})", 409) from exc
        trash = root / "_trash" / f"{page_id}_{stamp}{SUFFIX}"
        trash.parent.mkdir(parents=True, exist_ok=True)
        path.replace(trash)
    _history(roots, scope, "page_delete", page_id, user)
    return {"trash": str(trash), "data_trash": [str(dest) for dest, _ in moved]}


STAMP_LEN = len("_20261030_120000")


def _trash_id(stem: str) -> str | None:
    """<id>_<YYYYmmdd>_<HHMMSS> -> id (None for anything else in _trash/)."""
    stamp = stem[-STAMP_LEN:]
    if len(stem) <= STAMP_LEN or not stamp[1:9].isdigit() or stamp[9] != "_" or not stamp[10:].isdigit():
        return None
    return stem[:-STAMP_LEN] if NAME_RE.match(stem[:-STAMP_LEN]) else None


def _data_trashes(roots: Mapping[str, Path | None], scope: str, stem: str) -> list[tuple[Path, Path]]:
    """(trash folder, its pages folder) of the data moved with the page *stem*."""
    targets = ["project"] if scope == "project" else ["team", "project"]
    out: list[tuple[Path, Path]] = []
    for target in targets:
        root = roots.get(target)
        if root is None:
            continue
        folder = Path(root) / "_trash" / f"{stem}_data"
        if folder.is_dir():
            out.append((folder, Path(root)))
    return out


def list_trash(roots: Mapping[str, Path | None], scope: str) -> list[dict[str, Any]]:
    """Deleted pages of *scope*, recent first: {file, id, at, label, data, exists}."""
    root = _root(roots, scope)
    folder = root / "_trash"
    if not folder.is_dir():
        return []
    out: list[dict[str, Any]] = []
    for f in folder.iterdir():
        page_id = _trash_id(f.stem) if f.is_file() and f.suffix == SUFFIX else None
        if page_id is None:
            continue
        page = _read(f)["page"]
        out.append(
            {
                "file": f.name,
                "id": page_id,
                "label": page.label if page else page_id,
                "at": datetime.strptime(f.stem[-STAMP_LEN + 1 :], "%Y%m%d_%H%M%S").isoformat(),
                "data": bool(_data_trashes(roots, scope, f.stem)),
                "exists": page_file(root, page_id).is_file(),
            }
        )
    return sorted(out, key=lambda e: e["at"], reverse=True)


def restore_page(roots: Mapping[str, Path | None], scope: str, file: str, *, user: str) -> dict[str, Any]:
    """Put a deleted page back with its data. 409 when the id is taken again, or one of its
    collections exists again: nothing is overwritten (delete or rename the new page first)."""
    _require_writable(scope)
    root = _root(roots, scope)
    source = root / "_trash" / Path(file).name
    page_id = _trash_id(source.stem) if source.suffix == SUFFIX else None
    if page_id is None or not source.is_file():
        raise FlowStoreError(f"{file} introuvable dans la corbeille ({scope})", 404)
    with _lock(root, page_id):
        path = page_file(root, page_id)
        if path.is_file():
            raise FlowStoreError(
                f"une page {page_id} existe deja ({scope}) : supprime-la ou renomme-la avant de restaurer",
                409,
                {"exists": True},
            )
        moves: list[tuple[Path, Path]] = []
        for folder, pages_folder in _data_trashes(roots, scope, source.stem):
            base = pages_folder.parent / "pages_data" / page_id
            for sub in sorted(p for p in folder.iterdir() if p.is_dir()):
                if (base / sub.name).exists():
                    raise FlowStoreError(
                        f"la collection {sub.name} de {page_id} a deja des donnees : rien n'est restaure",
                        409,
                        {"collection": sub.name},
                    )
                moves.append((sub, base / sub.name))
        moved: list[tuple[Path, Path]] = []
        try:
            for src, dest in moves:
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(src), str(dest))
                moved.append((src, dest))
        except OSError as exc:
            for src, dest in reversed(moved):
                shutil.move(str(dest), str(src))
            raise FlowStoreError(f"donnees de {page_id} occupees, reessaie ({exc})", 409) from exc
        for folder, _ in _data_trashes(roots, scope, source.stem):
            with suppress(OSError):
                folder.rmdir()  # emptied above; never removes a non-empty folder
        source.replace(path)
    _history(roots, scope, "page_restore", page_id, user, trash=source.name)
    return {"id": page_id, "rev": rev_of(read_shared_text(path)), "data": [str(dest) for _, dest in moved]}


def list_history(roots: Mapping[str, Path | None], scope: str, page_id: str) -> list[dict[str, Any]]:
    """Copies kept in _history/, recent first: {file, at}."""
    files = reversed(_history_files(_root(roots, scope) / "_history", _check_id(page_id)))
    listed: list[dict[str, Any]] = []
    for copy in files:
        saved_at = datetime.fromtimestamp(copy.stat().st_mtime)
        listed.append({"file": copy.name, "at": saved_at.isoformat(timespec="seconds")})
    return listed


def flow_lookup(flow_roots: Mapping[str, Path | None]) -> Callable[[str], FlowInfo | None]:
    """name -> FlowInfo for validate_page: the winning scope, the active version when the
    flow is active (what a button runs, A7), else its working file."""

    def lookup(name: str) -> FlowInfo | None:
        try:
            scope = store.resolve(flow_roots, name)
            if scope is None:
                return None
            got = store.read_flow(flow_roots, scope, name)
            state = got["state"]
            active = bool(state.get("active") and state.get("active_version"))
            flow = got["flow"]
            if active and scope != "shipped":
                flow = store.read_flow(flow_roots, scope, name, state["active_version"])["flow"]
            return FlowInfo(scope=scope, flow=flow, active=active, valid=state.get("valid"))
        except (FlowStoreError, ValueError):
            return None

    return lookup
