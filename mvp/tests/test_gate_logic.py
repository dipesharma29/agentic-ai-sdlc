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


class PrOutcome(unittest.TestCase):
    """The PR gate: approve, send back to Coding with a reason, or stop."""

    def test_approve(self):
        self.assertEqual(logic.pr_outcome(True, {"comment": ""}), (logic.APPROVED, ""))

    def test_reject_with_a_reason_sends_the_work_back(self):
        self.assertEqual(logic.pr_outcome(False, {"comment": "  Keep the old API  "}),
                         (logic.CHANGES_REQUESTED, "Keep the old API"))

    def test_reject_without_a_reason_stops_the_run(self):
        for payload in (None, {}, {"comment": "   "}, {"comment": None}, "no", ["x"]):
            self.assertEqual(logic.pr_outcome(False, payload), (logic.REJECTED, ""), payload)

    def test_a_send_back_keeps_the_build_loop_going_with_the_reason(self):
        updates = logic.pr_state_updates(logic.CHANGES_REQUESTED, "Keep the old API")
        # end_loop_if_approved ends the loop only on an approved verdict.
        self.assertEqual(updates[logic.REVIEW_VERDICT], logic.CHANGES_REQUESTED)
        self.assertEqual(updates[logic.PR_FEEDBACK], "Keep the old API")
        self.assertIs(updates[logic.PR_SENT_BACK], True)

    def test_approve_or_stop_change_no_state_so_the_loop_ends_as_before(self):
        self.assertEqual(logic.pr_state_updates(logic.APPROVED, "nice"), {})
        self.assertEqual(logic.pr_state_updates(logic.REJECTED, ""), {})

    def test_pr_feedback_belongs_to_one_run(self):
        self.assertIn(logic.PR_FEEDBACK, logic.RUN_KEYS)
        self.assertIn(logic.PR_SENT_BACK, logic.RUN_KEYS)
        self.assertIn(logic.BUILD_ROUND, logic.RUN_KEYS)

    def test_rounds_left_until_the_last_build_round(self):
        self.assertEqual(logic.MAX_REVIEW_ROUNDS, 3)
        self.assertTrue(logic.rounds_left(1))
        self.assertTrue(logic.rounds_left(2))
        self.assertFalse(logic.rounds_left(3))
        self.assertFalse(logic.rounds_left(4))
        self.assertFalse(logic.rounds_left(2, max_rounds=2))
        for unknown in (None, "2", True):  # not counted: behave as before rounds were counted
            self.assertTrue(logic.rounds_left(unknown), unknown)

    def test_a_send_back_in_the_last_round_stops_the_run_and_keeps_the_reason(self):
        self.assertEqual(logic.pr_send_back_outcome(logic.CHANGES_REQUESTED, "Fix it", 2),
                         (logic.CHANGES_REQUESTED, "Fix it"))
        self.assertEqual(logic.pr_send_back_outcome(logic.CHANGES_REQUESTED, "Fix it", 3),
                         (logic.REJECTED, "Fix it"))
        self.assertEqual(logic.pr_send_back_outcome(logic.CHANGES_REQUESTED, "Fix it", None),
                         (logic.CHANGES_REQUESTED, "Fix it"))
        # A stop changes no state, so the loop ends as for any rejection.
        self.assertEqual(logic.pr_state_updates(logic.REJECTED, "Fix it"), {})
        for verdict in (logic.APPROVED, logic.REJECTED):
            self.assertEqual(logic.pr_send_back_outcome(verdict, "", 3), (verdict, ""))


class StoryRounds(unittest.TestCase):
    """The story gate: a send-back in the last story round has no revision left."""

    def test_story_rounds_belong_to_one_run(self):
        self.assertEqual(logic.MAX_STORY_ROUNDS, 2)
        self.assertIn(logic.STORY_ROUND, logic.RUN_KEYS)
        self.assertIn(logic.STORY_ASKED, logic.RUN_KEYS)

    def test_a_new_turn_is_a_new_round_and_a_resumed_turn_is_not(self):
        self.assertEqual(logic.next_story_round(None, resuming=False), 1)
        self.assertEqual(logic.next_story_round(1, resuming=True), 1)
        self.assertEqual(logic.next_story_round(1, resuming=False), 2)
        # A resume with no round counted (state lost or older session) still counts one.
        self.assertEqual(logic.next_story_round(None, resuming=True), 1)
        for odd in ("1", True, 1.0):
            self.assertEqual(logic.next_story_round(odd, resuming=False), 1, odd)

    def test_a_send_back_in_the_last_story_round_stops_the_run_and_keeps_the_comment(self):
        self.assertEqual(logic.story_send_back_outcome(logic.CHANGES_REQUESTED, "Add paging", 1),
                         (logic.CHANGES_REQUESTED, "Add paging"))
        self.assertEqual(logic.story_send_back_outcome(logic.CHANGES_REQUESTED, "Add paging", 2),
                         (logic.REJECTED, "Add paging"))
        self.assertEqual(logic.story_send_back_outcome(logic.CHANGES_REQUESTED, "Add paging", None),
                         (logic.CHANGES_REQUESTED, "Add paging"))
        for verdict in (logic.APPROVED, logic.REJECTED):
            self.assertEqual(logic.story_send_back_outcome(verdict, "", 2), (verdict, ""))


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
