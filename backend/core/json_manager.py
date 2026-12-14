# json_manager.py — alias of flux_runtime.json_files during the bricks split (step 7).
#
# The same module object is registered under both names, so `from core.json_manager import ...` and test
# patches on this module keep working until each caller moves to flux_runtime.json_files.

import sys

from flux_runtime import json_files

sys.modules[__name__] = json_files
