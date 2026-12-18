"""Tools for the dev team's agents. Language-agnostic: everything repo-specific comes from
the target repo's .agent.json (test command, protected paths, optional editable paths,
optional test_report for per-test results, optional doc_paths for documentation).

Guardrails are enforced here in code, not in the prompt:
- every path must stay inside the target repo;
- if editable_paths is set, only files under those folders can be changed;
- protected paths (tests, config, .git) can't be edited;
- creatable_paths (globs) may allow a NEW file inside a protected folder, never .git/,
  and later edits to that file while it is still uncommitted; committed files stay locked;
- edits are exact find-and-replace (must match exactly once);
- doc_paths (globs) let write_doc create or replace .md documents only, never anything
  protected, never .agent.json, and only on an agent/ branch;
- the only command that can run is the repo's test_command (no shell), and it runs
  with an allow-listed environment, so the repo's code never sees the agent's secrets;
- the GitHub token is passed in the environment, never in a command line or URL;
- git work happens only on branches named agent/*; nothing is ever merged.
"""

import base64
import json
import os
import re
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path, PurePosixPath
from xml.etree import ElementTree

# Default matches mvp/docker-compose.yml and dev_team/.env.example. A wrong path here
# surfaces as "Target repo has no .agent.json" on the first tool call.
REPO = Path(os.getenv("TARGET_REPO", "/app/mvp/workspace/agentic-ai-sdlc")).resolve()
SKIP_DIRS = {".git", "node_modules", "target", "build", "dist", "__pycache__", ".venv",
             ".pytest_cache", ".ruff_cache", ".mypy_cache", ".tox"}
MAX_READ_LINES = 400
MAX_LIST_FILES = 500
MAX_DIFF_CHARS = 20000
MAX_REPORT_BYTES = 5_000_000
MAX_LISTED_TESTS = 200
MAX_TEST_CASES = 300
TEST_TIMEOUT_SECONDS = int(os.getenv("TEST_TIMEOUT_SECONDS", "300"))
BRANCH_PREFIX = "agent/"
# Never writable, whatever .agent.json says. A new file under .git/hooks/ would be run
# by the agent's own commit, so .git/ is kept out of reach of creatable_paths too.
HARD_PROTECTED = (".git/",)
# The test command runs the target repo's own code, so it gets only the environment it
# needs to run, never the agent's credentials. A repo can name more variables with
# "test_env" in .agent.json (e.g. JAVA_HOME); SECRET_ENV is refused even then.
TEST_ENV_ALLOW = (
    "PATH", "HOME", "LANG", "LC_ALL", "LC_CTYPE", "TZ", "TMPDIR", "TEMP", "TMP",
    "VIRTUAL_ENV",
    # Windows needs these to start a process at all.
    "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT", "USERPROFILE",
    "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE",
)
SECRET_ENV = ("GITHUB_TOKEN", "GOOGLE_APPLICATION_CREDENTIALS")


# ---------- helpers ----------

def _config() -> dict:
    path = REPO / ".agent.json"
    if not path.exists():
        raise FileNotFoundError("Target repo has no .agent.json (test_command, protected_paths)")
    return json.loads(path.read_text(encoding="utf-8"))


def _inside_repo(relative_path: str) -> Path:
    target = (REPO / relative_path).resolve()
    if target != REPO and REPO not in target.parents:
        raise PermissionError(f"'{relative_path}' is outside the repository")
    return target


def _under(rel: str, folder: str) -> bool:
    """True if rel is folder itself or inside it. 'src-other' is not inside 'src'."""
    p = folder.rstrip("/")
    return rel == p or rel.startswith(p + "/")


def _matches(rel: str, pattern: str) -> bool:
    """Anchored glob match against the repo-relative path. '*' never crosses a '/'."""
    return PurePosixPath("/" + rel).match("/" + pattern.lstrip("/"))


