"""Tests for the audit trail's redaction and storage (mvp/dev_team/audit_log.py) and the
run report (mvp/run_report.py).

Both are loaded straight from their paths, because importing the dev_team package pulls
in ADK. That keeps these runnable in CI with nothing installed.

Run from the repository root::

    python -m unittest discover -s mvp/tests -q
"""

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

MVP = Path(__file__).resolve().parents[1]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


audit_log = _load("audit_log_under_test", MVP / "dev_team" / "audit_log.py")
run_report = _load("run_report_under_test", MVP / "run_report.py")

TOKEN = "ghp_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"


class Redaction(unittest.TestCase):
    """Nothing secret reaches the audit trail, however it is passed."""

    def test_secret_keys_are_masked_at_any_depth(self):
        safe = audit_log.redact({"args": {"github_token": "x", "API_KEY": "y", "path": "a.py"}}, [])
        self.assertEqual(safe["args"], {"github_token": "***", "API_KEY": "***", "path": "a.py"})

    def test_token_counts_are_not_mistaken_for_secrets(self):
        counts = {"prompt_tokens": 1000, "output_tokens": 200, "total_tokens": 1200}
        self.assertEqual(audit_log.redact(counts, []), counts)

    def test_known_secret_values_are_masked_inside_text(self):
        safe = audit_log.redact({"message": "push failed for /secret/key.json"}, ["/secret/key.json"])
        self.assertEqual(safe["message"], "push failed for ***")

    def test_token_shapes_are_masked_without_being_known(self):
        text = audit_log.redact(f"remote: denied {TOKEN}; header Bearer abc.def-123", [])
        self.assertNotIn(TOKEN, text)
        self.assertNotIn("abc.def-123", text)

    def test_private_keys_are_masked(self):
        pem = "-----BEGIN PRIVATE KEY-----\nMIIabc\n-----END PRIVATE KEY-----"
        self.assertEqual(audit_log.redact(f"key: {pem}", []), "key: ***")

    def test_long_strings_and_lists_are_cut(self):
        self.assertIn("more characters", audit_log.redact("x" * 5000, []))
        self.assertEqual(len(audit_log.redact(list(range(80)), [])), audit_log.MAX_ITEMS + 1)

    def test_other_objects_become_text(self):
        self.assertEqual(audit_log.redact({"n": 1, "ok": True, "none": None, "obj": object}, [])["n"], 1)
        self.assertIsInstance(audit_log.redact(object, []), str)


class Storage(unittest.TestCase):

    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp(prefix="audit-test-"))
        self.log = audit_log.AuditLog(self.dir)

    def test_records_are_numbered_timestamped_and_redacted(self):
        self.log.write("s-1", "tool_call", tool="commit_and_open_pr", args={"token": TOKEN})
        self.log.write("s-1", "tool_result", tool="commit_and_open_pr", result={"message": TOKEN})
        records = audit_log.read(self.log.path("s-1"))
        self.assertEqual([r["seq"] for r in records], [1, 2])
        self.assertTrue(all("ts" in r for r in records))
        self.assertNotIn(TOKEN, self.log.path("s-1").read_text(encoding="utf-8"))

    def test_sessions_get_separate_files_and_ids_cannot_escape(self):
        self.log.write("s-1", "run_start")
        self.log.write("../../evil", "run_start")
        self.assertTrue(self.log.path("s-1").exists())
        self.assertEqual(self.log.path("../../evil").parent, self.dir)

    def test_an_unwritable_folder_never_raises(self):
        blocker = self.dir / "file"
        blocker.write_text("not a folder", encoding="utf-8")
        self.assertIsNone(audit_log.AuditLog(blocker / "sub").write("s", "run_start"))


def _part(text=None, thought=None, function_call=None):
    """A stand-in for google.genai.types.Part."""
    return SimpleNamespace(text=text, thought=thought, function_call=function_call)


