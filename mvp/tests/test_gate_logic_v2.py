"""Tests for the review gates v2 rules in mvp/dev_team/gate_logic.py: several plain-language
stories, locking, the per-story answer, the architecture review and the PR test section.

Standard library only: gate_logic.py is loaded from its path, so CI runs these with
nothing installed.

Run from the repository root::

    python -m unittest discover -s mvp/tests -q
"""

import importlib.util
import unittest
from pathlib import Path

LOGIC_PATH = Path(__file__).resolve().parents[1] / "dev_team" / "gate_logic.py"
_spec = importlib.util.spec_from_file_location("gate_logic_v2_under_test", LOGIC_PATH)
logic = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(logic)


def story(sid="", title="Upcoming visits", text="As a receptionist, I want to see a pet's "
          "upcoming visits, so that I can plan the day.", **extra) -> dict:
    return {"id": sid, "title": title, "user_story": text,
            "acceptance_criteria": ["Only future visits are shown"], "out_of_scope": "Billing",
            "technical_notes": "", **extra}


def stories(*ids, locked=()) -> list[dict]:
    return logic.apply_locks(logic.normalize_stories([story(i) for i in ids if i not in locked]),
                             [story(i) for i in locked])


class Jargon(unittest.TestCase):

    def test_plain_language_passes(self):
        self.assertEqual(logic.jargon("As a receptionist, I want to see a pet's upcoming "
                                      "visits, so that I can plan the day. Up to 20 at a time."), [])

    def test_http_verbs_only_as_whole_uppercase_words(self):
        self.assertEqual(logic.jargon("Send a GET and a DELETE"), ["GET", "DELETE"])
        self.assertEqual(logic.jargon("I get the list, then delete one; a target"), [])

    def test_technical_words_in_any_case(self):
        text = "the Endpoint returns json via the api with a payload, a query parameter, " \
               "a status code, http and a router"
        self.assertEqual(logic.jargon(text), ["Endpoint", "json", "api", "payload",
                                              "query parameter", "status code", "http"])

    def test_business_numbers_and_words_pass(self):
        for fine in ("Show the 250 most recent bookings", "Orders over $500 get free delivery",
                     "Loads in under 300 ms", "Refund 200 euros", "Router and modem bundle offer",
                     "Up to 50% off", "200% more", "costs 1,200 rupees", "iPhone and eBay",
                     "open 24/7, and/or by phone"):
            self.assertEqual(logic.jargon(fine), [], fine)

    def test_code_names_and_paths(self):
        self.assertEqual(logic.jargon("The list shows petId and ownerName"), ["petId", "ownerName"])
        self.assertEqual(logic.jargon("Visit /pets/7 or /pets/{id}/visits"),
                         ["/pets/7", "/pets/{id}/visits"])

    def test_standalone_status_codes(self):
        self.assertEqual(logic.jargon("It returns 404."), ["404"])
        self.assertEqual(logic.jargon("a 422 or 200 answer"), ["422", "200"])
        # Any 3-digit code next to a status word; a common one anywhere.
        self.assertEqual(logic.jargon("a 418 error, then status 299"), ["418", "299"])
        self.assertEqual(logic.jargon("Room 404 is booked"), ["404"])
        for fine in ("1200 rows", "1,250 rows", "2.500 kg", "199 pets", "600 pets", "v404x",
                     "in 2026"):
            self.assertEqual(logic.jargon(fine), [], fine)

    def test_backticks_file_names_and_snake_case(self):
        self.assertEqual(logic.jargon("`x`"), ["`"])
        self.assertEqual(logic.jargon("see store.py and config.yaml"), ["store.py", "config.yaml"])
        self.assertEqual(logic.jargon("set pet_id and MAX_ROWS"), ["pet_id", "MAX_ROWS"])

    def test_findings_name_the_story_and_skip_technical_notes_and_locked_stories(self):
        items = logic.normalize_stories([
            story("S1", technical_notes="GET /pets/{id} returns 404 from store.py"),
            story("S2", title="Not-found endpoint", text="As a clerk, I want a 404"),
            story("S3", out_of_scope="the JSON export")])
        self.assertEqual(logic.stories_jargon(items), ["S2: 'endpoint'", "S2: '404'",
                                                       "S3: 'JSON'"])
        items[1]["locked"] = True
        self.assertEqual(logic.stories_jargon(items), ["S3: 'JSON'"])

    def test_criteria_are_checked(self):
        items = logic.normalize_stories([story("S1", acceptance_criteria=["It answers 200"])])
        self.assertEqual(logic.stories_jargon(items), ["S1: '200'"])