def _check_editable(relative_path: str, *, creating: bool = False) -> Path:
    """Refuse any path the agent may not change. Order matters; each step only narrows.

    1. containment, 2. editable_paths allow-list, 3. HARD_PROTECTED (never config),
    4. creatable_paths: a NEW file matching a glob may be created even inside a
       protected folder, so a feature can add tests without being able to edit them.
       The same file may then be edited while it is not in HEAD, so an agent can fix
       a mistake (a lint error) in a test it wrote itself, never one already committed.
    5. protected_paths.
    """
    target = _inside_repo(relative_path)
    rel = target.relative_to(REPO).as_posix()
    config = _config()
    editable = [p.rstrip("/") for p in config.get("editable_paths", [])]  # optional allow-list
    if editable and not any(e in ("", ".") or _under(rel, e) for e in editable):
        raise PermissionError(f"'{rel}' is outside the editable paths {editable}")
    for hard in HARD_PROTECTED:
        if _under(rel, hard):
            raise PermissionError(f"'{rel}' is protected and can't be changed by the agent")
    if any(_matches(rel, pattern) for pattern in config.get("creatable_paths", [])) and (
            not target.exists() if creating else _not_in_head(rel)):
        return target
    for protected in config.get("protected_paths", []):
        if _under(rel, protected):
            raise PermissionError(f"'{rel}' is protected and can't be changed by the agent")
    return target


def _git(*args: str, env: dict | None = None) -> subprocess.CompletedProcess:
    # check=False: callers inspect returncode; a failed git command is a result, not a crash.
    return subprocess.run(["git", *args], cwd=REPO, capture_output=True, text=True,
                          timeout=120, check=False, env=env)


def _github_auth_env(token: str) -> dict:
    """The environment for a git call that talks to GitHub with the token.

    The token goes in an HTTP header set through GIT_CONFIG_* variables, so it never
    appears in a command line (visible to any process listing) or in a remote URL.
    """
    basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
    return {**os.environ,
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader",
            "GIT_CONFIG_VALUE_0": f"AUTHORIZATION: basic {basic}"}


def _test_env(config: dict) -> dict:
    """The allow-listed environment the repo's test command runs with."""
    extra = [name for name in config.get("test_env", []) if name not in SECRET_ENV]
    return {k: v for k, v in os.environ.items() if k.upper() in TEST_ENV_ALLOW or k in extra}


def _walk(root: Path) -> list[str]:
    """Every file under root as a sorted repo-relative path, skipping SKIP_DIRS."""
    return sorted(p.relative_to(REPO).as_posix() for p in root.rglob("*")
                  if p.is_file() and not (SKIP_DIRS & set(p.relative_to(REPO).parts)))


def _not_in_head(rel: str) -> bool:
    """True only if git positively says HEAD has no such path. Any git error means False,
    so a failure to check refuses the edit rather than allowing it."""
    result = _git("ls-tree", "--name-only", "HEAD", "--", rel)
    return result.returncode == 0 and not result.stdout.strip()


def _current_branch() -> str:
    return _git("rev-parse", "--abbrev-ref", "HEAD").stdout.strip()


def _repo_id() -> str:
    """Which checkout, at which commit. Attached to every empty or missing result.

    The agent works on a clone at TARGET_REPO, not on the human's working tree.
    When someone edits their own copy and the agent says "no such problem", both
    are telling the truth about different files. Saying where we looked turns a
    confusing disagreement into an obvious one.
    """
    head = _git("rev-parse", "--short", "HEAD").stdout.strip() or "unknown"
    return f"{REPO} @ {head} ({_current_branch() or 'unknown'})"


# ---------- read ----------

def list_files(sub_path: str = "") -> dict:
    """List files in the target repository (optionally under a sub-folder).

    Args:
        sub_path: folder inside the repo; empty for the whole repo.
    """
    try:
        root = _inside_repo(sub_path)
    except PermissionError as e:
        return {"status": "error", "message": str(e)}
    files = _walk(root)
    result = {"status": "success", "count": len(files), "files": files[:MAX_LIST_FILES]}
    if len(files) > MAX_LIST_FILES:
        result["truncated"] = True
        result["note"] = (f"Showing {MAX_LIST_FILES} of {len(files)} files. "
                          "Pass a sub_path to list one folder.")
    return result


