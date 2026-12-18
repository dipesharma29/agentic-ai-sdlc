"""Tests for the console's view of the feedback store (mvp/console/feedback_view.py).

Standard library only. Run from the repository root::

    python -m unittest discover -s mvp/tests -q
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

MVP = Path(__file__).resolve().parents[1]
if str(MVP) not in sys.path:
    sys.path.insert(0, str(MVP))

from console import feedback_view  # noqa: E402  after the path is set

from feedback.store import Decision, SqliteFeedbackStore  # noqa: E402


class FeedbackView(unittest.TestCase):

    def setUp(self) -> None:
        self.db = Path(tempfile.mkdtemp(prefix="feedback-view-")) / "feedback.db"
        store = SqliteFeedbackStore(self.db)
        store.record(Decision("o/r", "story", "approved", "fine", "USER STORY: x", "e-1",
                              created_at="2026-12-08T10:00:00+00:00"))
        store.record(Decision("o/r", "pr", "rejected", "not now", "", "e-2",
                              created_at="2026-12-09T10:00:00+00:00"))
        store.record(Decision("o/r", "story", "changes_requested", "add paging", "USER STORY: y", "e-3",
                              created_at="2026-12-10T10:00:00+00:00"))

    def test_newest_first_with_every_field(self):
        rows = feedback_view.decisions(self.db)
        self.assertEqual([r["comment"] for r in rows], ["add paging", "not now", "fine"])
        for key in ("id", "repo", "stage", "gate", "decision", "comment", "story", "run_id",
                    "agent_models", "commit", "created_at"):
            self.assertIn(key, rows[0])
        self.assertEqual(rows[0]["gate"], "story")

    def test_each_decision_is_mapped_to_its_session_through_the_trails(self):
        # run_id is the invocation that answered the gate; the trail's run_start names it.
        trails = {"s-aaa": [{"event": "run_start", "invocation": "e-0", "task": "Add paging"},
                            {"event": "run_end", "invocation": "e-0"},
                            {"event": "run_start", "invocation": "e-1", "task": ""}],
                  "s-bbb": [{"event": "run_start", "invocation": "e-2", "task": "Sort pets"}]}
        rows = {r["run_id"]: r for r in feedback_view.decisions(self.db, runs=trails)}
        self.assertEqual((rows["e-1"]["session_id"], rows["e-1"]["task"]), ("s-aaa", "Add paging"))
        self.assertEqual((rows["e-2"]["session_id"], rows["e-2"]["task"]), ("s-bbb", "Sort pets"))
        # No trail names e-3: no session, so the page shows it without a link.
        self.assertEqual((rows["e-3"]["session_id"], rows["e-3"]["task"]), (None, ""))
        self.assertIsNone(feedback_view.decisions(self.db)[0]["session_id"])

    def test_filter_by_gate(self):
        self.assertEqual([r["run_id"] for r in feedback_view.decisions(self.db, "pr")], ["e-2"])
        self.assertEqual(len(feedback_view.decisions(self.db, "story")), 2)
        with self.assertRaises(ValueError):
            feedback_view.decisions(self.db, "merge")

    def test_a_missing_database_is_empty_and_is_not_created(self):
        missing = self.db.parent / "nope" / "feedback.db"
        self.assertEqual(feedback_view.decisions(missing), [])
        self.assertFalse(missing.parent.exists())

    def test_each_row_says_whether_later_runs_read_it(self):
        rows = {r["run_id"]: r for r in feedback_view.decisions(self.db)}
        self.assertEqual({k: (r["lesson"], r["used_as_lesson"]) for k, r in rows.items()},
                         {"e-1": (True, False), "e-2": (True, True), "e-3": (True, True)})

    def test_set_lesson_switches_one_row(self):
        row = next(r for r in feedback_view.decisions(self.db) if r["run_id"] == "e-3")
        self.assertTrue(feedback_view.set_lesson(self.db, row["id"], False))
        again = next(r for r in feedback_view.decisions(self.db) if r["run_id"] == "e-3")
        self.assertEqual((again["lesson"], again["used_as_lesson"]), (False, False))
        self.assertFalse(feedback_view.set_lesson(self.db, "no-such-id", False))
        with self.assertRaises(ValueError):
            feedback_view.set_lesson(self.db, row["id"], 1)

    def test_set_lesson_never_creates_a_missing_database(self):
        missing = self.db.parent / "nope" / "feedback.db"
        self.assertFalse(feedback_view.set_lesson(missing, "x", False))
        self.assertFalse(missing.parent.exists())

    def test_the_path_comes_from_the_environment(self):
        with mock.patch.dict(os.environ, {"FEEDBACK_DB": str(self.db)}):
            self.assertEqual(feedback_view.db_path(), self.db)
            self.assertEqual(len(feedback_view.decisions()), 3)


if __name__ == "__main__":
    unittest.main()
