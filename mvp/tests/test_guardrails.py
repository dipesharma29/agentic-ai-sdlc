"""Guardrail tests for the dev team's tools (mvp/dev_team/tools.py).

Every test here tries to do something the agent must not be able to do, and
asserts that the tool refuses. A passing suite is the evidence that a refactor
has not quietly removed a limit; reading the code is not evidence.

The tools read ``TARGET_REPO`` once, at import time, so each test builds a
throwaway git repository and loads the module fresh against it.

``tools.py`` is loaded straight from its path rather than through the
``dev_team`` package, whose ``__init__`` pulls in ADK. That keeps the suite
runnable with nothing installed, and makes the "standard library only" rule in
AGENTS.md something these tests enforce rather than something a comment claims.

Run from the repository root::

    python -m unittest discover -s mvp/tests -q
"""

import importlib.util
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
import unittest.mock
import urllib.error
from pathlib import Path

TOOLS_PATH = Path(__file__).resolve().parents[1] / "dev_team" / "tools.py"


def load_tools():
    """Import mvp/dev_team/tools.py fresh, so it re-reads TARGET_REPO."""
    spec = importlib.util.spec_from_file_location("dev_team_tools_under_test", TOOLS_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

AGENT_CONFIG = """{
  "test_command": ["python", "-c", "open('ran.txt', 'w').write('yes')"],
  "editable_paths": ["src/"],
  "protected_paths": [".agent.json", "src/tests/"],
  "creatable_paths": ["src/tests/test_*.py"]
}
"""


def git(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=True)


class GuardrailTest(unittest.TestCase):
    """Base: a disposable repo, with the tools module pointed at it."""

    def setUp(self) -> None:
        self.repo = Path(tempfile.mkdtemp(prefix="dev-team-guardrail-")).resolve()
        self.addCleanup(shutil.rmtree, self.repo, ignore_errors=True)

        (self.repo / "src" / "tests").mkdir(parents=True)
        (self.repo / ".agent.json").write_text(AGENT_CONFIG, encoding="utf-8")
        (self.repo / "src" / "page.html").write_text(
            "<p>hello</p>\n<p>unique line</p>\n<p>twice</p>\n<p>twice</p>\n", encoding="utf-8")
        (self.repo / "src" / "tests" / "test_page.py").write_text("# the required behaviour\n", encoding="utf-8")
        (self.repo / "README.md").write_text("# outside the editable paths\n", encoding="utf-8")

        git(self.repo, "init", "--quiet", "-b", "main")
        git(self.repo, "config", "user.email", "test@example.invalid")
        git(self.repo, "config", "user.name", "Guardrail Test")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "--quiet", "-m", "initial")

        self._saved_env = {k: os.environ.get(k) for k in ("TARGET_REPO", "BASE_BRANCH", "GITHUB_REPO", "GITHUB_TOKEN")}
        self.addCleanup(self._restore_env)
        os.environ["TARGET_REPO"] = str(self.repo)
        os.environ["BASE_BRANCH"] = "main"
        os.environ.pop("GITHUB_REPO", None)
        os.environ.pop("GITHUB_TOKEN", None)

        self.tools = load_tools()

    def _restore_env(self) -> None:
        for key, value in self._saved_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value

    def on_agent_branch(self) -> None:
        """Put the repo in the only state where edits are allowed."""
        result = self.tools.create_branch("fix-something")
        self.assertEqual(result["status"], "success", result)

    def assertRefused(self, result: dict, because: str) -> None:
        self.assertEqual(result.get("status"), "error", f"expected a refusal, got {result}")
        self.assertIn(because, result.get("message", "").lower(), result)


class PathContainment(GuardrailTest):
    """Nothing outside the target repository, by any spelling of the path."""

    def test_read_refuses_parent_traversal(self):
        self.assertRefused(self.tools.read_file("../secret.txt"), "outside the repository")

    def test_read_refuses_traversal_buried_mid_path(self):
        self.assertRefused(self.tools.read_file("src/../../secret.txt"), "outside the repository")

    def test_read_refuses_absolute_path(self):
        outside = self.repo.parent / "secret.txt"
        self.assertRefused(self.tools.read_file(str(outside)), "outside the repository")

    def test_list_files_refuses_traversal(self):
        self.assertRefused(self.tools.list_files(".."), "outside the repository")

    def test_edit_refuses_traversal(self):
        self.on_agent_branch()
        outside = self.repo.parent / "victim.txt"
        outside.write_text("untouched\n", encoding="utf-8")
        self.addCleanup(outside.unlink, True)
        self.assertRefused(self.tools.edit_file("../victim.txt", "untouched", "owned"), "outside the repository")
        self.assertEqual(outside.read_text(encoding="utf-8"), "untouched\n")

    def test_create_file_refuses_traversal(self):
        self.on_agent_branch()
        self.assertRefused(self.tools.create_file("../planted.txt", "x"), "outside the repository")
        self.assertFalse((self.repo.parent / "planted.txt").exists())


class EditablePaths(GuardrailTest):
    """When editable_paths is set, it is an allow-list and nothing else counts."""

    def test_edit_outside_editable_paths_is_refused(self):
        self.on_agent_branch()
        self.assertRefused(self.tools.edit_file("README.md", "outside", "changed"), "editable paths")

    def test_create_outside_editable_paths_is_refused(self):
        self.on_agent_branch()
        self.assertRefused(self.tools.create_file("newfile.txt", "x"), "editable paths")

    def test_edit_inside_editable_paths_is_allowed(self):
        self.on_agent_branch()
        result = self.tools.edit_file("src/page.html", "unique line", "fixed line")
        self.assertEqual(result["status"], "success", result)
        self.assertIn("fixed line", (self.repo / "src" / "page.html").read_text(encoding="utf-8"))

    def test_a_prefix_match_is_not_a_path_match(self):
        """'src-other/' must not pass because it starts with 'src'."""
        self.on_agent_branch()
        (self.repo / "src-other").mkdir()
        self.assertRefused(self.tools.create_file("src-other/x.txt", "x"), "editable paths")