def search_code(keywords: str, max_results: int = 30) -> dict:
    """Find lines containing any of the keywords (case-insensitive). Lines matching more keywords rank first.

    Args:
        keywords: space-separated words, e.g. 'about href nav'.
        max_results: maximum lines to return.
    """
    words = [w.lower() for w in keywords.split() if w]
    if not words:
        return {"status": "error", "message": "Give at least one keyword"}
    scored = []
    # Every file, not list_files' capped listing: a search must not skip half a large repo.
    for rel in _walk(REPO):
        try:
            lines = (REPO / rel).read_text(encoding="utf-8").splitlines()
        except (UnicodeDecodeError, OSError):
            continue  # binary or unreadable file
        for n, line in enumerate(lines, 1):
            hits = sum(w in line.lower() for w in words)
            if hits:
                scored.append((hits, f"{rel}:{n}: {line.strip()[:200]}"))
    scored.sort(key=lambda s: -s[0])
    if not scored:
        return {"status": "success", "matches": [], "truncated": False,
                "searched": _repo_id(),
                "note": "No match in the target repo. If a human says it is there, they may "
                        "be looking at a different checkout, or the change is uncommitted."}
    return {"status": "success", "matches": [m for _, m in scored[:max_results]],
            "truncated": len(scored) > max_results}


def read_file(path: str, offset: int = 1, limit: int = MAX_READ_LINES) -> dict:
    """Read a text file from the target repository, with line numbers. Returns up to 400
    lines at a time; for a longer file, call again with offset set to next_offset.

    Args:
        path: repo-relative path.
        offset: first line to return, counted from 1.
        limit: most lines to return, at most 400.
    """
    try:
        target = _inside_repo(path)
        lines = target.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return {"status": "error", "message": f"No such file in {_repo_id()}: {path}"}
    except (PermissionError, UnicodeDecodeError, IsADirectoryError) as e:
        return {"status": "error", "message": str(e)}
    start = max(int(offset), 1)
    end = min(start - 1 + max(min(int(limit), MAX_READ_LINES), 1), len(lines))
    numbered = "\n".join(f"{i:4}| {lines[i - 1]}" for i in range(start, end + 1))
    result = {"status": "success", "path": path, "total_lines": len(lines),
              "from_line": start, "to_line": end, "content": numbered}
    if end < len(lines):
        result["next_offset"] = end + 1
    return result


# ---------- change ----------

def edit_file(path: str, old_text: str, new_text: str) -> dict:
    """Replace one exact piece of text in a file. old_text must appear exactly once
    (include enough surrounding text to make it unique). Do not include line-number prefixes.
    Existing tests can never be edited; a test file you created yourself in this run can be.

    Args:
        path: repo-relative path.
        old_text: exact existing text to replace.
        new_text: replacement text.
    """
    try:
        target = _check_editable(path)
        content = target.read_text(encoding="utf-8")
    except (PermissionError, FileNotFoundError, UnicodeDecodeError) as e:
        return {"status": "error", "message": str(e)}
    if not _current_branch().startswith(BRANCH_PREFIX):
        return {"status": "error", "message": "Create an agent/ branch with create_branch before editing"}
    count = content.count(old_text)
    if count != 1:
        return {"status": "error", "message": f"old_text found {count} times; it must match exactly once"}
    target.write_text(content.replace(old_text, new_text, 1), encoding="utf-8")
    return {"status": "success", "path": path}


def create_file(path: str, content: str) -> dict:
    """Create a NEW text file in the target repository. Refuses to overwrite an existing file.
    A new test file may be created where the repo's creatable_paths allows it, even though
    existing tests can never be edited.

    Args:
        path: repo-relative path of the new file.
        content: full file content.
    """
    try:
        target = _check_editable(path, creating=True)
    except (PermissionError, FileNotFoundError) as e:
        return {"status": "error", "message": str(e)}
    if target.exists():
        return {"status": "error", "message": "File already exists; use edit_file instead"}
    if not _current_branch().startswith(BRANCH_PREFIX):
        return {"status": "error", "message": "Create an agent/ branch with create_branch before editing"}
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return {"status": "success", "path": path}


