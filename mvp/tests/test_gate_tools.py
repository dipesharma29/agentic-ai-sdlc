"""The ADK side of review gates v2 (mvp/dev_team/gates.py, review_tools.py, audit.py), with
fake tool and callback contexts: submit_stories, submit_architecture, the design loop's
callbacks, the last test result, the PR body's test section, the audit record of a
decision, and the function declaration Gemini sees for submit_stories.

Needs google-adk and skips cleanly without it (CI installs nothing); runs in the Docker
image. No network and no model: the feedback store, git and the test run are patched out.

Run from the repository root::

    python -m unittest discover -s mvp/tests -q
"""

import asyncio
import importlib
import importlib.util
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

MVP = Path(__file__).resolve().parents[1]
HAS_ADK = importlib.util.find_spec("google") is not None and \
    importlib.util.find_spec("google.adk") is not None

if HAS_ADK:
    from google.adk.tools import FunctionTool

PLAIN = {"title": "Upcoming visits", "user_story": "As a receptionist, I want to see a pet's "
         "upcoming visits, so that I can plan the day.",
         "acceptance_criteria": ["Only future visits are shown"], "out_of_scope": "Billing",
         "technical_notes": "GET /pets/{id}/appointments/upcoming, 404 for an unknown pet"}


def story(sid, **extra):
    return {**PLAIN, "id": sid, **extra}


class FakeState(dict):
    def to_dict(self):
        return dict(self)


class FakeToolContext:
    """What the gate tools use of ADK's ToolContext."""

    def __init__(self, state=None, confirmed=None, payload=None):
        self.state = FakeState(state or {})
        self.tool_confirmation = None if confirmed is None else SimpleNamespace(
            confirmed=confirmed, payload=payload)
        self.session = SimpleNamespace(id="sess-1")
        self.invocation_id = "e-1"
        self.asked = []

    def request_confirmation(self, hint, payload):
        self.asked.append({"hint": hint, "payload": payload})


def callback_context(state):
    return SimpleNamespace(state=FakeState(state), agent_name="architecture",
                           actions=SimpleNamespace(escalate=False))


@unittest.skipUnless(HAS_ADK, "google-adk is not installed (runs in the Docker image)")
class GateToolsTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        if str(MVP) not in sys.path:
            sys.path.insert(0, str(MVP))
        cls.gates = importlib.import_module("dev_team.gates")
        cls.logic = importlib.import_module("dev_team.gate_logic")

    def setUp(self):
        self.recorded = []
        g = self.gates
        docs = {"files": ["docs/adr/0004-x.md"], "docs_diff": "+# ADR 4", "truncated": False}
        for patch in (mock.patch.object(g, "_record", side_effect=self._record),
                      mock.patch.object(g, "_write_story_file",
                                        return_value={"status": "written", "path": "p"}),
                      mock.patch.object(g.tools, "docs_changes", return_value=docs)):
            patch.start()
            self.addCleanup(patch.stop)

    def _record(self, stage, decision, comment, story, run_id):
        self.recorded.append((stage, decision, comment, story))
        return True


