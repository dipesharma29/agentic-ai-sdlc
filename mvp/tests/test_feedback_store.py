"""Tests for the developer feedback store in mvp/feedback/.

Both stores run the same behaviour tests, so the in-memory one used elsewhere in
tests cannot drift from the SQLite one that holds real data. Each test that
touches disk works in its own temporary folder.

The ``feedback`` package is standard library only, so this suite needs nothing
installed. Run from the repository root::

    python -m unittest discover -s mvp/tests -q
"""

import importlib
import io
import json
import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

POC = Path(__file__).resolve().parents[1]
if str(POC) not in sys.path:
    sys.path.insert(0, str(POC))

store_mod = importlib.import_module("feedback.store")
export_mod = importlib.import_module("feedback.export")
Decision = store_mod.Decision


def decision(repo="acme/site", stage="pr", verdict="approved", **fields):
    """Build a Decision with sensible defaults for a test."""
    return Decision(repo=repo, stage=stage, decision=verdict, **fields)


class StoreBehaviour:
    """Tests every FeedbackStore must pass. Subclasses supply make_store()."""

    def make_store(self):
        raise NotImplementedError

    def setUp(self):
        self.store = self.make_store()

    def test_record_returns_id_and_fills_timestamp(self):
        d = decision(comment="Looks good")
        new_id = self.store.record(d)
        self.assertTrue(new_id)
        self.assertEqual(d.id, new_id)
        self.assertTrue(d.created_at.endswith("+00:00"), d.created_at)

    def test_recent_returns_what_was_recorded(self):
        new_id = self.store.record(
            decision(
                stage="story",
                verdict="changes_requested",
                comment="Story misses the mobile layout",
                story="As a visitor I want prices shown",
                run_id="run-1",
                agent_models={"code_review": "gemini-2.5-flash"},
                commit="abc123",
            )
        )
        [got] = self.store.recent("acme/site", "mobile")
        self.assertEqual(got.id, new_id)
        self.assertEqual(got.stage, "story")
        self.assertEqual(got.decision, "changes_requested")
        self.assertEqual(got.agent_models, {"code_review": "gemini-2.5-flash"})
        self.assertEqual(got.commit, "abc123")
        self.assertEqual(got.run_id, "run-1")

    def test_repos_are_isolated(self):
        self.store.record(decision(repo="acme/site", comment="pricing table wrong"))
        self.store.record(decision(repo="other/app", comment="pricing table wrong"))
        got = self.store.recent("acme/site", "pricing")
        self.assertEqual([d.repo for d in got], ["acme/site"])
        self.assertEqual(self.store.recent("nobody/none", "pricing"), [])

    def test_newest_first_when_nothing_matches(self):
        for n in range(3):
            self.store.record(decision(comment=f"note {n}", created_at=f"2026-12-0{n + 1}T00:00:00+00:00"))
        got = self.store.recent("acme/site", "", k=5)
        self.assertEqual([d.comment for d in got], ["note 2", "note 1", "note 0"])

    def test_same_timestamp_later_insert_counts_as_newer(self):
        stamp = "2026-12-01T00:00:00+00:00"
        self.store.record(decision(comment="first", created_at=stamp))
        self.store.record(decision(comment="second", created_at=stamp))
        self.assertEqual([d.comment for d in self.store.recent("acme/site")], ["second", "first"])

    def test_more_shared_words_ranks_higher_newest_breaks_ties(self):
        self.store.record(decision(comment="price formatting wrong", created_at="2026-12-01T00:00:00+00:00"))
        self.store.record(decision(comment="unrelated header colour", created_at="2026-12-02T00:00:00+00:00"))
        self.store.record(decision(comment="price wrong again", created_at="2026-12-03T00:00:00+00:00"))
        self.store.record(decision(story="consultation price formatting", created_at="2026-12-04T00:00:00+00:00"))
        got = self.store.recent("acme/site", "Fix the consultation price formatting", k=3)
        # 3 words, then 2 words (older), then 1 word; the header note has none.
        self.assertEqual(
            [d.created_at[:10] for d in got], ["2026-12-04", "2026-12-01", "2026-12-03"]
        )

    def test_k_limits_results(self):
        for n in range(4):
            self.store.record(decision(comment=f"note {n}"))
        self.assertEqual(len(self.store.recent("acme/site", "", k=2)), 2)
        self.assertEqual(self.store.recent("acme/site", "", k=0), [])

    def test_hostile_text_is_stored_literally(self):
        nasty = "x'); DROP TABLE feedback; -- \" OR 1=1 %s ? \\ é✓"
        self.store.record(decision(repo=nasty, comment=nasty, story=nasty))
        self.store.record(decision(comment="still here"))
        [got] = self.store.recent(nasty)
        self.assertEqual(got.repo, nasty)
        self.assertEqual(got.comment, nasty)
        self.assertEqual(got.story, nasty)
        self.assertEqual(len(self.store.all()), 2)

    def test_invalid_values_are_refused(self):
        with self.assertRaises(ValueError):
            self.store.record(decision(stage="deploy"))
        with self.assertRaises(ValueError):
            self.store.record(decision(verdict="maybe"))
        with self.assertRaises(ValueError):
            self.store.record(decision(repo=""))
        self.assertEqual(self.store.all(), [])

    def test_lessons_are_corrections_with_a_comment_that_are_switched_on(self):
        self.store.record(decision(verdict="approved", comment="good work"))
        self.store.record(decision(verdict="changes_requested", comment=""))
        sent_back = self.store.record(decision(verdict="changes_requested", comment="Split it"))
        rejected = self.store.record(decision(verdict="rejected", comment="Out of scope"))
        off = self.store.record(decision(verdict="changes_requested", comment="one more time",
                                         lesson=False))
        got = {d.id for d in self.store.recent("acme/site", "", k=10, lessons_only=True)}
        self.assertEqual(got, {sent_back, rejected})
        self.assertNotIn(off, got)
        self.assertEqual(len(self.store.recent("acme/site", "", k=10)), 5,
                         "without lessons_only every decision is still returned")

    def test_k_counts_lessons_only(self):
        for n in range(3):
            self.store.record(decision(verdict="approved", comment=f"praise {n}"))
        kept = self.store.record(decision(verdict="rejected", comment="real lesson"))
        self.assertEqual([d.id for d in self.store.recent("acme/site", "", k=1, lessons_only=True)],
                         [kept])

    def test_set_lesson_switches_a_decision_off_and_on(self):
        new_id = self.store.record(decision(verdict="changes_requested", comment="Split it"))
        self.assertTrue(self.store.set_lesson(new_id, False))
        self.assertEqual(self.store.recent("acme/site", lessons_only=True), [])
        [row] = self.store.all()
        self.assertIs(row.lesson, False)
        self.assertEqual(row.comment, "Split it", "nothing else changes")
        self.assertTrue(self.store.set_lesson(new_id, True))
        self.assertEqual(len(self.store.recent("acme/site", lessons_only=True)), 1)

    def test_set_lesson_on_an_unknown_id_or_with_a_non_bool(self):
        self.assertFalse(self.store.set_lesson("no-such-id", False))
        new_id = self.store.record(decision(verdict="rejected", comment="x"))
        with self.assertRaises(ValueError):
            self.store.set_lesson(new_id, "no")
        with self.assertRaises(ValueError):
            self.store.record(decision(lesson="yes"))


