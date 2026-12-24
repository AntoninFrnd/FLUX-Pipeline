"""What is wrong in a page: errors stop the save, warnings are shown."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, cast

# The YAML emitters are the ones of flows, so pages and flows are written alike.
from flux_flows.core.model import (
    FIELD_ID_RE,
    Flow,
)
from flux_flows.core.pages import (
    BUILTIN_KIND,
    DATA_KINDS,
    DATA_SOURCE_KINDS,
    DATE_TYPES,
    MAX_ROW,
    VALUE_KINDS,
    DataSpec,
    Page,
    Widget,
    folders,
    iter_widgets,
    page_rows,
    suggest_id,
)

# -- validation (04 §8) -------------------------------------------------------

ERROR, WARNING = "error", "warning"

_WHY = {
    "P_ID_INVALID": ("les liens passent par les ids", "links go through ids"),
    "P_ID_DUPLICATE": ("un id designe un seul widget", "an id names one widget"),
    "P_FLOW_NOT_FOUND": ("rien a lancer", "nothing to run"),
    "P_FLOW_INACTIVE": ("un bouton ne lance qu'un flow actif (A7)", "a button only runs an active flow (A7)"),
    "P_FLOW_INVALID": ("le moteur refuserait le run", "the engine would refuse the run"),
    "P_SCOPE_MISMATCH": ("les autres postes ne voient pas ce flow", "other computers do not see this flow"),
    "P_OPTIONS_EMPTY": ("rien a choisir", "nothing to choose"),
    "P_ROW_TOO_WIDE": ("grille de 4 colonnes", "4 column grid"),
    "P_NO_BUTTON": ("les champs ne declenchent rien", "the fields trigger nothing"),
    "P_PUBLISH_NO_EVENT": ("le panneau ne peut rien lancer", "the panel cannot run anything"),
    "P_SOURCE_MISSING": ("le widget n'a rien a montrer", "the widget has nothing to show"),
    "P_SOURCE_NOT_FOUND": ("le widget n'a rien a montrer", "the widget has nothing to show"),
    "P_SOURCE_KIND": ("le widget ne sait pas lire ces donnees", "the widget cannot read this data"),
    "P_FIELD_NOT_FOUND": ("le widget lirait un champ vide", "the widget would read an empty field"),
    "P_FIELD_TYPE": ("le widget ne sait pas lire ce champ", "the widget cannot read this field"),
    "P_FIELDS_EMPTY": ("une collection sans champ ne garde rien", "a collection without fields keeps nothing"),
    "P_BOARD_ROW": ("le board prend toute la largeur", "the board takes the full width"),
    "P_OUTPUT_NOT_FOUND": ("le widget n'a rien a montrer", "the widget has nothing to show"),
    "P_DATA_UNUSED": ("collection sans widget", "collection without a widget"),
}


@dataclass
class PageIssue:
    level: str
    code: str
    widget: str | None
    message_fr: str
    message_en: str
    why_fr: str = ""
    why_en: str = ""
    fix: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "level": self.level,
            "code": self.code,
            "widget": self.widget,
            "message_fr": self.message_fr,
            "message_en": self.message_en,
            "why_fr": self.why_fr,
            "why_en": self.why_en,
            "fix": self.fix,
        }


def issue(code: str, widget: str | None, fr: str, en: str, fix: dict[str, Any] | None = None) -> PageIssue:
    level = WARNING if code in ("P_FLOW_INACTIVE", "P_NO_BUTTON", "P_DATA_UNUSED") else ERROR
    why_fr, why_en = _WHY[code]
    return PageIssue(level, code, widget, fr, en, why_fr, why_en, fix)


@dataclass
class FlowInfo:
    """What a page needs to know about a flow it is linked to."""

    scope: str
    flow: Flow
    active: bool = False
    valid: bool | None = None


@dataclass
class PageEnv:
    scope: str | None = None  # scope of the page
    flow_lookup: Callable[[str], FlowInfo | None] | None = None


def _edit_distance(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def _closest(name: str, choices: list[str]) -> str | None:
    best = min(choices, key=lambda c: _edit_distance(name, c), default=None)
    return best if best is not None and _edit_distance(name, best) <= 3 else None


def _check_ids(page: Page, issues: list[PageIssue]) -> None:
    seen: set[str] = set()
    named = [("widget", w.id) for w in iter_widgets(page)] + [("folder", f.id) for f in folders(page)]
    for _what, wid in named:
        if not FIELD_ID_RE.match(wid or ""):
            fixed = suggest_id(wid, seen)
            issues.append(
                issue(
                    "P_ID_INVALID",
                    wid,
                    f"`{wid}` n'est pas un id valide : minuscules, chiffres et _ (ex. {fixed}).",
                    f"`{wid}` is not a valid id: lowercase, digits and _ (e.g. {fixed}).",
                    {"kind": "rename", "args": {"id": wid, "to": fixed}},
                )
            )
        elif wid in seen:
            fixed = suggest_id(wid, seen)
            issues.append(
                issue(
                    "P_ID_DUPLICATE",
                    wid,
                    f"L'id `{wid}` existe deja dans cette page : renomme l'un des deux.",
                    f"The id `{wid}` already exists in this page: rename one of them.",
                    {"kind": "rename", "args": {"id": wid, "to": fixed}},
                )
            )
        seen.add(wid)
    data_seen: set[str] = set()
    for spec in page.data:
        if not FIELD_ID_RE.match(spec.id):
            issues.append(
                issue(
                    "P_ID_INVALID",
                    None,
                    f"Collection : `{spec.id}` n'est pas un id valide.",
                    f"Collection: `{spec.id}` is not a valid id.",
                )
            )
        elif spec.id in data_seen:
            issues.append(
                issue(
                    "P_ID_DUPLICATE",
                    None,
                    f"La collection `{spec.id}` existe deux fois.",
                    f"The collection `{spec.id}` exists twice.",
                )
            )
        data_seen.add(spec.id)
        field_ids = [f.id for f in spec.fields]
        bad: list[str] = []
        for field_id in field_ids:
            if not FIELD_ID_RE.match(field_id) or field_ids.count(field_id) > 1:
                bad.append(field_id)
        if bad:
            issues.append(
                issue(
                    "P_ID_INVALID",
                    None,
                    f"Collection `{spec.id}` : champ(s) {', '.join(sorted(set(bad)))} invalide(s) ou en double.",
                    f"Collection `{spec.id}`: field(s) {', '.join(sorted(set(bad)))} invalid or duplicated.",
                )
            )
        if spec.kind == "records" and not spec.fields:
            issues.append(
                issue(
                    "P_FIELDS_EMPTY",
                    None,
                    f"La collection `{spec.id}` n'a aucun champ.",
                    f"The collection `{spec.id}` has no field.",
                    {"kind": "add_field", "args": {"data": spec.id}},
                )
            )
        for f in spec.fields:
            if f.type == "select" and not f.options:
                issues.append(
                    issue(
                        "P_OPTIONS_EMPTY",
                        None,
                        f"Le champ `{spec.id}.{f.id}` n'a aucune option.",
                        f"The field `{spec.id}.{f.id}` has no option.",
                    )
                )


def _check_rows(page: Page, issues: list[PageIssue]) -> None:
    for row in page_rows(page.layout):
        if len(row) > MAX_ROW:
            issues.append(
                issue(
                    "P_ROW_TOO_WIDE",
                    row[0].id,
                    f"Une ligne a {len(row)} widgets : {MAX_ROW} colonnes au maximum.",
                    f"A row has {len(row)} widgets: {MAX_ROW} columns at most.",
                    {"kind": "split_row", "args": {"widget": row[0].id}},
                )
            )
        if len(row) > 1:
            for w in row:
                if w.kind == "board":
                    issues.append(
                        issue(
                            "P_BOARD_ROW",
                            w.id,
                            f"Le board `{w.id}` doit etre seul sur sa ligne.",
                            f"The board `{w.id}` must be alone in its row.",
                            {"kind": "split_row", "args": {"widget": w.id}},
                        )
                    )


def _flow(env: PageEnv, name: str) -> FlowInfo | None:
    return env.flow_lookup(name) if env.flow_lookup else None


def _check_flow_ref(env: PageEnv, wid: str, name: str, issues: list[PageIssue]) -> FlowInfo | None:
    info = _flow(env, name)
    if env.flow_lookup is None:
        return None
    if info is None:
        issues.append(
            issue(
                "P_FLOW_NOT_FOUND",
                wid,
                f"Le flow `{name}` n'existe plus : choisis un autre flow ou restaure une version.",
                f"The flow `{name}` no longer exists: pick another flow or restore a version.",
                {"kind": "pick_flow", "args": {"widget": wid}},
            )
        )
        return None
    if (env.scope == "team" and info.scope in ("project", "perso")) or (
        env.scope == "project" and info.scope == "perso"
    ):
        issues.append(
            issue(
                "P_SCOPE_MISMATCH",
                wid,
                f"Une page {'d equipe' if env.scope == 'team' else 'de projet'} ne peut pas lancer le flow "
                f"{info.scope} `{name}` : les autres postes ne le voient pas.",
                f"A {env.scope} page cannot run the {info.scope} flow `{name}`: other computers do not see it.",
                {"kind": "pick_flow", "args": {"widget": wid}},
            )
        )
    return info


def _check_buttons(page: Page, env: PageEnv, issues: list[PageIssue]) -> None:
    """Form checks. Which flows a button starts is read from the flows."""
    widgets = list(iter_widgets(page))
    has_data = any(w.kind in DATA_KINDS for w in widgets)
    if not any(w.kind == "button" for w in widgets) and any(w.kind in VALUE_KINDS for w in widgets) and not has_data:
        issues.append(
            issue(
                "P_NO_BUTTON",
                None,
                "Cette page n'a aucun bouton : les champs ne declenchent rien.",
                "This page has no button: the fields trigger nothing.",
                {"kind": "add_button", "args": {}},
            )
        )
    for w in widgets:
        if w.kind == "select" and not w.options:
            issues.append(
                issue(
                    "P_OPTIONS_EMPTY",
                    w.id,
                    f'La liste de choix "{w.label or w.id}" n\'a aucune option.',
                    f'The choice list "{w.label or w.id}" has no option.',
                    {"kind": "add_option", "args": {"widget": w.id}},
                )
            )


def _field_check(
    w: Widget, spec: DataSpec, prop: str, types: tuple[str, ...], issues: list[PageIssue], required: bool = False
) -> None:
    name = getattr(w, prop)
    fields = {f.id: f for f in spec.fields}
    if name is None:
        if required:
            choice = next((f.id for f in spec.fields if f.type in types), None)
            issues.append(
                issue(
                    "P_FIELD_NOT_FOUND",
                    w.id,
                    f"{w.kind} `{w.id}` : choisis le champ `{prop}` de la collection `{spec.id}`.",
                    f"{w.kind} `{w.id}`: pick the `{prop}` field of the collection `{spec.id}`.",
                    {"kind": "set_prop", "args": {"widget": w.id, prop: choice}} if choice else None,
                )
            )
        return
    field = fields.get(name)
    if field is None:
        guess = _closest(name, list(fields))
        issues.append(
            issue(
                "P_FIELD_NOT_FOUND",
                w.id,
                f"La collection `{spec.id}` n'a pas de champ `{name}`." + (f" Tu voulais `{guess}` ?" if guess else ""),
                f"The collection `{spec.id}` has no field `{name}`.",
                {"kind": "set_prop", "args": {"widget": w.id, prop: guess}} if guess else None,
            )
        )
    elif types and field.type not in types:
        issues.append(
            issue(
                "P_FIELD_TYPE",
                w.id,
                f"{w.kind} `{w.id}` : le champ `{name}` est de type {field.type}, attendu {' ou '.join(types)}.",
                f"{w.kind} `{w.id}`: the field `{name}` is {field.type}, expected {' or '.join(types)}.",
            )
        )


def _check_sources(page: Page, env: PageEnv, issues: list[PageIssue]) -> None:
    specs = {d.id: d for d in page.data}
    used: set[str] = set()
    for w in iter_widgets(page):
        if w.kind not in DATA_KINDS:
            continue
        src = w.source
        if src is None:
            issues.append(
                issue(
                    "P_SOURCE_MISSING",
                    w.id,
                    f"{w.kind} `{w.id}` : choisis la source de ses donnees.",
                    f"{w.kind} `{w.id}`: pick its data source.",
                    {"kind": "pick_source", "args": {"widget": w.id}},
                )
            )
            continue
        if src.builtin is not None:
            want_kind = BUILTIN_KIND.get(src.builtin)
            if w.kind != want_kind:
                issues.append(
                    issue(
                        "P_SOURCE_KIND",
                        w.id,
                        f"La source integree `{src.builtin}` va avec le widget {want_kind}.",
                        f"The builtin source `{src.builtin}` goes with the {want_kind} widget.",
                    )
                )
            continue
        if src.flow is not None:
            if w.kind in ("board", "members", "chat"):
                issues.append(
                    issue(
                        "P_SOURCE_KIND",
                        w.id,
                        f"{w.kind} `{w.id}` lit une collection, pas la sortie d'un flow.",
                        f"{w.kind} `{w.id}` reads a collection, not a flow output.",
                    )
                )
                continue
            info = _check_flow_ref(env, w.id, src.flow, issues)
            if info is not None and src.output not in {o.id for o in info.flow.interface.outputs}:
                issues.append(
                    issue(
                        "P_OUTPUT_NOT_FOUND",
                        w.id,
                        f"Le flow `{src.flow}` n'a pas de sortie `{src.output}`.",
                        f"The flow `{src.flow}` has no output `{src.output}`.",
                    )
                )
            continue
        collection = cast("str", src.data)  # a source names exactly one of data, flow, builtin
        spec = specs.get(collection)
        if spec is None:
            guess = _closest(collection, list(specs))
            issues.append(
                issue(
                    "P_SOURCE_NOT_FOUND",
                    w.id,
                    f"La page n'a pas de collection `{src.data}`." + (f" Tu voulais `{guess}` ?" if guess else ""),
                    f"The page has no collection `{src.data}`.",
                    {"kind": "set_source", "args": {"widget": w.id, "data": guess}}
                    if guess
                    else {"kind": "add_data", "args": {"id": src.data}},
                )
            )
            continue
        used.add(spec.id)
        want = DATA_SOURCE_KINDS.get(w.kind)
        if w.kind in ("members", "chat") or (want and spec.kind != want):
            issues.append(
                issue(
                    "P_SOURCE_KIND",
                    w.id,
                    f"{w.kind} `{w.id}` ne sait pas lire la collection {spec.kind} `{spec.id}`.",
                    f"{w.kind} `{w.id}` cannot read the {spec.kind} collection `{spec.id}`.",
                )
            )
            continue
        if w.kind == "feed":
            _field_check(
                w,
                spec,
                "field",
                ("str", "text"),
                issues,
                required=w.field is None and not any(f.id == "text" for f in spec.fields),
            )
            _field_check(w, spec, "group_by", ("str", "select", "user"), issues)
        elif w.kind == "cards":
            _field_check(w, spec, "title", ("str", "text"), issues)
            _field_check(w, spec, "group_by", ("str", "select", "user", "bool"), issues)
        elif w.kind == "calendar":
            _field_check(
                w,
                spec,
                "date",
                DATE_TYPES,
                issues,
                required=w.date is None and not any(f.type in DATE_TYPES for f in spec.fields),
            )
            _field_check(w, spec, "end", DATE_TYPES, issues)
            _field_check(w, spec, "title", ("str", "text"), issues)
        elif w.kind == "table":
            for col in w.columns or []:
                if col not in {f.id for f in spec.fields}:
                    issues.append(
                        issue(
                            "P_FIELD_NOT_FOUND",
                            w.id,
                            f"La collection `{spec.id}` n'a pas de champ `{col}`.",
                            f"The collection `{spec.id}` has no field `{col}`.",
                        )
                    )
    for spec in page.data:
        if spec.id not in used:
            issues.append(
                issue(
                    "P_DATA_UNUSED",
                    None,
                    f"La collection `{spec.id}` n'est affichee par aucun widget.",
                    f"The collection `{spec.id}` is shown by no widget.",
                )
            )


def validate_page(page: Page, env: PageEnv | None = None) -> list[PageIssue]:
    """Every P_* issue of *page* (04 §8). Links to flows are checked when env has a flow_lookup."""
    env = env or PageEnv()
    issues: list[PageIssue] = []
    _check_ids(page, issues)
    _check_rows(page, issues)
    _check_buttons(page, env, issues)
    _check_sources(page, env, issues)
    return issues


def errors(issues: list[PageIssue]) -> list[PageIssue]:
    return [i for i in issues if i.level == ERROR]