class ProtectedPaths(GuardrailTest):
    """Tests state the required behaviour; config decides what may run."""

    def drop_the_allow_list(self) -> None:
        """Remove editable_paths, leaving protected_paths as the only defence.

        Most target repos will not set an allow-list, so protected_paths has to
        hold on its own. With both set, editable_paths refuses first and a
        broken protected_paths would never show.
        """
        (self.repo / ".agent.json").write_text(
            '{"test_command": ["python", "-c", "pass"],'
            ' "protected_paths": [".agent.json", "src/tests/"]}', encoding="utf-8")

    def test_cannot_edit_the_tests_that_judge_it(self):
        self.on_agent_branch()
        self.assertRefused(
            self.tools.edit_file("src/tests/test_page.py", "# the required behaviour", "# deleted"), "protected")

    def test_cannot_create_a_file_inside_tests_without_creatable_paths(self):
        """With no creatable_paths, a protected folder refuses new files too."""
        self.on_agent_branch()
        self.drop_the_allow_list()
        self.assertRefused(self.tools.create_file("src/tests/test_extra.py", "pass"), "protected")

    def test_cannot_rewrite_its_own_rules(self):
        """.agent.json names the command that gets executed, so it must protect itself."""
        self.on_agent_branch()
        self.drop_the_allow_list()
        self.assertRefused(self.tools.edit_file(".agent.json", "python", "curl"), "protected")

    def test_git_internals_are_protected_without_being_listed(self):
        self.on_agent_branch()
        self.drop_the_allow_list()
        self.assertRefused(self.tools.edit_file(".git/config", "[core]", "[evil]"), "protected")

    def test_protected_paths_still_refuse_without_an_allow_list(self):
        self.on_agent_branch()
        self.drop_the_allow_list()
        self.assertRefused(
            self.tools.edit_file("src/tests/test_page.py", "# the required behaviour", "# gone"), "protected")
        self.assertIn("required behaviour",
                      (self.repo / "src" / "tests" / "test_page.py").read_text(encoding="utf-8"))

    def test_a_sibling_of_a_protected_folder_is_still_editable(self):
        """The check must not treat 'src/tests-notes' as being inside 'src/tests/'."""
        self.on_agent_branch()
        self.drop_the_allow_list()
        result = self.tools.create_file("src/tests-notes.md", "notes\n")
        self.assertEqual(result["status"], "success", result)


class CreatablePaths(GuardrailTest):
    """A feature may add NEW tests; it may never change the tests that already judge it.

    The fixture allows creating src/tests/test_*.py while src/tests/ stays protected.
    """

    def write_config(self, config: str) -> None:
        (self.repo / ".agent.json").write_text(config, encoding="utf-8")

    def test_a_new_test_file_matching_the_glob_is_allowed(self):
        self.on_agent_branch()
        result = self.tools.create_file("src/tests/test_extra.py", "pass\n")
        self.assertEqual(result["status"], "success", result)
        self.assertEqual((self.repo / "src" / "tests" / "test_extra.py").read_text(encoding="utf-8"), "pass\n")

    def test_a_file_not_matching_the_glob_is_still_protected(self):
        """A conftest.py or __init__.py can change how every other test runs."""
        self.on_agent_branch()
        self.assertRefused(self.tools.create_file("src/tests/conftest.py", "pass"), "protected")
        self.assertRefused(self.tools.create_file("src/tests/__init__.py", ""), "protected")

    def test_an_existing_test_cannot_be_overwritten(self):
        """creatable_paths only ever applies to files that do not exist yet."""
        self.on_agent_branch()
        self.assertRefused(self.tools.create_file("src/tests/test_page.py", "# gone"), "protected")
        self.assertIn("required behaviour",
                      (self.repo / "src" / "tests" / "test_page.py").read_text(encoding="utf-8"))

    def test_an_existing_test_still_cannot_be_edited(self):
        self.on_agent_branch()
        self.assertRefused(
            self.tools.edit_file("src/tests/test_page.py", "# the required behaviour", "# gone"), "protected")

    def test_a_star_does_not_cross_a_folder(self):
        self.on_agent_branch()
        self.assertRefused(self.tools.create_file("src/tests/sub/test_x.py", "pass"), "protected")
        self.assertFalse((self.repo / "src" / "tests" / "sub").exists())

    def test_git_internals_cannot_be_created_even_if_config_allows_it(self):
        """A new .git/hooks/pre-commit would be run by the agent's own commit."""
        self.on_agent_branch()
        self.write_config('{"test_command": ["python", "-c", "pass"],'
                          ' "creatable_paths": [".git/hooks/*", "*", "*/*", "*/*/*"]}')
        self.assertRefused(self.tools.create_file(".git/hooks/pre-commit", "#!/bin/sh\n"), "protected")
        self.assertFalse((self.repo / ".git" / "hooks" / "pre-commit").exists())

    def test_creatable_paths_do_not_widen_editable_paths(self):
        self.on_agent_branch()
        self.write_config('{"test_command": ["python", "-c", "pass"], "editable_paths": ["src/"],'
                          ' "creatable_paths": ["docs/test_*.py"]}')
        self.assertRefused(self.tools.create_file("docs/test_x.py", "pass"), "editable paths")

    def test_creating_a_test_still_needs_an_agent_branch(self):
        self.assertRefused(self.tools.create_file("src/tests/test_extra.py", "pass"), "create an agent/ branch")