class SubmitStories(GateToolsTest):

    def submit(self, ctx, stories, summary="Visits"):
        return self.gates.submit_stories(summary, stories, tool_context=ctx)

    def open_gate(self, stories, state=None):
        ctx = FakeToolContext(state)
        return self.submit(ctx, stories), ctx

    def test_the_gate_opens_with_every_story_and_counts_the_round(self):
        result, ctx = self.open_gate([story(""), story("")])
        L = self.logic
        self.assertEqual(result["status"], "pending")
        self.assertEqual(result["story_round"], 1)
        [asked] = ctx.asked
        # The result carries the stories exactly as the human sees them: the console reads it.
        self.assertEqual(result["stories"], asked["payload"]["stories"])
        self.assertEqual(result["feature_summary"], "Visits")
        self.assertTrue(asked["hint"].startswith("Decide on each story"))
        self.assertIn("\n\nFEATURE: Visits\n\nS1: Upcoming visits\nUSER STORY:", asked["hint"])
        payload = asked["payload"]
        self.assertEqual(set(payload), {"feature_summary", "stories", "plain_language_warnings",
                                        "size_warnings", "comment", "decisions"})
        self.assertEqual((payload["size_warnings"], result["size_warnings"]), ([], []))
        self.assertEqual([(s["id"], s["locked"]) for s in payload["stories"]],
                         [("S1", False), ("S2", False)])
        self.assertEqual((ctx.state[L.STORY_ROUND], ctx.state[L.STORY_ASKED]), (1, True))

    def test_the_number_of_stories_is_checked(self):
        for items in ([], [story(f"S{i}") for i in range(1, 7)]):
            result, ctx = self.open_gate(items)
            self.assertEqual(result["status"], "error")
            self.assertEqual(ctx.asked, [])

    def test_jargon_is_refused_twice_per_round_then_shown_as_warnings(self):
        L = self.logic
        bad = [story("S1", title="The 404 endpoint")]
        ctx = FakeToolContext()
        for n in (1, 2):
            result = self.submit(ctx, bad)
            self.assertEqual(result["status"], "error")
            self.assertEqual(result["plain_language_problems"], ["S1: 'endpoint'", "S1: '404'"])
            self.assertEqual(ctx.state[L.JARGON_REFUSALS], n)
        result = self.submit(ctx, bad)
        self.assertEqual(result["status"], "pending")
        self.assertEqual(ctx.asked[0]["payload"]["plain_language_warnings"],
                         ["S1: 'endpoint'", "S1: '404'"])
        self.assertEqual(ctx.state[L.JARGON_REFUSALS], 0, "the count starts again next round")

    def test_a_story_too_big_is_refused_twice_per_round_then_shown_as_a_warning(self):
        # Prachi's rule: one feature is several small stories, each accepted on its own.
        L = self.logic
        big = [story("S1", acceptance_criteria=["Only future visits are shown",
                                                "An unknown pet gives a clear not-found message",
                                                "Visits can be limited to a date range"])]
        ctx = FakeToolContext()
        for n in (1, 2):
            result = self.submit(ctx, big)
            self.assertEqual(result["status"], "error")
            self.assertEqual(result["too_big"], ["S1: 3 acceptance criteria"])
            self.assertIn("Split these into separate stories", result["message"])
            self.assertEqual(ctx.state[L.SPLIT_REFUSALS], n)
            self.assertEqual(ctx.asked, [], "no human is asked about a story that is too big")
        result = self.submit(ctx, big)
        self.assertEqual(result["status"], "pending", "never stuck: the third try goes through")
        self.assertEqual(ctx.asked[0]["payload"]["size_warnings"], ["S1: 3 acceptance criteria"])
        self.assertEqual(result["size_warnings"], ["S1: 3 acceptance criteria"])
        self.assertEqual(ctx.state[L.SPLIT_REFUSALS], 0, "the count starts again next round")

    def test_stories_split_small_enough_go_straight_to_the_human(self):
        result, ctx = self.open_gate([
            story("S1", acceptance_criteria=["Only future visits are shown"]),
            story("S2", acceptance_criteria=["An unknown pet gives a clear not-found message"])])
        self.assertEqual(result["status"], "pending")
        self.assertEqual(ctx.asked[0]["payload"]["size_warnings"], [])
        self.assertIsNone(ctx.state.get(self.logic.SPLIT_REFUSALS) or None)

    def test_two_criteria_in_one_story_are_two_stories(self):
        # Prachi's example: the not-found rule is its own story, not a second criterion.
        two = ["Only future visits are shown", "An unknown pet gives a clear not-found message"]
        result, ctx = self.open_gate([story("S1", acceptance_criteria=two)])
        self.assertEqual((result["status"], result["too_big"]), ("error", ["S1: 2 acceptance criteria"]))
        self.assertIn("with one acceptance criterion", result["message"])
        self.assertEqual(ctx.asked, [])

    def test_the_size_limit_is_stated_where_the_model_reads_it(self):
        # ADK builds the model's function declaration from the docstring, and the prompt
        # sets the target: both must state the limit the code enforces.
        limit = self.logic.criteria_limit()
        self.assertIn(limit, " ".join(self.gates.submit_stories.__doc__.split()))
        prompts = importlib.import_module("dev_team.prompts")
        self.assertIn(limit, " ".join(prompts.ANALYST.split()))

    def test_technical_notes_are_never_checked(self):
        result, _ = self.open_gate([story("S1")])
        self.assertEqual((result["status"], result["plain_language_warnings"]), ("pending", []))

    def answer(self, stories, decisions, *, story_round=1, confirmed=True, comment=""):
        ctx = FakeToolContext({self.logic.STORY_ROUND: story_round,
                               self.logic.STORY_ASKED: True},
                              confirmed, {"decisions": decisions, "comment": comment})
        return self.submit(ctx, stories), ctx

    def test_a_send_back_locks_the_approved_and_names_what_to_revise(self):
        L = self.logic
        result, ctx = self.answer([story("S1"), story("S2"), story("S3")], [
            {"id": "S2", "decision": "send_back", "comment": "Say how many"},
            {"id": "S3", "decision": "drop", "comment": ""}])
        self.assertEqual(result["status"], L.CHANGES_REQUESTED)
        self.assertIn("S2: Say how many", result["message"])
        self.assertIn("locked", result["message"])
        self.assertIn("Dropped (do not send again): S3", result["message"])
        self.assertEqual(ctx.state[L.STORY_IDS_LOCKED], ["S1"])
        self.assertEqual([s["id"] for s in ctx.state[L.APPROVED_STORIES]], ["S1"])
        self.assertEqual(ctx.state["story_feedback"], "S2: Say how many")
        self.assertIsNone(ctx.state[L.STORY_ASKED])
        self.assertEqual([(r[0], r[1], r[2]) for r in self.recorded], [
            ("story", "approved", ""), ("story", "changes_requested", "Say how many"),
            ("story", "rejected", "")])
        self.assertTrue(self.recorded[1][3].startswith("S2: Upcoming visits\nUSER STORY:"))
        self.assertEqual(result["decisions"][1], {"id": "S2", "decision": "send_back",
                                                  "comment": "Say how many"})

        # Round 2: the agent changes S1 and leaves nothing else out; S1 comes back as approved.
        state = {k: ctx.state[k] for k in (L.APPROVED_STORIES, L.STORY_IDS_LOCKED, L.STORY_ROUND)}
        ctx2 = FakeToolContext({**state, L.STORY_VERDICT: L.CHANGES_REQUESTED})
        result = self.submit(ctx2, [story("S1", user_story="As a hacker, I want more"),
                                    story("S2", title="Count of visits")])
        self.assertEqual(result["status"], "pending")
        self.assertEqual(result["story_round"], 2)
        sent = ctx2.asked[0]["payload"]["stories"]
        self.assertEqual([(s["id"], s["locked"]) for s in sent], [("S1", True), ("S2", False)])
        self.assertTrue(sent[0]["user_story"].startswith("As a receptionist"))

        # A locked story the agent left out is added back.
        ctx3 = FakeToolContext({**state, L.STORY_VERDICT: L.CHANGES_REQUESTED})
        self.submit(ctx3, [story("S2")])
        self.assertEqual([s["id"] for s in ctx3.asked[0]["payload"]["stories"]], ["S1", "S2"])

    def test_a_dropped_story_never_comes_back(self):
        L = self.logic
        _, ctx = self.answer([story("S1"), story("S2"), story("S3")], [
            {"id": "S2", "decision": "send_back", "comment": "Say how many"},
            {"id": "S3", "decision": "drop"}])
        self.assertEqual(ctx.state[L.STORY_IDS_DROPPED], ["S3"])
        state = {k: ctx.state[k] for k in (L.APPROVED_STORIES, L.STORY_IDS_LOCKED,
                                           L.STORY_IDS_DROPPED, L.STORY_ROUND)}
        ctx2 = FakeToolContext({**state, L.STORY_VERDICT: L.CHANGES_REQUESTED})
        result = self.submit(ctx2, [story("S1"), story("S2"), story("S3")])
        self.assertEqual(result["status"], "pending")
        self.assertEqual([s["id"] for s in ctx2.asked[0]["payload"]["stories"]], ["S1", "S2"])
        self.assertEqual(result["dropped_ignored"], ["S3"])

    def test_a_dropped_story_is_kept_with_its_title_and_criterion(self):
        L = self.logic
        _, ctx = self.answer([story("S1"), story("S2", title="Unknown pet")],
                             [{"id": "S2", "decision": "drop"}])
        self.assertEqual(ctx.state[L.DROPPED_STORIES],
                         [{"id": "S2", "title": "Unknown pet",
                           "acceptance_criteria": PLAIN["acceptance_criteria"]}])

    def test_a_set_with_nothing_to_decide_is_refused(self):
        L = self.logic
        _, ctx = self.answer([story("S1"), story("S2")], [
            {"id": "S2", "decision": "send_back", "comment": "Say how many"}])
        state = {k: ctx.state[k] for k in (L.APPROVED_STORIES, L.STORY_IDS_LOCKED, L.STORY_ROUND)}
        ctx2 = FakeToolContext({**state, L.STORY_VERDICT: L.CHANGES_REQUESTED})
        result = self.submit(ctx2, [story("S1")])  # the sent-back S2 left out
        self.assertEqual(result["status"], "error")
        self.assertIn("already approved", result["message"])
        self.assertEqual(ctx2.asked, [])

    def test_a_confirmed_answer_with_no_open_story_is_not_recorded_as_a_rejection(self):
        L = self.logic
        locked = [{**self.logic.normalize_stories([story("S1")])[0]}]
        ctx = FakeToolContext({L.STORY_ROUND: 2, L.STORY_ASKED: True, L.APPROVED_STORIES: locked,
                               L.STORY_IDS_LOCKED: ["S1"]}, True, {"decisions": [], "comment": ""})
        with mock.patch.object(self.logic, "check_stories", return_value=None):
            result = self.submit(ctx, [story("S1")])
        self.assertEqual(result["status"], L.APPROVED)
        self.assertNotIn("rejected", [r[1] for r in self.recorded])

    def test_a_send_back_in_the_last_round_drops_the_story(self):
        L = self.logic
        result, ctx = self.answer([story("S1"), story("S2")],
                                  [{"id": "S2", "decision": "send_back", "comment": "No"}],
                                  story_round=L.MAX_STORY_ROUNDS)
        self.assertEqual((result["status"], result["dropped"]), (L.APPROVED, ["S2"]))
        self.assertEqual([r[1] for r in self.recorded], ["approved", "rejected"])
        self.assertIn("S1: Upcoming visits", ctx.state["approved_story"])
        self.assertNotIn("S2:", ctx.state["approved_story"])

    def test_whole_set_rejection_is_one_row_with_no_story_id(self):
        L = self.logic
        result, ctx = self.answer([story("S1"), story("S2")], [], confirmed=False, comment="")
        self.assertEqual(result["status"], L.REJECTED)
        self.assertIn("Do not call submit_stories again", result["message"])
        [row] = self.recorded
        self.assertEqual(row[:2], ("story", "rejected"))
        self.assertTrue(row[3].startswith("FEATURE: Visits"))
        self.assertEqual(ctx.state[L.STORY_VERDICT], L.REJECTED)

    def test_no_approved_story_stops_the_run(self):
        result, ctx = self.answer([story("S1")], [{"id": "S1", "decision": "drop"}])
        self.assertEqual((result["status"], result["comment"]),
                         (self.logic.REJECTED, "no story was approved"))

    def test_a_decided_gate_never_reopens(self):
        L = self.logic
        for verdict in (L.APPROVED, L.REJECTED):
            result, ctx = self.open_gate([story("S1")], {L.STORY_VERDICT: verdict})
            self.assertEqual(result["status"], "error")
            self.assertEqual(ctx.asked, [])

    def test_approval_sets_the_stories_of_record(self):
        L = self.logic
        result, ctx = self.answer([story("S1"), story("S2")], [
            {"id": "S2", "decision": "edit", "edited": "As an owner, I want my visits"}])
        self.assertEqual(result["status"], L.APPROVED)
        self.assertEqual([s["id"] for s in ctx.state[L.APPROVED_STORIES]], ["S1", "S2"])
        self.assertIn("S2: Upcoming visits\nUSER STORY: As an owner, I want my visits",
                      ctx.state["approved_story"])
        self.assertIn("TECHNICAL NOTES: GET", ctx.state["approved_story"])
        self.assertEqual(result["story_file"]["status"], "written")
        self.assertIn("As an owner", self.recorded[1][3])