def edit_new_test(path: str, old_text: str, new_text: str) -> dict:
    """Fix a test file YOU created in this run, for example after a lint error. Works like
    edit_file, but only on an uncommitted file matching the repo's creatable_paths. It can
    never change source code, or a test that is already committed.

    Args:
        path: repo-relative path of a test file you created with create_file.
        old_text: exact existing text to replace.
        new_text: replacement text.
    """
    try:
        rel = _inside_repo(path).relative_to(REPO).as_posix()
        patterns = _config().get("creatable_paths", [])
    except (PermissionError, FileNotFoundError) as e:
        return {"status": "error", "message": str(e)}
    if not (any(_matches(rel, pattern) for pattern in patterns) and _not_in_head(rel)):
        return {"status": "error", "message": f"'{rel}' is not a test file you created in this run; "
                                              "existing tests and source code can't be changed here"}
    return edit_file(path, old_text, new_text)


def write_doc(path: str, content: str) -> dict:
    """Create or fully replace a Markdown document the repo allows for documentation, such
    as its architecture document or an architecture decision record (ADR). Only paths the
    repo's .agent.json lists under doc_paths are accepted, and only .md files. It can never
    write code, tests or configuration.

    Args:
        path: repo-relative path of a .md file matching doc_paths, e.g. 'docs/adr/0002-x.md'.
        content: the whole new content of the document, in Markdown.
    """
    try:
        target = _inside_repo(path)
        rel = target.relative_to(REPO).as_posix()
        config = _config()
    except (PermissionError, FileNotFoundError) as e:
        return {"status": "error", "message": str(e)}
    patterns = config.get("doc_paths", [])
    if not patterns:
        return {"status": "error", "message": "This repo lists no doc_paths in .agent.json"}
    if not rel.endswith(".md"):
        return {"status": "error", "message": f"'{rel}' is not a Markdown (.md) document"}
    if not any(_matches(rel, pattern) for pattern in patterns):
        return {"status": "error", "message": f"'{rel}' is not under the doc_paths {patterns}"}
    # doc_paths can never reach what protects the repo, whatever .agent.json says.
    off_limits = [*HARD_PROTECTED, ".agent.json", *config.get("protected_paths", [])]
    if any(_under(rel, p) for p in off_limits) or target.name == ".agent.json":
        return {"status": "error", "message": f"'{rel}' is protected and can't be changed by the agent"}
    if not _current_branch().startswith(BRANCH_PREFIX):
        return {"status": "error", "message": "Create an agent/ branch with create_branch before editing"}
    existed = target.exists()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return {"status": "success", "path": rel, "action": "replaced" if existed else "created"}


def run_tests() -> dict:
    """Run the repository's own test command (from .agent.json). No other commands can be run.
    If the repo names a JUnit XML "test_report", the result also lists every test that
    passed, failed or was skipped."""
    try:
        config = _config()
        command = config["test_command"]
        report_path = _test_report_path(config)
    except (FileNotFoundError, KeyError) as e:
        return {"status": "error", "message": f"No test_command configured: {e}"}
    except PermissionError as e:
        return {"status": "error", "message": str(e)}
    if report_path and report_path.exists():
        report_path.unlink()  # a report left by an earlier run must never be read as this one
    try:
        # check=False: a failing test suite is the normal case this tool reports on.
        # env: the repo's tests are its own code, so they never see the agent's secrets.
        result = subprocess.run(command, cwd=REPO, capture_output=True, text=True,
                                timeout=TEST_TIMEOUT_SECONDS, check=False,
                                env=_test_env(config))
    except subprocess.TimeoutExpired:
        return {"status": "error", "message": f"Tests timed out after {TEST_TIMEOUT_SECONDS}s"}
    output = (result.stdout + result.stderr)[-4000:]
    outcome = {"status": "passed" if result.returncode == 0 else "failed",
               "exit_code": result.returncode, "output": output}
    if report_path:
        outcome["tests"] = _read_junit(report_path)
    return outcome


