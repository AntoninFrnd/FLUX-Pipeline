"""pages.py — the TOOL page YAML schema and its validation (04_PAGES_TOOL §2, §3, §8, ADR 0066).

A page is the interface of one or more flows: a grid (folder > row > widget, 0057
n°13). Form widgets SEND values to a flow; data widgets SHOW records of a source
(a data collection of the page, the last run of a flow, or a builtin source) and
the board widget holds a free surface inside its own row (ADR 0066).

Same rules as model.py for flows:
  * strict pydantic schema (``extra="forbid"``) + per kind props: a typo fails with
    the field path;
  * the model checks the SHAPE; ids, links to flows, sources and types are reported
    by ``validate_page`` (codes P_*) so a page the editor saved always reloads;
  * ``scope`` is written by the store for humans and ignored on read;
  * our own emitter, one widget per line, stable key order.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any, Literal, cast

import yaml
from pydantic import BaseModel, ConfigDict, ValidationError, model_validator

# The YAML emitters are the ones of flows, so pages and flows are written alike.
from flux_flows.core.model import (
    NAME_RE,
)
from flux_flows.core.ports import plugged_ports

PAGE_FORMAT = 1
MAX_BYTES = 512 * 1024
MAX_WIDGETS = 300
MAX_ROW = 4
LABEL_MAX = 80
MAX_DEPTH = 4  # folders inside folders
SCOPES = ("team", "project")  # no perso page (A16)
PAGE_SCOPES = (*SCOPES, "shipped")

# Kind -> its own props (04 §3). Common props are in COMMON_PROPS.
FORM_KINDS = ("button", "float", "int", "text", "path", "dir", "toggle", "select", "list")
DECOR_KINDS = ("separator", "label")
DATA_KINDS = ("feed", "table", "cards", "calendar", "members", "board", "chat")
KINDS = FORM_KINDS + DECOR_KINDS + DATA_KINDS
VALUE_KINDS = tuple(k for k in FORM_KINDS if k != "button")
KIND_PROPS: dict[str, tuple[str, ...]] = {
    "button": ("icon", "confirm"),
    "float": ("min", "max", "step", "unit"),
    "int": ("min", "max", "step"),
    "text": ("multiline", "placeholder", "max_len"),
    "path": ("mode", "filters"),
    "dir": (),
    "toggle": (),
    "select": ("options",),
    "list": ("item",),
    "separator": (),
    "label": ("text",),
    "feed": ("source", "field", "group_by", "height"),
    "table": ("source", "columns", "editable"),
    "cards": ("source", "title", "group_by", "editable"),
    "calendar": ("source", "date", "end", "title"),
    "members": ("source",),
    "board": ("source", "height"),
    "chat": ("source", "height"),  # the project team chat, channels, calls
}
COMMON_PROPS = ("id", "kind", "label", "tooltip", "w")
VALUE_PROPS = ("default", "remember")

# Value type a form widget sends, and the interface types it may feed (04 §3, B3:
# identity or a safe conversion: int -> float, path -> str, dir -> path).
FEEDS: dict[str, tuple[str, ...]] = {
    "float": ("float",),
    "int": ("int", "float"),
    "text": ("str", "pattern"),
    "path": ("path", "str"),
    "dir": ("dir", "path", "str"),
    "toggle": ("bool",),
    "select": ("select", "str"),
    "list": ("list[str]",),
}
# Interface type -> the widget kind a generated form uses (04 §7).
KIND_FOR_TYPE = {
    "float": "float",
    "int": "int",
    "bool": "toggle",
    "str": "text",
    "pattern": "text",
    "path": "path",
    "dir": "dir",
    "select": "select",
    "list[str]": "list",
}

# Data collections.
FIELD_TYPES = ("str", "text", "int", "float", "bool", "date", "datetime", "user", "select", "image", "path")
DATE_TYPES = ("date", "datetime")
# Board schema: flat fields only, so the per field merge never loses a style change.
# v3 adds frames, free drawing (points relative to x / y) and FLUX cards (ref only, read live).
# v4 adds comments and reactions on an object (`target`, one record per author) and a shared timer.
# v5: `locked` = move lock only, `text_locked` = text lock (absent: follows `locked`, old boards);
# the shotboard (grid read live from Production) and its per shot cells (`frame_at`, `frame_at2`).
BOARD_SCHEMA = 5
BOARD_FIELDS = (
    "type",
    "x",
    "y",
    "w",
    "h",
    "z",
    "text",
    "color",
    "image",
    "from",
    "to",
    "shape",
    "stroke",
    "font_size",
    "bold",
    "label",
    "dash",
    "arrow_start",
    "arrow_end",
    "group",
    "locked",
    "points",
    "stroke_width",
    "highlight",
    "ref",
    "target",
    "emoji",
    "ends_at",
    "seconds",
    "text_locked",
    "frame_at",
    "frame_at2",
)
BuiltinSource = Literal["users", "team_chat"]
BUILTIN_SOURCES = ("users", "team_chat")
# A builtin source goes with one widget kind.
BUILTIN_KIND: dict[BuiltinSource, str] = {"users": "members", "team_chat": "chat"}
BUILTIN_KIND_OF: dict[str, BuiltinSource] = {kind: src for src, kind in BUILTIN_KIND.items()}
DATA_SOURCE_KINDS = {"feed": "records", "table": "records", "cards": "records", "calendar": "records", "board": "board"}

# Static routes of /flows/pages: a page cannot take one of these ids.
RESERVED_IDS = frozenset(
    ["validate", "links", "buttons", "link_button", "rename_param", "publish_panel", "templates", "data", "media"]
)
PAGE_ICONS = frozenset(
    [
        "wrench",
        "film",
        "camera",
        "clapperboard",
        "folder",
        "box",
        "package",
        "layers",
        "image",
        "brush",
        "palette",
        "calendar",
        "message-square",
        "users",
        "kanban",
        "layout-dashboard",
        "list-checks",
        "rocket",
        "send",
        "bell",
        "star",
        "zap",
    ]
)


class PageSchemaError(ValueError):
    """The text or document is not a valid page. The message names the field."""


# -- schema -------------------------------------------------------------------


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Option(_Strict):
    value: str
    label: str = ""


class Source(_Strict):
    data: str | None = None  # a collection of this page
    flow: str | None = None  # the last run of a flow ...
    output: str | None = None  # ... and one of its interface outputs
    builtin: BuiltinSource | None = None

    @model_validator(mode="after")
    def _one(self) -> Source:
        given = [k for k in ("data", "flow", "builtin") if getattr(self, k) is not None]
        if len(given) != 1:
            raise ValueError("une source est data, flow (+ output) ou builtin, une seule")
        if (self.output is not None) != (self.flow is not None):
            raise ValueError("'output' va avec 'flow'")
        return self


class Widget(_Strict):
    id: str
    kind: str
    label: str = ""
    tooltip: str = ""
    w: float | None = None
    default: Any = None
    remember: Literal["user", "none"] | None = None
    # button
    icon: str | None = None
    confirm: str | None = None
    # numbers
    min: float | None = None
    max: float | None = None
    step: float | None = None
    unit: str | None = None
    # text
    multiline: bool | None = None
    placeholder: str | None = None
    max_len: int | None = None
    # path
    mode: Literal["open", "save"] | None = None
    filters: list[str] | None = None
    # select / list / label
    options: list[Option] | None = None
    item: Literal["str"] | None = None
    text: str | None = None
    # data widgets
    source: Source | None = None
    field: str | None = None
    group_by: str | None = None
    columns: list[str] | None = None
    editable: bool | None = None
    title: str | None = None
    date: str | None = None
    end: str | None = None
    height: int | None = None

    @model_validator(mode="after")
    def _props(self) -> Widget:
        if self.kind not in KINDS:
            raise ValueError(f"kind '{self.kind}' inconnu (attendu : {', '.join(KINDS)})")
        allowed = set(COMMON_PROPS) | set(KIND_PROPS[self.kind])
        if self.kind in VALUE_KINDS:
            allowed |= set(VALUE_PROPS)
        extra: list[str] = []
        for name in self.model_fields_set:
            if name not in allowed and getattr(self, name) is not None:
                extra.append(name)
        if extra:
            raise ValueError(
                f"{self.kind} '{self.id}' : propriete(s) {', '.join(sorted(extra))} non prise(s) en charge"
            )
        if self.kind == "members" and self.source is None:
            self.source = Source(builtin="users")
        if self.kind == "chat" and self.source is None:
            self.source = Source(builtin="team_chat")
        if self.w is not None and not 0 < self.w <= 12:
            raise ValueError("w : poids entre 0 et 12")
        if self.height is not None and not 120 <= self.height <= 4000:
            raise ValueError("height : entre 120 et 4000 px")
        return self


class Folder(_Strict):
    id: str
    label: str = ""
    mode: Literal["plain", "tabs", "collapsible"] = "plain"


class LayoutItem(_Strict):
    folder: Folder | None = None
    children: list[LayoutItem] | None = None
    row: list[Widget] | None = None

    @model_validator(mode="after")
    def _one(self) -> LayoutItem:
        if (self.folder is None) == (self.row is None):
            raise ValueError("un element de layout est un folder (+ children) ou une row")
        if self.row is not None and self.children is not None:
            raise ValueError("'children' va avec 'folder'")
        if self.folder is not None and self.children is None:
            self.children = []
        if self.row is not None and not self.row:
            raise ValueError("une row vide")
        return self


class DataField(_Strict):
    id: str
    type: str
    label: str = ""
    options: list[Option] | None = None
    required: bool = False

    @model_validator(mode="after")
    def _check(self) -> DataField:
        if self.type not in FIELD_TYPES:
            raise ValueError(f"champ '{self.id}' : type '{self.type}' inconnu (attendu : {', '.join(FIELD_TYPES)})")
        if (self.options is not None) != (self.type == "select"):
            raise ValueError(f"champ '{self.id}' : 'options' va avec le type select, et seulement lui")
        return self


class DataSpec(_Strict):
    id: str
    label: str = ""
    kind: Literal["records", "board"] = "records"
    per: Literal["project", "team"] = "project"  # where the records live
    write: Literal["all", "team_td"] = "all"  # who may add / change records
    fields: list[DataField] = []

    @model_validator(mode="after")
    def _check(self) -> DataSpec:
        if self.kind == "board" and self.fields:
            raise ValueError(f"donnees '{self.id}' : un board a ses champs fixes ({', '.join(BOARD_FIELDS)})")
        return self


# Who a page is meant for (2026-10-30). Empty = everyone. Otherwise a person
# matches when one list names them (OR): by name or by project role. The others do not see
# the page, except who may edit pages, under "Other tools". Departments are gone
# now: an old file's `departments` is dropped on read.
# Roles mirror flux_roles.ROLES (flux_flows imports no feature brick).
ACCESS_ROLES = ("junior", "artist", "lead", "supervisor")
_TOKEN_RE = re.compile(r"^[A-Z0-9_\-]{1,40}$")


class Access(_Strict):
    users: list[str] = []
    roles: list[str] = []

    @model_validator(mode="before")
    @classmethod
    def _drop_departments(cls, data: object) -> object:
        if not isinstance(data, dict) or "departments" not in data:
            return cast("object", data)
        return {k: v for k, v in cast("dict[str, Any]", data).items() if k != "departments"}

    @model_validator(mode="after")
    def _check(self) -> Access:
        names: set[str] = set()
        for user in self.users:
            name = user.strip().upper()
            if name:
                names.add(name)
        self.users = sorted(names)
        bad = [r for r in self.roles if r not in ACCESS_ROLES]
        if bad:
            raise ValueError(f"access.roles : '{bad[0]}' inconnu (attendu : {', '.join(ACCESS_ROLES)})")
        self.roles = [r for r in ACCESS_ROLES if r in self.roles]
        for token in self.users:
            if not _TOKEN_RE.match(token):
                raise ValueError(f"access : '{token}' invalide (lettres, chiffres, _ et -)")
        return self

    def is_everyone(self) -> bool:
        return not (self.users or self.roles)


def page_for(access: Access | None, user: str | None, role: str | None = None) -> bool:
    """True when the page is meant for this person (everyone when *access* is empty)."""
    if access is None or access.is_everyone():
        return True
    user = (user or "").strip().upper()
    if user and user in access.users:
        return True
    if user and access.users:
        # A person picked before a rename keeps access under the new name.
        try:
            renamed = plugged_ports().artists.renamed()
        except (OSError, RuntimeError):
            renamed = dict[str, str]()
        if any(renamed.get(picked) == user for picked in access.users):
            return True
    return bool(role and role in access.roles)


class Page(_Strict):
    page: int
    id: str
    label: str = ""
    icon: str = "wrench"
    scope: str | None = None  # written by the store, ignored on read
    description: str = ""
    access: Access | None = None
    data: list[DataSpec] = []
    layout: list[LayoutItem] = []

    @model_validator(mode="after")
    def _check(self) -> Page:
        if self.page != PAGE_FORMAT:
            raise ValueError(f"format de page {self.page} non pris en charge (attendu {PAGE_FORMAT})")
        if not NAME_RE.match(self.id):
            raise ValueError(
                "id de page invalide : minuscules, chiffres et _, 2 a 41 caracteres, commence par une lettre"
            )
        if self.id in RESERVED_IDS:
            raise ValueError(f"l'id de page '{self.id}' est reserve")
        if len(self.label) > LABEL_MAX:
            raise ValueError(f"libelle trop long (max {LABEL_MAX} caracteres)")
        if self.icon not in PAGE_ICONS:
            raise ValueError(f"icone '{self.icon}' hors liste (attendu : {', '.join(sorted(PAGE_ICONS))})")
        depth = max((d for d, _ in _walk_folders(self.layout)), default=0)
        if depth > MAX_DEPTH:
            raise ValueError(f"{depth} niveaux de dossiers : maximum {MAX_DEPTH}")
        count = sum(1 for _ in iter_widgets(self))
        if count > MAX_WIDGETS:
            raise ValueError(f"{count} widgets : maximum {MAX_WIDGETS}")
        return self


LayoutItem.model_rebuild()


def _walk_folders(items: list[LayoutItem], depth: int = 0) -> Iterator[tuple[int, Folder]]:
    for item in items:
        if item.folder is not None:
            yield depth + 1, item.folder
            yield from _walk_folders(item.children or [], depth + 1)


def page_rows(items: list[LayoutItem]) -> Iterator[list[Widget]]:
    for item in items:
        if item.row is not None:
            yield item.row
        else:
            yield from page_rows(item.children or [])


def iter_widgets(page: Page) -> Iterator[Widget]:
    """Every widget, in layout order."""
    for row in page_rows(page.layout):
        yield from row


def folders(page: Page) -> list[Folder]:
    return [f for _, f in _walk_folders(page.layout)]


# -- read ---------------------------------------------------------------------


def _format_error(exc: ValidationError) -> str:
    parts: list[str] = []
    for err in exc.errors():
        where = ".".join(str(p) for p in err.get("loc", ())) or "page"
        msg = str(err.get("msg", "")).removeprefix("Value error, ")
        parts.append(f"{where} : {msg}")
    return " ; ".join(parts)


def parse_page(data: object) -> Page:
    """Validate a decoded page document. ``scope`` is dropped."""
    if not isinstance(data, dict):
        raise PageSchemaError("une page est un document YAML de type map")
    document = _strip_flow_links(cast("dict[str, Any]", data))
    try:
        page = Page.model_validate(document)
    except ValidationError as exc:
        raise PageSchemaError(_format_error(exc)) from None
    page.scope = None
    return page


def _strip_flow_links(data: dict[str, Any]) -> dict[str, Any]:
    """A page no longer points to flows. on_click and bind of older files are
    dropped (gone at the next save); the flow picks its page with an InputsPageReader."""

    def walk(items: object) -> object:
        if not isinstance(items, list):
            return items
        out: list[object] = []
        for entry in cast("list[object]", items):
            if not isinstance(entry, dict):
                out.append(entry)
                continue
            item = cast("dict[str, Any]", entry)
            if "children" in item:
                item = {**item, "children": walk(item["children"])}
            elif isinstance(item.get("row"), list):
                item = {**item, "row": _without_links(cast("list[object]", item["row"]))}
            out.append(item)
        return out

    return {**data, "layout": walk(data.get("layout"))} if "layout" in data else data


def _without_links(row: list[object]) -> list[object]:
    kept: list[object] = []
    for widget in row:
        if isinstance(widget, dict):
            widget = {k: v for k, v in cast("dict[str, Any]", widget).items() if k not in ("on_click", "bind")}
        kept.append(cast("object", widget))
    return kept


def load_page_text(text: str) -> Page:
    if len(text.encode("utf-8")) > MAX_BYTES:
        raise PageSchemaError(f"fichier trop gros (max {MAX_BYTES // 1024} Ko)")
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise PageSchemaError(f"YAML illisible : {exc}") from None
    return parse_page(data)


# -- ids ----------------------------------------------------------------------

_ACCENTS = str.maketrans(
    "àâäáãéèêëíìîïóòôöõúùûüçñÀÂÄÁÃÉÈÊËÍÌÎÏÓÒÔÖÕÚÙÛÜÇÑ", "aaaaaeeeeiiiiooooouuuucnAAAAAEEEEIIIIOOOOOUUUUCN"
)


def suggest_id(label: str, taken: set[str] | None = None) -> str:
    """Readable id from a label (04 §4): "Dossier de destination" -> dossier_de_destination."""
    text = re.sub(r"[^a-z0-9]+", "_", (label or "").translate(_ACCENTS).lower()).strip("_")
    if not text or not text[0].isalpha():
        text = f"w_{text}" if text else "widget"
    base = text[:41].rstrip("_")
    taken = taken or set()
    candidate, n = base, 2
    while candidate in taken:
        suffix = f"_{n}"
        candidate, n = base[: 41 - len(suffix)] + suffix, n + 1
    return candidate