class Declaration(GateToolsTest):

    def test_the_architecture_diagram_is_declared_inline_and_optional(self):
        schema = self.gates.InlineSchemaTool(self.gates.submit_architecture)._get_declaration() \
            .parameters_json_schema
        self.assertNotIn("$ref", str(schema))
        self.assertNotIn("diagram", schema.get("required", []))
        diagram = schema["properties"]["diagram"]
        parts = diagram["properties"]["parts"]["items"]["properties"]
        self.assertEqual(set(parts), {"id", "name", "kind", "status"})
        links = diagram["properties"]["links"]["items"]["properties"]
        self.assertEqual(set(links), {"source", "target", "label"})

    def test_gemini_sees_an_array_of_objects_with_properties(self):
        fields = {"id", "title", "user_story", "acceptance_criteria", "out_of_scope",
                  "technical_notes"}
        plain = FunctionTool(self.gates.submit_stories)._get_declaration()
        schema = plain.parameters_json_schema or plain.parameters.model_dump(exclude_none=True)
        stories = schema["properties"]["stories"]
        self.assertEqual(stories["type"].lower() if isinstance(stories["type"], str)
                         else stories["type"], "array")
        items = stories["items"]
        if "$ref" in items:
            items = schema["$defs"][items["$ref"].rsplit("/", 1)[-1]]
        self.assertEqual(set(items["properties"]), fields)

        inline = self.gates.InlineSchemaTool(self.gates.submit_stories)
        self.assertEqual(inline.name, "submit_stories")
        schema = inline._get_declaration().parameters_json_schema
        self.assertNotIn("$ref", str(schema))
        self.assertNotIn("$defs", schema)
        items = schema["properties"]["stories"]["items"]
        self.assertEqual(items["type"], "object")
        self.assertEqual(set(items["properties"]), fields)
        self.assertEqual(items["properties"]["acceptance_criteria"]["type"], "array")
        self.assertEqual(set(schema["required"]), {"feature_summary", "stories"})
        self.assertNotIn("tool_context", schema["properties"])

    def test_the_tool_turns_the_model_s_dicts_into_stories(self):
        tool = self.gates.InlineSchemaTool(self.gates.submit_stories)
        ctx = FakeToolContext()
        ctx.tool_confirmation = None
        ctx.actions = SimpleNamespace(skip_summarization=False)
        result = asyncio.run(tool.run_async(
            args={"feature_summary": "Visits", "stories": [story("S1")]}, tool_context=ctx))
        self.assertEqual(result["status"], "pending", result)
        self.assertEqual(ctx.asked[0]["payload"]["stories"][0]["title"], "Upcoming visits")