def _test_report_path(config: dict) -> Path | None:
    """The JUnit XML file .agent.json names as "test_report", if any, inside the repo."""
    name = config.get("test_report")
    if not name:
        return None
    path = _inside_repo(name)  # PermissionError if it points outside the repo
    rel = path.relative_to(REPO).as_posix()
    if any(_under(rel, hard) for hard in HARD_PROTECTED):
        raise PermissionError(f"test_report '{rel}' is inside a protected folder")
    return path


def _read_junit(path: Path) -> dict:
    """Per-test results from a JUnit XML report: the format pytest, Maven Surefire, Gradle
    and jest-junit all write. Never raises: a missing or broken report is reported."""
    if not path.exists():
        return {"note": f"The test command wrote no report at {path.relative_to(REPO).as_posix()}"}
    if path.stat().st_size > MAX_REPORT_BYTES:
        return {"note": f"The test report is over {MAX_REPORT_BYTES // 1_000_000} MB; not read"}
    try:
        # The file comes from the repo's own test run. Python's expat parser does not
        # resolve external entities and caps entity expansion, so a hostile file cannot
        # reach the network or the disk through it.
        root = ElementTree.parse(path).getroot()
    except ElementTree.ParseError as e:
        return {"note": f"The test report is not valid XML: {e}"}
    passed, failed, skipped, cases = [], [], [], []
    for case in root.iter("testcase"):
        name = "::".join(p for p in (case.get("classname"), case.get("name")) if p)
        problem = case.find("failure")
        if problem is None:
            problem = case.find("error")
        if problem is not None:
            detail = (problem.get("message") or problem.text or "").strip()
            failed.append({"test": name, "message": detail[:300]})
            outcome = "failed"
        elif case.find("skipped") is not None:
            skipped.append(name)
            outcome = "skipped"
        else:
            passed.append(name)
            outcome = "passed"
        if len(cases) < MAX_TEST_CASES:
            cases.append({"test": name, "outcome": outcome})
    return {"total": len(passed) + len(failed) + len(skipped), "passed": len(passed),
            "failed": len(failed), "skipped": len(skipped),
            "failures": failed[:MAX_LISTED_TESTS], "passed_tests": passed[:MAX_LISTED_TESTS],
            "skipped_tests": skipped[:MAX_LISTED_TESTS], "cases": cases}


# ---------- git / PR ----------

def create_branch(name: str) -> dict:
    """Create and switch to a new working branch from the base branch. The name gets the 'agent/' prefix.

    Args:
        name: short kebab-case name, e.g. 'fix-about-link'.
    """
    slug = re.sub(r"[^a-z0-9-]+", "-", name.lower()).strip("-")
    slug = re.sub(r"^agent-", "", slug)[:50]
    if not slug:
        return {"status": "error", "message": "Invalid branch name"}
    base = os.getenv("BASE_BRANCH", "main")
    if _git("status", "--porcelain").stdout.strip():
        return {"status": "error",
                "message": "Working tree has uncommitted changes; a human must clean it up first"}
    # Branch from the remote's latest base, not from whatever the clone last saw, so the
    # agent never re-fixes something already merged. Without a remote, or if the fetch
    # fails, fall back to the local base and say so.
    start, notes, remote_heads = base, [], set()
    if _git("remote", "get-url", "origin").returncode == 0:
        token = os.getenv("GITHUB_TOKEN", "")
        auth = _github_auth_env(token) if token else None
        fetched = _git("fetch", "--quiet", "origin", base, env=auth)
        if fetched.returncode == 0:
            start = f"origin/{base}"
        else:
            notes.append("Could not fetch origin; branched from the local base, which may be out of date.")
        heads = _remote_heads(auth)
        if heads is None:
            notes.append("Could not list the remote's branches; the name was checked locally only.")
        else:
            remote_heads = heads
    # A name already used, here or on the remote (an earlier run of the same task, or work
    # set aside by park_leftovers), gets a number, so the push can never clash with it.
    branch = _free_branch(BRANCH_PREFIX + slug, remote_heads)
    if branch is None:
        return {"status": "error", "message": f"Every name from {BRANCH_PREFIX}{slug} to "
                                              f"-{MAX_BRANCH_SUFFIX} is taken; pick another name"}
    _git("checkout", base)
    r = _git("checkout", "-b", branch, start)
    if r.returncode != 0:
        return {"status": "error", "message": r.stderr.strip()}
    result = {"status": "success", "branch": branch, "base": start}
    if branch != BRANCH_PREFIX + slug:
        notes.append(f"{BRANCH_PREFIX}{slug} was already taken, so this run works on {branch}.")
    if notes:
        result["note"] = " ".join(notes)
    return result


