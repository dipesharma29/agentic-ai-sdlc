# Sample site

A small static site, used as the practice target for the Fix Agent.

- `.agent.json` tells the agent how to run the tests, which paths it must not change, and
  where it may add new test files (`creatable_paths`).
- Tests: `python run_checks.py` (builds the Services page, then runs every test)

A bug is deliberately planted here before a demonstration, so a failing suite in this
folder is often the intended state. See `../../docs/TESTING_THE_AGENT.md`.
