"""Backend tests.

Importing core puts the src folder of every brick that left backend/ on sys.path (core/__init__.py). A test
module run alone may reach a brick (flux_naming through flux_flows) before anything imports core, so the
test package does it first.

The Flows engine asks FLUX through ports that main.py plugs at startup: many tests reach Flows without main.py
(publish switch, team pages), so they are plugged here for all of them.
"""

import core  # noqa: F401
from flow_ports import plug_flow_ports

plug_flow_ports()
