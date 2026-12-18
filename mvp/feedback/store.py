"""Where developer decisions are kept, and how past ones are found again.

A *decision* is a human's verdict at an approval gate: a generated user story
(``stage="story"``), the design (``stage="architecture"``) or the pull request
(``stage="pr"``), with an optional comment.
Later runs call ``recent`` to pull the lessons that look relevant to the new task.

The layout is chosen so a move to Firestore is an adapter plus an export, not a
redesign:

- one table, ``feedback``, which becomes one collection;
- ``id`` is a UUID string, which becomes the document id;
- ``repo``, ``stage``, ``decision``, ``created_at`` and ``schema_version`` are real
  columns, because those are what queries filter and sort on;
- every other field lives in one JSON ``data`` column whose keys map 1:1 to
  document fields, so adding a field needs no migration.

A decision is a *lesson* for later runs only if a human corrected something (a send-back
or a rejection), it has a comment, and no human has switched it off (``lesson=False``):
an approval's comment ("good work") is praise, not guidance. ``set_lesson`` switches one
decision on or off; nothing is ever deleted.

Invalid input (an unknown stage or decision, an empty repo) raises ``ValueError``.
This is a library, not an agent tool: the tool that wraps it turns errors into the
``{"status": "error", ...}`` dict the model reads.
"""

import json
import os
import re
import sqlite3
import uuid
from contextlib import closing
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol

SCHEMA_VERSION = 1
STAGES = ("story", "architecture", "pr")
DECISIONS = ("approved", "rejected", "changes_requested")
# Only a correction can teach a later run something.
LESSON_DECISIONS = ("changes_requested", "rejected")

# Fields stored in the JSON ``data`` column. Everything else is a column of its own. A row
# saved before a field existed reads it as the field's default (``lesson`` is True).
DATA_FIELDS = ("run_id", "comment", "story", "agent_models", "commit", "lesson")

DEFAULT_DB = Path(__file__).resolve().parents[1] / "data" / "feedback.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS feedback (
    id             TEXT PRIMARY KEY,
    repo           TEXT NOT NULL,
    stage          TEXT NOT NULL,
    decision       TEXT NOT NULL,
    created_at     TEXT NOT NULL,
    schema_version INTEGER NOT NULL,
    data           TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS feedback_repo_created ON feedback (repo, created_at);
