# test_events_bus.py - core.events: activity emits, the listeners of event_wiring react,
# a failing listener never fails the emitter.

from __future__ import annotations

import unittest
from unittest import mock

from core import events
from features.activity import api as activity_api


class EventsBus(unittest.TestCase):
    def test_listener_gets_the_payload_once_and_can_leave(self) -> None:
        got = []
        events.listen("t_kind", got.append)
        events.listen("t_kind", got.append)
        try:
            events.emit("t_kind", {"a": 1})
        finally:
            events.unlisten("t_kind", got.append)
        events.emit("t_kind", {"a": 2})
        self.assertEqual(got, [{"a": 1}])

    def test_a_failing_listener_never_reaches_the_emitter(self) -> None:
        got = []

        def boom(_payload: dict) -> None:
            raise RuntimeError("boom")

        events.listen("t_fail", boom)
        events.listen("t_fail", got.append)
        try:
            events.emit("t_fail", {"x": 1})
        finally:
            events.unlisten("t_fail", boom)
            events.unlisten("t_fail", got.append)
        self.assertEqual(got, [{"x": 1}])

    def test_publish_reaches_notify_and_flows_through_the_wiring(self) -> None:
        with mock.patch.object(activity_api.Journal, "log_event", return_value=True), \
                mock.patch("features.notify.api.on_publish") as notify, \
                mock.patch("flux_flows.infrastructure.events.publish_done") as flows:
            self.assertTrue(activity_api.log_publish("ADAM", "a_v001.ma", "PROJ", "/x", soft="maya"))
        notify.assert_called_once_with("ADAM", "a_v001.ma", "PROJ")
        flows.assert_called_once_with("ADAM", "a_v001.ma", "PROJ", "/x", soft="maya")

    def test_notify_failing_never_fails_the_publish(self) -> None:
        with mock.patch.object(activity_api.Journal, "log_event", return_value=True), \
                mock.patch("features.notify.api.on_publish", side_effect=RuntimeError("down")):
            self.assertTrue(activity_api.log_publish("ADAM", "a_v001.ma", "PROJ", "/x"))


if __name__ == "__main__":
    unittest.main()
