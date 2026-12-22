"""The Markdown of docs/user/flows turned into HTML.

The converter only knows what docs/user/flows uses: #, ##, ### headings, paragraphs, "* " and "1. " lists (one nested
level), pipe tables, `code`, **bold**, [links]; a line starting with "<!--" is a note for the doc writers and is
skipped.
"""

from __future__ import annotations

import html
import re
from collections.abc import Callable

# The three source files and where a link to each lands in the page.
LINKS = {"01_GLOBAL.md": "#global", "02_DISPO_ET_A_VENIR.md": "#dispo", "03_INDEX_NODES.md": "#nodes"}
PART_LABELS = {"#global": "Global", "#dispo": "Dispo et a venir", "#nodes": "Index des nodes"}

# "### family.node_name : Label": one node of the index.
NODE_HEADING = re.compile(r"^###\s+([a-z][a-z0-9_]*\.[a-z0-9_]+)\s*:\s*(.+)$")
_LIST_ITEM = re.compile(r"^(\s*)(\*|\d+\.)\s+(.*)$")
_NESTED_INDENT = 2


def inline_html(text: str) -> str:
    """One line of Markdown: `code`, **bold** and [links] to the three source files."""
    out: list[str] = []

    for part in re.split(r"(`[^`]+`)", text):
        if part.startswith("`") and part.endswith("`") and len(part) > 1:
            out.append(f"<code>{html.escape(part[1:-1])}</code>")
            continue

        escaped = html.escape(part, quote=False)
        escaped = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", escaped)
        out.append(re.sub(r"\[([^\]]+)\]\(([^)]+)\)", _link_html, escaped))

    return "".join(out)


def blocks(lines: list[str], example_class: bool = False) -> str:
    """Body Markdown (no # / ## heading) to HTML; ### becomes <h2>."""
    out: list[str] = []
    index = 0

    while index < len(lines):
        line = lines[index]

        if not line.strip() or line.startswith("<!--"):  # blank, or a note for the doc writers
            index += 1
        elif line.startswith("### "):
            out.append(f"<h2>{inline_html(line[4:].strip())}</h2>")
            index += 1
        elif line.startswith("|"):
            end = _run_end(lines, index, lambda text: text.startswith("|"))
            out.append(_table_html(lines[index:end]))
            index = end
        elif _LIST_ITEM.match(line):
            end = _run_end(lines, index + 1, _continues_list)
            out.append(list_html(lines[index:end]))
            index = end
        else:
            end = _run_end(lines, index + 1, _continues_paragraph)
            text = " ".join(part.strip() for part in lines[index:end])
            css_class = ' class="ex"' if example_class and text.startswith("Exemple") else ""
            out.append(f"<p{css_class}>{inline_html(text)}</p>")
            index = end

    return "\n".join(out)


def list_html(lines: list[str]) -> str:
    """A "* " or "1. " list with one nested level; an indented line without a marker continues the item."""
    items: list[tuple[int, bool, str]] = []

    for line in lines:
        match = _LIST_ITEM.match(line)
        if match:
            level = 1 if len(match.group(1)) >= _NESTED_INDENT else 0
            items.append((level, match.group(2) != "*", match.group(3)))
        elif items:
            level, ordered, text = items[-1]
            items[-1] = (level, ordered, text + " " + line.strip())

    out: list[str] = []
    open_tags: list[str] = []

    for level, ordered, text in items:
        while len(open_tags) > level + 1:
            out.append(f"</li></{open_tags.pop()}>")

        if len(open_tags) == level + 1:
            out.append("</li>")

        while len(open_tags) < level + 1:
            tag = "ol" if ordered else "ul"
            open_tags.append(tag)
            out.append(f"<{tag}>")

        out.append(f"<li>{inline_html(text)}")

    while open_tags:
        out.append(f"</li></{open_tags.pop()}>")

    return "".join(out)


def split_headings(markdown: str, level: int) -> tuple[list[str], list[tuple[str, list[str]]]]:
    """Lines before the first heading of *level* and (title, lines) per heading."""
    mark = "#" * level + " "
    head: list[str] = []
    parts: list[tuple[str, list[str]]] = []

    for line in markdown.splitlines():
        if line.startswith(mark):
            parts.append((line[len(mark) :].strip(), []))
        elif parts:
            parts[-1][1].append(line)
        else:
            head.append(line)

    return head, parts


def _link_html(match: re.Match[str]) -> str:
    target = LINKS.get(match.group(2))
    if not target:
        return match.group(1)

    text = PART_LABELS[target] if match.group(1).endswith(".md") else match.group(1)
    return f'<a href="{target}">{text}</a>'


def _split_row(row: str) -> list[str]:
    """The cells of one markdown table row, outer pipes and spaces removed."""
    cells: list[str] = []
    for cell in row.strip().strip("|").split("|"):
        cells.append(cell.strip())
    return cells


def _is_separator_row(cells: list[str]) -> bool:
    """True for the |---|:--:| row that sits under the header."""
    return all(re.fullmatch(r":?-+:?", cell) for cell in cells)


def _row_html(cells: list[str]) -> str:
    """One body row of the table as HTML."""
    return "<tr>" + "".join(f"<td>{inline_html(cell)}</td>" for cell in cells) + "</tr>"


def _table_html(rows: list[str]) -> str:
    cells: list[list[str]] = []
    for row in rows:
        cells.append(_split_row(row))

    body: list[list[str]] = []
    for row in cells[1:]:
        if not _is_separator_row(row):
            body.append(row)

    head = "".join(f"<th>{inline_html(cell)}</th>" for cell in cells[0])
    lines = "".join(_row_html(row) for row in body)
    return f"<table><tr>{head}</tr>{lines}</table>"


def _run_end(lines: list[str], start: int, belongs: Callable[[str], bool]) -> int:
    """Index of the first line from *start* that is not part of the block."""
    end = start
    while end < len(lines) and belongs(lines[end]):
        end += 1
    return end


def _continues_list(line: str) -> bool:
    """A list goes on with another item or an indented continuation line."""
    return bool(line.strip()) and (bool(_LIST_ITEM.match(line)) or line.startswith(" "))


def _continues_paragraph(line: str) -> bool:
    return bool(line.strip()) and not line.startswith(("|", "#", "<!--")) and not _LIST_ITEM.match(line)