class NormalizeAndCheck(unittest.TestCase):

    def test_ids_are_filled_in_without_clashing(self):
        items = logic.normalize_stories([story(), story("S1"), story(), story("s4")])
        self.assertEqual([s["id"] for s in items], ["S2", "S1", "S3", "S4"])

    def test_lists_and_strings_are_both_accepted(self):
        [s] = logic.normalize_stories([{"title": ["A", "title"], "user_story": "As a clerk",
                                        "acceptance_criteria": "one\n- two",
                                        "out_of_scope": ["x", "y"], "technical_notes": None}])
        self.assertEqual((s["title"], s["acceptance_criteria"], s["out_of_scope"],
                          s["technical_notes"]), ("A title", ["one", "two"], "x; y", ""))

    def test_objects_with_model_dump_are_read(self):
        class Model:
            def model_dump(self):
                return story("S7")
        self.assertEqual(logic.normalize_stories([Model()])[0]["id"], "S7")

    def test_one_to_five_stories(self):
        self.assertIn("1 to 5", logic.check_stories([]))
        self.assertIn("not 6", logic.check_stories(stories(*[f"S{i}" for i in range(1, 7)])))
        self.assertIsNone(logic.check_stories(stories("S1")))
        self.assertIsNone(logic.check_stories(stories(*[f"S{i}" for i in range(1, 6)])))

    def test_a_set_of_only_locked_stories_is_refused(self):
        self.assertIn("already approved", logic.check_stories(stories("S1", "S2", locked=("S1", "S2"))))
        self.assertIsNone(logic.check_stories(stories("S2", locked=("S1",))))

    def test_dropped_stories_are_left_out(self):
        kept, ignored = logic.without_dropped(logic.normalize_stories([story("S1"), story("s3")]),
                                              ["S3"])
        self.assertEqual(([s["id"] for s in kept], ignored), (["S1"], ["S3"]))
        self.assertIn(logic.STORY_IDS_DROPPED, logic.RUN_KEYS)

    def test_repeated_ids_and_empty_stories_are_refused(self):
        items = logic.normalize_stories([story("S1"), story("S1")])
        self.assertIn("repeated: S1", logic.check_stories(items))
        self.assertIn("no user_story", logic.check_stories(logic.normalize_stories(
            [story("S1", text="")])))


class Locks(unittest.TestCase):

    def test_locked_stories_keep_their_approved_text(self):
        approved = story("S1", text="As an approved story")
        sent = logic.normalize_stories([story("S1", text="As a changed story"), story("S2")])
        merged = logic.apply_locks(sent, [approved])
        self.assertEqual(merged[0]["user_story"], "As an approved story")
        self.assertEqual([(s["id"], s["locked"]) for s in merged], [("S1", True), ("S2", False)])

    def test_a_locked_story_left_out_is_added_back_in_id_order(self):
        merged = logic.apply_locks(logic.normalize_stories([story("S3"), story("S2")]),
                                   [story("S1")])
        self.assertEqual([s["id"] for s in merged], ["S1", "S2", "S3"])
        self.assertTrue(merged[0]["locked"])