class SubmitArchitecture(GateToolsTest):

    def test_the_gate_opens_with_the_summary_and_the_document_changes(self):
        L = self.logic
        ctx = FakeToolContext({L.STORY_VERDICT: L.APPROVED})
        result = self.gates.submit_architecture(True, "Adds a visits view.", tool_context=ctx)
        self.assertEqual((result["status"], result["design_round"]), ("pending", 1))
        self.assertEqual((result["files"], result["docs_diff"]), (["docs/adr/0004-x.md"], "+# ADR 4"))
        [asked] = ctx.asked
        self.assertTrue(asked["hint"].endswith("\n\nAdds a visits view."))
        self.assertEqual(asked["payload"], {"design_impact": True, "summary": "Adds a visits view.",
                                            "files": ["docs/adr/0004-x.md"],
                                            "docs_diff": "+# ADR 4", "diagram": None, "comment": ""})
        self.assertEqual((ctx.state[L.DESIGN_ROUND], ctx.state[L.DESIGN_ASKED]), (1, True))
        self.assertIsNone(result["diagram"], "a design without a diagram still opens the gate")

    def test_the_gate_carries_the_checked_diagram(self):
        L = self.logic
        ctx = FakeToolContext({L.STORY_VERDICT: L.APPROVED})
        diagram = self.gates.Diagram(
            parts=[self.gates.DiagramPart(id="Visits", name="Visits view", kind="module", status="new"),
                   self.gates.DiagramPart(id="store", name="Store", status="maybe")],
            links=[self.gates.DiagramLink(source="visits", target="store", label="reads"),
                   self.gates.DiagramLink(source="visits", target="ghost")])
        result = self.gates.submit_architecture(True, "Adds a visits view.", tool_context=ctx,
                                                diagram=diagram)
        drawn = {"parts": [{"id": "visits", "name": "Visits view", "kind": "module", "status": "new"},
                           {"id": "store", "name": "Store", "kind": "", "status": "existing"}],
                 "links": [{"source": "visits", "target": "store", "label": "reads"}]}
        self.assertEqual(result["diagram"], drawn)
        self.assertEqual(ctx.asked[0]["payload"]["diagram"], drawn)
        self.assertEqual(len(result["diagram_warnings"]), 2)
        # A dict, as a model may send it, is read the same way.
        ctx2 = FakeToolContext({L.STORY_VERDICT: L.APPROVED})
        as_dict = self.gates.submit_architecture(True, "Adds a visits view.", tool_context=ctx2,
                                                 diagram=diagram.model_dump())
        self.assertEqual(as_dict["diagram"], drawn)

    def answer(self, confirmed, comment="", design_round=1):
        L = self.logic
        ctx = FakeToolContext({L.DESIGN_ROUND: design_round, L.DESIGN_ASKED: True,
                               "approved_story": "S1: x"}, confirmed, {"comment": comment})
        return self.gates.submit_architecture(False, "No design impact.", tool_context=ctx), ctx

    def test_approve(self):
        L = self.logic
        result, ctx = self.answer(True)
        self.assertEqual(result["status"], L.APPROVED)
        self.assertEqual((ctx.state[L.DESIGN_VERDICT], ctx.state[L.APPROVED_DESIGN]),
                         (L.APPROVED, "No design impact."))
        self.assertIsNone(ctx.state[L.DESIGN_ASKED])
        self.assertEqual(self.recorded, [("architecture", "approved", "", "S1: x")])
        self.assertEqual((result["design_impact"], result["files"]),
                         (False, ["docs/adr/0004-x.md"]))

    def test_send_back_with_a_round_left(self):
        L = self.logic
        result, ctx = self.answer(False, "Write an ADR")
        self.assertEqual(result["status"], L.CHANGES_REQUESTED)
        self.assertEqual(ctx.state[L.DESIGN_FEEDBACK], "Write an ADR")
        self.assertNotIn(L.APPROVED_DESIGN, ctx.state)

    def test_reject_and_last_round_send_back_stop_the_run(self):
        L = self.logic
        result, _ = self.answer(False, "")
        self.assertEqual(result["status"], L.REJECTED)
        result, ctx = self.answer(False, "Still no ADR", design_round=L.MAX_DESIGN_ROUNDS)
        self.assertEqual((result["status"], result["comment"]), (L.REJECTED, "Still no ADR"))
        self.assertIn("last design round", result["message"])
        self.assertEqual(self.recorded[-1][:3], ("architecture", "rejected", "Still no ADR"))

    def test_a_decided_design_never_reopens(self):
        L = self.logic
        ctx = FakeToolContext({L.DESIGN_VERDICT: L.APPROVED})
        self.assertEqual(self.gates.submit_architecture(True, "x", tool_context=ctx)["status"],
                         "error")
        self.assertEqual(ctx.asked, [])

    def test_a_git_failure_still_opens_the_gate(self):
        with mock.patch.object(self.gates.tools, "docs_changes", side_effect=OSError("no git")), \
                self.assertLogs(self.gates.log, "ERROR"):
            ctx = FakeToolContext()
            result = self.gates.submit_architecture(True, "x", tool_context=ctx)
        self.assertEqual((result["status"], result["files"]), ("pending", []))
        self.assertIn("OSError", result["note"])