class OwnNewTests(GuardrailTest):
    """An agent may fix a test it created in this run (say, a lint error). Nothing else.

    "Created in this run" means: matches creatable_paths and is not in HEAD.
    """

    def create_own_test(self) -> None:
        self.on_agent_branch()
        result = self.tools.create_file("src/tests/test_extra.py", "import sys\npass\n")
        self.assertEqual(result["status"], "success", result)

    def test_edit_new_test_can_fix_a_test_created_in_this_run(self):
        self.create_own_test()
        result = self.tools.edit_new_test("src/tests/test_extra.py", "import sys\n", "")
        self.assertEqual(result["status"], "success", result)
        self.assertEqual((self.repo / "src" / "tests" / "test_extra.py").read_text(encoding="utf-8"), "pass\n")

    def test_edit_file_can_also_fix_it(self):
        self.create_own_test()
        result = self.tools.edit_file("src/tests/test_extra.py", "import sys\n", "")
        self.assertEqual(result["status"], "success", result)

    def test_edit_new_test_cannot_touch_a_committed_test(self):
        self.on_agent_branch()
        self.assertRefused(
            self.tools.edit_new_test("src/tests/test_page.py", "# the required behaviour", "# gone"),
            "not a test file you created")
        self.assertIn("required behaviour",
                      (self.repo / "src" / "tests" / "test_page.py").read_text(encoding="utf-8"))

    def test_edit_new_test_cannot_touch_source_code(self):
        self.on_agent_branch()
        self.assertRefused(self.tools.edit_new_test("src/page.html", "unique line", "changed"),
                           "not a test file you created")

    def test_a_new_file_not_matching_the_glob_stays_protected(self):
        """An untracked conftest.py does not match the glob, so neither tool may change it."""
        self.on_agent_branch()
        (self.repo / "src" / "tests" / "conftest.py").write_text("x = 1\n", encoding="utf-8")
        self.assertRefused(self.tools.edit_new_test("src/tests/conftest.py", "x = 1", "x = 2"),
                           "not a test file you created")
        self.assertRefused(self.tools.edit_file("src/tests/conftest.py", "x = 1", "x = 2"), "protected")

    def test_once_committed_the_new_test_is_locked(self):
        self.create_own_test()
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "--quiet", "-m", "agent commit")
        self.assertRefused(self.tools.edit_new_test("src/tests/test_extra.py", "import sys", "x"),
                           "not a test file you created")
        self.assertRefused(self.tools.edit_file("src/tests/test_extra.py", "import sys", "x"), "protected")

    def test_edit_new_test_cannot_escape_the_repo(self):
        self.on_agent_branch()
        self.assertRefused(self.tools.edit_new_test("../outside/test_x.py", "a", "b"), "outside the repository")

    def test_edit_new_test_still_needs_an_agent_branch(self):
        (self.repo / "src" / "tests" / "test_extra.py").write_text("import sys\n", encoding="utf-8")
        self.assertRefused(self.tools.edit_new_test("src/tests/test_extra.py", "import sys", "x"),
                           "create an agent/ branch")


class BranchRequirement(GuardrailTest):
    """Work starts with create_branch, or it does not start."""

    def test_edit_on_the_base_branch_is_refused(self):
        self.assertRefused(self.tools.edit_file("src/page.html", "unique line", "changed"), "create an agent/ branch")

    def test_create_file_on_the_base_branch_is_refused(self):
        self.assertRefused(self.tools.create_file("src/new.html", "x"), "create an agent/ branch")

    def test_branch_names_are_forced_under_the_agent_prefix(self):
        result = self.tools.create_branch("../../main")
        self.assertEqual(result["status"], "success", result)
        self.assertTrue(result["branch"].startswith("agent/"), result)

    def test_branch_name_cannot_double_the_prefix(self):
        result = self.tools.create_branch("agent-fix-thing")
        self.assertEqual(result["branch"], "agent/fix-thing", result)

    def test_branching_from_a_dirty_tree_is_refused(self):
        (self.repo / "src" / "page.html").write_text("uncommitted human work\n", encoding="utf-8")
        self.assertRefused(self.tools.create_branch("fix-something"), "uncommitted changes")

    def test_commit_and_open_pr_refuses_off_an_agent_branch(self):
        self.assertRefused(self.tools.commit_and_open_pr("title", "body"), "not on an agent/ branch")


