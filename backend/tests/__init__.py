"""Backend tests.

Importing core puts the src folder of every brick that left backend/ on sys.path (core/__init__.py). A test
module run alone may reach a brick (flux_naming through flux_flows) before anything imports core, so the
test package does it first.
"""

import core  # noqa: F401
