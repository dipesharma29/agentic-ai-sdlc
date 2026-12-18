"""The feedback store as the console shows it: every human decision at any gate (story,
architecture, PR), newest first, optionally for one gate.

Reads feedback.store.SqliteFeedbackStore. Standard library only, so CI tests it. A missing
database is an empty list, never an error, and is never created by reading.
"""

import os
from pathlib import Path

from feedback.store import DEFAULT_DB, SqliteFeedbackStore, is_lesson

GATES = ("story", "architecture", "pr")


def db_path() -> Path:
    """FEEDBACK_DB if set, else mvp/data/feedback.db."""
    return Path(os.getenv("FEEDBACK_DB") or DEFAULT_DB)


def sessions_by_invocation(runs: dict[str, list[dict]]) -> dict[str, dict]:
    """{invocation id: {"session_id", "task"}} from the audit trails.

    The feedback store's run_id is the ADK invocation id of the run that answered the gate
    (gates.py records tool_context.invocation_id); the console's runs are ADK sessions. Each
    trail's run_start and run_end records carry their invocation, which gives the mapping.
    The task is the session's: a gate answer's run_start has no task text of its own.

    Args:
        runs: {session id: its trail's records}, as runs.load_trail gives them.
    """
    out: dict[str, dict] = {}
    for session_id, records in runs.items():
        task = ""
        for r in records:
            if r.get("event") == "run_start" and str(r.get("task") or "").strip():
                task = str(r["task"]).strip()
                break
        for r in records:
            invocation = r.get("invocation")
            if r.get("event") in ("run_start", "run_end") and isinstance(invocation, str) and invocation:
                out.setdefault(invocation, {"session_id": session_id, "task": task})
    return out


def decisions(path: str | os.PathLike | None = None, gate: str | None = None,
              runs: dict[str, list[dict]] | None = None) -> list[dict]:
    """Every decision as a dict, newest first.

    Each row has the store's fields, "gate" (the stage), and "session_id" and "task": the
    console run the decision belongs to and its task, or None and "" when no audit trail
    names its invocation (an old or deleted trail). Link to session_id, never to run_id.
    "lesson" is the human's switch; "used_as_lesson" says whether later runs read it (a
    correction with a comment, switched on).

    Args:
        path: the SQLite file; defaults to db_path(). Missing means no decisions.
        gate: "story", "architecture" or "pr" to keep only that gate's decisions; None
            keeps all.
        runs: {session id: trail records} used to find each decision's session.

    Raises:
        ValueError: gate is not None or one of GATES.
    """
    if gate is not None and gate not in GATES:
        raise ValueError(f"gate must be one of {', '.join(GATES)}")
    path = Path(path) if path else db_path()
    if not path.is_file():
        return []
    sessions = sessions_by_invocation(runs or {})
    rows = []
    for d in reversed(SqliteFeedbackStore(path).all()):
        if gate and d.stage != gate:
            continue
        doc = d.to_document()
        doc["gate"] = d.stage
        doc["used_as_lesson"] = is_lesson(d)
        found = sessions.get(d.run_id) or {}
        doc["session_id"] = found.get("session_id")
        doc["task"] = found.get("task", "")
        rows.append(doc)
    return rows


def set_lesson(path: str | os.PathLike | None, decision_id: str, lesson: bool) -> bool:
    """Switch one decision on or off as a lesson for later runs. False if the database or
    the decision does not exist; a missing database is never created.

    Args:
        path: the SQLite file; defaults to db_path().
        decision_id: the decision's id.
        lesson: False keeps it out of every later run's lessons.

    Raises:
        ValueError: lesson is not a bool.
    """
    if not isinstance(lesson, bool):
        raise ValueError("lesson must be true or false")
    path = Path(path) if path else db_path()
    if not path.is_file():
        return False
    return SqliteFeedbackStore(path).set_lesson(str(decision_id), lesson)
