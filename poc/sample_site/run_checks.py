"""The sample site's test command: build the generated pages, then run every test.

Protected in .agent.json, like tests/, so the agent cannot change how it is checked.
"""

import sys
import traceback
import unittest
from pathlib import Path

SITE = Path(__file__).resolve().parent
sys.path.insert(0, str(SITE))

try:
    import build

    build.main()
except Exception:
    print("BUILD FAILED: services.html could not be generated")
    traceback.print_exc()
    sys.exit(1)

suite = unittest.defaultTestLoader.discover(str(SITE / "tests"))
result = unittest.TextTestRunner(verbosity=1).run(suite)
sys.exit(0 if result.wasSuccessful() else 1)
