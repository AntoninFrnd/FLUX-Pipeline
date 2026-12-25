"""FLUX Shot Import node: the menu of a variant set, on a real stage and without Houdini."""

from __future__ import annotations

import unittest
from typing import Any

from dcc.houdini.hda import flux_shot_switch_hda as hda
from pxr import Usd


class _Parm:
    def name(self) -> str:
        return "var_sel1"


class VariantMenu(unittest.TestCase):
    def test_a_retired_variant_is_not_offered(self) -> None:
        stage = Usd.Stage.CreateInMemory()
        prim = stage.DefinePrim("/utah")
        model = prim.GetVariantSets().AddVariantSet("model")
        for name in ("clean", "damaged"):
            model.AddVariant(name)
        model.SetVariantSelection("clean")
        prim.SetCustomDataByKey("retiredVariants", {"model": ["damaged"]})

        self.assertEqual(_menu(stage, "/utah", "model"), ["", "(stage : clean)", "clean", "clean"])


def _menu(stage: Usd.Stage, path: str, variant_set: str) -> list[str]:
    module: dict[str, Any] = {}
    exec(hda.MODULE_FUNCTIONS, module)  # the code that the node holds
    module["ACTIVE_ROW"] = hda.ACTIVE_ROW
    module["_var_rows"] = lambda node: [[path, variant_set]]
    module["_source_stage"] = lambda node: stage
    return module["menu_variant"](None, _Parm())


if __name__ == "__main__":
    unittest.main()