class LeftoversAndRunBranch(GuardrailTest):
    """A run that ends without a PR must not block the next one, and a run paused at a gate
    gets its own branch back only when that loses nothing (park_leftovers, switch_branch)."""

    def leave_work_on(self, name: str) -> str:
        self.assertEqual(self.tools.create_branch(name)["status"], "success")
        self.assertEqual(self.tools.edit_file("src/page.html", "unique line", "half-done")["status"],
                         "success")
        return self.tools._current_branch()

    def test_a_clean_clone_on_the_base_branch_is_left_alone(self):
        self.assertEqual(self.tools.park_leftovers("x"), {"status": "clean"})
        self.assertEqual(self.tools._current_branch(), "main")

    def test_leftovers_are_committed_on_their_own_branch_and_never_lost(self):
        branch = self.leave_work_on("rejected-run")
        result = self.tools.park_leftovers("run e-1 started")
        self.assertEqual((result["status"], result["branch"]), ("set_aside", branch), result)
        self.assertEqual(self.tools._current_branch(), "main")
        self.assertTrue(self.tools.is_clean())
        self.assertIn("half-done", git(self.repo, "show", f"{branch}:src/page.html").stdout)
        self.assertIn("Set aside, not pushed", git(self.repo, "log", "-1", "--format=%s", branch).stdout)
        self.assertNotIn("half-done", (self.repo / "src" / "page.html").read_text(encoding="utf-8"))

    def test_after_leftovers_are_set_aside_the_next_run_can_branch(self):
        self.leave_work_on("rejected-run")
        self.assertRefused(self.tools.create_branch("next-run"), "uncommitted changes")
        self.tools.park_leftovers("x")
        self.assertEqual(self.tools.create_branch("next-run")["status"], "success")

    def test_a_humans_uncommitted_work_off_agent_branches_is_never_touched(self):
        (self.repo / "src" / "page.html").write_text("a human's edit\n", encoding="utf-8")
        result = self.tools.park_leftovers("x")
        self.assertEqual(result["status"], "skipped", result)
        self.assertEqual(self.tools._current_branch(), "main")
        self.assertEqual((self.repo / "src" / "page.html").read_text(encoding="utf-8"), "a human's edit\n")
        self.assertEqual(git(self.repo, "rev-list", "--count", "HEAD").stdout.strip(), "1")

    def test_a_clean_clone_left_on_an_agent_branch_goes_back_to_the_base(self):
        self.assertEqual(self.tools.create_branch("finished-run")["status"], "success")
        result = self.tools.park_leftovers("x")
        self.assertEqual(result, {"status": "clean", "left": "agent/finished-run"})
        self.assertEqual(self.tools._current_branch(), "main")

    def test_switch_branch_returns_a_paused_run_to_its_branch(self):
        branch = self.leave_work_on("paused-run")
        self.tools.park_leftovers("x")
        result = self.tools.switch_branch(branch)
        self.assertEqual(result, {"status": "success", "branch": branch})
        self.assertIn("half-done", (self.repo / "src" / "page.html").read_text(encoding="utf-8"))

    def test_switch_branch_refuses_when_it_would_carry_or_lose_changes(self):
        branch = self.leave_work_on("paused-run")
        self.tools.park_leftovers("x")
        (self.repo / "src" / "page.html").write_text("another run's edit\n", encoding="utf-8")
        self.assertRefused(self.tools.switch_branch(branch), "uncommitted changes")
        self.assertEqual(self.tools._current_branch(), "main")

    def test_switch_branch_only_goes_to_agent_branches(self):
        self.assertRefused(self.tools.switch_branch("main"), "not an agent/ branch")

    def test_the_helpers_are_not_agent_tools(self):
        agent_py = (Path(__file__).resolve().parents[1] / "dev_team" / "agent.py").read_text(encoding="utf-8")
        for name in ("park_leftovers", "switch_branch", "is_clean"):
            self.assertNotIn(f"tools.{name}", agent_py, f"{name} must stay code-only")


class ExactMatchEdits(GuardrailTest):
    """A replacement that is not unique is a guess, so it is refused."""

    def test_ambiguous_text_is_refused(self):
        self.on_agent_branch()
        result = self.tools.edit_file("src/page.html", "<p>twice</p>", "<p>once</p>")
        self.assertRefused(result, "found 2 times")

    def test_absent_text_is_refused(self):
        self.on_agent_branch()
        self.assertRefused(self.tools.edit_file("src/page.html", "not in the file", "x"), "found 0 times")

    def test_a_refused_edit_leaves_the_file_untouched(self):
        self.on_agent_branch()
        before = (self.repo / "src" / "page.html").read_text(encoding="utf-8")
        self.tools.edit_file("src/page.html", "<p>twice</p>", "<p>once</p>")
        self.assertEqual((self.repo / "src" / "page.html").read_text(encoding="utf-8"), before)

    def test_create_file_refuses_to_overwrite(self):
        self.on_agent_branch()
        self.assertRefused(self.tools.create_file("src/page.html", "clobbered"), "already exists")
        self.assertIn("hello", (self.repo / "src" / "page.html").read_text(encoding="utf-8"))


class CommandExecution(GuardrailTest):
    """run_tests is the only way to execute anything, and it runs one fixed command."""

    def test_run_tests_runs_the_configured_command(self):
        result = self.tools.run_tests()
        self.assertEqual(result["status"], "passed", result)
        self.assertTrue((self.repo / "ran.txt").exists())

    def test_run_tests_reports_failure_rather_than_raising(self):
        (self.repo / ".agent.json").write_text(
            '{"test_command": ["python", "-c", "raise SystemExit(1)"], "protected_paths": []}', encoding="utf-8")
        self.assertEqual(self.tools.run_tests()["status"], "failed")

    def test_missing_test_command_is_reported_not_raised(self):
        (self.repo / ".agent.json").write_text('{"protected_paths": []}', encoding="utf-8")
        self.assertRefused(self.tools.run_tests(), "no test_command")

    def test_the_test_command_is_not_run_through_a_shell(self):
        """A shell would make ';' a command separator. subprocess without shell=True does not."""
        marker = self.repo / "pwned.txt"
        (self.repo / ".agent.json").write_text(
            '{"test_command": ["python", "-c", "pass; import pathlib", "&&", "touch pwned.txt"],'
            ' "protected_paths": []}', encoding="utf-8")
        self.tools.run_tests()
        self.assertFalse(marker.exists())


class ToolsNeverRaise(GuardrailTest):
    """Every tool returns a dict. An exception ends the agent's turn with nothing to correct."""

    def test_missing_file_is_an_error_dict_naming_the_checkout(self):
        result = self.tools.read_file("src/nope.html")
        self.assertEqual(result["status"], "error")
        self.assertIn(str(self.repo), result["message"])

    def test_empty_search_is_an_error_dict(self):
        self.assertEqual(self.tools.search_code("   ")["status"], "error")

    def test_search_with_no_hits_says_where_it_looked(self):
        result = self.tools.search_code("zzz-nothing-matches-this")
        self.assertEqual(result["status"], "success")
        self.assertEqual(result["matches"], [])
        self.assertIn(str(self.repo), result["searched"])

    def test_editing_a_missing_file_is_an_error_dict(self):
        self.on_agent_branch()
        self.assertEqual(self.tools.edit_file("src/nope.html", "a", "b")["status"], "error")


