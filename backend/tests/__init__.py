"""Backend tests.

Importing core puts the src folder of every brick that left backend/ on sys.path (core/__init__.py). A test
module run alone may reach a brick (flux_naming through flux_flows) before anything imports core, so the
test package does it first.

The Flows engine asks FLUX through ports that main.py plugs at startup: many tests reach Flows without main.py
(publish switch, team pages), so they are plugged here for all of them.

The API guard refuses any Host that is not this machine, and Starlette's TestClient says "testserver" by default.
Every TestClient of the suite talks to 127.0.0.1 instead (one place, the product never allows "testserver").
"""

from starlette.testclient import TestClient

import core  # noqa: F401
from flow_ports import plug_flow_ports

plug_flow_ports()


def _talk_to_this_machine() -> None:
    """Make 127.0.0.1 the default base_url of every TestClient (it is the first defaulted parameter)."""
    defaults = list(TestClient.__init__.__defaults__ or ())
    defaults[0] = "http://127.0.0.1"
    TestClient.__init__.__defaults__ = tuple(defaults)


_talk_to_this_machine()
