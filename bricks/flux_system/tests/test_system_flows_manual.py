"""The Markdown of docs/user/flows turned into the Flows manual page."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from flux_system.core.flows_markdown import blocks, inline_html, list_html, split_headings
from flux_system.services.flows_manual import FlowsManual


class MarkdownTests(unittest.TestCase):
    def test_inline_code_bold_and_links(self):
        self.assertEqual(
            inline_html("a `<b>` **c** [d](02_DISPO_ET_A_VENIR.md) [e](x.md)"),
            'a <code>&lt;b&gt;</code> <b>c</b> <a href="#dispo">d</a> e',
        )

    def test_link_named_after_its_file_shows_the_part_label(self):
        self.assertEqual(inline_html("[03_INDEX_NODES.md](03_INDEX_NODES.md)"), '<a href="#nodes">Index des nodes</a>')

    def test_nested_list(self):
        self.assertEqual(
            list_html(["1. one", "   * sub", "2. two"]),
            "<ol><li>one<ul><li>sub</li></ul></li><li>two</li></ol>",
        )

    def test_table_paragraph_and_writer_note(self):
        html = blocks(["<!-- note -->", "| a | b |", "|---|---|", "| 1 | 2 |", "", "text", "more"])
        table = "<table><tr><th>a</th><th>b</th></tr><tr><td>1</td><td>2</td></tr></table>"
        self.assertEqual(html, table + "\n<p>text more</p>")

    def test_example_paragraph_class(self):
        self.assertEqual(blocks(["Exemple : x"], example_class=True), '<p class="ex">Exemple : x</p>')

    def test_split_headings(self):
        head, parts = split_headings("# T\nintro\n## A\na\n## B\nb", 2)
        self.assertEqual(head, ["# T", "intro"])
        self.assertEqual(parts, [("A", ["a"]), ("B", ["b"])])


class FlowsManualTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.docs = root / "docs"
        self.manual_dir = root / "manual"
        self.docs.mkdir()
        self.manual_dir.mkdir()
        (self.manual_dir / "FLUX_Manuel.html").write_text("<style>body{}</style>", encoding="utf-8")
        (self.docs / "01_GLOBAL.md").write_text("# Global\n## 1. Start\ntext", encoding="utf-8")
        (self.docs / "02_DISPO_ET_A_VENIR.md").write_text("# Dispo\n## Now\n* a", encoding="utf-8")
        (self.docs / "03_INDEX_NODES.md").write_text(
            "# Nodes\n## Logic\n### logic.branch : Branch\nSplits.\nExemple : x\n", encoding="utf-8"
        )

    def test_every_node_gets_a_card_and_a_tile(self):
        page = FlowsManual(self.docs, self.manual_dir).build_html()
        self.assertIn('id="n-logic.branch"', page)
        self.assertIn('href="#n-logic.branch"', page)
        self.assertIn("les 1 nodes", page)
        self.assertIn("<style>body{}", page)

    def test_write_lands_next_to_the_flux_manual(self):
        manual = FlowsManual(self.docs, self.manual_dir)
        self.assertEqual(manual.write(), self.manual_dir / "FLUX_Flows.html")
        self.assertEqual(manual.output.read_text(encoding="utf-8"), manual.build_html())


if __name__ == "__main__":
    unittest.main()