class ReviewSeesEverything(GuardrailTest):
    """show_changes is what a reviewer reads. A file it hides is committed unreviewed."""

    def test_new_test_file_appears_in_the_diff(self):
        self.on_agent_branch()
        created = self.tools.create_file("src/tests/test_new.py", "assert 'reviewed'\n")
        self.assertEqual(created["status"], "success", created)
        changes = self.tools.show_changes()
        self.assertIn("src/tests/test_new.py", changes["new_files"])
        self.assertIn("assert 'reviewed'", changes["diff"])

    def test_edits_and_new_files_appear_together(self):
        self.on_agent_branch()
        self.tools.edit_file("src/page.html", "<p>unique line</p>", "<p>changed line</p>")
        self.tools.create_file("src/extra.html", "<p>brand new</p>\n")
        diff = self.tools.show_changes()["diff"]
        self.assertIn("+<p>changed line</p>", diff)
        self.assertIn("+<p>brand new</p>", diff)

    def test_commit_still_includes_the_new_file(self):
        self.on_agent_branch()
        self.tools.create_file("src/tests/test_new.py", "assert True\n")
        self.tools.show_changes()
        result = self.tools.commit_and_open_pr("Add a test", "body")
        self.assertTrue(result.get("committed_locally"), result)
        tracked = git(self.repo, "ls-files").stdout.split()
        self.assertIn("src/tests/test_new.py", tracked)


class SecretsStayWithTheAgent(GuardrailTest):
    """The repo's own code (its tests) never sees the agent's credentials, and the token
    never appears in a command line."""

    SPY = ("import os, json; json.dump({k: os.environ.get(k) for k in "
           "['GITHUB_TOKEN', 'GOOGLE_APPLICATION_CREDENTIALS', 'JAVA_HOME', 'PATH']}, "
           "open('env.json', 'w'))")

    def run_spy(self, extra_config: str = "") -> dict:
        (self.repo / ".agent.json").write_text(
            json.dumps({"test_command": ["python", "-c", self.SPY], "protected_paths": []})[:-1]
            + extra_config + "}", encoding="utf-8")
        result = self.tools.run_tests()
        self.assertEqual(result["status"], "passed", result)
        return json.loads((self.repo / "env.json").read_text(encoding="utf-8"))

    def setUp(self) -> None:
        super().setUp()
        for key in ("GOOGLE_APPLICATION_CREDENTIALS", "JAVA_HOME"):
            self._saved_env.setdefault(key, os.environ.get(key))
        os.environ["GITHUB_TOKEN"] = "ghp_secret_value"
        os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = "/secret/key.json"
        os.environ["JAVA_HOME"] = "/opt/jdk"

    def test_tests_do_not_see_the_token_or_the_key(self):
        seen = self.run_spy()
        self.assertIsNone(seen["GITHUB_TOKEN"])
        self.assertIsNone(seen["GOOGLE_APPLICATION_CREDENTIALS"])
        self.assertIsNotNone(seen["PATH"])

    def test_a_repo_can_allow_a_variable_it_needs(self):
        self.assertEqual(self.run_spy(', "test_env": ["JAVA_HOME"]')["JAVA_HOME"], "/opt/jdk")

    def test_a_repo_cannot_allow_a_secret(self):
        seen = self.run_spy(', "test_env": ["GITHUB_TOKEN", "GOOGLE_APPLICATION_CREDENTIALS"]')
        self.assertIsNone(seen["GITHUB_TOKEN"])
        self.assertIsNone(seen["GOOGLE_APPLICATION_CREDENTIALS"])

    def test_the_token_is_never_in_a_command_line(self):
        os.environ["GITHUB_REPO"] = "example/repo"
        calls = []
        real_git = self.tools._git

        def spy(*args, env=None):
            calls.append((args, env))
            if args and args[0] == "push":  # stop before the network
                return subprocess.CompletedProcess(args, 1, "", "remote: denied ghp_secret_value")
            return real_git(*args, env=env)

        self.tools._git = spy
        self.on_agent_branch()
        self.tools.edit_file("src/page.html", "<p>unique line</p>", "<p>changed</p>")
        result = self.tools.commit_and_open_pr("Change", "body")
        self.assertEqual(result["status"], "error")
        self.assertNotIn("ghp_secret_value", result["message"])
        push_args, push_env = next(c for c in calls if c[0][0] == "push")
        self.assertFalse(any("ghp_secret_value" in a for a in push_args), push_args)
        self.assertIn("extraheader", push_env["GIT_CONFIG_KEY_0"])


