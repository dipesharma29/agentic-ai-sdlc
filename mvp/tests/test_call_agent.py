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


def stories_call(*ids: str, locked: tuple = ()) -> dict:
    stories = [{"id": i, "locked": i in locked} for i in ids]
    return {"id": "c", "name": "adk_request_confirmation", "args": {
        "originalFunctionCall": {"name": "submit_stories"},
        "toolConfirmation": {"payload": {"stories": stories}}}}


class StoriesAnswer(unittest.TestCase):
    """The stories gate decides per story; the old single-story payload no longer fits."""

    def answer(self, confirmed, options, call=None):
        opts = call_agent.gate_payload(options)
        return call_agent.answer_payload(confirmed, opts, call or stories_call("S1", "S2", "S3", locked=("S1",)))

    def test_approve_approves_every_open_story(self):
        confirmed, payload = self.answer(True, [])
        self.assertTrue(confirmed)
        self.assertEqual([(d["id"], d["decision"]) for d in payload["decisions"]],
                         [("S2", "approve"), ("S3", "approve")])

    def test_reject_with_a_comment_sends_back_instead_of_stopping(self):
        confirmed, payload = self.answer(False, ["--comment", "Say who sees it"])
        self.assertTrue(confirmed)
        self.assertEqual([(d["id"], d["decision"], d["comment"]) for d in payload["decisions"]],
                         [("S2", "send_back", "Say who sees it"), ("S3", "send_back", "Say who sees it")])

    def test_reject_with_a_comment_and_a_story_sends_back_only_that_one(self):
        _, payload = self.answer(False, ["--comment", "Shorter", "--story", "s3"])
        self.assertEqual([(d["id"], d["decision"]) for d in payload["decisions"]],
                         [("S2", "approve"), ("S3", "send_back")])

    def test_plain_reject_rejects_the_whole_set(self):
        self.assertEqual(self.answer(False, []), (False, {"decisions": [], "comment": ""}))

    def test_edit_needs_a_story_when_several_are_open(self):
        with self.assertRaises(ValueError):
            self.answer(True, ["--edit", "As a clerk"])
        _, payload = self.answer(True, ["--edit", "As a clerk", "--story", "S2"])
        self.assertEqual(payload["decisions"][0], {"id": "S2", "decision": "edit", "comment": "",
                                                   "edited": "As a clerk"})
        self.assertEqual(payload["decisions"][1]["decision"], "approve")

    def test_edit_with_one_open_story_needs_no_id(self):
        _, payload = self.answer(True, ["--edit", "As a clerk"], stories_call("S1"))
        self.assertEqual(payload["decisions"], [{"id": "S1", "decision": "edit", "comment": "",
                                                 "edited": "As a clerk"}])

    def test_unknown_or_locked_story_is_refused(self):
        for story in ("S9", "S1"):
            with self.subTest(story=story), self.assertRaises(ValueError):
                self.answer(False, ["--comment", "x", "--story", story])

    def test_other_gates_keep_the_plain_payload(self):
        call = {"args": {"originalFunctionCall": {"name": "submit_architecture"}}}
        self.assertEqual(call_agent.answer_payload(False, {"comment": "Add a diagram", "edited_story": ""}, call),
                         (False, {"comment": "Add a diagram", "edited_story": ""}))
        with self.assertRaises(ValueError):
            call_agent.answer_payload(True, {"comment": "", "edited_story": "", "story": "S1"}, call)


if __name__ == "__main__":
    unittest.main()
