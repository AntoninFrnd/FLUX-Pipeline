# logger.py — alias of flux_runtime.logs during the bricks split (step 7).
#
# The same module object is registered under both names, so `from core.logger import ...` and test
# patches on this module keep working until each caller moves to flux_runtime.logs.

import sys

from flux_runtime import logs

sys.modules[__name__] = logs