MAX_BRANCH_SUFFIX = 50


def _remote_heads(env) -> set[str] | None:
    """The branch names origin has, or None if they could not be listed."""
    listed = _git("ls-remote", "--heads", "origin", env=env)
    if listed.returncode != 0:
        return None
    return {line.split("refs/heads/", 1)[1].strip()
            for line in listed.stdout.splitlines() if "refs/heads/" in line}


def _free_branch(name: str, remote_heads: set[str]) -> str | None:
    """name, or name-2, name-3 and so on: the first not used locally or on the remote."""
    for n in range(1, MAX_BRANCH_SUFFIX + 1):
        candidate = name if n == 1 else f"{name}-{n}"
        local = _git("rev-parse", "--verify", "--quiet", f"refs/heads/{candidate}").returncode == 0
        if not local and candidate not in remote_heads:
            return candidate
    return None


def is_clean() -> bool:
    """Whether the clone has no uncommitted changes. A git failure counts as not clean."""
    status = _git("status", "--porcelain")
    return status.returncode == 0 and not status.stdout.strip()


def park_leftovers(note: str) -> dict:
    """Set aside what an earlier run left uncommitted, so the next run starts from a clean
    clone. Code calls this when a run starts; it is never an agent's tool.

    A run that ends without a pull request (rejected at a gate, out of rounds, or cut off)
    leaves its files uncommitted on its agent/ branch, and create_branch then refuses to
    start the next run. This commits those files on that same branch and checks out the
    base branch. Nothing is pushed and nothing is deleted: the work stays on its branch.
    Uncommitted changes on a branch that is not an agent/ branch are a human's: they are
    left alone, and create_branch still refuses. A clean clone left on an agent/ branch is
    switched to the base branch too, so a new run can never adopt an earlier run's branch.
    Never raises.

    Args:
        note: why, for the commit message.
    """
    try:
        branch = _current_branch()
        base = os.getenv("BASE_BRANCH", "main")
        if is_clean():
            if branch.startswith(BRANCH_PREFIX) and _git("checkout", base).returncode == 0:
                return {"status": "clean", "left": branch}
            return {"status": "clean"}
        if not branch.startswith(BRANCH_PREFIX):
            return {"status": "skipped", "branch": branch,
                    "message": f"Uncommitted changes on '{branch}', which is not an agent/ "
                               "branch, are left for a human."}
        _git("add", "-A")
        committed = _git("commit", "-m", f"Set aside, not pushed: {note}"[:200])
        if committed.returncode != 0:
            return {"status": "error", "branch": branch,
                    "message": (committed.stderr or committed.stdout).strip()}
        switched = _git("checkout", base)
        if switched.returncode != 0:
            return {"status": "error", "branch": branch, "set_aside": True,
                    "message": switched.stderr.strip()}
        return {"status": "set_aside", "branch": branch,
                "commit": _git("rev-parse", "--short", branch).stdout.strip()}
    except (OSError, subprocess.SubprocessError) as e:
        return {"status": "error", "message": f"{type(e).__name__}: {e}"}


def switch_branch(branch: str) -> dict:
    """Check out a run's own agent/ branch again, only when nothing is uncommitted. Code
    calls this when a paused run resumes after another run used the clone; it is never an
    agent's tool. Never raises."""
    try:
        if not branch.startswith(BRANCH_PREFIX):
            return {"status": "error", "message": f"'{branch}' is not an agent/ branch"}
        if not is_clean():
            return {"status": "error", "message": "The clone has uncommitted changes"}
        switched = _git("checkout", branch)
        if switched.returncode != 0:
            return {"status": "error", "message": switched.stderr.strip()}
        return {"status": "success", "branch": branch}
    except (OSError, subprocess.SubprocessError) as e:
        return {"status": "error", "message": f"{type(e).__name__}: {e}"}