class StoriesOutcome(unittest.TestCase):

    def outcome(self, decisions, items=None, story_round=1, confirmed=True, comment=""):
        items = items or stories("S1", "S2", "S3")
        return logic.stories_outcome(confirmed, {"decisions": decisions, "comment": comment},
                                     items, story_round)

    def test_a_plain_confirmation_approves_all(self):
        for payload in (None, {}, {"decisions": []}, "yes"):
            out = logic.stories_outcome(True, payload, stories("S1", "S2"), 1)
            self.assertEqual(out["verdict"], logic.APPROVED, payload)
            self.assertEqual([s["id"] for s in out["approved"]], ["S1", "S2"])
            self.assertEqual([d["decision"] for d in out["decisions"]], ["approve", "approve"])

    def test_not_confirmed_rejects_the_whole_set(self):
        out = self.outcome([{"id": "S1", "decision": "approve"}], confirmed=False, comment="No")
        self.assertEqual((out["verdict"], out["approved"], out["dropped"], out["comment"],
                          out["decisions"]), (logic.REJECTED, [], ["S1", "S2", "S3"], "No", []))

    def test_an_edit_replaces_the_user_story_and_keeps_the_proposal(self):
        out = self.outcome([{"id": "S2", "decision": "edit", "edited": "  As an owner, I want X "}])
        edited = out["approved"][1]
        self.assertEqual((edited["id"], edited["user_story"]), ("S2", "As an owner, I want X"))
        self.assertTrue(edited["proposed_user_story"].startswith("As a receptionist"))
        self.assertEqual(out["decisions"][1]["decision"], "edit")

    def test_an_empty_edit_is_an_approval(self):
        out = self.outcome([{"id": "S2", "decision": "edit", "edited": " "}])
        self.assertEqual(out["decisions"][1]["decision"], "approve")
        self.assertNotIn("proposed_user_story", out["approved"][1])

    def test_a_send_back_with_a_round_left_asks_for_a_revision(self):
        out = self.outcome([{"id": "S1", "decision": "approve"},
                            {"id": "S2", "decision": "send_back", "comment": "Say how many"},
                            {"id": "S3", "decision": "drop", "comment": "Later"}])
        self.assertEqual(out["verdict"], logic.CHANGES_REQUESTED)
        self.assertEqual([s["id"] for s in out["approved"]], ["S1"])
        self.assertEqual(out["sent_back"], [{"id": "S2", "comment": "Say how many"}])
        self.assertEqual(out["dropped"], ["S3"])

    def test_a_send_back_in_the_last_round_is_a_drop_and_keeps_the_comment(self):
        out = self.outcome([{"id": "S2", "decision": "send_back", "comment": "Say how many"}],
                           story_round=logic.MAX_STORY_ROUNDS)
        self.assertEqual(out["verdict"], logic.APPROVED)
        self.assertEqual((out["sent_back"], out["dropped"]), ([], ["S2"]))
        self.assertEqual(out["decisions"][1], {"id": "S2", "decision": "drop",
                                               "comment": "Say how many"})

    def test_no_approved_story_is_a_rejection(self):
        out = self.outcome([{"id": i, "decision": "drop"} for i in ("S1", "S2", "S3")])
        self.assertEqual((out["verdict"], out["comment"]), (logic.REJECTED, "no story was approved"))
        out = self.outcome([{"id": i, "decision": "send_back"} for i in ("S1", "S2", "S3")],
                           story_round=logic.MAX_STORY_ROUNDS)
        self.assertEqual(out["verdict"], logic.REJECTED)

    def test_locked_stories_stay_approved_and_get_no_decision(self):
        items = stories("S2", locked=("S1",))
        out = self.outcome([{"id": "S1", "decision": "drop"}, {"id": "S2", "decision": "approve"}],
                           items=items, story_round=2)
        self.assertEqual([s["id"] for s in out["approved"]], ["S1", "S2"])
        self.assertEqual([d["id"] for d in out["decisions"]], ["S2"])

    def test_odd_decisions(self):
        out = self.outcome([{"id": "s1", "decision": "REJECTED"}, {"id": "S2", "decision": "?"},
                            "junk", {"decision": "drop"}])
        self.assertEqual([d["decision"] for d in out["decisions"]], ["drop", "send_back", "approve"])

    def test_an_unknown_decision_word_is_never_an_approval(self):
        out = self.outcome([{"id": "S1", "decision": "send back", "comment": "Plainer"},
                            {"id": "S2", "decision": "revise"}])
        self.assertEqual(out["verdict"], logic.CHANGES_REQUESTED)
        self.assertEqual(out["sent_back"], [
            {"id": "S1", "comment": "unrecognised decision 'send back'; Plainer"},
            {"id": "S2", "comment": "unrecognised decision 'revise'"}])
        self.assertEqual([s["id"] for s in out["approved"]], ["S3"])
        last = self.outcome([{"id": "S1", "decision": "revise"}], story_round=logic.MAX_STORY_ROUNDS)
        self.assertEqual(last["dropped"], ["S1"], "in the last round it is a drop")

    def test_two_send_backs_are_allowed_before_the_last_round(self):
        # Rounds 1 and 2 may send a story back; only the third (last) round cannot.
        self.assertEqual(logic.MAX_STORY_ROUNDS, 3)
        for story_round in (1, 2):
            out = self.outcome([{"id": "S2", "decision": "send_back", "comment": "Plainer"}],
                               story_round=story_round)
            self.assertEqual(out["verdict"], logic.CHANGES_REQUESTED, story_round)
            self.assertEqual(out["sent_back"], [{"id": "S2", "comment": "Plainer"}])
        last = self.outcome([{"id": "S2", "decision": "send_back", "comment": "Plainer"}],
                            story_round=3)
        self.assertEqual((last["sent_back"], last["dropped"]), ([], ["S2"]))

    def test_unknown_round_counts_as_a_round_left(self):
        out = self.outcome([{"id": "S1", "decision": "send_back"}], story_round=None)
        self.assertEqual(out["verdict"], logic.CHANGES_REQUESTED)


