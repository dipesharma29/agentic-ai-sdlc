"""Tests for tools.docs_changes (the architecture review's document diff) and the per-test
cases run_tests reports. Standard library only: tools.py is loaded from its path against a
throwaway git repository, like test_guardrails.py.

Run from the repository root::

    python -m unittest discover -s mvp/tests -q
"""

import importlib.util
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

TOOLS_PATH = Path(__file__).resolve().parents[1] / "dev_team" / "tools.py"


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=True)


class RepoTest(unittest.TestCase):
    """Base: a disposable repo on an agent/ branch, with tools.py pointed at it."""

    def setUp(self):
        self.repo = Path(tempfile.mkdtemp(prefix="dev-team-docs-")).resolve()
        self.addCleanup(shutil.rmtree, self.repo, ignore_errors=True)
        self.config({"test_command": ["python", "-c", "pass"],
                     "doc_paths": ["docs/architecture.md", "docs/adr/*.md"]})
        (self.repo / "docs" / "adr").mkdir(parents=True)
        (self.repo / "docs" / "architecture.md").write_text("# Arch\n\nOne app.\n", encoding="utf-8")
        (self.repo / "app.py").write_text("x = 1\n", encoding="utf-8")
        git(self.repo, "init", "--quiet", "-b", "main")
        git(self.repo, "config", "user.email", "test@example.invalid")
        git(self.repo, "config", "user.name", "Docs Test")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "--quiet", "-m", "initial")
        git(self.repo, "checkout", "--quiet", "-b", "agent/x")
        saved = {k: os.environ.get(k) for k in ("TARGET_REPO", "BASE_BRANCH")}
        self.addCleanup(lambda: [os.environ.pop(k, None) if v is None else
                                 os.environ.__setitem__(k, v) for k, v in saved.items()])
        os.environ["TARGET_REPO"] = str(self.repo)
        os.environ["BASE_BRANCH"] = "main"
        spec = importlib.util.spec_from_file_location("tools_docs_under_test", TOOLS_PATH)
        self.tools = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.tools)

    def config(self, data: dict) -> None:
        (self.repo / ".agent.json").write_text(json.dumps(data), encoding="utf-8")


