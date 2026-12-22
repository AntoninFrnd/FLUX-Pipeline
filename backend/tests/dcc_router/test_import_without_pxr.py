# The router mounts alone (main.mount_bricks): a broken pxr must cost its USD routes, not every DCC route.
import subprocess
import sys
import unittest
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
# None in sys.modules makes the import raise ImportError.
CODE = """
import sys
sys.modules["pxr"] = None
import routers.dcc
print(sorted(m for m in sys.modules if m.split(".")[0] in ("flux_actions", "OpenImageIO")))
"""


class ImportWithoutPxrTests(unittest.TestCase):
    def test_router_imports_without_pxr_nor_flux_actions(self):
        run = subprocess.run([sys.executable, "-c", CODE], cwd=BACKEND, capture_output=True, text=True, timeout=120)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertEqual(run.stdout.strip().splitlines()[-1], "[]")


if __name__ == "__main__":
    unittest.main()