class InMemoryStoreTest(StoreBehaviour, unittest.TestCase):
    def make_store(self):
        return store_mod.InMemoryFeedbackStore()


class SqliteStoreTest(StoreBehaviour, unittest.TestCase):
    def make_store(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        return store_mod.SqliteFeedbackStore(self.tmp / "feedback.db")

    def test_missing_folder_is_created(self):
        path = self.tmp / "not" / "yet" / "there" / "feedback.db"
        s = store_mod.SqliteFeedbackStore(path)
        s.record(decision())
        self.assertTrue(path.is_file())

    def test_env_var_sets_the_path(self):
        path = self.tmp / "from_env" / "fb.db"
        with mock.patch.dict(os.environ, {"FEEDBACK_DB": str(path)}):
            s = store_mod.SqliteFeedbackStore()
        self.assertEqual(s.path, path)
        self.assertTrue(path.is_file())

    def test_data_survives_a_new_instance(self):
        new_id = self.store.record(decision(comment="persisted"))
        again = store_mod.SqliteFeedbackStore(self.store.path)
        self.assertEqual([d.id for d in again.recent("acme/site")], [new_id])

    def test_a_row_saved_before_the_lesson_field_reads_as_switched_on(self):
        with sqlite3.connect(self.store.path) as conn:
            conn.execute(
                "INSERT INTO feedback (id, repo, stage, decision, created_at, schema_version, data)"
                " VALUES ('old', 'acme/site', 'story', 'changes_requested', '2026-12-01T00:00:00+00:00',"
                " 1, ?)", (json.dumps({"run_id": "", "comment": "Split it", "story": "",
                                       "agent_models": {}, "commit": ""}),))
        conn.close()
        [old] = self.store.recent("acme/site", lessons_only=True)
        self.assertIs(old.lesson, True)
        self.assertTrue(self.store.set_lesson("old", False))
        self.assertEqual(self.store.recent("acme/site", lessons_only=True), [])

    def test_schema_matches_the_firestore_shape(self):
        self.store.record(decision(comment="c", story="s", run_id="r", commit="h", agent_models={"a": "b"}))
        with sqlite3.connect(self.store.path) as conn:
            mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
            columns = [row[1] for row in conn.execute("PRAGMA table_info(feedback)")]
            data = json.loads(conn.execute("SELECT data FROM feedback").fetchone()[0])
        conn.close()
        self.assertEqual(mode, "wal")
        self.assertEqual(
            columns, ["id", "repo", "stage", "decision", "created_at", "schema_version", "data"]
        )
        self.assertEqual(set(data), {"run_id", "comment", "story", "agent_models", "commit", "lesson"})


class ExportTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.source = store_mod.SqliteFeedbackStore(self.tmp / "source.db")
        self.source.record(decision(stage="story", verdict="rejected", comment="too vague ✓"))
        self.source.record(decision(repo="other/app", agent_models={"dev": "gemini-2.5-pro"}))

    def test_one_json_object_per_line_with_id_and_every_field(self):
        out = io.StringIO()
        self.assertEqual(export_mod.write_jsonl(self.source, out), 2)
        lines = out.getvalue().splitlines()
        self.assertEqual(len(lines), 2)
        expected = {
            "id", "repo", "stage", "decision", "created_at", "schema_version",
            "run_id", "comment", "story", "agent_models", "commit", "lesson",
        }
        for line in lines:
            self.assertEqual(set(json.loads(line)), expected)

    def test_round_trip_keeps_every_document(self):
        for target in (store_mod.InMemoryFeedbackStore(), store_mod.SqliteFeedbackStore(self.tmp / "t.db")):
            with self.subTest(target=type(target).__name__):
                export_mod.round_trip(self.source, target, self.tmp / "export.jsonl")
                self.assertEqual(
                    [d.to_document() for d in target.all()],
                    [d.to_document() for d in self.source.all()],
                )

    def test_command_line_writes_the_file(self):
        out = self.tmp / "cli.jsonl"
        with mock.patch("sys.stderr", io.StringIO()):
            code = export_mod.main(["--db", str(self.source.path), "--out", str(out)])
        self.assertEqual(code, 0)
        self.assertEqual(len(export_mod.read_jsonl(out)), 2)


if __name__ == "__main__":
    unittest.main()