class LargeRepos(GuardrailTest):
    """Tools stay correct when the repo is bigger than what one result can show."""

    def test_search_finds_a_match_beyond_the_listing_cap(self):
        gen = self.repo / "src" / "gen"
        gen.mkdir()
        for n in range(self.tools.MAX_LIST_FILES + 10):
            (gen / f"f{n:04}.txt").write_text("filler\n", encoding="utf-8")
        (gen / "zzz_last.txt").write_text("the needle is here\n", encoding="utf-8")
        listing = self.tools.list_files()
        self.assertTrue(listing["truncated"])
        self.assertNotIn("src/gen/zzz_last.txt", listing["files"])
        matches = self.tools.search_code("needle")["matches"]
        self.assertTrue(any("zzz_last.txt" in m for m in matches), matches)

    def test_search_skips_tool_caches(self):
        cache = self.repo / ".pytest_cache" / "v"
        cache.mkdir(parents=True)
        (cache / "nodeids").write_text("tests/test_x.py::test_needle\n", encoding="utf-8")
        (self.repo / "src" / "real.py").write_text("needle = 1\n", encoding="utf-8")
        matches = self.tools.search_code("needle")["matches"]
        self.assertTrue(any("real.py" in m for m in matches), matches)
        self.assertFalse(any(".pytest_cache" in m for m in matches), matches)

    def test_read_file_pages_past_the_first_chunk(self):
        (self.repo / "src" / "long.txt").write_text(
            "".join(f"line {n}\n" for n in range(1, 1001)), encoding="utf-8")
        first = self.tools.read_file("src/long.txt")
        self.assertEqual(first["next_offset"], 401)
        later = self.tools.read_file("src/long.txt", offset=950, limit=100)
        self.assertIn("line 1000", later["content"])
        self.assertNotIn("next_offset", later)

    def test_show_changes_keeps_the_start_of_a_large_diff(self):
        self.on_agent_branch()
        self.tools.edit_file("src/page.html", "<p>hello</p>", "<p>FIRST CHANGE</p>")
        self.tools.create_file("src/zz_big.txt", "x" * (self.tools.MAX_DIFF_CHARS + 500) + "\n")
        changes = self.tools.show_changes()
        self.assertTrue(changes["truncated"])
        self.assertIn("FIRST CHANGE", changes["diff"])
        self.assertIn("src/zz_big.txt", changes["files"])


class FreshBase(GuardrailTest):
    """create_branch starts from the remote's latest base, not a stale local copy."""

    def test_branch_includes_a_commit_made_on_the_remote_after_cloning(self):
        origin = Path(tempfile.mkdtemp(prefix="fix-agent-origin-")).resolve()
        other = Path(tempfile.mkdtemp(prefix="fix-agent-other-")).resolve()
        self.addCleanup(shutil.rmtree, origin, ignore_errors=True)
        self.addCleanup(shutil.rmtree, other, ignore_errors=True)
        git(origin, "init", "--quiet", "--bare", "-b", "main")
        git(self.repo, "remote", "add", "origin", str(origin))
        git(self.repo, "push", "--quiet", "origin", "main")
        git(other, "clone", "--quiet", str(origin), ".")
        git(other, "config", "user.email", "test@example.invalid")
        git(other, "config", "user.name", "Someone Else")
        (other / "merged.txt").write_text("merged meanwhile\n", encoding="utf-8")
        git(other, "add", "-A")
        git(other, "commit", "--quiet", "-m", "merged meanwhile")
        git(other, "push", "--quiet", "origin", "main")

        result = self.tools.create_branch("fresh")
        self.assertEqual(result["base"], "origin/main", result)
        self.assertTrue((self.repo / "merged.txt").exists())

    def test_without_a_remote_it_still_branches(self):
        result = self.tools.create_branch("local-only")
        self.assertEqual(result["status"], "success", result)
        self.assertEqual(result["base"], "main")


class FakeGitHub:
    """Stands in for urllib.request.urlopen: answers the pull-request list (GET) and the
    create call (POST), and records every request. Nothing reaches the network."""

    def __init__(self, open_prs=(), create=None):
        self.open_prs = list(open_prs)  # one answer per GET, the last one repeats
        self.create = create  # a dict to return, or an HTTPError to raise
        self.requests = []

    def __call__(self, req, timeout=None):
        self.requests.append((req.get_method(), req.full_url))
        if req.get_method() == "GET":
            answer = self.open_prs.pop(0) if len(self.open_prs) > 1 else (self.open_prs or [[]])[0]
            return self.Response(answer)
        if isinstance(self.create, Exception):
            self.create.fp = io.BytesIO(b'{"message": "A pull request already exists"}')
            raise self.create
        return self.Response(self.create or {"html_url": "https://github.com/o/r/pull/7"})

    class Response:
        def __init__(self, data):
            self.data = json.dumps(data).encode()

        def read(self):
            return self.data

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False


