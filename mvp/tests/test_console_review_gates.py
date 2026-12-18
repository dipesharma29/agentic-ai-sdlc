"""Tests for the console's reading of review gates v2 (mvp/REVIEW_GATES_SPEC.md section 2):
several stories at one story gate, the architecture review, tests at the PR gate, and the
answers to each. Older single-story trails must still read as before.

Standard library only, so CI runs them with nothing installed::

    python -m unittest discover -s mvp/tests -q
"""

import re
import sys
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

MVP = Path(__file__).resolve().parents[1]
if str(MVP) not in sys.path:
    sys.path.insert(0, str(MVP))

from console import demo_data, feedback_view, runs  # noqa: E402  after the path is set

PRICES = runs.load_prices()
REAL_TRAIL = MVP / "runs" / "s-3de8bed4.jsonl"  # a real run with the single-story gate; git-ignored

S1 = {"id": "S1", "title": "Cancel", "user_story": "As an owner, I want to cancel, so that the slot frees up.",
      "acceptance_criteria": ["It shows as cancelled"], "out_of_scope": "Refunds",
      "technical_notes": "POST /appointments/{id}/cancel"}
S2 = {"id": "S2", "title": "Reason", "user_story": "As an owner, I want to give a reason, so that they know.",
      "acceptance_criteria": ["The reason is kept"], "out_of_scope": "", "technical_notes": ""}
S2_REVISED = {**S2, "user_story": "As an owner, I want to give a reason if I wish, so that they know."}
S3 = {"id": "S3", "title": "Twice", "user_story": "As an owner, I want a clear message, so that I know.",
      "acceptance_criteria": ["I am told it was already cancelled"], "out_of_scope": "", "technical_notes": "409"}


class Trail:
    """Builds a trail record by record."""

    def __init__(self, task="Let owners cancel"):
        self.records = []
        self.add("run_start", task=task)

    def add(self, event, **fields):
        seq = len(self.records) + 1
        self.records.append({"seq": seq, "ts": f"2026-12-15T10:{seq // 60:02d}:{seq % 60:02d}+00:00",
                             "event": event, **fields})
        return self

    def tool(self, agent, tool, args, status, result=None):
        self.add("tool_call", agent=agent, tool=tool, args=args)
        return self.add("tool_result", agent=agent, tool=tool, status=status,
                        result={"status": status, **(result or {})})

    def ask_stories(self, stories, result=None):
        return self.tool("code_analysis", "submit_stories", {"feature_summary": "Cancel", "stories": stories},
                         "pending", result)

    def answer_stories(self, decisions, confirmed=True, comment=""):
        self.add("run_start", task="")
        self.tool("code_analysis", "submit_stories", {}, "x")
        return self.add("human_decision", agent="code_analysis", gate="story", confirmed=confirmed,
                        payload={"decisions": decisions, "comment": comment},
                        stories=[{"id": d["id"], "decision": d["decision"], "comment": d.get("comment", "")}
                                 for d in decisions])

    def ask_design(self, impact=True):
        return self.tool("architecture", "submit_architecture", {"design_impact": impact, "summary": "An ADR"},
                         "pending", {"files": ["docs/adr/0004.md"], "docs_diff": "+# 4."})

    def answer_design(self, confirmed, comment=""):
        self.add("run_start", task="")
        self.tool("architecture", "submit_architecture", {}, "x")
        return self.add("human_decision", agent="architecture", gate="architecture", confirmed=confirmed,
                        payload={"comment": comment}, design_impact=True, files=["docs/adr/0004.md"])


def d(story_id, decision, comment="", edited=""):
    return {"id": story_id, "decision": decision, "comment": comment, "edited": edited}


def sent_back_then_approved() -> Trail:
    t = Trail()
    t.add("agent_start", agent="code_analysis")
    t.ask_stories([S1, S2, S3], {"plain_language_warnings": ["S2: 'API'"],
                                 "size_warnings": ["S3: 3 acceptance criteria"]})
    t.add("run_end")
    t.answer_stories([d("S1", "approve"), d("S2", "send_back", "Make it optional"), d("S3", "approve")])
    t.ask_stories([S2_REVISED])  # the agent sends only the story to revise
    t.add("run_end")
    return t.answer_stories([d("S2", "edit", edited="As an owner, edited")])


