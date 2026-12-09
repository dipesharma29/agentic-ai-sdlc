"""Tests for mvp/call_agent.py: an approval is sent only for a gate nobody has answered.

Answering a gate twice makes ADK replay the run while the first is still going, which
cancelled a live run on 8 December 2026 (see docs/STATE.md).

Run from the repository root::

    python -m unittest discover -s mvp/tests -q
"""

import importlib.util
import tempfile
import unittest
from pathlib import Path

_spec = importlib.util.spec_from_file_location(
    "call_agent_under_test", Path(__file__).resolve().parents[1] / "call_agent.py")
call_agent = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(call_agent)


def ask(call_id: str, tool: str = "submit_story") -> dict:
    return {"author": "code_analysis", "content": {"parts": [{"functionCall": {
        "id": call_id, "name": "adk_request_confirmation",
        "args": {"originalFunctionCall": {"name": tool}}}}]}}


def answer(call_id: str) -> dict:
    return {"author": "user", "content": {"parts": [{"functionResponse": {
        "id": call_id, "name": "adk_request_confirmation", "response": {"confirmed": True}}}]}}


class PendingApproval(unittest.TestCase):

    def test_an_unanswered_gate_is_pending(self):
        pending = call_agent.pending_approval({"events": [ask("a")]})
        self.assertEqual(pending["id"], "a")

    def test_an_answered_gate_is_not_pending(self):
        self.assertIsNone(call_agent.pending_approval({"events": [ask("a"), answer("a")]}))

    def test_after_the_story_is_answered_the_pr_gate_is_pending(self):
        events = [ask("story"), answer("story"), ask("pr", "commit_and_open_pr")]
        self.assertEqual(call_agent.pending_approval({"events": events})["id"], "pr")

    def test_a_session_with_no_gate_or_no_events_has_nothing_pending(self):
        self.assertIsNone(call_agent.pending_approval({"events": [{"content": None}]}))
        self.assertIsNone(call_agent.pending_approval({}))


class GatePayload(unittest.TestCase):
    """What an answer to a gate carries."""

    def test_no_options_is_a_plain_answer(self):
        self.assertEqual(call_agent.gate_payload([]), {"comment": "", "edited_story": ""})

    def test_text_options(self):
        payload = call_agent.gate_payload(["--comment", " Add paging ", "--edit", "As a clerk"])
        self.assertEqual(payload, {"comment": "Add paging", "edited_story": "As a clerk"})

    def test_text_from_a_file_keeps_quotes_and_lines(self):
        story = 'USER STORY: As a clerk...\n- "dr. iyer" is Dr. Iyer\n'
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "story.txt"
            path.write_text(story, encoding="utf-8-sig")  # Notepad's BOM is dropped
            payload = call_agent.gate_payload(["--edit-file", str(path)])
        self.assertEqual(payload["edited_story"], story.strip())

    def test_bad_options_are_refused(self):
        for options in (["--comment"], ["--approve", "x"], ["--edit", "a", "--edit-file", "b"]):
            with self.subTest(options=options), self.assertRaises(ValueError):
                call_agent.gate_payload(options)

    def test_a_missing_file_is_an_error(self):
        with self.assertRaises(OSError):
            call_agent.gate_payload(["--comment-file", "no/such/file.txt"])


if __name__ == "__main__":
    unittest.main()