class DesignLoopCallbacks(GateToolsTest):

    def test_a_turn_without_a_submission_blocks_the_run_and_ends_the_loop(self):
        L = self.logic
        ctx = callback_context({L.STORY_VERDICT: L.APPROVED})
        self.gates.end_design_loop(ctx)
        self.assertEqual(ctx.state["run_blocked"], L.DESIGN_NOT_SUBMITTED)
        self.assertTrue(ctx.actions.escalate)

    def test_a_paused_turn_is_left_alone(self):
        L = self.logic
        ctx = callback_context({L.STORY_VERDICT: L.APPROVED, L.DESIGN_ASKED: True})
        self.gates.end_design_loop(ctx)
        self.assertNotIn("run_blocked", ctx.state)
        self.assertFalse(ctx.actions.escalate)

    def test_a_send_back_keeps_the_loop_going(self):
        L = self.logic
        ctx = callback_context({L.STORY_VERDICT: L.APPROVED, L.DESIGN_VERDICT: L.CHANGES_REQUESTED})
        self.gates.end_design_loop(ctx)
        self.assertFalse(ctx.actions.escalate)
        self.assertNotIn("run_blocked", ctx.state)

    def test_a_new_turn_after_a_send_back_clears_the_verdict_but_not_the_comment(self):
        L = self.logic
        state = {L.STORY_VERDICT: L.APPROVED, L.DESIGN_VERDICT: L.CHANGES_REQUESTED,
                 L.DESIGN_FEEDBACK: "Add an ADR"}
        ctx = callback_context(state)
        self.assertIsNone(self.gates.start_design_round(ctx))
        self.assertIsNone(ctx.state[L.DESIGN_VERDICT])
        self.assertEqual(ctx.state[L.DESIGN_FEEDBACK], "Add an ADR")
        resumed = callback_context({**state, L.DESIGN_ASKED: True})
        self.gates.start_design_round(resumed)
        self.assertEqual(resumed.state[L.DESIGN_VERDICT], L.CHANGES_REQUESTED)

    def test_no_design_work_without_approved_stories(self):
        ctx = callback_context({})
        self.assertIn("stories were not approved", self.gates.start_design_round(ctx).parts[0].text)

    def test_code_needs_both_approvals(self):
        L = self.logic
        ctx = callback_context({L.STORY_VERDICT: L.APPROVED})
        self.assertIn("design was not approved", self.gates.require_approved(ctx).parts[0].text)
        self.assertIsNotNone(self.gates.start_build_round(ctx))
        self.assertNotIn(L.BUILD_ROUND, ctx.state)
        ok = callback_context({L.STORY_VERDICT: L.APPROVED, L.DESIGN_VERDICT: L.APPROVED})
        self.assertIsNone(self.gates.require_approved(ok))