class Stories(unittest.TestCase):

    def test_each_opening_is_a_version_and_refusals_are_not(self):
        t = Trail()
        t.tool("code_analysis", "submit_stories", {"stories": [S1]}, "error", {"message": "plain language"})
        t.ask_stories([S1, S2])
        versions = runs.stories(t.records)
        self.assertEqual(len(versions), 1)
        v = versions[0]
        self.assertEqual(([s["id"] for s in v["stories"]], v["verdict"], v["feature_summary"]),
                         (["S1", "S2"], "pending", "Cancel"))
        self.assertEqual((v["user_story"], v["acceptance_criteria"], v["out_of_scope"]),
                         (S1["user_story"], S1["acceptance_criteria"], "Refunds"), "the first story, for old clients")
        self.assertEqual(v["stories"][0]["technical_notes"], S1["technical_notes"])
        self.assertIn("S2: Reason", v["final_text"])

    def test_a_send_back_locks_the_approved_and_round_two_puts_them_back(self):
        t = sent_back_then_approved()
        first, second = runs.stories(t.records)
        self.assertEqual(first["plain_language_warnings"], ["S2: 'API'"])
        self.assertEqual(first["size_warnings"], ["S3: 3 acceptance criteria"])
        self.assertEqual(second["size_warnings"], [], "a version without the field has none")
        self.assertEqual(first["verdict"], "sent_back")
        self.assertEqual([(s["id"], s["verdict"]) for s in first["stories"]],
                         [("S1", "approved"), ("S2", "sent_back"), ("S3", "approved")])
        self.assertEqual(first["stories"][1]["comment"], "Make it optional")
        self.assertEqual([(s["id"], s["locked"]) for s in second["stories"]],
                         [("S1", True), ("S2", False), ("S3", True)])
        self.assertEqual(second["stories"][1]["user_story"], S2_REVISED["user_story"])
        self.assertEqual(second["verdict"], "approved_edited")
        self.assertEqual([s["verdict"] for s in second["stories"]], ["approved", "approved_edited", "approved"])
        self.assertEqual(second["stories"][1]["edited"], "As an owner, edited")
        made = runs.decisions(t.records)
        self.assertEqual([m["verdict"] for m in made], ["sent_back", "approved_edited"])
        self.assertEqual(made[0]["stories"][1], {"id": "S2", "decision": "send_back", "verdict": "sent_back",
                                                 "comment": "Make it optional"})

    def test_the_tools_own_list_of_stories_wins(self):
        t = Trail()
        t.ask_stories([S1, S2])
        t.answer_stories([d("S1", "approve"), d("S2", "send_back", "Again")])
        t.ask_stories([S2_REVISED], {"stories": [{**S1, "locked": True}, S2_REVISED]})
        self.assertEqual([(s["id"], s["locked"]) for s in runs.stories(t.records)[-1]["stories"]],
                         [("S1", True), ("S2", False)])

    def test_the_dev_teams_pending_result_shape_keeps_the_story_text(self):
        """gates.submit_stories returns the stories as the human sees them; older builds
        returned only their ids. Either way the console shows the text and the locks."""
        for shape in ("dicts", "ids"):
            with self.subTest(shape):
                t = Trail()
                t.ask_stories([S1, S2], self.pending([S1, S2], (), shape))
                t.answer_stories([d("S1", "approve"), d("S2", "send_back", "Again")])
                t.ask_stories([S2_REVISED], self.pending([S1, S2_REVISED], ("S1",), shape))
                first, second = runs.stories(t.records)
                self.assertEqual(first["stories"][0]["user_story"], S1["user_story"])
                self.assertEqual([(s["id"], s["locked"], s["user_story"]) for s in second["stories"]],
                                 [("S1", True, S1["user_story"]), ("S2", False, S2_REVISED["user_story"])])
                gate = runs.gate_from_trail(t.records)
                self.assertEqual([(s["id"], s["locked"], s["title"]) for s in gate["story"]["stories"]],
                                 [("S1", True, "Cancel"), ("S2", False, "Reason")])
                rows = runs.all_stories({"s-1": t.records})
                self.assertEqual(rows[0]["stories"][1]["acceptance_criteria"], S2["acceptance_criteria"])

    @staticmethod
    def pending(stories, locked, shape):
        """A pending submit_stories result as gates.submit_stories builds it."""
        shown = [{**s, "locked": s["id"] in locked} for s in stories]
        return {"message": "Waiting for a human to review the stories.", "story_round": 1,
                "feature_summary": "Cancel", "plain_language_warnings": [],
                "stories": shown if shape == "dicts" else [s["id"] for s in shown]}

    def test_story_ids_are_filled_in_as_the_dev_team_does(self):
        items = runs.story_items([{**S1, "id": ""}, {**S2, "id": "s1"}, {**S3, "id": ""}])
        self.assertEqual([s["id"] for s in items], ["S2", "S1", "S3"])
        self.assertEqual(runs.story_items(["S1", "S2"]), [], "a list of ids is not stories")
        self.assertEqual(runs.story_items(["As a clerk"], from_args=True)[0]["user_story"], "As a clerk")

    def test_an_unknown_decision_word_is_a_send_back(self):
        stories = [runs.story_item(s, i) for i, s in enumerate([S1, S2])]
        record = {"confirmed": True, "payload": {"decisions": [{"id": "S1", "decision": "revise"}]}}
        out = runs.stories_outcome(record, stories, True)
        self.assertEqual((out["verdict"], [s["verdict"] for s in out["stories"]]),
                         ("sent_back", ["sent_back", "approved"]))
        self.assertEqual(runs.stories_outcome(record, stories, False)["stories"][0]["verdict"], "dropped")

    def test_verdict_rules(self):
        stories = [runs.story_item(s, i) for i, s in enumerate([S1, S2])]

        def outcome(decisions, confirmed=True, can_send_back=True, payload_only=False):
            record = {"event": "human_decision", "confirmed": confirmed,
                      "payload": {"decisions": decisions, "comment": ""}}
            return runs.stories_outcome(record, stories, can_send_back)

        self.assertEqual(outcome([])["verdict"], "approved", "no decision is approve")
        self.assertEqual(outcome([d("S1", "edit")])["stories"][0]["verdict"], "approved", "empty edit")
        self.assertEqual(outcome([d("S1", "drop")])["verdict"], "approved")
        self.assertEqual(outcome([d("S1", "drop"), d("S2", "drop")])["verdict"], "rejected")
        self.assertEqual(outcome([d("S1", "drop"), d("S2", "send_back", "x")])["verdict"], "sent_back")
        last = outcome([d("S1", "drop"), d("S2", "send_back", "x")], can_send_back=False)
        self.assertEqual((last["verdict"], [s["verdict"] for s in last["stories"]]),
                         ("rejected", ["dropped", "dropped"]))
        self.assertEqual(outcome([], confirmed=False)["verdict"], "rejected")
        # The audit's copy (human_decision.stories) may name decisions as outcomes.
        record = {"confirmed": True, "payload": {}, "stories": [{"id": "S2", "decision": "rejected"}]}
        self.assertEqual([s["verdict"] for s in runs.stories_outcome(record, stories, True)["stories"]],
                         ["approved", "dropped"])

    def test_a_whole_set_rejection_stops_the_run(self):
        t = Trail()
        t.ask_stories([S1, S2])
        t.answer_stories([], confirmed=False)
        t.add("run_end")
        self.assertEqual(runs.decisions(t.records)[0]["verdict"], "rejected")
        self.assertEqual(runs.status(t.records), "stopped")

    def test_rounds_count_gate_openings_and_the_last_send_back_drops(self):
        t = Trail()
        t.add("agent_start", agent="code_analysis")
        self.assertEqual(runs.story_round(t.records), 1, "the first turn, before the gate opens")
        t.ask_stories([S1, S2])
        t.answer_stories([d("S1", "approve"), d("S2", "send_back", "Again")])
        t.add("agent_start", agent="code_analysis")  # a resumed turn is not a round
        t.ask_stories([S2_REVISED])
        self.assertEqual(runs.story_round(t.records), 2)
        gate = runs.with_rounds(runs.gate_from_trail(t.records), t.records)
        self.assertEqual((gate["kind"], gate["round"], gate["max_rounds"], gate["can_send_back"], gate["version"]),
                         ("story", 2, 3, True, 2), "a second send-back is still allowed")
        t.answer_stories([d("S2", "send_back", "Plainer")])
        t.ask_stories([S2_REVISED])
        self.assertEqual(runs.story_round(t.records), 3)
        gate = runs.with_rounds(runs.gate_from_trail(t.records), t.records)
        self.assertEqual((gate["round"], gate["max_rounds"], gate["can_send_back"], gate["version"]),
                         (3, 3, False, 3), "the last round cannot be sent back")
        t.answer_stories([d("S2", "send_back", "Still no")])
        made = runs.decisions(t.records)[-1]
        self.assertEqual((made["verdict"], made["stories"][1]["verdict"]), ("approved", "dropped"))

    def test_all_stories_lists_each_story(self):
        rows = runs.all_stories({"s-1": sent_back_then_approved().records})
        self.assertEqual([r["version"] for r in rows], [2, 1])
        self.assertEqual([s["id"] for s in rows[0]["stories"]], ["S1", "S2", "S3"])


