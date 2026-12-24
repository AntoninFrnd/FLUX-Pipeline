"""The FLUX Export node where the FLUX folder is gone: it is created and changed as usual, publishing says why not."""

from __future__ import annotations

import sys
import unittest
from unittest import mock

from dcc.houdini.hda import flux_exporter_hda


class Parm:
    def __init__(self, value):
        self.value = value

    def evalAsString(self):
        return str(self.value)

    def set(self, value):
        self.value = value


class Node:
    """A SOP FLUX Export of an asset, in a format that FLUX publishes by department."""

    def __init__(self):
        values = {"project": "demo", "flux_kind": "asset", "flux_format": "usd", "preview": "", "status_msg": ""}
        self.parms = {name: Parm(value) for name, value in values.items()}

    def parm(self, name):
        return self.parms.get(name)

    def type(self):
        return mock.Mock(**{"category.return_value.name.return_value": "Sop"})

    def path(self):
        return "/obj/geo/flux_exporter"


class ExporterWithoutFluxTests(unittest.TestCase):
    def setUp(self):
        # None in sys.modules makes the import fail, as with a backend folder that does not exist.
        missing = mock.patch.dict(sys.modules, {"dcc.houdini.houdini_publish_button": None})
        missing.start()
        self.addCleanup(missing.stop)
        self.module = {}
        exec(flux_exporter_hda.MODULE_FUNCTIONS, self.module)  # noqa: S102 - what the node runs
        # Nothing answers, and no thread outlives the test.
        self.module["_get"] = lambda *_, **__: {"_offline": True}
        self.module["_prefetch"] = lambda node: None
        self.node = Node()

    def test_created_and_changed_without_an_error(self):
        self.module["on_created"](self.node)
        self.module["on_change"](self.node)
        self.assertIn("FLUX injoignable", self.node.parm("preview").value)

    def test_publish_says_flux_is_needed(self):
        self.module["export_geo"](self.node)
        self.assertEqual(self.node.parm("status_msg").value, "Il faut FLUX sur ce poste pour publier.")


if __name__ == "__main__":
    unittest.main()
