# R1 retakes 3 and 10: the infos output of PublishRequest and OnPublish and the
# data.publish_infos node that splits it. Bodies called directly with a fake ctx.

from __future__ import annotations

import asyncio
import unittest
from types import SimpleNamespace

from flux_flows.nodes import registry
from flux_flows.nodes.contract import NodeError
from flux_flows.core.publish_records import PUBLISH_INFO_KEYS, publish_infos


def _call(node_type, ctx, inputs=None, params=None):
    out = registry.get_node(node_type).func(ctx, dict(inputs or {}), dict(params or {}))
    return asyncio.run(out) if asyncio.iscoroutine(out) else out


def _ctx(interface=None, payload=None):
    return SimpleNamespace(interface=dict(interface or {}), payload=dict(payload or {}),
                           context={"project": "demo", "user": "ADAM"})


class PublishInfosTest(unittest.TestCase):
    def test_asset_and_shot_names(self):
        a = publish_infos("demo_char_hero_rig_rigging_body_v003.ma", project="demo")
        self.assertEqual((a["mode"], a["type"], a["name"], a["step"], a["task"], a["variant"], a["version"], a["soft"]),
                         ("asset", "char", "hero", "rig", "rigging", "body", 3, "maya"))
        s = publish_infos("demo_sq010_sh0020_anim_blocking_main_live.abc")
        self.assertEqual((s["mode"], s["step"], s["task"], s["seq"], s["shot"], s["ep"], s["name"], s["version"]),
                         ("shot", "anim", "blocking", "010", "0020", "", "", None))
        self.assertEqual(s["project"], "demo")                       # from the name when not given
        e = publish_infos("demo_ep001_sq020_sh0010_fx_fx_main_v001.bgeo.sc")
        self.assertEqual((e["ep"], e["seq"], e["shot"], e["file_type"]), ("001", "020", "0010", "cache"))
        self.assertEqual(publish_infos("notes.png")["mode"], "")
        self.assertEqual(set(a), set(PUBLISH_INFO_KEYS))

    def test_publish_request_keeps_values_and_adds_infos(self):
        ctx = _ctx({"name": "demo_char_hero_rig_rigging_main", "format": ".ma", "scope": "scene"}, {"soft": "maya"})
        out = _call("event.publish_request", ctx, params={"soft": "maya"})
        self.assertEqual(out["values"]["scope"], "scene")          # the P6a outputs are unchanged
        self.assertEqual((out["name"], out["soft"]), ("demo_char_hero_rig_rigging_main", "maya"))
        infos = out["infos"]
        self.assertEqual((infos["mode"], infos["step"], infos["name"], infos["soft"], infos["project"], infos["user"]),
                         ("asset", "rig", "hero", "maya", "demo", "ADAM"))
        self.assertIsNone(infos["version"])

    def test_on_publish_gives_infos(self):
        rec = {"file": "demo_sq010_sh0020_anim_blocking_main_v004.abc", "path": "/p/demo_sq010_sh0020_anim_blocking_main_v004.abc", "user": "ADAM", "version": 4}
        out = _call("event.on_publish", _ctx(payload={"publish": rec, "project": "demo"}))
        self.assertEqual((out["infos"]["mode"], out["infos"]["shot"], out["infos"]["version"]), ("shot", "0020", 4))
        dry = _call("event.on_publish", _ctx())                     # editor Run: an example publish
        self.assertEqual(dry["infos"]["mode"], "asset")
        self.assertEqual((dry["publish"]["user"], dry["infos"]["user"]), ("ADAM", "ADAM"))   # T1: {user} resolves

    def test_run_by_hand_says_when_the_filters_refuse_the_example(self):
        logs = []
        ctx = _ctx()
        ctx.log = lambda text, level="info": logs.append((level, text))
        _call("event.on_publish", ctx, params={"step": "anim"})     # the example is a rig publish
        self.assertEqual([lv for lv, _ in logs], ["warn"])
        logs.clear()
        _call("event.on_publish", ctx, params={"step": "rig"})
        self.assertEqual(logs, [])

    def test_soft_sent_by_the_publisher_wins_over_the_extension(self):
        from flux_flows.core import hooks

        signal = {"user": "ADAM", "filename": "demo_char_hero_geo_modeling_main_v002.abc", "project": "demo",
                  "dest_folder": ""}
        self.assertEqual(hooks.publish_payload(signal)["publish"]["soft"], "")       # .abc: no soft from the extension
        sent = hooks.publish_payload({**signal, "soft": "maya"})
        self.assertEqual((sent["publish"]["soft"], sent["infos"]["soft"]), ("maya", "maya"))
        self.assertTrue(hooks.wants({"soft": "maya"}, sent["publish"], sent["infos"]))

    def test_node_splits_infos_record_and_path(self):
        infos = publish_infos("demo_char_hero_rig_rigging_main_v003.ma", project="demo")
        out = _call("data.publish_infos", _ctx(), {"infos": infos})
        self.assertEqual((out["mode"], out["step"], out["name"], out["project"], out["version"]),
                         ("asset", "rig", "hero", "demo", 3))
        rec = {"path": "/p/demo_sq010_sh0020_anim_blocking_main_v002.abc", "file": "demo_sq010_sh0020_anim_blocking_main_v002.abc", "user": "ADAM", "version": 2}
        self.assertEqual(_call("data.publish_infos", _ctx(), {"infos": rec})["seq"], "010")
        self.assertEqual(_call("data.publish_infos", _ctx(),
                               {"infos": "demo_props_tree_geo_modeling_main_live.usd"})["name"], "tree")
        with self.assertRaises(NodeError):
            _call("data.publish_infos", _ctx(), {"infos": None})


if __name__ == "__main__":
    unittest.main()
