"""An importer whose FLUX does not answer keeps the file it already shows."""

from __future__ import annotations

import unittest
from unittest import mock

from dcc.houdini.hda import flux_importer_hda


class _Parm:
    def __init__(self, value: str = "") -> None:
        self.value = value

    def eval(self) -> str:
        return self.value

    def evalAsString(self) -> str:
        return str(self.value)

    def set(self, value: str) -> None:
        self.value = value


class _Node:
    """Fake importer: every parameter exists."""

    def __init__(self, **values: str) -> None:
        self.parms = {name: _Parm(value) for name, value in values.items()}

    def parm(self, name: str) -> _Parm:
        return self.parms.setdefault(name, _Parm())

    def evalParm(self, name: str) -> str:
        return self.parm(name).eval()


class ImporterOffline(unittest.TestCase):
    def test_resolve_without_flux_keeps_the_import(self) -> None:
        served: dict = {}
        exec(flux_importer_hda._MODULE_FUNCTIONS, served)
        node = _Node(project="proj", source_mode="tokens", resolved_path="/p/hero.usda")

        with mock.patch("urllib.request.urlopen", side_effect=OSError("refused")):
            served["resolve_path"](node)

        self.assertEqual(node.evalParm("resolved_path"), "/p/hero.usda")
        self.assertIn("FLUX injoignable", node.evalParm("status_msg"))


if __name__ == "__main__":
    unittest.main()