class OldTrails(unittest.TestCase):
    """A trail from the single-story gate (submit_story) reads as before, as one story S1."""

    def test_a_single_story_version_is_a_list_of_one(self):
        story = {"user_story": "As a clerk, I want paging", "acceptance_criteria": ["50 rows"],
                 "out_of_scope": "Other lists"}
        t = Trail()
        t.tool("code_analysis", "submit_story", story, "pending")
        t.add("run_start", task="")
        t.tool("code_analysis", "submit_story", story, "approved")
        t.add("human_decision", gate="story", confirmed=True, payload={"comment": "", "edited_story": "Edited"})
        (v,) = runs.stories(t.records)
        self.assertEqual((v["verdict"], v["final_text"], v["feature_summary"]), ("approved_edited", "Edited", ""))
        self.assertEqual(v["stories"], [{"id": "S1", "title": "", "user_story": "As a clerk, I want paging",
                                         "acceptance_criteria": ["50 rows"], "out_of_scope": "Other lists",
                                         "technical_notes": "", "locked": False, "decision": None,
                                         "verdict": "approved_edited", "comment": "", "edited": "Edited"}])
        self.assertNotIn("stories", runs.decisions(t.records)[0])

    def test_an_old_story_gate_keeps_its_actions(self):
        story = {"user_story": "As a clerk", "acceptance_criteria": ["one"], "out_of_scope": ""}
        t = Trail()
        t.tool("code_analysis", "submit_story", story, "pending")
        gate = {**runs.gate_from_trail(t.records), "call_id": "c"}
        self.assertEqual((gate["tool"], [s["id"] for s in gate["story"]["stories"]]), ("submit_story", ["S1"]))
        part = runs.answer_part(gate, "edit", "", "As a clerk, edited")
        self.assertEqual(part["functionResponse"]["response"],
                         {"confirmed": True, "payload": {"comment": "", "edited_story": "As a clerk, edited"}})
        with self.assertRaises(ValueError):
            runs.answer_part(gate, "decide", decisions=[d("S1", "approve")])

    @unittest.skipUnless(REAL_TRAIL.is_file(), "the real trail mvp/runs/s-3de8bed4.jsonl is not here")
    def test_the_real_trail_still_reads(self):
        records = runs.load_trail(REAL_TRAIL)
        self.assertIsNone(runs.gate_from_trail(records))
        out = runs.detail("s-3de8bed4", records, PRICES, {})
        self.assertEqual(out["status"], "pr_opened")
        self.assertEqual([(m["gate"], m["verdict"]) for m in out["decisions"]], [("story", "approved"), ("pr", "approved")])
        self.assertEqual([(v["verdict"], [s["id"] for s in v["stories"]]) for v in out["stories"]],
                         [("approved", ["S1"])])
        stages = {s["key"]: s["state"] for s in out["stages"]}
        self.assertEqual((stages["story_gate"], stages["design_gate"], stages["pr_gate"]),
                         ("done", "skipped", "done"))
        self.assertEqual(out["graph_state"]["agents"]["architecture"]["rounds"], 1)