class StoryLoopScope(GateToolsTest):
    """end_story_loop: once the stories are approved, code writes the build scope and takes
    the lines about dropped stories out of the analysis the builders read."""

    ANALYSIS = ("PROPOSED CHANGES:\n"
                "app/pets.py: upcoming visits (S1)\n"
                "app/pets.py: not-found message (S2)\n"
                "STORIES: approved S1")

    def state(self, verdict, dropped=True):
        L = self.logic
        return {L.STORY_VERDICT: verdict,
                L.APPROVED_STORIES: L.normalize_stories([story("S1")]),
                L.DROPPED_STORIES: [{"id": "S2", "title": "Unknown pet",
                                     "acceptance_criteria": []}] if dropped else [],
                "analysis": self.ANALYSIS}

    def test_approved_with_a_drop_writes_the_scope_and_trims_the_analysis(self):
        L = self.logic
        ctx = callback_context(self.state(L.APPROVED))
        self.gates.end_story_loop(ctx)
        self.assertTrue(ctx.actions.escalate)
        self.assertIn("BUILD ONLY: S1.", ctx.state[L.BUILD_SCOPE])
        self.assertIn("- S2: Unknown pet", ctx.state[L.BUILD_SCOPE])
        self.assertNotIn("not-found", ctx.state["analysis"])
        self.assertIn("upcoming visits (S1)", ctx.state["analysis"])

    def test_approved_with_nothing_dropped_leaves_the_analysis_alone(self):
        L = self.logic
        ctx = callback_context(self.state(L.APPROVED, dropped=False))
        self.gates.end_story_loop(ctx)
        self.assertEqual(ctx.state["analysis"], self.ANALYSIS)
        self.assertIn("nothing was dropped", ctx.state[L.BUILD_SCOPE])

    def test_a_send_back_or_a_rejection_writes_no_scope(self):
        L = self.logic
        for verdict in (L.CHANGES_REQUESTED, L.REJECTED):
            with self.subTest(verdict=verdict):
                ctx = callback_context(self.state(verdict))
                self.gates.end_story_loop(ctx)
                self.assertNotIn(L.BUILD_SCOPE, ctx.state)
                self.assertEqual(ctx.state["analysis"], self.ANALYSIS)


class TestsInThePr(GateToolsTest):

    def test_the_last_run_tests_result_is_kept(self):
        ctx = FakeToolContext()
        tool = SimpleNamespace(name="run_tests")
        self.assertIsNone(self.gates.remember_tests(tool, {}, ctx, {"status": "failed"}))
        self.gates.remember_tests(SimpleNamespace(name="read_file"), {}, ctx, {"status": "x"})
        self.assertEqual(ctx.state[self.logic.LAST_TESTS], {"status": "failed"})

    def test_approval_keeps_its_own_test_run(self):
        rt = importlib.import_module("dev_team.review_tools")
        ctx = FakeToolContext()
        with mock.patch.object(rt.tools, "run_tests", return_value={"status": "passed"}):
            rt.approve_changes("ok", tool_context=ctx)
        self.assertEqual(ctx.state[self.logic.LAST_TESTS], {"status": "passed"})

    def test_the_pr_body_ends_with_the_test_section_written_by_code(self):
        rt = importlib.import_module("dev_team.review_tools")
        last = {"status": "passed", "exit_code": 0,
                "tests": {"total": 2, "passed": 2, "failed": 0, "skipped": 0, "failures": []}}
        ctx = FakeToolContext({self.logic.LAST_TESTS: last})
        with mock.patch.object(rt.tools, "commit_and_open_pr", return_value={"status": "success"}) as c:
            rt.commit_and_open_pr("Visits", "## Task\nVisits\n\n", tool_context=ctx)
        title, body = c.call_args.args
        self.assertEqual(title, "Visits")
        self.assertTrue(body.startswith("## Task\nVisits\n\n## Test results\n"))
        self.assertIn("- Tests: 2 total, 2 passed, 0 failed, 0 skipped", body)

    def test_the_pr_body_lists_dropped_stories_before_the_test_results(self):
        rt = importlib.import_module("dev_team.review_tools")
        L = self.logic
        last = {"status": "passed", "exit_code": 0,
                "tests": {"total": 1, "passed": 1, "failed": 0, "skipped": 0, "failures": []}}
        dropped = [{"id": "S2", "title": "Unknown pet", "acceptance_criteria": []}]
        ctx = FakeToolContext({L.LAST_TESTS: last, L.DROPPED_STORIES: dropped})
        with mock.patch.object(rt.tools, "commit_and_open_pr", return_value={"status": "success"}) as c:
            rt.commit_and_open_pr("Visits", "## Task\nVisits", tool_context=ctx)
        _, body = c.call_args.args
        self.assertTrue(body.startswith("## Task\nVisits\n\n## Not built\n"))
        self.assertIn("- S2: Unknown pet", body)
        self.assertLess(body.index("## Not built"), body.index("## Test results"))

    def test_the_pr_body_has_no_not_built_section_when_nothing_was_dropped(self):
        rt = importlib.import_module("dev_team.review_tools")
        ctx = FakeToolContext({self.logic.LAST_TESTS: {"status": "passed"}})
        with mock.patch.object(rt.tools, "commit_and_open_pr", return_value={"status": "success"}) as c:
            rt.commit_and_open_pr("Visits", "## Task", tool_context=ctx)
        self.assertNotIn("Not built", c.call_args.args[1])

    def test_a_run_opens_at_most_one_pull_request(self):
        rt = importlib.import_module("dev_team.review_tools")
        L = self.logic
        ctx = FakeToolContext({L.LAST_TESTS: {"status": "passed"}})
        opened = {"status": "success", "branch": "agent/x", "pr_url": "https://github.com/o/r/pull/7"}
        with mock.patch.object(rt.tools, "commit_and_open_pr", return_value=opened) as c:
            first = rt.commit_and_open_pr("Visits", "Body", tool_context=ctx)
            second = rt.commit_and_open_pr("Visits", "Body", tool_context=ctx)
        self.assertEqual(c.call_count, 1, "the second call never reaches git or GitHub")
        self.assertEqual(first, opened)
        self.assertEqual((second["status"], second["pr_url"], second["already_open"]),
                         ("success", opened["pr_url"], True))
        self.assertEqual(ctx.state[L.PR_OPENED], {"branch": "agent/x", "pr_url": opened["pr_url"]})

    def test_a_failed_or_local_only_attempt_is_not_remembered(self):
        rt = importlib.import_module("dev_team.review_tools")
        for result in ({"status": "error", "committed_locally": True, "pushed": False, "branch": "agent/x"},
                       {"status": "success", "committed_locally": True, "branch": "agent/x"}):
            with self.subTest(result=result):
                ctx = FakeToolContext()
                with mock.patch.object(rt.tools, "commit_and_open_pr", return_value=result) as c:
                    rt.commit_and_open_pr("Visits", "Body", tool_context=ctx)
                    rt.commit_and_open_pr("Visits", "Body", tool_context=ctx)
                self.assertEqual(c.call_count, 2, "a retry reaches the tool")
                self.assertNotIn(self.logic.PR_OPENED, ctx.state)

    def test_the_wrapper_declares_the_same_arguments(self):
        rt = importlib.import_module("dev_team.review_tools")
        decl = FunctionTool(rt.commit_and_open_pr)._get_declaration()
        self.assertEqual(decl.name, "commit_and_open_pr")
        schema = decl.parameters_json_schema or decl.parameters.model_dump(exclude_none=True)
        self.assertEqual(set(schema["properties"]), {"title", "body"})


