"""The Flows manual (resources/manual/FLUX_Flows.html, Settings > Doc > Flows) is built
from docs/user/flows/*.md by the flux_system brick: the committed HTML must match."""

import unittest

from features.system import api as system_api
from flux_system.core.flows_markdown import NODE_HEADING


@unittest.skipUnless(system_api.FLOWS_DOCS_DIR.is_dir(), "docs/user/flows/ not shipped (frozen build)")
class FlowsDoc(unittest.TestCase):
    def test_html_is_up_to_date(self):
        self.assertTrue(
            system_api.FLOWS_SOURCE.read_text(encoding="utf-8") == system_api.build_flows_manual(),
            "docs/user/flows changed: run `flux system flows-manual` from the repo root and commit the HTML")

    def test_every_node_section_has_a_card(self):
        page = system_api.build_flows_manual()
        md = (system_api.FLOWS_DOCS_DIR / "03_INDEX_NODES.md").read_text(encoding="utf-8")
        types = [m.group(1) for m in map(NODE_HEADING.match, md.splitlines()) if m]
        self.assertGreater(len(types), 0)
        for node_type in types:
            self.assertIn(f'id="n-{node_type}"', page)
            self.assertIn(f'href="#n-{node_type}"', page)


if __name__ == "__main__":
    unittest.main()
