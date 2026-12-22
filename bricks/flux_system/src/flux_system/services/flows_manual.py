"""Build the Flows manual (resources/manual/FLUX_Flows.html) from docs/user/flows/*.md.

The Markdown files are the single source: the editor's (i) button reads 03_INDEX_NODES.md, Settings > Doc > Flows
shows this HTML. The page reuses the <style> of FLUX_Manuel.html so both manuals look the same.

Dev command, from the repo root, after any change in docs/user/flows/: `flux system flows-manual` (or
`python -m flux_system flows-manual`); backend/tests/system/test_flows_doc.py fails while the HTML is out of date.
"""

from __future__ import annotations

import html
import re
from pathlib import Path

from flux_system.core.flows_markdown import NODE_HEADING, blocks, inline_html, split_headings
from flux_system.core.flows_page import COVER_TEMPLATE, EXTRA_CSS, FAMILY_COLORS, SCRIPT

TITLE = "FLUX Flows"
MANUAL_STYLE_FILE = "FLUX_Manuel.html"
OUTPUT_FILE = "FLUX_Flows.html"

# (file, part id, part label, chapter id prefix)
PARTS: tuple[tuple[str, str, str, str], ...] = (
    ("01_GLOBAL.md", "global", "Global", "g"),
    ("02_DISPO_ET_A_VENIR.md", "dispo", "Dispo et a venir", "d"),
    ("03_INDEX_NODES.md", "nodes", "Index des nodes", "f"),
)

# One node family: (chapter id, chapter title, [(node type, label)]).
Family = tuple[str, str, list[tuple[str, str]]]

_STYLE_OPEN = "<style>"
_STYLE_CLOSE = "</style>"
_TILES_MARK = "@@TILES@@"
_DEFAULT_COLOR = "var(--acc)"


class FlowsManual:
    """Builds the Flows manual from the Markdown folder, styled like the FLUX manual of the manual folder."""

    def __init__(self, docs_dir: Path, manual_dir: Path) -> None:
        """*docs_dir*: docs/user/flows. *manual_dir*: the folder holding FLUX_Manuel.html and FLUX_Flows.html."""
        self.docs_dir = docs_dir
        self.manual_dir = manual_dir

    @property
    def output(self) -> Path:
        """The HTML file this manual is written to."""
        return self.manual_dir / OUTPUT_FILE

    def build_html(self) -> str:
        """The whole page, from the three Markdown files."""
        style_source = (self.manual_dir / MANUAL_STYLE_FILE).read_text(encoding="utf-8")
        css = style_source[style_source.index(_STYLE_OPEN) + len(_STYLE_OPEN) : style_source.index(_STYLE_CLOSE)]

        nav: list[str] = ['<a class="brand" href="#top">FLUX <small>Flows</small></a>']
        body: list[str] = []
        families: list[Family] = []

        for number, part in enumerate(PARTS, start=1):
            self._add_part(number, part, nav, body, families)

        tiles = "\n".join(_family_tiles(family) for family in families)
        page = "\n\n".join(body).replace(_TILES_MARK, tiles)
        node_count = sum(len(nodes) for _, _, nodes in families)
        cover = COVER_TEMPLATE.replace("@@COUNT@@", str(node_count))

        return (
            '<!doctype html>\n<html lang="fr">\n<head>\n<meta charset="utf-8">\n'
            f"<title>{TITLE}</title>\n<style>{css}{EXTRA_CSS}</style>\n</head>\n"
            '<body id="top">\n<div class="layout">\n<nav class="side">\n'
            + "\n".join(nav)
            + "\n</nav>\n<main>\n\n"
            + cover
            + "\n\n"
            + page
            + '\n\n</main>\n</div>\n<a class="top" href="#top">Haut</a>\n'
            f"<script>{SCRIPT}</script>\n</body>\n</html>\n"
        )

    def write(self) -> Path:
        """Write the page next to the FLUX manual and return its path."""
        self.output.write_text(self.build_html(), encoding="utf-8", newline="\n")
        return self.output

    def _add_part(
        self,
        number: int,
        part: tuple[str, str, str, str],
        nav: list[str],
        body: list[str],
        families: list[Family],
    ) -> None:
        """One Markdown file: its part banner, its intro, then one chapter per ## heading."""
        filename, part_id, part_label, prefix = part
        head, chapters = split_headings((self.docs_dir / filename).read_text(encoding="utf-8"), 2)
        title = next((line[2:].strip() for line in head if line.startswith("# ")), part_label)
        intro = blocks([line for line in head if not line.startswith("# ")])

        nav.append(f'<div class="grp">{number} · {html.escape(part_label)}</div>')
        body.append(
            f'<section class="part" id="{part_id}">\n  <div class="n">PARTIE {number}</div>\n'
            f'  <div class="t">{inline_html(title)}</div>\n</section>'
        )

        if part_id == "nodes":
            body.append(
                f'<section class="chap" id="{prefix}-index">\n<h1>Tous les nodes</h1>\n{intro}\n'
                '<input id="find" class="find" type="search" placeholder="Chercher un node (nom ou type)">\n'
                f"{_TILES_MARK}\n</section>"
            )
            nav.append(f'<a href="#{prefix}-index" data-id="{prefix}-index"><span>≡</span>Tous les nodes</a>')
        elif intro:
            body.append(f'<section class="chap">\n{intro}\n</section>')

        for position, (chapter_title, lines) in enumerate(chapters, start=1):
            chapter_number, name = _split_number(chapter_title)

            if part_id == "nodes":
                types = [match.group(1) for match in map(NODE_HEADING.match, lines) if match]
                chapter_id = f"{prefix}-{types[0].split('.')[0] if types else _slug(name)}"
                section, nodes = _nodes_chapter(chapter_id, name, lines)
                families.append((chapter_id, name, nodes))
                nav.append(_nav_link(chapter_id, str(len(nodes)), html.escape(name)))
                body.append(section)
                continue

            chapter_id = f"{prefix}{chapter_number or position}"
            label = f"{chapter_number}. {name}" if chapter_number else name
            shown_number = html.escape(chapter_number or str(position))
            nav.append(_nav_link(chapter_id, shown_number, inline_html(name)))
            body.append(_chapter(chapter_id, inline_html(label), blocks(lines)))