class Architecture(unittest.TestCase):

    def test_the_design_gate_waits_and_counts_its_rounds(self):
        t = Trail()
        t.add("agent_start", agent="architecture")
        t.ask_design()
        gate = runs.with_rounds(runs.gate_from_trail(t.records), t.records)
        self.assertEqual(gate["architecture"], {"design_impact": True, "summary": "An ADR",
                                                "files": ["docs/adr/0004.md"], "docs_diff": "+# 4.",
                                                "diagram": None})
        self.assertEqual((gate["round"], gate["max_rounds"], gate["can_send_back"]), (1, 2, True))
        self.assertEqual(runs.status(t.records, gate), "waiting_design")
        stages = {s["key"]: s for s in runs.stages(t.records, "waiting_design")}
        self.assertEqual((stages["design_gate"]["state"], stages["design_gate"]["label"]),
                         ("waiting", "Architecture review (you)"))
        state = runs.graph_state(t.records, "waiting_design")
        self.assertEqual(state["agents"]["architecture"]["state"], "waiting")
        self.assertEqual(state["loops"]["define_design"], {"round": 1, "max_rounds": 2})

    def test_send_back_then_the_last_round_send_back_is_a_stop(self):
        t = Trail()
        t.ask_design()
        t.answer_design(False, "Add the job to the diagram")
        t.ask_design()
        self.assertEqual(runs.design_round(t.records), 2)
        gate = runs.with_rounds(runs.gate_from_trail(t.records), t.records)
        self.assertFalse(gate["can_send_back"])
        t.answer_design(False, "Still missing")
        t.add("run_end")
        self.assertEqual([(m["gate"], m["verdict"]) for m in runs.decisions(t.records)],
                         [("architecture", "sent_back"), ("architecture", "rejected")])
        self.assertEqual(runs.status(t.records), "stopped")
        self.assertEqual({s["key"]: s["state"] for s in runs.stages(t.records, "stopped")}["design_gate"], "failed")