CREATE INDEX IF NOT EXISTS feedback_stage ON feedback (stage);
CREATE INDEX IF NOT EXISTS feedback_decision ON feedback (decision);
"""

# Words shorter than this ("a", "to", "of") match almost everything and say nothing.
MIN_WORD = 3


@dataclass
class Decision:
    """One human verdict at an approval gate.

    ``id`` and ``created_at`` are filled in by ``record`` when left empty.
    """

    repo: str
    stage: str
    decision: str
    comment: str = ""
    story: str = ""
    run_id: str = ""
    agent_models: dict = field(default_factory=dict)
    commit: str = ""
    lesson: bool = True
    id: str = ""
    created_at: str = ""
    schema_version: int = SCHEMA_VERSION

    def to_document(self) -> dict:
        """Return every field as one flat dict: the Firestore document, plus its id."""
        return {
            "id": self.id,
            "repo": self.repo,
            "stage": self.stage,
            "decision": self.decision,
            "created_at": self.created_at,
            "schema_version": self.schema_version,
            **{name: getattr(self, name) for name in DATA_FIELDS},
        }

    @classmethod
    def from_document(cls, doc: dict) -> "Decision":
        """Build a Decision from a flat dict, ignoring keys it does not know.

        Args:
            doc: A dict shaped like ``to_document``'s output.
        """
        known = {name for name in cls.__dataclass_fields__}
        return cls(**{key: value for key, value in doc.items() if key in known})


class FeedbackStore(Protocol):
    """What the agents need from any feedback store, local or cloud."""

    def record(self, decision: Decision) -> str:
        """Save a decision and return its id.

        Args:
            decision: The verdict to save. An empty ``id`` or ``created_at`` is filled in.
        """
        ...

    def recent(self, repo: str, query: str = "", k: int = 5,
               lessons_only: bool = False) -> list[Decision]:
        """Return up to k past decisions for one repo, most relevant first.

        Args:
            repo: Only decisions for this repository are considered.
            query: Free text, usually the new task. Ranked by shared words with each
                decision's comment and story; newer wins a tie.
            k: The most decisions to return.
            lessons_only: keep only decisions that are lessons (see is_lesson).
        """
        ...

    def set_lesson(self, decision_id: str, lesson: bool) -> bool:
        """Switch one decision on or off as a lesson. Returns False if no such id.

        Args:
            decision_id: The decision's id.
            lesson: False keeps it out of every later run's lessons.
        """
        ...

    def all(self) -> list[Decision]:
        """Return every decision, oldest first. Used by the export."""
        ...


def default_db_path() -> Path:
    """Return the database path: ``FEEDBACK_DB`` if set, else ``mvp/data/feedback.db``."""
    return Path(os.environ.get("FEEDBACK_DB") or DEFAULT_DB)


def words(text: str) -> set[str]:
    """Return the lower-cased words in text worth matching on.

    Args:
        text: Any text.
    """
    return {word for word in re.findall(r"[a-z0-9]+", text.lower()) if len(word) >= MIN_WORD}


def rank(decisions: list[Decision], query: str, k: int) -> list[Decision]:
    """Order decisions by word overlap with query, keeping the given order on a tie.

    Args:
        decisions: Candidates, newest first.
        query: Free text to match against each comment and story.
        k: The most decisions to return.
    """
    wanted = words(query)
    # sorted() is stable, so equal scores keep their newest-first order.
    ranked = sorted(decisions, key=lambda d: -len(wanted & words(f"{d.comment} {d.story}")))
    return ranked[: max(k, 0)]


def is_lesson(decision: Decision) -> bool:
    """Whether a later run should read this decision: a correction, with a comment, that
    no human switched off."""
    return (decision.lesson is not False and decision.decision in LESSON_DECISIONS
            and bool(str(decision.comment or "").strip()))


def _lessons(decisions: list[Decision], lessons_only: bool) -> list[Decision]:
    return [d for d in decisions if is_lesson(d)] if lessons_only else decisions


def prepare(decision: Decision) -> Decision:
    """Check a decision and fill in its id and timestamp.

    Args:
        decision: The decision about to be saved. Changed in place and returned.
    """
    if not decision.repo:
        raise ValueError("repo is required")
    if decision.stage not in STAGES:
        raise ValueError(f"stage must be one of {STAGES}, not {decision.stage!r}")
    if decision.decision not in DECISIONS:
        raise ValueError(f"decision must be one of {DECISIONS}, not {decision.decision!r}")
    if not isinstance(decision.lesson, bool):
        raise ValueError("lesson must be True or False")
    if not decision.id:
        decision.id = str(uuid.uuid4())
    if not decision.created_at:
        decision.created_at = datetime.now(UTC).isoformat()
    return decision


class InMemoryFeedbackStore:
    """A FeedbackStore kept in a list. For tests; nothing survives the process."""

    def __init__(self):
        self.rows: list[Decision] = []

    def record(self, decision: Decision) -> str:
        """Save a decision and return its id.

        Args:
            decision: The verdict to save. An empty ``id`` or ``created_at`` is filled in.
        """
        prepare(decision)
        self.rows.append(Decision.from_document(decision.to_document()))
        return decision.id

    def recent(self, repo: str, query: str = "", k: int = 5,
               lessons_only: bool = False) -> list[Decision]:
        """Return up to k past decisions for one repo, most relevant first.

        Args:
            repo: Only decisions for this repository are considered.
            query: Free text ranked by shared words with comment and story.
            k: The most decisions to return.
            lessons_only: keep only decisions that are lessons (see is_lesson).
        """
        # Newest first; on an equal timestamp the later insert counts as newer.
        indexed = [(row.created_at, n, row) for n, row in enumerate(self.rows) if row.repo == repo]
        newest = [row for _, _, row in sorted(indexed, key=lambda t: (t[0], t[1]), reverse=True)]
        return rank(_lessons(newest, lessons_only), query, k)

    def set_lesson(self, decision_id: str, lesson: bool) -> bool:
        """Switch one decision on or off as a lesson. Returns False if no such id.

        Args:
            decision_id: The decision's id.
            lesson: False keeps it out of every later run's lessons.
        """
        if not isinstance(lesson, bool):
            raise ValueError("lesson must be True or False")
        for row in self.rows:
            if row.id == decision_id:
                row.lesson = lesson
                return True
        return False

    def all(self) -> list[Decision]:
        """Return every decision, oldest first."""
        return sorted(self.rows, key=lambda row: row.created_at)


class SqliteFeedbackStore:
    """A FeedbackStore in a local SQLite file, created with its folder on first use."""

    def __init__(self, path: str | os.PathLike | None = None):
        """Open (or create) the store.

        Args:
            path: The database file. Defaults to ``default_db_path()``.
        """
        self.path = Path(path) if path else default_db_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as conn, conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(SCHEMA)

    def connect(self) -> sqlite3.Connection:
        """Open a new connection. Each call site closes its own."""
        return sqlite3.connect(self.path)

    def record(self, decision: Decision) -> str:
        """Save a decision and return its id.

        Args:
            decision: The verdict to save. An empty ``id`` or ``created_at`` is filled in.
        """
        prepare(decision)
        data = json.dumps({name: getattr(decision, name) for name in DATA_FIELDS}, ensure_ascii=False)
        with closing(self.connect()) as conn, conn:
            conn.execute(
                "INSERT INTO feedback (id, repo, stage, decision, created_at, schema_version, data)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    decision.id,
                    decision.repo,
                    decision.stage,
                    decision.decision,
                    decision.created_at,
                    decision.schema_version,
                    data,
                ),
            )
        return decision.id

    def recent(self, repo: str, query: str = "", k: int = 5,
               lessons_only: bool = False) -> list[Decision]:
        """Return up to k past decisions for one repo, most relevant first.

        Args:
            repo: Only decisions for this repository are considered.
            query: Free text ranked by shared words with comment and story.
            k: The most decisions to return.
            lessons_only: keep only decisions that are lessons (see is_lesson).
        """
        # rowid breaks a tie between two inserts with the same timestamp.
        rows = self.select("WHERE repo = ? ORDER BY created_at DESC, rowid DESC", (repo,))
        return rank(_lessons(rows, lessons_only), query, k)

    def set_lesson(self, decision_id: str, lesson: bool) -> bool:
        """Switch one decision on or off as a lesson. Returns False if no such id. Only the
        ``lesson`` key of the row's data changes; the rest of the row is kept as it is.

        Args:
            decision_id: The decision's id.
            lesson: False keeps it out of every later run's lessons.
        """
        if not isinstance(lesson, bool):
            raise ValueError("lesson must be True or False")
        with closing(self.connect()) as conn, conn:
            row = conn.execute("SELECT data FROM feedback WHERE id = ?", (decision_id,)).fetchone()
            if row is None:
                return False
            data = {**json.loads(row[0]), "lesson": lesson}
            conn.execute("UPDATE feedback SET data = ? WHERE id = ?",
                         (json.dumps(data, ensure_ascii=False), decision_id))
        return True

    def all(self) -> list[Decision]:
        """Return every decision, oldest first."""
        return self.select("ORDER BY created_at, rowid", ())

    def select(self, clause: str, params: tuple) -> list[Decision]:
        """Run a SELECT over the feedback table and build Decisions from the rows.

        Args:
            clause: The SQL after ``FROM feedback``. Constant text only; values go in params.
            params: Values for the clause's ``?`` placeholders.
        """
        sql = "SELECT id, repo, stage, decision, created_at, schema_version, data FROM feedback " + clause
        with closing(self.connect()) as conn:
            rows = conn.execute(sql, params).fetchall()
        return [
            Decision.from_document(
                {
                    "id": row[0],
                    "repo": row[1],
                    "stage": row[2],
                    "decision": row[3],
                    "created_at": row[4],
                    "schema_version": row[5],
                    **json.loads(row[6]),
                }
            )
            for row in rows
        ]