class DocsChanges(RepoTest):

    def test_nothing_changed(self):
        result = self.tools.docs_changes()
        self.assertEqual((result["files"], result["docs_diff"], result["base"]), ([], "", "main"))

    def test_changed_and_new_documents_but_not_code(self):
        (self.repo / "docs" / "architecture.md").write_text("# Arch\n\nTwo apps.\n", encoding="utf-8")
        (self.repo / "docs" / "adr" / "0001-paging.md").write_text("# ADR 1\nPaging\n", encoding="utf-8")
        (self.repo / "docs" / "notes.txt").write_text("not a doc path\n", encoding="utf-8")
        (self.repo / "app.py").write_text("x = 2\n", encoding="utf-8")
        result = self.tools.docs_changes()
        self.assertEqual(result["files"], ["docs/adr/0001-paging.md", "docs/architecture.md"])
        diff = result["docs_diff"]
        self.assertIn("-One app.\n+Two apps.", diff)
        self.assertIn("--- /dev/null\n+++ b/docs/adr/0001-paging.md\n@@ -0,0 +1,2 @@\n+# ADR 1\n+Paging\n",
                      diff)
        self.assertNotIn("app.py", diff)
        self.assertNotIn("notes.txt", diff)

    def test_committed_changes_on_the_branch_count_too(self):
        (self.repo / "docs" / "adr" / "0002-x.md").write_text("# ADR 2\n", encoding="utf-8")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "--quiet", "-m", "adr")
        self.assertEqual(self.tools.docs_changes()["files"], ["docs/adr/0002-x.md"])

    def test_a_new_file_added_with_intent_to_add_is_listed_once(self):
        (self.repo / "docs" / "adr" / "0003-y.md").write_text("# ADR 3\n", encoding="utf-8")
        self.tools.show_changes()  # marks new files intent-to-add
        result = self.tools.docs_changes()
        self.assertEqual(result["files"], ["docs/adr/0003-y.md"])
        self.assertEqual(result["docs_diff"].count("+# ADR 3"), 1)

    def test_the_diff_is_capped(self):
        (self.repo / "docs" / "adr" / "0004-big.md").write_text("x" * 30000, encoding="utf-8")
        result = self.tools.docs_changes()
        self.assertEqual(len(result["docs_diff"]), self.tools.MAX_DIFF_CHARS)
        self.assertTrue(result["truncated"])
        self.assertEqual(result["files"], ["docs/adr/0004-big.md"])

    def test_files_after_the_cap_are_not_read(self):
        (self.repo / "docs" / "adr" / "0004-big.md").write_text("x" * 30000, encoding="utf-8")
        (self.repo / "docs" / "adr" / "0005-small.md").write_text("# Small\n", encoding="utf-8")
        result = self.tools.docs_changes()
        self.assertNotIn("0005-small.md", result["docs_diff"])
        self.assertTrue(result["truncated"])

    def test_an_untracked_link_is_not_followed(self):
        outside = Path(tempfile.mkdtemp(prefix="dev-team-outside-")).resolve()
        self.addCleanup(shutil.rmtree, outside, ignore_errors=True)
        (outside / "secret.md").write_text("SECRET OUTSIDE\n", encoding="utf-8")
        (self.repo / "docs" / "adr" / "0006-inside.md").write_text("INSIDE\n", encoding="utf-8")
        try:
            (self.repo / "docs" / "adr" / "0007-link.md").symlink_to(outside / "secret.md")
            (self.repo / "docs" / "adr" / "0008-link.md").symlink_to(
                self.repo / "docs" / "adr" / "0006-inside.md")
        except OSError:
            self.skipTest("symlinks are not allowed here")
        diff = self.tools.docs_changes()["docs_diff"]
        self.assertNotIn("SECRET OUTSIDE", diff)
        self.assertNotIn("0008-link.md", diff)
        self.assertIn("+INSIDE", diff)

    def test_no_doc_paths_or_no_base_is_a_note(self):
        self.config({"test_command": ["python", "-c", "pass"]})
        self.assertIn("no doc_paths", self.tools.docs_changes()["note"])
        self.config({"test_command": ["python", "-c", "pass"], "doc_paths": ["docs/*.md"]})
        os.environ["BASE_BRANCH"] = "trunk"
        self.assertIn("No base branch 'trunk'", self.tools.docs_changes()["note"])


class TestCases(RepoTest):

    def test_run_tests_lists_each_case_with_its_outcome(self):
        junit = ('<testsuite><testcase classname="t" name="ok"/>'
                 '<testcase classname="t" name="bad"><failure message="no"/></testcase>'
                 '<testcase classname="t" name="later"><skipped/></testcase></testsuite>')
        (self.repo / "junit_src.xml").write_text(junit, encoding="utf-8")
        self.config({"test_report": "out.xml", "test_command": [
            "python", "-c", "import shutil; shutil.copy('junit_src.xml', 'out.xml')"]})
        cases = self.tools.run_tests()["tests"]["cases"]
        self.assertEqual(cases, [{"test": "t::ok", "outcome": "passed"},
                                 {"test": "t::bad", "outcome": "failed"},
                                 {"test": "t::later", "outcome": "skipped"}])

    def test_at_most_300_cases(self):
        junit = "<testsuite>" + "".join(f'<testcase name="t{i}"/>' for i in range(350)) + "</testsuite>"
        (self.repo / "junit_src.xml").write_text(junit, encoding="utf-8")
        self.config({"test_report": "out.xml", "test_command": [
            "python", "-c", "import shutil; shutil.copy('junit_src.xml', 'out.xml')"]})
        tests = self.tools.run_tests()["tests"]
        self.assertEqual((tests["total"], len(tests["cases"])), (350, 300))


if __name__ == "__main__":
    unittest.main()