class PrTests(unittest.TestCase):

    def build(self):
        t = Trail()
        t.add("agent_start", agent="coding")
        t.tool("testing", "create_file", {"path": "tests/test_cancel.py"}, "success", {"path": "tests/test_cancel.py"})
        t.tool("testing", "create_file", {"path": "app/cancel.py"}, "success", {"path": "app/cancel.py"})
        t.tool("testing", "create_file", {"path": "tests/test_bad.py"}, "error")
        cases = [{"test": "t1", "outcome": "passed"}, {"test": "t2", "outcome": "failed"}]
        t.tool("testing", "run_tests", {}, "failed",
               {"tests": {"total": 2, "passed": 1, "failed": 1, "skipped": 0, "cases": cases,
                          "failures": [{"test": "t2", "message": "assert 1 == 2"}]}})
        return t

    def test_latest_result_with_cases_freshness_and_new_test_files(self):
        t = self.build()
        found = runs.pr_tests(t.records)
        self.assertEqual((found["latest"]["failed"], found["latest"]["cases"][1]),
                         (1, {"test": "t2", "outcome": "failed"}))
        self.assertEqual((found["fresh"], found["new_test_files"]), (True, ["tests/test_cancel.py"]))
        t.tool("coding", "edit_file", {"path": "app/cancel.py"}, "success")
        self.assertFalse(runs.pr_tests(t.records)["fresh"])
        self.assertEqual(runs.pr_tests([]), {"latest": None, "fresh": False, "new_test_files": []})
        self.assertTrue(runs._is_test_path("src/test/java/A.java"))
        self.assertFalse(runs._is_test_path("app/contest.py"))

    def test_the_pr_gate_carries_its_tests(self):
        t = self.build()
        t.tool("code_review", "commit_and_open_pr", {"title": "T", "body": "B"}, None,
               {"error": "This tool call requires confirmation"})
        gate = runs.with_rounds(runs.gate_from_trail(t.records), t.records)
        self.assertEqual(gate["pr"]["tests"]["new_test_files"], ["tests/test_cancel.py"])
        # tests() rows without cases keep their old shape.
        self.assertNotIn("cases", runs.tests([{"event": "tool_result", "tool": "run_tests", "result": {}}])[0])


class DroppedAtThePrGate(unittest.TestCase):
    """The PR gate lists the stories a human dropped, so the reviewer can check none was built."""

    def pr_gate(self, t):
        t.tool("code_review", "commit_and_open_pr", {"title": "T", "body": "B"}, None,
               {"error": "This tool call requires confirmation"})
        return runs.with_rounds(runs.gate_from_trail(t.records), t.records)

    def test_drops_across_rounds_once_each_in_order(self):
        t = Trail()
        t.ask_stories([S1, S2, S3])
        t.answer_stories([d("S1", "approve"), d("S2", "send_back", "Say why"), d("S3", "drop")])
        t.ask_stories([S2_REVISED])
        t.answer_stories([d("S2", "drop")])
        self.assertEqual(runs.dropped_stories(t.records),
                         [{"id": "S3", "title": "Twice"}, {"id": "S2", "title": "Reason"}])
        self.assertEqual(self.pr_gate(t)["pr"]["dropped"],
                         [{"id": "S3", "title": "Twice"}, {"id": "S2", "title": "Reason"}])

    def test_nothing_dropped_is_an_empty_list(self):
        t = sent_back_then_approved()
        self.assertEqual(runs.dropped_stories(t.records), [])
        self.assertEqual(self.pr_gate(t)["pr"]["dropped"], [])

    def test_a_new_task_forgets_the_last_tasks_drops(self):
        t = Trail()
        t.ask_stories([S1, S2])
        t.answer_stories([d("S1", "approve"), d("S2", "drop")])
        t.add("run_start", task="Another task")
        self.assertEqual(runs.dropped_stories(t.records), [])

    def test_a_rejected_set_is_not_a_drop(self):
        t = Trail()
        t.ask_stories([S1, S2])
        t.answer_stories([], confirmed=False, comment="No")
        self.assertEqual(runs.dropped_stories(t.records), [])


DIAGRAM = {"parts": [{"id": "pets_router", "name": "Pets router", "kind": "module", "status": "existing"},
                     {"id": "cancel", "name": "Cancel route", "kind": "module", "status": "new"},
                     {"id": "store", "name": "Clinic store", "kind": "store", "status": "changed"}],
           "links": [{"source": "pets_router", "target": "store", "label": "reads pets"},
                     {"source": "cancel", "target": "store", "label": "frees the slot"}]}