class StorySize(unittest.TestCase):
    """A story small enough to accept on its own has at most MAX_CRITERIA_PER_STORY criteria:
    one, as the product owner asked (every rule is a story of its own)."""

    def items(self, *counts, locked=()):
        return [{"id": f"S{i}", "locked": f"S{i}" in locked,
                 "acceptance_criteria": [f"criterion {n}" for n in range(c)]}
                for i, c in enumerate(counts, start=1)]

    def test_only_stories_over_the_limit_are_named(self):
        self.assertEqual(logic.MAX_CRITERIA_PER_STORY, 1)
        self.assertEqual(logic.stories_too_big(self.items(1, 2, 1, 5)),
                         ["S2: 2 acceptance criteria", "S4: 5 acceptance criteria"])
        self.assertEqual(logic.stories_too_big(self.items(0, 1, 1)), [])

    def test_a_locked_story_is_never_flagged(self):
        # A human already approved it; it cannot be changed, so it is not the agent's to split.
        self.assertEqual(logic.stories_too_big(self.items(4, 3, locked=("S1",))),
                         ["S2: 3 acceptance criteria"])

    def test_the_limit_can_be_given(self):
        self.assertEqual(logic.stories_too_big(self.items(2, 3), max_criteria=2),
                         ["S2: 3 acceptance criteria"])

    def test_the_limit_in_words(self):
        self.assertEqual(logic.criteria_limit(), "one acceptance criterion")
        self.assertEqual(logic.criteria_limit(1), "one acceptance criterion")
        self.assertEqual(logic.criteria_limit(3), "at most 3 acceptance criteria")

    def test_the_refusal_count_belongs_to_one_run(self):
        self.assertEqual(logic.MAX_SPLIT_REFUSALS, 2)
        self.assertIn(logic.SPLIT_REFUSALS, logic.RUN_KEYS)


class Formatting(unittest.TestCase):

    def test_format_stories_numbers_every_story_with_its_notes(self):
        items = logic.normalize_stories([story("S1", technical_notes="GET /pets"), story("S2")])
        text = logic.format_stories("Upcoming visits", items)
        self.assertTrue(text.startswith("FEATURE: Upcoming visits\n\nS1: Upcoming visits\nUSER STORY:"))
        self.assertIn("TECHNICAL NOTES: GET /pets", text)
        self.assertIn("\n\nS2: Upcoming visits\n", text)
        self.assertEqual(text.count("TECHNICAL NOTES"), 1)