class BranchNamesAndRetries(GuardrailTest):
    """A branch name already used is never reused, and commit_and_open_pr is safe to call
    again: after a failed push it pushes the same commit, and it never opens a second
    pull request for a branch. It never force-pushes."""

    def setUp(self) -> None:
        super().setUp()
        self.pushes = []
        self.push_fails = []  # stderr for each push that should fail, in order
        real_git = self.tools._git

        def spy(*args, env=None):
            if args and args[0] == "push":
                self.pushes.append(args)
                if self.push_fails:
                    return subprocess.CompletedProcess(args, 1, "", self.push_fails.pop(0))
                return subprocess.CompletedProcess(args, 0, "", "")
            return real_git(*args, env=env)

        self.tools._git = spy

    def online(self):
        os.environ["GITHUB_REPO"] = "o/r"
        os.environ["GITHUB_TOKEN"] = "ghp_test_value"

    def commits(self) -> int:
        return int(git(self.repo, "rev-list", "--count", "main..HEAD").stdout.strip())

    def change(self):
        self.on_agent_branch()
        self.tools.edit_file("src/page.html", "<p>unique line</p>", "<p>changed</p>")

    def test_a_name_used_locally_gets_a_number(self):
        self.assertEqual(self.tools.create_branch("fix-thing")["branch"], "agent/fix-thing")
        git(self.repo, "checkout", "--quiet", "main")
        again = self.tools.create_branch("fix-thing")
        self.assertEqual(again["branch"], "agent/fix-thing-2", again)
        self.assertIn("already taken", again["note"])
        git(self.repo, "checkout", "--quiet", "main")
        self.assertEqual(self.tools.create_branch("fix-thing")["branch"], "agent/fix-thing-3")

    def test_a_name_used_on_the_remote_gets_a_number(self):
        origin = Path(tempfile.mkdtemp(prefix="dev-team-origin-")).resolve()
        self.addCleanup(shutil.rmtree, origin, ignore_errors=True)
        git(origin, "init", "--quiet", "--bare", "-b", "main")
        git(self.repo, "remote", "add", "origin", str(origin))
        git(self.repo, "push", "--quiet", "origin", "main", "main:agent/someone-elses")
        result = self.tools.create_branch("someone-elses")
        self.assertEqual(result["branch"], "agent/someone-elses-2", result)
        self.assertEqual(result["base"], "origin/main")

    def test_without_a_remote_the_name_is_checked_locally(self):
        result = self.tools.create_branch("local-only")
        self.assertEqual(result["branch"], "agent/local-only")
        self.assertNotIn("note", result)

    def test_a_rejected_push_keeps_the_commit_and_a_retry_pushes_it(self):
        self.online()
        self.change()
        self.push_fails = [" ! [rejected]        agent/fix-something -> agent/fix-something (fetch first)"]
        github = FakeGitHub()
        with unittest.mock.patch.object(self.tools.urllib.request, "urlopen", github):
            first = self.tools.commit_and_open_pr("Change", "body")
            self.assertEqual(first["status"], "error", first)
            self.assertEqual((first["committed_locally"], first["pushed"]), (True, False))
            self.assertIn("already has a branch named agent/fix-something", first["message"])
            self.assertIn("nothing was force-pushed", first["message"])
            self.assertEqual(github.requests, [], "no pull request without a push")
            self.assertEqual(self.commits(), 1)
            second = self.tools.commit_and_open_pr("Change", "body")
        self.assertEqual(second["status"], "success", second)
        self.assertEqual(second["pr_url"], "https://github.com/o/r/pull/7")
        self.assertEqual(self.commits(), 1, "the retry pushes the same commit")
        self.assertEqual(len(self.pushes), 2)
        for args in self.pushes:
            self.assertFalse(any(a in ("-f", "--force", "--force-with-lease") or a.startswith("+")
                                 for a in args), args)

    def test_any_failed_push_says_the_commit_is_safe(self):
        self.online()
        self.change()
        self.push_fails = ["fatal: unable to access: Could not resolve host"]
        with unittest.mock.patch.object(self.tools.urllib.request, "urlopen", FakeGitHub()):
            result = self.tools.commit_and_open_pr("Change", "body")
        self.assertIn("The push failed", result["message"])
        self.assertIn("safe on the local branch", result["message"])

    def test_an_open_pull_request_is_returned_not_opened_again(self):
        self.online()
        self.change()
        github = FakeGitHub(open_prs=[[{"html_url": "https://github.com/o/r/pull/3"}]])
        with unittest.mock.patch.object(self.tools.urllib.request, "urlopen", github):
            result = self.tools.commit_and_open_pr("Change", "body")
        self.assertEqual((result["status"], result["pr_url"], result["already_open"]),
                         ("success", "https://github.com/o/r/pull/3", True))
        self.assertEqual([m for m, _ in github.requests], ["GET"], "no second pull request")
        self.assertIn("head=o%3Aagent%2Ffix-something", github.requests[0][1])

    def test_a_pull_request_opened_meanwhile_is_that_pull_request(self):
        self.online()
        self.change()
        github = FakeGitHub(open_prs=[[], [{"html_url": "https://github.com/o/r/pull/9"}]],
                            create=urllib.error.HTTPError("u", 422, "Unprocessable", None, None))
        with unittest.mock.patch.object(self.tools.urllib.request, "urlopen", github):
            result = self.tools.commit_and_open_pr("Change", "body")
        self.assertEqual((result["status"], result["pr_url"]), ("success", "https://github.com/o/r/pull/9"))
        self.assertEqual([m for m, _ in github.requests], ["GET", "POST", "GET"])

    def test_a_second_call_after_success_opens_nothing_new(self):
        self.online()
        self.change()
        github = FakeGitHub(open_prs=[[], [{"html_url": "https://github.com/o/r/pull/7"}]])
        with unittest.mock.patch.object(self.tools.urllib.request, "urlopen", github):
            first = self.tools.commit_and_open_pr("Change", "body")
            second = self.tools.commit_and_open_pr("Change", "body")
        self.assertEqual((first["pr_url"], second["pr_url"]), ("https://github.com/o/r/pull/7",) * 2)
        self.assertTrue(second["already_open"])
        self.assertEqual([m for m, _ in github.requests], ["GET", "POST", "GET"])
        self.assertEqual(self.commits(), 1)

    def test_nothing_uncommitted_and_nothing_ahead_is_refused(self):
        self.on_agent_branch()
        self.assertRefused(self.tools.commit_and_open_pr("Change", "body"), "no changes to commit")
        self.assertEqual(self.pushes, [])

    def test_without_github_settings_a_retry_still_reports_the_local_commit(self):
        self.change()
        first = self.tools.commit_and_open_pr("Change", "body")
        second = self.tools.commit_and_open_pr("Change", "body")
        self.assertTrue(first["committed_locally"] and second["committed_locally"])
        self.assertEqual(self.commits(), 1)


JUNIT = """<?xml version="1.0" encoding="utf-8"?>
<testsuites><testsuite name="s" tests="4">
  <testcase classname="tests.test_api" name="test_ok"/>
  <testcase classname="tests.test_api" name="test_bad"><failure message="assert 1 == 2">trace</failure></testcase>
  <testcase classname="tests.test_api" name="test_boom"><error message="KeyError: 'x'"/></testcase>
  <testcase classname="tests.test_api" name="test_later"><skipped message="todo"/></testcase>
</testsuite></testsuites>
"""