class ArchitectureDiagram(unittest.TestCase):
    """The architecture review and the Architecture drawer carry the app's diagram."""

    def test_the_open_design_gate_carries_the_diagram(self):
        t = Trail()
        t.add("agent_start", agent="architecture")
        t.tool("architecture", "submit_architecture", {"design_impact": True, "summary": "ADR 4",
                                                       "diagram": DIAGRAM}, "pending",
               {"files": ["docs/adr/0004.md"], "docs_diff": "+# 4.", "diagram": DIAGRAM})
        gate = runs.gate_from_trail(t.records)
        self.assertEqual(gate["architecture"]["diagram"], DIAGRAM)
        session = gate_session("submit_architecture", {"design_impact": True, "summary": "ADR 4",
                                                       "diagram": DIAGRAM},
                               {"design_impact": True, "summary": "ADR 4", "files": [], "docs_diff": ""})
        self.assertEqual(runs.gate_from_session(session)["architecture"]["diagram"], DIAGRAM,
                         "an older payload without the diagram falls back to the call's arguments")

    def test_a_broken_diagram_is_cleaned_by_the_teams_own_rule(self):
        broken = {"parts": [{"id": "a", "name": "A"}, {"id": "a", "name": "Again"}, {"name": ""}],
                  "links": [{"source": "a", "target": "nowhere"}]}
        drawn = runs._diagram(broken)
        self.assertEqual([p["id"] for p in drawn["parts"]], ["a"])
        self.assertEqual(drawn["links"], [])
        self.assertIsNone(runs._diagram(None, "text", {"parts": []}))

    def test_the_drawer_gets_the_latest_design_and_its_verdict(self):
        t = Trail()
        self.assertIsNone(runs.design(t.records))
        t.add("agent_start", agent="architecture")
        t.tool("architecture", "submit_architecture", {"design_impact": True, "summary": "First"},
               "pending", {"files": [], "docs_diff": ""})
        first = runs.design(t.records)
        self.assertEqual((first["round"], first["summary"], first["diagram"], first["verdict"]),
                         (1, "First", None, "pending"))
        t.answer_design(False, "Draw the store")
        self.assertEqual(runs.design(t.records)["verdict"], "sent_back")
        t.tool("architecture", "submit_architecture", {"design_impact": True, "summary": "Second",
                                                       "diagram": DIAGRAM}, "pending",
               {"files": [], "docs_diff": "", "diagram": DIAGRAM})
        second = runs.design(t.records)
        self.assertEqual((second["round"], second["summary"], second["verdict"]), (2, "Second", "pending"))
        self.assertEqual(second["diagram"], DIAGRAM)
        t.answer_design(True)
        self.assertEqual(runs.design(t.records)["verdict"], "approved")
        # A new task starts without a design.
        t.add("run_start", task="Something else")
        self.assertIsNone(runs.design(t.records))

    def test_the_run_detail_has_the_design(self):
        t = Trail()
        t.tool("architecture", "submit_architecture", {"design_impact": False, "summary": "None",
                                                       "diagram": DIAGRAM}, "pending",
               {"files": [], "docs_diff": "", "diagram": DIAGRAM})
        self.assertEqual(runs.detail("s-x", t.records, PRICES)["design"]["diagram"], DIAGRAM)


def gate_session(tool, oargs, payload, hint="Review these.\n\nS1: Cancel"):
    return {"events": [{"author": "code_analysis", "content": {"parts": [{"functionCall": {
        "id": "adk-7", "name": "adk_request_confirmation",
        "args": {"originalFunctionCall": {"name": tool, "args": oargs},
                 "toolConfirmation": {"hint": hint, "payload": payload}}}}]}}]}