class RunSafety(GateToolsTest):
    """The checks that keep runs apart and bounded: the run's own branch on every tool, the
    leftovers set aside at the start, and model calls and test runs per turn."""

    def tool_ctx(self, state, agent="coding"):
        ctx = FakeToolContext(state)
        ctx.agent_name = agent
        return ctx

    def guard(self, state, current, clean, switch_ok=True):
        g = self.gates
        switched = {"status": "success"} if switch_ok else {"status": "error", "message": "nope"}
        with mock.patch.object(g.tools, "_current_branch", return_value=current), \
                mock.patch.object(g.tools, "is_clean", return_value=clean), \
                mock.patch.object(g.tools, "switch_branch", return_value=switched) as switch:
            result = g.require_own_branch(SimpleNamespace(name="edit_file"), {}, self.tool_ctx(state))
        return result, switch

    def test_tools_run_on_the_runs_own_branch(self):
        result, switch = self.guard({self.logic.RUN_BRANCH: "agent/a"}, "agent/a", clean=False)
        self.assertIsNone(result)
        switch.assert_not_called()

    def test_a_paused_run_gets_its_branch_back_when_nothing_is_lost(self):
        result, switch = self.guard({self.logic.RUN_BRANCH: "agent/a"}, "agent/b", clean=True)
        self.assertIsNone(result)
        switch.assert_called_once_with("agent/a")

    def test_a_failed_switch_refuses_the_tool(self):
        result, _ = self.guard({self.logic.RUN_BRANCH: "agent/a"}, "main", clean=True, switch_ok=False)
        self.assertEqual(result["status"], "error")
        self.assertIn("agent/a", result["message"])

    def test_another_runs_uncommitted_work_refuses_the_tool(self):
        result, switch = self.guard({self.logic.RUN_BRANCH: "agent/a"}, "agent/b", clean=False)
        self.assertIn("Another run is using the clone", result["message"])
        switch.assert_not_called()

    def test_an_old_run_without_a_branch_cannot_push(self):
        result, _ = self.guard({}, "agent/b", clean=True)
        self.assertIn("no recorded working branch", result["message"])

    def test_the_orchestrator_records_the_branch_it_created(self):
        g, ctx = self.gates, SimpleNamespace(state=FakeState(), invocation_id="e-12345678")
        with mock.patch.object(g.tools, "_current_branch", return_value="agent/fix-x"):
            g.ensure_branch(ctx)
        self.assertEqual(ctx.state[self.logic.RUN_BRANCH], "agent/fix-x")
        ctx = SimpleNamespace(state=FakeState(), invocation_id="e-12345678")
        with mock.patch.object(g.tools, "_current_branch", return_value="main"), \
                mock.patch.object(g.tools, "create_branch",
                                  return_value={"status": "success", "branch": "agent/task-12345678"}):
            g.ensure_branch(ctx)
        self.assertEqual(ctx.state[self.logic.RUN_BRANCH], "agent/task-12345678")

    def test_no_branch_is_recorded_when_none_could_be_created(self):
        g, ctx = self.gates, SimpleNamespace(state=FakeState(), invocation_id="e-12345678")
        with mock.patch.object(g.tools, "_current_branch", return_value="main"), \
                mock.patch.object(g.tools, "create_branch",
                                  return_value={"status": "error", "message": "dirty"}):
            g.ensure_branch(ctx)
        self.assertNotIn(self.logic.RUN_BRANCH, ctx.state)
        self.assertIn("dirty", ctx.state["run_blocked"])

    def test_a_new_run_sets_aside_leftovers_before_anything_else(self):
        g = self.gates
        ctx = SimpleNamespace(state=FakeState({self.logic.RUN_BRANCH: "agent/old"}),
                              invocation_id="e-9", user_content=None)
        store = mock.Mock()
        store.recent.return_value = []
        with mock.patch.object(g.tools, "park_leftovers", return_value={"status": "set_aside"}) as park, \
                mock.patch.object(g, "_feedback_store", return_value=store):
            g.start_run(ctx)
        park.assert_called_once()
        self.assertIn("e-9", park.call_args.args[0])
        self.assertIsNone(ctx.state[self.logic.RUN_BRANCH])
        # Only corrections a human left switched on are read back as lessons.
        self.assertTrue(store.recent.call_args.kwargs.get("lessons_only"))

    def test_test_runs_stop_at_the_limit_in_each_turn(self):
        g, limit = self.gates, self.logic.MAX_TEST_RUNS_PER_TURN
        ctx = self.tool_ctx({self.logic.BUILD_ROUND: 1})
        run_tests = SimpleNamespace(name="run_tests")
        for _ in range(limit):
            self.assertIsNone(g.limit_test_runs(run_tests, {}, ctx))
        refused = g.limit_test_runs(run_tests, {}, ctx)
        self.assertEqual(refused["status"], "error")
        self.assertIn("Do not run the tests again", refused["message"])
        ctx.state[self.logic.BUILD_ROUND] = 2
        self.assertIsNone(g.limit_test_runs(run_tests, {}, ctx), "a new round starts over")

    def test_other_tools_are_not_counted(self):
        ctx = self.tool_ctx({})
        for _ in range(self.logic.MAX_TEST_RUNS_PER_TURN + 1):
            self.assertIsNone(self.gates.limit_test_runs(SimpleNamespace(name="read_file"), {}, ctx))
        self.assertNotIn(self.logic.TEST_RUNS, ctx.state)

    def test_model_calls_stop_at_the_limit_with_a_reply_instead(self):
        g, limit = self.gates, self.logic.MAX_MODEL_CALLS_PER_TURN
        ctx = SimpleNamespace(state=FakeState({self.logic.BUILD_ROUND: 1}), agent_name="coding")
        for _ in range(limit):
            self.assertIsNone(g.limit_model_calls(ctx, None))
        with self.assertLogs(g.log, "WARNING"):
            reply = g.limit_model_calls(ctx, None)
        self.assertIn(f"limit of {limit} model calls", reply.content.parts[0].text)
        self.assertEqual(ctx.state[self.logic.MODEL_CALLS], {"coding:1": limit})


