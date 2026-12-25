"""What the FLUX window of Maya and Houdini shows, refuses and asks."""

from __future__ import annotations

import unittest

from dcc.flux_window import exchange

HERO = {"type": "char", "name": "hero"}
SHOT = {"seq": "010", "shot": "0020"}
STEPS = {"model": "geo", "look": "shading", "rig": "rig", "groom": "groom"}


def choice(**changes: object) -> exchange.ExportChoice:
    values = {"project": "demo", "entity": HERO, "step": "geo", "task": "modeling", "format": "abc", **changes}
    return exchange.ExportChoice(**values)


class WindowExchangeTests(unittest.TestCase):
    def test_assets_then_shots(self) -> None:
        entities = exchange.list_entities({"name": {"hero": "char"}, "shot": {"010/0020": {}, "e1/010/0030": {}}})
        self.assertEqual(entities["hero  (char)"], HERO)
        self.assertEqual(entities["010 / 0020"], SHOT)
        self.assertEqual(entities["e1 / 010 / 0030"], {"ep": "e1", "seq": "010", "shot": "0030"})

    def test_the_assembled_usd_comes_first_and_has_no_version(self) -> None:
        formats = {"usd": {"live": "a_live.usd", "v001": "a_v001.usd"}, "abc": {"v001": "a_v001.abc"}}
        product = {"step": "geo", "task": "modeling", "variant": "old", "element": "", "formats": formats}
        assembled, usd, abc = exchange.import_lines({"assembled": "a.usda", "products": [product]}, HERO)

        self.assertEqual((assembled.label, assembled.path_of("")), ("Asset assemblé", "a.usda"))
        self.assertEqual(
            (usd.label, usd.shown_version, usd.path_of("v001")), ("geo · modeling · old", "live", "a_v001.usd")
        )
        self.assertEqual(abc.path_of("live"), "a_v001.abc")

    def test_departments(self) -> None:
        self.assertEqual(exchange.department_of(HERO, "shading", STEPS), "look")
        self.assertEqual(exchange.department_of(HERO, "groom", STEPS), "groom")
        self.assertEqual(exchange.department_of(HERO, "cfx", STEPS), "")
        self.assertEqual(exchange.department_of(SHOT, "cfx", STEPS), "cfx")
        self.assertEqual(exchange.department_of(SHOT, "anim", STEPS), "anim")
        self.assertEqual(exchange.department_of(SHOT, "layout", STEPS), "")

    def test_what_stops_a_publish(self) -> None:
        self.assertEqual(exchange.problem_of("maya", choice(), ""), "")
        self.assertIn("tâche", exchange.problem_of("maya", choice(task=""), ""))
        self.assertIn("nœud", exchange.problem_of("houdini", choice(), ""))
        self.assertIn("élément", exchange.problem_of("maya", choice(entity=SHOT, step="anim"), "anim"))
        self.assertIn("élément", exchange.problem_of("houdini", choice(entity=SHOT, step="cfx"), "cfx"))

    def test_maya_writes_the_scene_when_nothing_is_selected(self) -> None:
        _route, body = exchange.file_request("maya", choice(format="ma", frames=(1, 10)), "base", 7001)
        self.assertEqual((body["scope"], body["frame_range"], body["port"]), ("scene", None, 7001))
        _route, body = exchange.file_request("maya", choice(selection=["|hero"], frames=(1, 10)), "base", 7001)
        self.assertEqual((body["scope"], body["frame_range"]), ("selection", [1, 10, 1]))

    def test_houdini_writes_the_selected_node(self) -> None:
        route, body = exchange.file_request("houdini", choice(selection=["/obj/hero"]), "base", 8100)
        self.assertEqual(route, "/dcc/houdini/exporter/export")
        self.assertEqual((body["source_path"], body["name"], body["houdini_port"]), ("/obj/hero", "hero", 8100))


if __name__ == "__main__":
    unittest.main()