class Answers(unittest.TestCase):

    def stories_gate(self, can_send_back=True):
        payload = {"feature_summary": "Cancel", "stories": [{**S1, "locked": True}, S2, S3],
                   "plain_language_warnings": ["S2: 'API'"],
                   "size_warnings": ["S3: 3 acceptance criteria"], "comment": "", "decisions": []}
        gate = runs.gate_from_session(gate_session("submit_stories", {"stories": [S2, S3]}, payload))
        return {**gate, "round": 1, "max_rounds": 2, "can_send_back": can_send_back}

    def test_stories_gate_from_an_adk_session(self):
        gate = self.stories_gate()
        self.assertEqual((gate["kind"], gate["tool"], gate["call_id"]), ("story", "submit_stories", "adk-7"))
        story = gate["story"]
        self.assertEqual([(s["id"], s["locked"]) for s in story["stories"]], [("S1", True), ("S2", False), ("S3", False)])
        self.assertEqual((story["text"], story["plain_language_warnings"], story["user_story"]),
                         ("S1: Cancel", ["S2: 'API'"], S1["user_story"]))
        self.assertEqual(story["size_warnings"], ["S3: 3 acceptance criteria"])
        self.assertIsNone(gate["architecture"])

    def test_size_warnings_reach_the_gate_from_the_trail_and_the_stories_list(self):
        t = Trail()
        t.add("agent_start", agent="code_analysis")
        t.ask_stories([S1, S2], {"size_warnings": ["S1: 3 acceptance criteria"]})
        gate = runs.gate_from_trail(t.records)
        self.assertEqual(gate["story"]["size_warnings"], ["S1: 3 acceptance criteria"])
        (row,) = runs.all_stories({"s-1": t.records})
        self.assertEqual(row["size_warnings"], ["S1: 3 acceptance criteria"])
        old = runs.story_gate("", [], [], "text")
        self.assertEqual(old["size_warnings"], [], "older callers pass none")

    def test_decide_sends_one_decision_per_open_story(self):
        part = runs.answer_part(self.stories_gate(), "decide", " ok ",
                                decisions=[d("S2", "edit", edited=" Better "), d("S3", "send_back", "Plainer")])
        self.assertEqual(part["functionResponse"]["response"], {"confirmed": True, "payload": {
            "decisions": [d("S2", "edit", edited="Better"), d("S3", "send_back", "Plainer")], "comment": "ok"}})
        approve = runs.answer_part(self.stories_gate(), "approve")["functionResponse"]["response"]
        self.assertEqual(approve, {"confirmed": True, "payload": {
            "decisions": [d("S2", "approve"), d("S3", "approve")], "comment": ""}})
        reject = runs.answer_part(self.stories_gate(), "reject", "why")["functionResponse"]["response"]
        self.assertEqual(reject, {"confirmed": False, "payload": {"decisions": [], "comment": ""}})

    def test_decide_rules(self):
        gate = self.stories_gate()
        cases = {
            "no decisions": [],
            "missing S3": [d("S2", "approve")],
            "locked S1": [d("S1", "approve"), d("S2", "approve"), d("S3", "approve")],
            "unknown": [d("S2", "approve"), d("S3", "approve"), d("S9", "approve")],
            "twice": [d("S2", "approve"), d("S2", "drop"), d("S3", "approve")],
            "bad choice": [d("S2", "merge"), d("S3", "approve")],
            "send back without comment": [d("S2", "send_back"), d("S3", "approve")],
            "edit without text": [d("S2", "edit"), d("S3", "approve")],
        }
        for name, decisions in cases.items():
            with self.subTest(name), self.assertRaises(ValueError):
                runs.answer_part(gate, "decide", decisions=decisions)
        with self.assertRaises(ValueError) as caught:
            runs.answer_part(self.stories_gate(can_send_back=False), "decide",
                             decisions=[d("S2", "send_back", "x"), d("S3", "approve")])
        self.assertIn("No story round is left", str(caught.exception))
        for action in ("edit", "send_back"):
            with self.subTest(action), self.assertRaises(ValueError):
                runs.answer_part(gate, action, "c", "e")

    def test_a_gate_with_every_story_locked_can_be_decided_with_no_decisions(self):
        payload = {"feature_summary": "Cancel", "stories": [{**S1, "locked": True}],
                   "plain_language_warnings": [], "comment": "", "decisions": []}
        gate = runs.gate_from_session(gate_session("submit_stories", {"stories": []}, payload))
        part = runs.answer_part({**gate, "can_send_back": True}, "decide", decisions=[])
        self.assertEqual(part["functionResponse"]["response"],
                         {"confirmed": True, "payload": {"decisions": [], "comment": ""}})

    def test_architecture_gate_answers(self):
        payload = {"design_impact": True, "summary": "ADR 4", "files": ["docs/adr/0004.md"], "docs_diff": "+x"}
        gate = runs.gate_from_session(gate_session("submit_architecture", {"design_impact": True,
                                                                           "summary": "ADR 4"}, payload))
        self.assertEqual((gate["kind"], gate["architecture"]), ("architecture", {**payload, "diagram": None}))
        gate = {**gate, "round": 1, "max_rounds": 2, "can_send_back": True}

        def response(*args):
            return runs.answer_part(gate, *args)["functionResponse"]["response"]
        self.assertEqual(response("approve", "fine"), {"confirmed": True, "payload": {"comment": "fine"}})
        self.assertEqual(response("send_back", "Add a diagram"),
                         {"confirmed": False, "payload": {"comment": "Add a diagram"}})
        self.assertEqual(response("reject", "ignored"), {"confirmed": False, "payload": {"comment": ""}})
        for action, comment in (("send_back", ""), ("edit", "x"), ("decide", "")):
            with self.subTest(action), self.assertRaises(ValueError):
                runs.answer_part(gate, action, comment, "x")
        with self.assertRaises(ValueError) as caught:
            runs.answer_part({**gate, "round": 2, "can_send_back": False}, "send_back", "More")
        self.assertIn("No design round is left", str(caught.exception))

    def test_the_pr_gate_does_not_take_decide(self):
        with self.assertRaises(ValueError):
            runs.answer_part({"kind": "pr", "call_id": "p"}, "decide", decisions=[])