class ReplyText(unittest.TestCase):
    """model_call records carry the reply's text, cut and redacted."""

    def test_text_parts_are_joined_and_thoughts_and_calls_left_out(self):
        parts = [_part(thought=True, text="planning..."), _part("The story "), _part("is ready."),
                 _part(function_call={"name": "submit_story"})]
        self.assertEqual(audit_log.reply_text(parts), "The story is ready.")

    def test_empty_replies_give_no_text(self):
        self.assertEqual(audit_log.reply_text(None), "")
        self.assertEqual(audit_log.reply_text([_part(function_call={"name": "x"}), _part("  ")]), "")

    def test_long_replies_are_cut_at_4000_with_an_ellipsis(self):
        text = audit_log.reply_text([_part("x" * 5000)])
        self.assertEqual(len(text), audit_log.MAX_REPLY)
        self.assertTrue(text.endswith("…"))
        self.assertEqual(audit_log.reply_text([_part("y" * 4000)]), "y" * 4000)

    def test_written_text_is_redacted_but_not_cut_at_the_usual_limit(self):
        log = audit_log.AuditLog(Path(tempfile.mkdtemp(prefix="audit-test-")))
        text = audit_log.reply_text([_part("z" * 3000 + f" pushed with {TOKEN}")])
        record = log.write("s-1", "model_call", agent="coding", total_tokens=10, text=text)
        self.assertNotIn(TOKEN, record["text"])
        self.assertIn("***", record["text"])
        self.assertNotIn("more characters", record["text"])
        self.assertEqual(audit_log.read(log.path("s-1"))[0]["text"], record["text"])

    def test_a_secret_across_the_cut_is_masked_before_it_is_cut(self):
        token = "ghp_" + "A" * 36
        for secrets in ([], [token]):  # by pattern, and as a known value
            text = audit_log.reply_text([_part("x" * 3980 + token + " more")], secrets=secrets)
            self.assertNotIn("ghp_A", text, secrets)
            self.assertIn("***", text)
            written = audit_log.redact({"text": text}, secrets=secrets)["text"]
            self.assertNotIn("ghp_", written)
        known = "s3cret-value-123"
        self.assertEqual(audit_log.reply_text([_part(f"x{known}y")], secrets=[known]), "x***y")


def _trail() -> list[dict]:
    def rec(seq, event, **f):
        return {"seq": seq, "ts": f"2026-12-08T10:00:{seq:02d}+00:00", "event": event, **f}
    return [
        rec(1, "run_start", task="Add an appointments endpoint"),
        rec(2, "agent_start", agent="code_analysis"),
        rec(3, "model_call", agent="code_analysis", prompt_tokens=1000, output_tokens=200),
        rec(4, "tool_result", agent="code_analysis", tool="run_tests", status="failed", duration_ms=2100,
            result={"status": "failed", "tests": {"total": 3, "passed": 2, "failed": 1, "skipped": 0,
                                                  "failures": [{"test": "t::test_x", "message": "boom"}]}}),
        rec(5, "human_decision", agent="code_analysis", gate="story", confirmed=False,
            payload={"comment": "Add paging"}),
        rec(6, "agent_end", agent="code_analysis", duration_ms=40000),
        rec(7, "tool_error", agent="coding", tool="edit_file", error="KeyError: x"),
        rec(8, "human_decision", agent="code_review", gate="pr", confirmed=True, payload=None),
    ]


class Report(unittest.TestCase):

    def test_report_names_tests_decisions_tokens_and_errors(self):
        report = run_report.render(_trail())
        self.assertIn("**Task:** Add an appointments endpoint", report)
        self.assertIn("failed: 2 passed, 1 failed, 0 skipped of 3", report)
        self.assertIn("FAILED `t::test_x`: boom", report)
        self.assertIn("**story gate: sent back**: Add paging", report)
        self.assertIn("**pr gate: approved**", report)
        self.assertIn("| code_analysis | 1 | 40.0s | 1000 | 200 |", report)
        self.assertIn("tool_error", report)

    def test_load_reads_a_file_and_skips_bad_lines(self):
        path = Path(tempfile.mkdtemp()) / "s.jsonl"
        path.write_text("\n".join(json.dumps(r) for r in _trail()) + "\nnot json\n", encoding="utf-8")
        self.assertEqual(len(run_report.load(str(path))), len(_trail()))

    def test_masked_or_missing_counts_do_not_break_the_report(self):
        trail = _trail() + [{"seq": 9, "ts": "2026-12-08T10:00:09+00:00", "event": "model_call",
                             "agent": "coding", "prompt_tokens": "***", "output_tokens": None}]
        self.assertIn("| **total** | | | 1000 | 200 |", run_report.render(trail))

    def test_each_kind_of_gate_answer_is_named(self):
        def decision(gate, confirmed, payload):
            return {"event": "human_decision", "gate": gate, "confirmed": confirmed,
                    "payload": payload}
        cases = [
            (decision("story", True, {"comment": "", "edited_story": ""}), "approved"),
            (decision("story", True, {"edited_story": "As a clerk"}), "approved with an edited story"),
            (decision("story", False, {"comment": "Add paging"}), "sent back"),
            (decision("story", False, {"comment": ""}), "rejected"),
            (decision("pr", False, {"comment": "Not now"}), "rejected"),
            (decision("pr", True, None), "approved"),
        ]
        for record, expected in cases:
            with self.subTest(expected=expected):
                self.assertEqual(run_report._verdict(record), expected)

    def test_an_empty_trail_says_so(self):
        self.assertIn("empty", run_report.render([]))


if __name__ == "__main__":
    unittest.main()
