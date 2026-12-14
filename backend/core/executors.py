# executors.py — alias of flux_runtime.pools during the bricks split (step 7).
#
# The same module object is registered under both names, so `from core.executors import ...` and test
# patches on this module keep working until each caller moves to flux_runtime.pools.

import sys

from flux_runtime import pools

sys.modules[__name__] = pools