class DemoRuns(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.out = demo_data.build(Path(tempfile.mkdtemp(prefix="console-demo-")),
                                  now=datetime(2026, 12, 15, 12, 0, tzinfo=UTC))
        cls.trails = {k: runs.load_trail(v) for k, v in runs.trails(cls.out["audit_dir"]).items()}

    def detail(self, run_id):
        records = self.trails[run_id]
        return runs.detail(run_id, records, PRICES,
                           {"gate": runs.with_rounds(runs.gate_from_trail(records), records)})

    def test_three_stories_a_design_review_and_a_pr_gate_with_tests(self):
        run = self.detail("s-demo0005")
        self.assertEqual(run["status"], "waiting_pr")
        self.assertEqual([v["verdict"] for v in run["stories"]], ["sent_back", "approved"])
        self.assertEqual([(s["id"], s["locked"]) for s in run["stories"][1]["stories"]],
                         [("S1", True), ("S2", False), ("S3", True)])
        self.assertEqual([(m["gate"], m["verdict"]) for m in run["decisions"]],
                         [("story", "sent_back"), ("story", "approved"), ("architecture", "approved")])
        tests = run["gate"]["pr"]["tests"]
        self.assertEqual((tests["latest"]["total"], len(tests["latest"]["cases"]), tests["fresh"]), (24, 24, True))
        self.assertEqual(tests["new_test_files"], ["tests/test_cancel_appointment.py"])
        self.assertEqual(run["graph_state"]["loops"]["define_story"]["round"], 2)

    def test_a_run_waiting_at_the_architecture_review(self):
        run = self.detail("s-demo0006")
        self.assertEqual(run["status"], "waiting_design")
        self.assertTrue(run["gate"]["architecture"]["design_impact"])
        self.assertIn("docs/adr/0004-appointment-reminders.md", run["gate"]["architecture"]["files"])

    def test_demo_pending_results_have_the_dev_teams_shape(self):
        for run_id in ("s-demo0005", "s-demo0006"):
            pending = [r["result"] for r in self.trails[run_id] if runs._pending(r, "submit_stories")]
            self.assertTrue(pending)
            for result in pending:
                self.assertTrue(all(isinstance(s, dict) and "locked" in s for s in result["stories"]))

    def test_demo_diff_hunks_count_their_lines(self):
        hunks = re.split(r"(?m)^(@@ .* @@)$", demo_data.REMIND_DOCS_DIFF)[1:]
        for head, body in zip(hunks[::2], hunks[1::2], strict=True):
            old, new = (int(n) for n in re.findall(r"[-+]\d+,(\d+)", head))
            lines = [x for x in body.strip("\n").split("\n") if not x.startswith(("diff ", "---", "+++", "new "))]
            self.assertEqual((sum(not x.startswith("+") for x in lines), sum(not x.startswith("-") for x in lines)),
                             (old, new), head)

    def test_demo_pr_body_names_tests_that_ran(self):
        run = self.detail("s-demo0005")
        cases = {c["test"].rsplit("::", 1)[-1] for c in run["gate"]["pr"]["tests"]["latest"]["cases"]}
        named = set(re.findall(r"\btest_\w+", run["gate"]["pr"]["body"]))
        self.assertTrue(named)
        self.assertLessEqual(named, cases)
        self.assertFalse(any(re.fullmatch(r"test_case_\d+", c) for c in cases))

    def test_story_feedback_rows_link_to_their_runs(self):
        rows = feedback_view.decisions(self.out["feedback_db"], "story", self.trails)
        self.assertEqual(sum(1 for r in rows if r["session_id"] == "s-demo0005"), 4)
        if "architecture" in feedback_view.GATES:
            feedback_view.decisions(self.out["feedback_db"], "architecture", self.trails)  # accepted


if __name__ == "__main__":
    unittest.main()