def _nav_link(chapter_id: str, badge: str, label_html: str) -> str:
    """One entry of the side menu."""
    return f'<a href="#{chapter_id}" data-id="{chapter_id}"><span>{badge}</span>{label_html}</a>'


def _chapter(chapter_id: str, title_html: str, body_html: str) -> str:
    """One chapter section: its title and its body."""
    return f'<section class="chap" id="{chapter_id}">\n<h1>{title_html}</h1>\n{body_html}\n</section>'


def _split_number(title: str) -> tuple[str, str]:
    """ "3. Title" -> ("3", "Title"); a title without a number keeps an empty number."""
    match = re.match(r"^(\d+)\.\s+(.*)$", title)
    if match:
        return match.group(1), match.group(2)
    return "", title


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _node_card(node_type: str, label: str, lines: list[str]) -> str:
    """One node of the index: its label, its type, its description in the family color."""
    family = node_type.split(".", 1)[0]
    find = html.escape(f"{node_type} {label}".lower())
    color = FAMILY_COLORS.get(family, _DEFAULT_COLOR)
    return (
        f'<div class="node" id="n-{node_type}" data-find="{find}" style="--fam:{color}">'
        f'<div class="node-h"><b>{html.escape(label)}</b><code>{node_type}</code></div>\n'
        f"{blocks(lines, example_class=True)}</div>"
    )


def _nodes_chapter(chapter_id: str, title: str, lines: list[str]) -> tuple[str, list[tuple[str, str]]]:
    """One family chapter of the node index: its intro then one card per ### node heading."""
    intro: list[str] = []
    nodes: list[tuple[str, str, list[str]]] = []

    for line in lines:
        match = NODE_HEADING.match(line)
        if match:
            nodes.append((match.group(1), match.group(2).strip(), []))
        elif nodes:
            nodes[-1][2].append(line)
        else:
            intro.append(line)

    cards = "\n".join(_node_card(node_type, label, body) for node_type, label, body in nodes)
    section = _chapter(chapter_id, inline_html(title), f"{blocks(intro)}\n{cards}")
    return section, [(node_type, label) for node_type, label, _ in nodes]


def _family_tiles(family: Family) -> str:
    """The tiles of one family on the "Tous les nodes" page."""
    chapter_id, name, nodes = family
    color = FAMILY_COLORS.get(chapter_id.split("-", 1)[1], _DEFAULT_COLOR)
    find = html.escape(" ".join(f"{node_type} {label}".lower() for node_type, label in nodes))

    tile_html: list[str] = []
    for node_type, label in nodes:
        searchable = html.escape((node_type + " " + label).lower())
        tile_html.append(
            f'<a class="tile fam" style="--fam:{color}" href="#n-{node_type}" '
            f'data-find="{searchable}">'
            f"<span>{html.escape(label)}</span><i>{node_type}</i></a>"
        )
    tiles = "".join(tile_html)
    heading = f'<h2><a href="#{chapter_id}">{html.escape(name)}</a></h2>'
    return f'<div data-find="{find}">{heading}\n<div class="tiles">{tiles}</div></div>'