def docs_changes() -> dict:
    """The document changes for the architecture review: the diff of every file under the
    repo's doc_paths against where this branch left the base branch (origin/<base> when
    known, else the local base), new untracked files in full. Code calls this, not an
    agent. Never raises: a problem is a note.
    """
    result = {"files": [], "docs_diff": "", "truncated": False}
    try:
        patterns = _config().get("doc_paths", [])
    except (FileNotFoundError, json.JSONDecodeError) as e:
        return {**result, "note": f"Could not read .agent.json: {e}"}
    if not patterns:
        return {**result, "note": "This repo lists no doc_paths in .agent.json"}
    base = os.getenv("BASE_BRANCH", "main")
    ref = next((r for r in (f"origin/{base}", base)
                if _git("rev-parse", "--verify", "--quiet", r).returncode == 0), None)
    since = _git("merge-base", ref, "HEAD").stdout.strip() if ref else ""
    if not since:
        return {**result, "note": f"No base branch '{base}' to compare with"}

    def docs(paths: list[str]) -> list[str]:
        return [p for p in paths if p and any(_matches(p, pattern) for pattern in patterns)]

    changed = docs(_git("diff", "--name-only", since).stdout.splitlines())
    new = docs(_git("ls-files", "--others", "--exclude-standard").stdout.splitlines())
    diff = _git("diff", since, "--", *changed).stdout if changed else ""
    for rel in new:
        if len(diff) > MAX_DIFF_CHARS:
            break
        try:
            # Same containment as the write tools; never follow a link, even inside the repo.
            target = _inside_repo(rel)
            if (REPO / rel).is_symlink() or not target.is_file():
                continue
            with target.open(encoding="utf-8") as f:
                lines = f.read(MAX_DIFF_CHARS + 1).splitlines()
        except (OSError, UnicodeDecodeError):  # PermissionError is an OSError
            continue
        diff += (f"diff --git a/{rel} b/{rel}\nnew file mode 100644\n--- /dev/null\n"
                 f"+++ b/{rel}\n@@ -0,0 +1,{len(lines)} @@\n"
                 + "".join(f"+{line}\n" for line in lines))
    return {"files": sorted({*changed, *new}), "docs_diff": diff[:MAX_DIFF_CHARS],
            "truncated": len(diff) > MAX_DIFF_CHARS, "base": ref}


def show_changes() -> dict:
    """Show the diff of all uncommitted changes the agent has made, including new files."""
    # Plain `git diff` skips untracked files, so a new test file would be committed without
    # ever appearing in a review. Intent-to-add records the path only, not its content.
    new_files = [f for f in _git("ls-files", "--others", "--exclude-standard").stdout.splitlines() if f]
    if new_files:
        _git("add", "--intent-to-add", "--", *new_files)
    diff = _git("diff").stdout
    result = {"status": "success", "branch": _current_branch(), "new_files": new_files,
              "files": [f for f in _git("diff", "--name-only").stdout.splitlines() if f],
              "stat": _git("diff", "--stat").stdout,
              # Head first: the start of a change is never the part that gets dropped.
              "diff": diff[:MAX_DIFF_CHARS], "truncated": len(diff) > MAX_DIFF_CHARS}
    if result["truncated"]:
        result["note"] = (f"The diff is {len(diff)} characters; only the first {MAX_DIFF_CHARS} "
                          "are shown. Read the remaining files in 'files' with read_file.")
    return result


