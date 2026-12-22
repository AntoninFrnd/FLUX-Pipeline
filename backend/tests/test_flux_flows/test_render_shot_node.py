# RenderShot (flux_render.flow_nodes): the node plans, warns, sends, and turns the dispatcher's refusals into node errors.

from __future__ import annotations

import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from features.dispatcher import api as dispatcher_door
from flux_flows.nodes import registry
from flux_flows.nodes.contract import NodeError
from flux_render import flow_nodes
from node_packs import plug_node_packs

JOB = SimpleNamespace(title="sh0010", tasks=["a", "b"])
INFO = {"usd": "stage_v002.usda", "output": "render/v001", "frames": [1, 10], "backend": "local", "warnings": ["no LAST"]}


def setUpModule() -> None:  # noqa: N802 (unittest API)
    plug_node_packs()


class RenderShotNode(unittest.TestCase):
    def setUp(self) -> None:
        self.logged: list[str] = []
        self.ctx = SimpleNamespace(
            node_id="n1",
            context={"project": "DEMO", "project_path": "D:/DEMO", "user": "ADAM"},
            log=lambda text, *_level: self.logged.append(text),
        )
        self.node = registry.get_node("dispatcher.render_shot")

    def test_sends_the_planned_job(self) -> None:
        with (
            mock.patch.object(dispatcher_door, "plan_render_shot", return_value=(JOB, INFO)) as plan,
            mock.patch.object(dispatcher_door, "submit", return_value={"job_id": "local:1", "backend": "local"}) as submit,
        ):
            out = self.node.func(self.ctx, {"shot": "0010"}, {"seq": "010", "shot": "0020", "freeze": False})

        asked = plan.call_args.kwargs
        self.assertEqual((asked["seq"], asked["shot"], asked["freeze"], asked["dry"]), ("010", "0010", False, False))
        submit.assert_called_once_with(JOB, Path("D:/DEMO"))
        self.assertEqual((out["job_id"], out["usd"], out["frames"]), ("local:1", "stage_v002.usda", [1, 10]))
        self.assertIn("no LAST", self.logged)

    def test_dry_run_sends_nothing(self) -> None:
        with (
            mock.patch.object(dispatcher_door, "plan_render_shot", return_value=(JOB, INFO)) as plan,
            mock.patch.object(dispatcher_door, "submit") as submit,
        ):
            report = self.node.simulate(self.ctx, {}, {"usd": "a.usd"})
        self.assertTrue(plan.call_args.kwargs["dry"])
        submit.assert_not_called()
        self.assertEqual(report["outputs"]["job_id"], "dry:n1")

    def test_a_refusal_keeps_its_text(self) -> None:
        refusal = dispatcher_door.DispatchError("Plage de frames inconnue")
        with mock.patch.object(dispatcher_door, "plan_render_shot", side_effect=refusal):
            with self.assertRaises(NodeError) as caught:
                self.node.func(self.ctx, {}, {"usd": "a.usd"})
        self.assertEqual((caught.exception.message, caught.exception.code), ("Plage de frames inconnue", "E_DISPATCH"))

    def test_without_a_host_the_node_says_so(self) -> None:
        with mock.patch.object(flow_nodes, "_host", None), self.assertRaises(NodeError):
            self.node.func(self.ctx, {}, {"usd": "a.usd"})


if __name__ == "__main__":
    unittest.main()