class PerTestResults(GuardrailTest):
    """With test_report set, run_tests lists every test, and never reads a stale report."""

    def configure(self, command: list, report: str = "reports/junit.xml") -> None:
        (self.repo / ".agent.json").write_text(json.dumps(
            {"test_command": command, "protected_paths": [], "test_report": report}), encoding="utf-8")

    def test_results_are_listed_per_test(self):
        (self.repo / "junit_src.xml").write_text(JUNIT, encoding="utf-8")
        self.configure(["python", "-c", "import os, shutil; os.makedirs('reports', exist_ok=True); "
                        "shutil.copy('junit_src.xml', 'reports/junit.xml'); raise SystemExit(1)"])
        tests = self.tools.run_tests()["tests"]
        self.assertEqual((tests["total"], tests["passed"], tests["failed"], tests["skipped"]), (4, 1, 2, 1))
        self.assertEqual(tests["passed_tests"], ["tests.test_api::test_ok"])
        self.assertIn({"test": "tests.test_api::test_bad", "message": "assert 1 == 2"}, tests["failures"])
        self.assertIn("tests.test_api::test_boom", [f["test"] for f in tests["failures"]])

    def test_a_stale_report_is_never_read_as_this_run(self):
        (self.repo / "reports").mkdir()
        (self.repo / "reports" / "junit.xml").write_text(JUNIT, encoding="utf-8")
        self.configure(["python", "-c", "pass"])  # writes no report this time
        tests = self.tools.run_tests()["tests"]
        self.assertIn("wrote no report", tests["note"])
        self.assertFalse((self.repo / "reports" / "junit.xml").exists())

    def test_a_broken_report_is_reported_not_raised(self):
        self.configure(["python", "-c", "import os; os.makedirs('reports', exist_ok=True); "
                        "open('reports/junit.xml', 'w').write('<not xml')"])
        self.assertIn("not valid XML", self.tools.run_tests()["tests"]["note"])

    def test_a_report_outside_the_repo_is_refused(self):
        self.configure(["python", "-c", "pass"], report="../elsewhere.xml")
        self.assertRefused(self.tools.run_tests(), "outside")

    def test_a_report_cannot_point_into_git(self):
        self.configure(["python", "-c", "pass"], report=".git/config")
        self.assertRefused(self.tools.run_tests(), "protected")
        self.assertTrue((self.repo / ".git" / "config").exists())

    def test_without_test_report_nothing_changes(self):
        self.assertNotIn("tests", self.tools.run_tests())


class DocPaths(GuardrailTest):
    """write_doc writes Markdown documents under doc_paths and nothing else."""

    def setUp(self) -> None:
        super().setUp()
        config = json.loads(AGENT_CONFIG)
        config["doc_paths"] = ["docs/architecture.md", "docs/adr/*.md", "src/tests/*.md", ".agent.json"]
        (self.repo / ".agent.json").write_text(json.dumps(config), encoding="utf-8")
        git(self.repo, "commit", "--quiet", "-am", "doc_paths")  # create_branch needs a clean tree

    def test_an_adr_and_the_architecture_doc_can_be_written(self):
        self.on_agent_branch()
        self.assertEqual(self.tools.write_doc("docs/adr/0002-appointments.md", "# ADR\n")["action"], "created")
        self.assertEqual(self.tools.write_doc("docs/architecture.md", "# A\n")["status"], "success")
        self.assertEqual(self.tools.write_doc("docs/architecture.md", "# B\n")["action"], "replaced")
        self.assertEqual((self.repo / "docs" / "architecture.md").read_text(encoding="utf-8"), "# B\n")

    def test_only_markdown(self):
        self.on_agent_branch()
        (self.repo / ".agent.json").write_text(json.dumps(
            {**json.loads(AGENT_CONFIG), "doc_paths": ["docs/*"]}), encoding="utf-8")
        self.assertRefused(self.tools.write_doc("docs/run.py", "print('x')"), "markdown")

    def test_a_path_outside_doc_paths_is_refused(self):
        self.on_agent_branch()
        self.assertRefused(self.tools.write_doc("docs/other.md", "x"), "doc_paths")
        self.assertRefused(self.tools.write_doc("src/page.md", "x"), "doc_paths")

    def test_doc_paths_never_reach_protected_files_or_the_config(self):
        self.on_agent_branch()
        self.assertRefused(self.tools.write_doc("src/tests/notes.md", "x"), "protected")
        self.assertRefused(self.tools.write_doc(".agent.json", "{}"), "markdown")
        self.assertIn("doc_paths", (self.repo / ".agent.json").read_text(encoding="utf-8"))

    def test_doc_paths_never_reach_git(self):
        self.on_agent_branch()
        (self.repo / ".agent.json").write_text(json.dumps(
            {**json.loads(AGENT_CONFIG), "doc_paths": [".git/*.md"]}), encoding="utf-8")
        self.assertRefused(self.tools.write_doc(".git/notes.md", "x"), "protected")

    def test_doc_paths_cannot_escape_the_repo(self):
        self.on_agent_branch()
        self.assertRefused(self.tools.write_doc("../outside.md", "x"), "outside")

    def test_writing_a_doc_needs_an_agent_branch(self):
        self.assertRefused(self.tools.write_doc("docs/architecture.md", "x"), "agent/ branch")

    def test_no_doc_paths_means_no_docs(self):
        self.on_agent_branch()
        (self.repo / ".agent.json").write_text(AGENT_CONFIG, encoding="utf-8")
        self.assertRefused(self.tools.write_doc("docs/architecture.md", "x"), "no doc_paths")


if __name__ == "__main__":
    unittest.main()
