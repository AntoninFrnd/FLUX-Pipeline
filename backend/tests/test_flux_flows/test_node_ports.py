# test_node_ports.py - the nodes saved flows rely on: every id with its ports, whatever package ships the node.
#
# node_ports.txt was written from dev before the publish nodes left flux_flows. A node that moves to a pack changes
# nothing here; a node added, removed or given other ports changes its line, on purpose and in the same commit.

from __future__ import annotations

import unittest
from pathlib import Path
from unittest import mock

from flux_flows.services import dcc_nodes
from flux_flows.nodes import registry
from node_packs import plug_node_packs

RECORDED = Path(__file__).with_name("node_ports.txt")


def setUpModule() -> None:  # noqa: N802 (unittest API)
    plug_node_packs()


def _ports(ports) -> str:
    return " ".join(f"{port.name}:{port.type}" for port in ports)


def _line(spec) -> str:
    return f"{spec.type} | {_ports(spec.inputs)} | {_ports(spec.outputs)} | {_ports(spec.params)}"


class NodePorts(unittest.TestCase):
    maxDiff = None

    def test_every_node_keeps_its_id_and_ports(self) -> None:
        # The team nodes of this workstation are not FLUX's.
        self.addCleanup(dcc_nodes.reset_cache)
        with mock.patch.object(dcc_nodes, "_team_dir", return_value=None):
            dcc_nodes.reset_cache()
            nodes = [_line(spec) for spec in registry.all_nodes() if spec.source == "flux"]
        self.assertEqual(nodes, RECORDED.read_text(encoding="utf-8").splitlines())


if __name__ == "__main__":
    unittest.main()
