# The Flows engine on its ports: a host without FLUX, a forgotten registration, and the FLUX implementation.

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import node_packs
from core import dcc_instances
from features.dispatcher import api as dispatcher_door
from flow_ports import FluxFolders, plug_flow_ports
from flux_flows.bridges import headless, primitives, session, softs
from flux_flows.core import pages, ports, resolver
from flux_flows.infrastructure import hosts, locations, switch
from flux_flows.nodes import common
from flux_flows.services import board_mentions, check_net, engine, rights


class ForgottenHost(unittest.TestCase):
    """No silent default: the callers that swallow every error of the host still report a missing one."""

    def setUp(self) -> None:
        patch = mock.patch.object(ports, "_plugged", None)
        patch.start()
        self.addCleanup(patch.stop)

    def test_every_entry_says_it(self) -> None:
        comment = [{"op": "put", "fields": {"type": "comment", "text": "@BOB"}}]
        calls = {
            "roots_for": lambda: locations.roots_for(user="ADAM", project=None),
            "team_nodes_dir": locations.team_nodes_dir,
            "lock_path": hosts.lock_path,
            "base_context": lambda: engine.base_context("ADAM", "DEMO", "flow", "run"),
            "resolver": lambda: resolver.resolve("$FLUX/x", {}, path_field=True),
            "default_env": check_net.default_env,
            "publish_engine": lambda: switch.publish_engine("DEMO"),
            "current_rights": rights.current_rights,
            "page_for": lambda: pages.page_for(pages.Access(users=["OLD"]), "NEW"),
            "launch": lambda: primitives.launch("maya"),
            "find_mayapy": headless.find_mayapy,
            "as_path": lambda: common.as_path(None, "$FLUX/x"),
            "port_range": lambda: softs.port_range("maya"),
            "notify_comments": lambda: board_mentions.notify_comments(comment, "ADAM", "DEMO", "board"),
        }
        for name, call in calls.items():
            with self.subTest(name), self.assertRaises(ports.PortsNotPluggedError):
                call()


class HostWithoutFlux(unittest.TestCase):
    def test_the_engine_reads_only_its_host(self) -> None:
        root = Path(tempfile.gettempdir()) / "other_pipe"
        folders = SimpleNamespace(
            config_dir=lambda: root / "team",
            project_setup_dir=lambda project: root / project / "setup",
            user_dir=lambda user: root / "people" / user,
        )
        artists = SimpleNamespace(
            current_user=lambda: "LEA", user_settings=lambda user: {"flows_td": True}, renamed=lambda: {"OLD": "LEA"}
        )
        settings = SimpleNamespace(
            project_config=lambda project: {"publish_engine": "v2"}, dcc_port_ranges=lambda: {"Maya": (9000, 2)}
        )
        unused = mock.Mock()
        others = dict.fromkeys(("mentions", "programs", "archive", "jobs", "roles", "chat"), unused)
        host = ports.FlowPorts(folders, settings, artists, **others)
        with mock.patch.object(ports, "_plugged", host):
            roots = locations.roots_for(user="LEA", project="DEMO")
            self.assertEqual(roots["team"], root / "team" / "extensions" / "flows")
            self.assertEqual(roots["project"], root / "DEMO" / "setup" / "flows")
            self.assertEqual(roots["perso"], root / "people" / "LEA" / "flows")
            self.assertTrue(rights.current_rights()["td"])
            self.assertEqual(switch.publish_engine("DEMO"), "v2")
            self.assertTrue(pages.page_for(pages.Access(users=["OLD"]), "lea"))
            self.assertFalse(pages.page_for(pages.Access(users=["TOM"]), "lea"))
            self.assertEqual(softs.port_range("maya"), range(9000, 9002))
            self.assertEqual(softs.port_range("houdini"), range(0))


class FluxHost(unittest.TestCase):
    def test_a_refused_job_keeps_its_text(self) -> None:
        job = ports.FlowJob("t", "ADAM", "DEMO", None, tasks=[], priority=100, metadata={})
        refusal = dispatcher_door.DispatchError("no program declared")
        with (
            mock.patch.object(dispatcher_door, "submit", side_effect=refusal),
            self.assertRaisesRegex(ports.JobRefusedError, "no program declared"),
        ):
            ports.plugged_ports().jobs.send(job)

    def test_a_lost_instance_keeps_its_text(self) -> None:
        lost = dcc_instances.InstanceLostError("choose another one")
        running = [{"port": 48884, "pid": 3}]
        with (
            mock.patch.object(dcc_instances, "resolve_port", side_effect=lost),
            self.assertRaisesRegex(session.BridgeError, "choose another one"),
        ):
            session.find_instance("houdini", instances=running)

    def test_the_node_packs_bring_the_ports(self) -> None:
        with mock.patch.object(ports, "_plugged", None):
            node_packs.plug_node_packs()
            self.assertIsInstance(ports.plugged_ports().folders, FluxFolders)

    def test_a_missing_root_only_leaves_the_shipped_flows(self) -> None:
        with mock.patch("core.paths.get_flux_root", return_value=None):
            roots = locations.roots_for(user="ADAM", project="DEMO")
            self.assertIsNone(locations.team_nodes_dir())
            self.assertIsNone(hosts.lock_path())
        self.assertEqual(roots, {"shipped": locations.shipped_dir(), "team": None, "project": None, "perso": None})

    def test_an_old_name_in_a_comment_reaches_the_artist_once(self) -> None:
        text = "@old @New @adam @nobody"
        with (
            mock.patch("features.activity.api.get_user_list", return_value=["ADAM", "NEW"]),
            mock.patch("features.activity.api.load_aliases", return_value={"OLD": "NEW"}),
            mock.patch("features.notify.api.on_mentions") as notified,
        ):
            plug_flow_ports()
            self.assertTrue(ports.plugged_ports().mentions.notify(text, "ADAM", "DEMO", "board"))
            self.assertFalse(ports.plugged_ports().mentions.notify("@adam", "ADAM", "DEMO", "board"))
        notified.assert_called_once_with("ADAM", ["NEW"], "DEMO", "mention", "board", "board", text)


if __name__ == "__main__":
    unittest.main()