class DesignGate(unittest.TestCase):

    def test_answers(self):
        self.assertEqual(logic.design_outcome(True, {"comment": "ok"}, 1), (logic.APPROVED, "ok"))
        self.assertEqual(logic.design_outcome(False, {"comment": "Use the store"}, 1),
                         (logic.CHANGES_REQUESTED, "Use the store"))
        self.assertEqual(logic.design_outcome(False, {"comment": ""}, 1), (logic.REJECTED, ""))

    def test_a_send_back_in_the_last_round_is_a_rejection_with_the_comment(self):
        self.assertEqual(logic.design_outcome(False, {"comment": "Again"}, 2),
                         (logic.REJECTED, "Again"))
        self.assertEqual(logic.design_outcome(True, {}, 2), (logic.APPROVED, ""))

    def test_a_paused_turn_changes_nothing(self):
        self.assertEqual(logic.design_turn_end({logic.DESIGN_ASKED: True}), (False, None))

    def test_the_loop_goes_on_only_after_a_send_back(self):
        ok = {logic.STORY_VERDICT: logic.APPROVED}
        for verdict, end in ((logic.APPROVED, True), (logic.REJECTED, True),
                             (logic.CHANGES_REQUESTED, False)):
            self.assertEqual(logic.design_turn_end({**ok, logic.DESIGN_VERDICT: verdict}),
                             (end, None), verdict)

    def test_a_turn_with_no_submission_blocks_the_run(self):
        self.assertEqual(logic.design_turn_end({logic.STORY_VERDICT: logic.APPROVED}),
                         (True, logic.DESIGN_NOT_SUBMITTED))

    def test_a_skipped_architect_is_not_blamed(self):
        self.assertEqual(logic.design_turn_end({}), (True, None))
        self.assertEqual(logic.design_turn_end({logic.STORY_VERDICT: logic.APPROVED,
                                                "run_blocked": "no branch"}), (True, None))


class TestSection(unittest.TestCase):

    def test_no_test_run(self):
        for result in (None, {}, "passed"):
            self.assertIn("No tests were run", logic.format_test_section(result))

    def test_counts_and_failures(self):
        text = logic.format_test_section({
            "status": "failed", "exit_code": 1, "output": "...",
            "tests": {"total": 3, "passed": 1, "failed": 1, "skipped": 1,
                      "failures": [{"test": "tests.t::test_bad", "message": "assert 1 == 2\ntrace"}]}})
        self.assertTrue(text.startswith("## Test results\n"))
        self.assertIn("- Result: failed (exit code 1)", text)
        self.assertIn("- Tests: 3 total, 1 passed, 1 failed, 1 skipped", text)
        self.assertIn("- `tests.t::test_bad`: assert 1 == 2\n", text)
        self.assertNotIn("trace", text)

    def test_a_repo_without_per_test_results(self):
        text = logic.format_test_section({"status": "passed", "exit_code": 0, "output": "ok"})
        self.assertIn("- Result: passed (exit code 0)", text)
        self.assertIn("does not report individual tests", text)
        text = logic.format_test_section({"status": "error", "message": "Tests timed out"})
        self.assertIn("- Tests timed out", text)



class TestCasesInThePr(unittest.TestCase):
    """The PR body names every test that ran, folded, so a GitHub reviewer sees them."""

    def result(self, cases, total=None):
        return {"status": "passed", "exit_code": 0,
                "tests": {"total": len(cases) if total is None else total, "passed": len(cases),
                          "failed": 0, "skipped": 0, "failures": [], "cases": cases}}

    def test_every_case_is_listed_with_its_outcome(self):
        cases = [{"test": "tests.test_pets::test_list", "outcome": "passed"},
                 {"test": "tests.test_pets::test_404", "outcome": "failed"},
                 {"test": "tests.test_pets::test_later", "outcome": "skipped"}]
        section = logic.format_test_section(self.result(cases))
        self.assertIn("<details>\n<summary>All 3 test cases</summary>", section)
        for line in ("- passed: `tests.test_pets::test_list`", "- failed: `tests.test_pets::test_404`",
                     "- skipped: `tests.test_pets::test_later`"):
            self.assertIn(line, section)
        self.assertTrue(section.rstrip().endswith("</details>"))
        self.assertLess(section.index("- Tests:"), section.index("<details>"))

    def test_no_cases_means_no_list(self):
        self.assertNotIn("<details>", logic.format_test_section(self.result([])))
        self.assertNotIn("<details>", logic.format_test_section(
            {"status": "passed", "tests": {"total": 2, "passed": 2, "failed": 0, "skipped": 0}}))
        self.assertEqual(logic.format_test_cases(None), "")
        self.assertEqual(logic.format_test_cases([{"test": "", "outcome": "passed"}, "x"]), "")

    def test_a_long_list_is_capped_and_says_how_many_more(self):
        cases = [{"test": f"t{n}", "outcome": "passed"} for n in range(logic.MAX_PR_CASES)]
        section = logic.format_test_cases(cases, total=450)
        self.assertIn("All 450 test cases", section)
        self.assertIn("- and 150 more, not listed here", section)

    def test_the_list_stays_inside_its_character_budget(self):
        cases = [{"test": "x" * 300 + str(n), "outcome": "passed"} for n in range(200)]
        section = logic.format_test_cases(cases)
        self.assertLess(len(section), logic.MAX_PR_CASES_CHARS + 500)
        self.assertIn("more, not listed here", section)

    def test_a_backtick_in_a_name_cannot_break_the_markdown(self):
        section = logic.format_test_cases([{"test": "test_`odd`", "outcome": "passed"}])
        self.assertIn("`test_'odd'`", section)


