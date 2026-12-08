"""Tests for the dev team's gate decisions (mvp/dev_team/gate_logic.py).

gate_logic.py is loaded straight from its path, like tools.py in test_guardrails.py,
because importing the dev_team package pulls in ADK. That keeps these runnable in CI
with nothing installed.

Run from the repository root::

    python -m unittest discover -s mvp/tests -q
"""

import importlib.util
import unittest
from dataclasses import dataclass
from pathlib import Path

LOGIC_PATH = Path(__file__).resolve().parents[1] / "dev_team" / "gate_logic.py"
_spec = importlib.util.spec_from_file_location("gate_logic_under_test", LOGIC_PATH)
logic = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(logic)

STORY = "USER STORY: As a clerk, I want X, so that Y."


class StoryOutcome(unittest.TestCase):
    """Every way a human can answer the story gate maps to exactly one verdict."""

    def test_approve_as_is(self):
        self.assertEqual(logic.story_outcome(True, {}, STORY), (logic.APPROVED, STORY, ""))

    def test_approve_with_an_edited_story_uses_the_edit(self):
        verdict, story, _ = logic.story_outcome(True, {"edited_story": "Better story"}, STORY)
        self.assertEqual((verdict, story), (logic.APPROVED, "Better story"))

    def test_a_blank_edit_keeps_the_original(self):
        self.assertEqual(logic.story_outcome(True, {"edited_story": "  "}, STORY)[1], STORY)

    def test_reject_with_a_comment_asks_for_a_revision(self):
        verdict, story, comment = logic.story_outcome(False, {"comment": "Add paging"}, STORY)
        self.assertEqual((verdict, story, comment), (logic.CHANGES_REQUESTED, STORY, "Add paging"))

    def test_reject_without_a_comment_stops_the_run(self):
        self.assertEqual(logic.story_outcome(False, {"comment": ""}, STORY)[0], logic.REJECTED)

    def test_a_missing_or_odd_payload_is_not_an_approval(self):
        for payload in (None, "yes", ["approved"], {"comment": None}):
            self.assertEqual(logic.story_outcome(False, payload, STORY)[0], logic.REJECTED, payload)


class BlockedReason(unittest.TestCase):
    """No agent after the gate runs without an approved story, and nothing old counts."""

    def test_no_decision_blocks_later_agents(self):
        self.assertIsNotNone(logic.blocked_reason({}, needs_story=True))

    def test_sent_back_or_rejected_blocks_later_agents(self):
        for verdict in (logic.CHANGES_REQUESTED, logic.REJECTED, "anything else"):
            self.assertIsNotNone(logic.blocked_reason({logic.STORY_VERDICT: verdict}, True))

    def test_an_approved_story_lets_later_agents_run(self):
        self.assertIsNone(logic.blocked_reason({logic.STORY_VERDICT: logic.APPROVED}, True))

    def test_a_blocked_run_blocks_even_with_an_approved_story(self):
        state = {logic.STORY_VERDICT: logic.APPROVED, "run_blocked": "no branch"}
        self.assertEqual(logic.blocked_reason(state, True), "no branch")
        self.assertEqual(logic.blocked_reason(state, False), "no branch")

    def test_analysis_itself_does_not_need_a_story(self):
        self.assertIsNone(logic.blocked_reason({}, needs_story=False))

    def test_every_gate_verdict_is_cleared_at_the_start_of_a_run(self):
        for key in (logic.STORY_VERDICT, logic.REVIEW_VERDICT, "approved_story", "run_blocked"):
            self.assertIn(key, logic.RUN_KEYS)


class Formatting(unittest.TestCase):

    def test_story_lists_every_criterion(self):
        text = logic.format_story("As a clerk, I want X", ["Given A", " ", "When B"], "")
        self.assertIn("- Given A", text)
        self.assertIn("- When B", text)
        self.assertIn("OUT OF SCOPE: nothing stated", text)

    def test_lists_and_strings_are_both_accepted_for_every_field(self):
        """Seen live: a model sent out_of_scope as a list. A tool must never raise."""
        text = logic.format_story(["As a clerk,", "I want X"], "Given A\n- When B",
                                  ["the price rules", "existing tests"])
        self.assertIn("USER STORY: As a clerk, I want X", text)
        self.assertIn("- When B", text)
        self.assertIn("OUT OF SCOPE: the price rules; existing tests", text)
        self.assertIn("none given", logic.format_story(None, None, None))

    def test_lessons_skip_decisions_without_a_comment(self):
        @dataclass
        class D:
            stage: str
            decision: str
            comment: str
            created_at: str

        lessons = logic.format_lessons([
            D("story", "changes_requested", "Keep the old endpoint", "2026-12-07T10:00:00Z"),
            D("pr", "approved", "", "2026-12-07T11:00:00Z")])
        self.assertEqual(lessons, "- [story, changes_requested, 2026-12-07] Keep the old endpoint")


if __name__ == "__main__":
    unittest.main()
