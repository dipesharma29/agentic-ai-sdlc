"""The sample site's test command: build the generated pages, run every test, then lint.

Protected in .agent.json, like tests/, so the agent cannot change how it is checked.

The lint step is the same `ruff check` that CI runs on every pull request, with the
repository's own pyproject.toml rules. Running it here means an agent sees a lint failure
while it can still fix it, and the Code Review agent cannot approve code that CI would
then reject. Only this folder is linted: it is the only place the agent can change.
"""

import importlib.util
import subprocess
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
tests_passed = unittest.TextTestRunner(verbosity=1).run(suite).wasSuccessful()

# Lint results go to stderr, after the test output, so they are never cut off when the
# caller keeps only the tail of the output.
if importlib.util.find_spec("ruff") is None:
    print("\nLINT SKIPPED: ruff is not installed here. CI will still run it.", file=sys.stderr)
    lint_passed = True
else:
    lint = subprocess.run([sys.executable, "-m", "ruff", "check", "--output-format", "concise",
                           str(SITE)], capture_output=True, text=True, check=False)
    lint_passed = lint.returncode == 0
    print("\nLINT OK (ruff, same rules as CI)" if lint_passed else
          "\nLINT FAILED (ruff, same rules as CI). Fix these before the change can be approved:\n"
          + lint.stdout.strip(), file=sys.stderr)

sys.exit(0 if tests_passed and lint_passed else 1)