def commit_and_open_pr(title: str, body: str) -> dict:
    """Commit all changes on the current agent/ branch, push it, and open a pull request.
    Only call this after run_tests passed. A human reviews and merges the PR; you never merge.
    Safe to call again: it commits only what is uncommitted, pushes again if a push failed,
    and returns the pull request already open for this branch instead of opening another.

    Args:
        title: short PR title.
        body: PR description: the task, root cause, what changed, test result.
    """
    branch = _current_branch()
    if not branch.startswith(BRANCH_PREFIX):
        return {"status": "error", "message": "Not on an agent/ branch"}
    if _git("status", "--porcelain").stdout.strip():
        _git("add", "-A")
        c = _git("commit", "-m", title)
        if c.returncode != 0:
            return {"status": "error", "message": c.stderr.strip()}
    elif not _commits_ahead():
        return {"status": "error", "message": "No changes to commit"}
    # From here on the work is committed on the branch, whatever happens next.

    repo_slug, token = os.getenv("GITHUB_REPO", ""), os.getenv("GITHUB_TOKEN", "")
    if not (repo_slug and token):
        return {"status": "success", "committed_locally": True, "branch": branch,
                "note": "GITHUB_REPO / GITHUB_TOKEN not set, so nothing was pushed and no PR was opened."}

    # The token travels in a header set through the environment, never in argv or the URL.
    # Never a force-push: a branch of the same name on GitHub is someone else's work.
    auth_env = _github_auth_env(token)
    p = _git("push", f"https://github.com/{repo_slug}.git", f"{branch}:{branch}", env=auth_env)
    if p.returncode != 0:
        message = p.stderr.replace(token, "***").replace(auth_env["GIT_CONFIG_VALUE_0"], "***").strip()
        clash = any(w in message for w in ("non-fast-forward", "fetch first", "[rejected]"))
        why = (f"GitHub already has a branch named {branch} with other work, so it was not "
               "overwritten." if clash else f"The push failed: {message}")
        return {"status": "error", "committed_locally": True, "pushed": False, "branch": branch,
                "message": f"{why} The commit is safe on the local branch {branch}; nothing "
                           "was force-pushed. A human can push it, or calling commit_and_open_pr "
                           "again retries the push.", "detail": message[:300]}

    existing = _open_pr(repo_slug, branch, token)
    if existing:
        return {"status": "success", "branch": branch, "pr_url": existing, "already_open": True}
    req = urllib.request.Request(
        f"https://api.github.com/repos/{repo_slug}/pulls", method="POST",
        data=json.dumps({"title": title, "body": body, "head": branch,
                         "base": os.getenv("BASE_BRANCH", "main")}).encode(),
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            pr = json.loads(resp.read())
    except urllib.error.HTTPError as e:
        # A pull request opened meanwhile (a call made twice) is that pull request.
        existing = _open_pr(repo_slug, branch, token) if e.code == 422 else None
        if existing:
            return {"status": "success", "branch": branch, "pr_url": existing, "already_open": True}
        # The branch is already pushed, so say so: the work is not lost and a human can
        # open the PR by hand. A common cause: the token lacks pull-request write access.
        detail = e.read().decode("utf-8", "replace")[:300].replace(token, "***")
        return {"status": "error", "pushed": True, "branch": branch,
                "message": f"Pushed, but GitHub refused the pull request ({e.code}): {detail}"}
    except urllib.error.URLError as e:
        return {"status": "error", "pushed": True, "branch": branch,
                "message": f"Pushed, but could not reach GitHub: {str(e.reason)[:200]}"}
    return {"status": "success", "branch": branch, "pr_url": pr.get("html_url")}


def _commits_ahead() -> bool:
    """Whether the branch has commits its base does not (the remote's base when known)."""
    base = os.getenv("BASE_BRANCH", "main")
    for ref in (f"origin/{base}", base):
        if _git("rev-parse", "--verify", "--quiet", ref).returncode == 0:
            counted = _git("rev-list", "--count", f"{ref}..HEAD")
            return counted.returncode == 0 and counted.stdout.strip() not in ("", "0")
    return False


def _open_pr(repo_slug: str, branch: str, token: str) -> str | None:
    """The link of the open pull request for this branch, or None (none, or GitHub could
    not be asked: then the caller opens one, and GitHub refuses a duplicate itself)."""
    owner = repo_slug.split("/", 1)[0]
    query = urllib.parse.urlencode({"head": f"{owner}:{branch}", "state": "open"})
    req = urllib.request.Request(
        f"https://api.github.com/repos/{repo_slug}/pulls?{query}",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            found = json.loads(resp.read())
    except (urllib.error.URLError, ValueError, TimeoutError):
        return None
    if isinstance(found, list) and found and isinstance(found[0], dict):
        return found[0].get("html_url")
    return None