class ArchitectureDiagram(unittest.TestCase):
    """normalize_diagram: what the console can draw, never a reason to stop a run."""

    def test_a_good_diagram_is_kept_as_sent(self):
        diagram = {"parts": [{"id": "api", "name": "API", "kind": "Service", "status": "new"},
                             {"id": "db", "name": "Database", "kind": "database"}],
                   "links": [{"source": "api", "target": "db", "label": "stores visits"}]}
        drawn, warnings = logic.normalize_diagram(diagram)
        self.assertEqual(drawn, {"parts": [{"id": "api", "name": "API", "kind": "service", "status": "new"},
                                           {"id": "db", "name": "Database", "kind": "database",
                                            "status": "existing"}],
                                 "links": [{"source": "api", "target": "db", "label": "stores visits"}]})
        self.assertEqual(warnings, [])

    def test_what_cannot_be_drawn_is_dropped_with_a_warning(self):
        diagram = {"parts": [{"id": "a", "name": "A"}, {"id": "a", "name": "A again"},
                             {"id": "b", "name": ""}, {"id": "c", "name": "C", "status": "deleted"}, "x"],
                   "links": [{"source": "a", "target": "c"}, {"source": "a", "target": "a"},
                             {"source": "a", "target": "gone"}, {"source": "a", "target": "c"}]}
        drawn, warnings = logic.normalize_diagram(diagram)
        self.assertEqual([p["id"] for p in drawn["parts"]], ["a", "c"])
        self.assertEqual(drawn["parts"][1]["status"], "existing")
        self.assertEqual(drawn["links"], [{"source": "a", "target": "c", "label": ""}],
                         "a repeated link is drawn once, a self-link and an unknown target not at all")
        self.assertEqual(len(warnings), 5)

    def test_ids_are_made_safe_and_a_missing_id_comes_from_the_name(self):
        drawn, _ = logic.normalize_diagram({"parts": [{"id": "Pets Router!", "name": "Pets router"},
                                                      {"id": "", "name": "Clinic Store"}],
                                            "links": [{"source": "pets router", "target": "clinic_store"}]})
        self.assertEqual([p["id"] for p in drawn["parts"]], ["pets_router", "clinic_store"])
        self.assertEqual(len(drawn["links"]), 1)

    def test_sizes_are_capped(self):
        parts = [{"id": f"p{n}", "name": f"P{n}"} for n in range(logic.MAX_DIAGRAM_PARTS + 5)]
        links = [{"source": "p0", "target": f"p{n}", "label": str(n)} for n in range(1, 20)] * 3
        drawn, warnings = logic.normalize_diagram({"parts": parts, "links": links})
        self.assertEqual(len(drawn["parts"]), logic.MAX_DIAGRAM_PARTS)
        self.assertLessEqual(len(drawn["links"]), logic.MAX_DIAGRAM_LINKS)
        self.assertTrue(any("first 20 parts" in w for w in warnings))
        long, _ = logic.normalize_diagram({"parts": [{"id": "x", "name": "N" * 200, "kind": "k" * 50}]})
        self.assertEqual((len(long["parts"][0]["name"]), len(long["parts"][0]["kind"])), (60, 20))

    def test_nothing_to_draw_is_none(self):
        for value in (None, {}, {"parts": []}, {"parts": [{"name": ""}]}):
            with self.subTest(value=value):
                self.assertIsNone(logic.normalize_diagram(value)[0])
        self.assertEqual(logic.normalize_diagram("a picture")[1],
                         ["The diagram was not an object, so it was left out."])