class TeamWiring(unittest.TestCase):
    """agent.py: every agent after the Orchestrator has the run-safety checks."""

    @classmethod
    def setUpClass(cls):
        if not HAS_ADK:
            raise unittest.SkipTest("google-adk is not installed (runs in the Docker image)")
        if str(MVP) not in sys.path:
            sys.path.insert(0, str(MVP))
        cls.agent = importlib.import_module("dev_team.agent")
        cls.gates = importlib.import_module("dev_team.gates")
        cls.review_tools = importlib.import_module("dev_team.review_tools")

    @staticmethod
    def as_list(callbacks):
        return callbacks if isinstance(callbacks, list) else [callbacks]

    def test_every_agent_after_the_orchestrator_checks_its_branch(self):
        a = self.agent
        for agent in (a.analyst, a.architect, a.developer, a.tester, a.reviewer):
            with self.subTest(agent=agent.name):
                self.assertIn(self.gates.require_own_branch, self.as_list(agent.before_tool_callback))

    def test_every_agent_that_runs_tests_is_limited(self):
        a = self.agent
        for agent in (a.analyst, a.developer, a.tester, a.reviewer):
            with self.subTest(agent=agent.name):
                self.assertIn(self.gates.limit_test_runs, self.as_list(agent.before_tool_callback))

    def test_every_agent_has_the_model_call_limit(self):
        a = self.agent
        for agent in (a.orchestrator, a.analyst, a.architect, a.developer, a.tester, a.reviewer):
            with self.subTest(agent=agent.name):
                self.assertIs(agent.before_model_callback, self.gates.limit_model_calls)

    def test_the_review_still_needs_its_own_approval_before_a_pr(self):
        self.assertIn(self.review_tools.require_review_approval,
                      self.as_list(self.agent.reviewer.before_tool_callback))

    def test_every_agent_after_the_story_review_reads_the_build_scope(self):
        a = self.agent
        for agent in (a.architect, a.developer, a.tester, a.reviewer):
            with self.subTest(agent=agent.name):
                self.assertIn("{build_scope?}", agent.instruction)

    def test_coding_can_fix_a_test_file_it_created(self):
        names = [getattr(t, "__name__", getattr(t, "name", "")) for t in self.agent.developer.tools]
        self.assertIn("edit_new_test", names)


class AuditDecision(GateToolsTest):

    def test_gate_fields(self):
        audit = importlib.import_module("dev_team.audit")
        self.assertEqual(audit.GATE_TOOLS["submit_story"], "story")
        self.assertEqual(audit.GATE_TOOLS["submit_stories"], "story")
        self.assertEqual(audit.GATE_TOOLS["submit_architecture"], "architecture")
        self.assertEqual(audit.GATE_TOOLS["commit_and_open_pr"], "pr")
        decisions = [{"id": "S1", "decision": "approve", "comment": ""}]
        self.assertEqual(audit.decision_fields("story", {}, {"decisions": decisions}),
                         {"gate": "story", "stories": decisions})
        self.assertEqual(audit.decision_fields("story", {}, {"status": "approved"}),
                         {"gate": "story"})  # an old submit_story result
        self.assertEqual(audit.decision_fields("architecture", {"design_impact": True},
                                               {"files": ["docs/a.md"]}),
                         {"gate": "architecture", "design_impact": True, "files": ["docs/a.md"]})
        self.assertEqual(audit.decision_fields("pr", {}, None), {"gate": "pr"})

    def test_the_plugin_writes_the_decision(self):
        audit = importlib.import_module("dev_team.audit")
        log = mock.Mock()
        plugin = audit.AuditPlugin(log=log)
        ctx = FakeToolContext(confirmed=False, payload={"comment": "x"})
        ctx.agent_name, ctx.function_call_id = "architecture", "c1"
        asyncio.run(plugin.after_tool_callback(
            tool=SimpleNamespace(name="submit_architecture"), tool_args={"design_impact": False},
            tool_context=ctx, result={"status": "changes_requested", "files": []}))
        event, fields = log.write.call_args_list[-1].args[1], log.write.call_args_list[-1].kwargs
        self.assertEqual(event, "human_decision")
        self.assertEqual((fields["gate"], fields["design_impact"], fields["files"],
                          fields["confirmed"]), ("architecture", False, [], False))


if __name__ == "__main__":
    unittest.main()
