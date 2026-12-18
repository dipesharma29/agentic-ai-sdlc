"""Tests for the dev team's gate decisions (mvp/dev_team/gate_logic.py).

gate_logic.py is loaded straight from its path, like tools.py in test_guardrails.py,
because importing the dev_team package pulls in ADK. That keeps these runnable in CI
with nothing installed.

Run from the repository root::

    python -m unittest discover -s mvp/tests -q
"""

import importlib.util
import itertools
import unittest
from dataclasses import dataclass
from pathlib import Path

LOGIC_PATH = Path(__file__).resolve().parents[1] / "dev_team" / "gate_logic.py"
_spec = importlib.util.spec_from_file_location("gate_logic_under_test", LOGIC_PATH)
logic = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(logic)

STORY = "USER STORY: As a clerk, I want X, so that Y."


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

    def test_a_send_back_past_the_human_limit_stops_the_run_and_keeps_the_reason(self):
        self.assertEqual(logic.MAX_PR_SEND_BACKS, 2)
        for used in (0, 1):  # send-backs the human already made
            self.assertEqual(logic.pr_send_back_outcome(logic.CHANGES_REQUESTED, "Fix it", used),
                             (logic.CHANGES_REQUESTED, "Fix it"))
        self.assertEqual(logic.pr_send_back_outcome(logic.CHANGES_REQUESTED, "Fix it", 2),
                         (logic.REJECTED, "Fix it"))
        self.assertEqual(logic.pr_send_back_outcome(logic.CHANGES_REQUESTED, "Fix it", None),
                         (logic.CHANGES_REQUESTED, "Fix it"))
        # A stop changes no state, so the loop ends as for any rejection.
        self.assertEqual(logic.pr_state_updates(logic.REJECTED, "Fix it"), {})
        for verdict in (logic.APPROVED, logic.REJECTED):
            self.assertEqual(logic.pr_send_back_outcome(verdict, "", 3), (verdict, ""))


class BuildRoundKinds(unittest.TestCase):
    """Code Review's rounds and the human's send-back rounds are counted apart."""

    def test_the_loop_is_the_sum_of_both_limits(self):
        self.assertEqual((logic.MAX_REVIEW_ROUNDS, logic.MAX_PR_SEND_BACKS, logic.MAX_BUILD_ROUNDS),
                         (3, 2, 5))
        for key in (logic.REVIEW_ROUNDS, logic.PR_SEND_BACKS):
            self.assertIn(key, logic.RUN_KEYS)

    def test_a_round_without_a_send_back_is_a_code_review_round(self):
        updates, allowed = logic.next_build_round({})
        self.assertTrue(allowed)
        self.assertEqual(updates, {logic.BUILD_ROUND: 1, logic.REVIEW_ROUNDS: 1})

    def test_a_round_after_a_human_send_back_is_the_humans(self):
        state = {logic.BUILD_ROUND: 3, logic.REVIEW_ROUNDS: 3, logic.PR_SENT_BACK: True}
        updates, allowed = logic.next_build_round(state)
        self.assertTrue(allowed, "Code Review used its 3 rounds; the human's round still runs")
        self.assertEqual(updates, {logic.BUILD_ROUND: 4, logic.PR_SENT_BACK: None})

    def test_one_code_review_round_too_many_stops_the_run(self):
        updates, allowed = logic.next_build_round({logic.BUILD_ROUND: 3, logic.REVIEW_ROUNDS: 3})
        self.assertFalse(allowed)
        self.assertEqual(updates, {"run_blocked": logic.REVIEW_ROUNDS_USED})

    def test_every_allowed_sequence_fits_in_the_loop(self):
        # 3 Code Review rounds and 2 human rounds, in any order, never need a 6th iteration.
        for order in set(itertools.permutations("RRRHH")):
            if order[0] == "H":
                continue  # the first round never follows a human send-back
            state, rounds = {}, 0
            for kind in order:
                if kind == "H":
                    state[logic.PR_SENT_BACK] = True
                updates, allowed = logic.next_build_round(state)
                self.assertTrue(allowed, order)
                state.update(updates)
                rounds += 1
            self.assertLessEqual(rounds, logic.MAX_BUILD_ROUNDS)


class StoryRounds(unittest.TestCase):
    """Story rounds count gate openings; a send-back in the last one becomes a drop."""

    def test_story_rounds_belong_to_one_run(self):
        self.assertEqual(logic.MAX_STORY_ROUNDS, 3)
        for key in (logic.STORY_ROUND, logic.STORY_ASKED, logic.APPROVED_STORIES,
                    logic.STORY_IDS_LOCKED, logic.JARGON_REFUSALS, logic.LAST_TESTS):
            self.assertIn(key, logic.RUN_KEYS)

    def test_constants(self):
        self.assertEqual((logic.MAX_STORIES, logic.MAX_JARGON_REFUSALS, logic.MAX_DESIGN_ROUNDS),
                         (5, 2, 2))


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
        for key in (logic.STORY_VERDICT, logic.REVIEW_VERDICT, "approved_story", "run_blocked",
                    logic.DESIGN_VERDICT, logic.DESIGN_FEEDBACK, logic.DESIGN_ROUND,
                    logic.DESIGN_ASKED, logic.APPROVED_DESIGN):
            self.assertIn(key, logic.RUN_KEYS)

    def test_code_needs_the_design_approved_too(self):
        story_only = {logic.STORY_VERDICT: logic.APPROVED}
        self.assertIsNone(logic.blocked_reason(story_only, True))
        self.assertIn("design was not approved (no decision)",
                      logic.blocked_reason(story_only, True, needs_design=True))
        for verdict in (logic.CHANGES_REQUESTED, logic.REJECTED):
            state = {**story_only, logic.DESIGN_VERDICT: verdict}
            self.assertIn(verdict, logic.blocked_reason(state, True, needs_design=True))
        both = {**story_only, logic.DESIGN_VERDICT: logic.APPROVED}
        self.assertIsNone(logic.blocked_reason(both, True, needs_design=True))

    def test_the_story_is_checked_before_the_design(self):
        state = {logic.DESIGN_VERDICT: logic.APPROVED}
        self.assertIn("stories were not approved",
                      logic.blocked_reason(state, True, needs_design=True))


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