class RunBranch(unittest.TestCase):
    """branch_action: a run touches the shared clone only on its own branch."""

    def test_on_its_own_branch_the_run_goes_on(self):
        self.assertEqual(logic.branch_action("agent/a", "agent/a", clean=False), ("ok", None))

    def test_another_branch_with_nothing_uncommitted_is_switched_back(self):
        self.assertEqual(logic.branch_action("agent/a", "agent/b", clean=True), ("switch", None))
        self.assertEqual(logic.branch_action("agent/a", "main", clean=True), ("switch", None))

    def test_another_runs_uncommitted_work_is_never_touched(self):
        action, why = logic.branch_action("agent/a", "agent/b", clean=False)
        self.assertEqual(action, "refuse")
        self.assertIn("Another run is using the clone", why)

    def test_a_run_without_a_recorded_branch_may_do_nothing(self):
        for missing in (None, "", 3, ["agent/a"]):
            with self.subTest(run_branch=missing):
                action, why = logic.branch_action(missing, "agent/a", clean=True)
                self.assertEqual(action, "refuse")
                self.assertIn("no recorded working branch", why)

    def test_a_new_run_starts_without_the_last_runs_branch_or_counts(self):
        for key in (logic.RUN_BRANCH, logic.MODEL_CALLS, logic.TEST_RUNS):
            self.assertIn(key, logic.RUN_KEYS)


class TurnLimits(unittest.TestCase):
    """count_turn and turn_key: model calls and test runs per agent turn, counted in code."""

    def test_each_round_is_its_own_turn(self):
        self.assertEqual(logic.turn_key("coding", {logic.BUILD_ROUND: 2}), "coding:2")
        self.assertEqual(logic.turn_key("code_analysis", {logic.STORY_ROUND: 3}), "code_analysis:3")
        self.assertEqual(logic.turn_key("architecture", {logic.DESIGN_ROUND: 1}), "architecture:1")
        self.assertEqual(logic.turn_key("orchestrator", {logic.BUILD_ROUND: 2}), "orchestrator:0")
        self.assertEqual(logic.turn_key("coding", {logic.BUILD_ROUND: "2"}), "coding:0")
        self.assertEqual(logic.turn_key("coding", {logic.BUILD_ROUND: True}), "coding:0")

    def test_calls_up_to_the_limit_are_allowed_and_counted(self):
        counts = None
        for _ in range(3):
            counts, allowed = logic.count_turn(counts, "coding:1", 3)
            self.assertTrue(allowed)
        self.assertEqual(counts, {"coding:1": 3})

    def test_a_call_over_the_limit_is_refused_and_not_counted(self):
        counts, allowed = logic.count_turn({"coding:1": 3}, "coding:1", 3)
        self.assertFalse(allowed)
        self.assertEqual(counts, {"coding:1": 3})

    def test_a_new_round_starts_from_zero(self):
        counts, allowed = logic.count_turn({"coding:1": 3}, "coding:2", 3)
        self.assertTrue(allowed)
        self.assertEqual(counts, {"coding:1": 3, "coding:2": 1})

    def test_the_callers_counts_are_not_changed_in_place(self):
        before = {"coding:1": 1}
        logic.count_turn(before, "coding:1", 3)
        self.assertEqual(before, {"coding:1": 1})

    def test_bad_stored_counts_start_over(self):
        for stored in (None, [], "x", {"coding:1": "9"}):
            with self.subTest(stored=stored):
                _, allowed = logic.count_turn(stored, "coding:1", 1)
                self.assertTrue(allowed)

    def test_the_limits_are_well_above_a_normal_turn_and_below_the_stuck_one(self):
        # Measured: a normal turn used at most 32 model calls and 7 test runs; the stuck
        # Coding turn of 18 December used 137 and 40.
        self.assertTrue(32 < logic.MAX_MODEL_CALLS_PER_TURN < 137)
        self.assertTrue(7 < logic.MAX_TEST_RUNS_PER_TURN < 40)


