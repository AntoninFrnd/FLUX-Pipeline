# host_lock.py — alias of flux_runtime.host_lock during the bricks split (step 7).
#
# The same module object is registered under both names, so `from core.host_lock import ...` and test
# patches on this module keep working until each caller moves to flux_runtime.host_lock.

import sys

from flux_runtime import host_lock

sys.modules[__name__] = host_lock