class DroppedStoryScope(unittest.TestCase):
    """A dropped story is kept out of what the builders read: the build scope names it, the
    analysis loses the lines about it only, and the PR body lists it as not built."""

    def setUp(self):
        self.by_id = {"S2": story("S2", title="Unknown pet",
                                  acceptance_criteria=["A clear not-found message"])}

    def test_keys_belong_to_one_run(self):
        for key in (logic.DROPPED_STORIES, logic.BUILD_SCOPE):
            self.assertIn(key, logic.RUN_KEYS)

    def test_add_dropped_keeps_title_and_criterion_once_in_order(self):
        first = logic.add_dropped(None, ["S2"], self.by_id)
        self.assertEqual(first, [{"id": "S2", "title": "Unknown pet",
                                  "acceptance_criteria": ["A clear not-found message"]}])
        again = logic.add_dropped(first, ["S3", "S2"], {})
        self.assertEqual([d["id"] for d in again], ["S2", "S3"])
        self.assertEqual(again[1], {"id": "S3", "title": "", "acceptance_criteria": []})
        self.assertEqual(again[0]["title"], "Unknown pet", "an earlier entry is not replaced")

    def test_add_dropped_does_not_change_its_input(self):
        first = logic.add_dropped(None, ["S2"], self.by_id)
        logic.add_dropped(first, ["S3"], {})
        self.assertEqual(len(first), 1)

    def test_scope_names_the_stories_to_build_and_to_leave_out(self):
        scope = logic.format_build_scope([story("S1"), story("S3")],
                                         logic.add_dropped(None, ["S2"], self.by_id))
        self.assertTrue(scope.startswith("BUILD ONLY: S1, S3."))
        self.assertIn("NOT TO BUILD", scope)
        self.assertIn("- S2: Unknown pet (its criterion: A clear not-found message)", scope)

    def test_scope_with_nothing_dropped_says_so(self):
        scope = logic.format_build_scope([story("S1")], [])
        self.assertIn("BUILD ONLY: S1.", scope)
        self.assertIn("NOT TO BUILD: nothing was dropped.", scope)

    def test_scope_never_has_curly_braces(self):
        # The scope is read through ADK's template; braces in a story must not matter here,
        # because state values are inserted as they are, but the scope itself adds none.
        scope = logic.format_build_scope([story("S1")], [])
        self.assertNotIn("{", scope)

    def test_only_lines_about_dropped_stories_alone_are_taken_out(self):
        analysis = ("BASELINE: 25 passed\n"
                    "PROPOSED CHANGES:\n"
                    "app/pets.py: list upcoming visits (S1)\n"
                    "app/pets.py: not-found message for an unknown pet (S2)\n"
                    "app/schemas.py: shared response model (S1, S2)\n"
                    "RISKS: s2 could change the error format\n"
                    "STORIES: approved S1; dropped S2")
        text, removed = logic.without_dropped_lines(analysis, ["S2"], ["S1"])
        self.assertEqual(removed, 2)
        self.assertNotIn("not-found", text)
        self.assertNotIn("error format", text, "the id is matched in any case")
        for kept in ("app/schemas.py: shared response model (S1, S2)",
                     "STORIES: approved S1; dropped S2"):
            self.assertIn(kept, text, "a line that also names a kept story stays")
        self.assertIn("BASELINE: 25 passed", text)

    def test_a_longer_id_is_not_taken_for_a_shorter_one(self):
        text, removed = logic.without_dropped_lines("S12 only\nS1 only", ["S1"], ["S12"])
        self.assertEqual((text, removed), ("S12 only", 1))

    def test_nothing_dropped_leaves_the_analysis_as_it_is(self):
        self.assertEqual(logic.without_dropped_lines("S2 here", [], ["S1"]), ("S2 here", 0))
        self.assertEqual(logic.without_dropped_lines(None, ["S2"], ["S1"]), ("", 0))

    def test_pr_section_lists_the_dropped_stories(self):
        self.assertEqual(logic.format_dropped_section([]), "")
        self.assertEqual(logic.format_dropped_section(None), "")
        section = logic.format_dropped_section(logic.add_dropped(None, ["S2"], self.by_id))
        self.assertTrue(section.startswith("## Not built\n"))
        self.assertIn("- S2: Unknown pet", section)


if __name__ == "__main__":
    unittest.main()
