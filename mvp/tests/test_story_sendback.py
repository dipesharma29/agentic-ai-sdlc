"""The story and design gates, run through ADK's real LoopAgents with a scripted model.

What is proven here, with the dev team's own Code Analysis, Architecture and Testing agents
(cloned from agent.py: same prompts, callbacks and tools, only the model is a fake):
- rounds are counted per gate opening: a story sent back and revised inside the same
  Code Analysis turn is a new round; two send-backs are allowed, and a send-back in the
  third (last) round has no round left (the story is dropped), so a send-back can never
  loop for ever;
- approved stories are locked, and the run goes on with the approved ones;
- the architecture review: a send-back is revised and approved, a send-back in the last
  round stops the run, and an Architecture turn that never submits blocks the run;
- no code agent runs without both approvals.

The decisions themselves are tested without ADK in test_gate_logic_v2.py. This file needs
google-adk and skips cleanly without it (CI installs nothing); it runs in the Docker
image. No network and no Vertex AI: the model is a local fake, and the feedback store,
the story file and the docs diff are patched out.

Run from the repository root::

    python -m unittest discover -s mvp/tests -q
"""

import asyncio
import importlib
import importlib.util
import sys
import unittest
import warnings
from pathlib import Path
from unittest import mock

MVP = Path(__file__).resolve().parents[1]
HAS_ADK = importlib.util.find_spec("google") is not None and \
    importlib.util.find_spec("google.adk") is not None

if HAS_ADK:
    from google.adk.agents import LoopAgent, SequentialAgent
    from google.adk.apps import App, ResumabilityConfig
    from google.adk.models import BaseLlm, LlmResponse
    from google.adk.runners import InMemoryRunner
    from google.genai import types


def story(sid, title):
    return {"id": sid, "title": title,
            "user_story": f"As a clerk, I want {title.lower()}, so that lists load fast.",
            "acceptance_criteria": ["Given many rows, when I open the list, then I see a page"],
            "out_of_scope": "Other lists", "technical_notes": "limit and offset on GET /items"}


STORIES = {"feature_summary": "Paging", "stories": [story("S1", "Paging"),
                                                     story("S2", "Empty page")]}
DESIGN = {"design_impact": False, "summary": "No design impact: one route gains paging."}


RUN_BRANCH = "agent/test-run"


@unittest.skipUnless(HAS_ADK, "google-adk is not installed (runs in the Docker image)")
class GatesThroughTheLoops(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        if str(MVP) not in sys.path:
            sys.path.insert(0, str(MVP))
        cls.agent = importlib.import_module("dev_team.agent")
        cls.gates = importlib.import_module("dev_team.gates")
        cls.logic = importlib.import_module("dev_team.gate_logic")

        class ScriptedLlm(BaseLlm):
            """Calls its gate tool in a new turn, calls it again after a send-back (inside the
            same turn), and ends the turn on any other answer."""

            model: str = "scripted"
            role: str = ""
            tool: str = ""
            args: dict = {}
            instructions: list = []
            final: str = ""

            async def generate_content_async(self, llm_request, stream=False):
                self.instructions.append(str(llm_request.config.system_instruction or ""))
                yield LlmResponse(
                    content=types.Content(role="model", parts=[self._next(llm_request)]),
                    usage_metadata=types.GenerateContentResponseUsageMetadata(
                        prompt_token_count=1, candidates_token_count=1, total_token_count=2))

            def _next(self, llm_request):
                if not self.tool:
                    return types.Part(text=f"{self.role} done")
                last = llm_request.contents[-1].parts[-1] if llm_request.contents else None
                response = last.function_response if last is not None else None
                status = (response.response or {}).get("status") if response else None
                if response is None or response.name != self.tool or status == "changes_requested":
                    return types.Part(function_call=types.FunctionCall(name=self.tool,
                                                                       args=self.args))
                return types.Part(text=self.final or f"{self.role}: {status}")

        cls.ScriptedLlm = ScriptedLlm

    def setUp(self):
        self.recorded = []
        docs = {"files": [], "docs_diff": "", "truncated": False}
        for patch in (
                mock.patch.object(self.gates, "_record", side_effect=self._record),
                mock.patch.object(self.gates, "_write_story_file",
                                  return_value={"status": "written", "path": "docs/stories/x.md"}),
                mock.patch.object(self.gates.tools, "docs_changes", return_value=docs),
                # The run's own branch, as the Orchestrator records it (gates.ensure_branch);
                # the clone itself is never touched.
                mock.patch.object(self.gates.tools, "_current_branch", return_value=RUN_BRANCH),
                mock.patch.object(self.gates.tools, "is_clean", return_value=True)):
            patch.start()
            self.addCleanup(patch.stop)

    def build(self, architect_submits: bool = True, analysis: str = ""):
        self.models = {
            "analyst": self.ScriptedLlm(role="analyst", tool="submit_stories", args=STORIES,
                                        instructions=[], final=analysis),
            "architect": self.ScriptedLlm(role="architect", instructions=[],
                                          tool="submit_architecture" if architect_submits else "",
                                          args=DESIGN),
            "tester": self.ScriptedLlm(role="tester", instructions=[])}
        a = self.agent
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            story_loop = LoopAgent(name="define_story", max_iterations=a.MAX_STORY_ROUNDS,
                                   sub_agents=[a.analyst.clone({"model": self.models["analyst"]})])
            design_loop = LoopAgent(name="define_design", max_iterations=a.MAX_DESIGN_ROUNDS,
                                    sub_agents=[a.architect.clone(
                                        {"model": self.models["architect"]})])
            root = SequentialAgent(name="dev_team", sub_agents=[
                story_loop, design_loop, a.tester.clone({"model": self.models["tester"]})])
        app = App(name="gates_test", root_agent=root,
                  resumability_config=ResumabilityConfig(is_resumable=True))
        self.runner = InMemoryRunner(app=app)

    def _record(self, stage, decision, comment, story, run_id):
        self.recorded.append((stage, decision, comment))
        return True

    async def _start(self) -> list:
        session = await self.runner.session_service.create_session(
            app_name="gates_test", user_id="u",
            state={"plan": "GOAL: paging", "lessons": "none yet",
                   self.logic.RUN_BRANCH: RUN_BRANCH})
        self.session_id = session.id
        return await self._run(types.Content(role="user", parts=[types.Part(text="Go")]))

    async def _run(self, message) -> list:
        return [e async for e in self.runner.run_async(
            user_id="u", session_id=self.session_id, new_message=message)]

    @staticmethod
    def _pending_gate(events) -> str | None:
        calls = [fc for e in events for fc in e.get_function_calls()
                 if fc.name == "adk_request_confirmation"]
        return calls[-1].id if calls else None

    async def _answer(self, call_id: str, confirmed: bool, payload: dict) -> list:
        part = types.Part(function_response=types.FunctionResponse(
            id=call_id, name="adk_request_confirmation",
            response={"confirmed": confirmed, "payload": payload}))
        return await self._run(types.Content(role="user", parts=[part]))

    async def _state(self) -> dict:
        session = await self.runner.session_service.get_session(
            app_name="gates_test", user_id="u", session_id=self.session_id)
        return session.state

    def _calls(self, role: str) -> int:
        return len(self.models[role].instructions)

    @staticmethod
    def _told(events, tool: str) -> list:
        return [r.response for e in events for r in e.get_function_responses() if r.name == tool]

    async def _stories_approved(self) -> str:
        """Approve all stories at once; returns the design gate's call id."""
        gate = self._pending_gate(await self._start())
        return self._pending_gate(await self._answer(gate, True, {"decisions": [], "comment": ""}))

    def test_a_story_send_back_revised_in_the_same_turn_is_capped(self):
        self.build()
        asyncio.run(self._story_send_back_capped())

    async def _story_send_back_capped(self):
        L = self.logic
        self.assertEqual(L.MAX_STORY_ROUNDS, 3)
        back = {"decisions": [{"id": "S2", "decision": "send_back", "comment": "Say how many"}],
                "comment": ""}
        gate1 = self._pending_gate(await self._start())
        self.assertEqual((await self._state())[L.STORY_ROUND], 1)

        # Two send-backs are allowed. Each is revised inside the same turn, and each
        # revision is a new round.
        gate = gate1
        for round_no in (2, 3):
            events = await self._answer(gate, True, back)
            revised = self._pending_gate(events)
            self.assertIsNotNone(revised, f"the revision reaches the story gate again ({round_no})")
            self.assertNotEqual(gate, revised)
            gate = revised
            state = await self._state()
            self.assertEqual(state[L.STORY_ROUND], round_no)
            self.assertEqual(state[L.STORY_IDS_LOCKED], ["S1"])
        self.assertEqual(self.recorded, [("story", "approved", ""),
                                         ("story", "changes_requested", "Say how many"),
                                         ("story", "changes_requested", "Say how many")])

        # A third send-back, in the last round, has no round left: S2 is dropped.
        events = await self._answer(gate, True, back)
        told = self._told(events, "submit_stories")[-1]
        self.assertEqual((told["status"], told["dropped"], told["approved"]),
                         (L.APPROVED, ["S2"], ["S1"]))
        self.assertEqual(self.recorded[-1], ("story", "rejected", "Say how many"))
        self.assertEqual(len(self.recorded), 4, "the locked S1 is not recorded again")
        state = await self._state()
        self.assertEqual((state[L.STORY_VERDICT], state[L.STORY_ROUND]),
                         (L.APPROVED, L.MAX_STORY_ROUNDS))
        self.assertNotIn("S2:", state["approved_story"])
        # The run went on to the architecture review.
        self.assertEqual(self._calls("architect"), 1)
        self.assertIsNotNone(self._pending_gate(events))
        self.assertEqual(self._calls("tester"), 0)

    def test_a_design_sent_back_and_approved_lets_the_code_agents_run(self):
        self.build()
        asyncio.run(self._design_sent_back_then_approved())

    async def _design_sent_back_then_approved(self):
        L = self.logic
        gate1 = await self._stories_approved()
        self.assertIsNotNone(gate1, "the design gate opens")
        self.assertEqual((await self._state())[L.DESIGN_ROUND], 1)
        gate2 = self._pending_gate(await self._answer(gate1, False, {"comment": "Write an ADR"}))
        self.assertIsNotNone(gate2)
        self.assertEqual((await self._state())[L.DESIGN_ROUND], 2)
        self.assertEqual(self._calls("tester"), 0)
        events = await self._answer(gate2, True, {"comment": ""})
        self.assertIsNone(self._pending_gate(events))
        state = await self._state()
        self.assertEqual((state[L.DESIGN_VERDICT], state[L.APPROVED_DESIGN]),
                         (L.APPROVED, DESIGN["summary"]))
        self.assertEqual(self._calls("tester"), 1)
        self.assertEqual([r[:2] for r in self.recorded if r[0] == "architecture"],
                         [("architecture", "changes_requested"), ("architecture", "approved")])

    def test_a_design_send_back_in_the_last_round_stops_the_run(self):
        self.build()
        asyncio.run(self._design_last_round())

    async def _design_last_round(self):
        L = self.logic
        gate = await self._stories_approved()
        gate = self._pending_gate(await self._answer(gate, False, {"comment": "Write an ADR"}))
        events = await self._answer(gate, False, {"comment": "Still none"})
        self.assertIsNone(self._pending_gate(events), "no round after the last one")
        told = self._told(events, "submit_architecture")[-1]
        self.assertEqual((told["status"], told["comment"]), (L.REJECTED, "Still none"))
        self.assertEqual(self._calls("tester"), 0, "no code agent after a stop")
        self.assertEqual((await self._state())[L.DESIGN_VERDICT], L.REJECTED)

    def test_an_architect_that_never_submits_blocks_the_run(self):
        self.build(architect_submits=False)
        asyncio.run(self._architect_never_submits())

    async def _architect_never_submits(self):
        L = self.logic
        self.assertIsNone(await self._stories_approved())
        state = await self._state()
        self.assertEqual(state["run_blocked"], L.DESIGN_NOT_SUBMITTED)
        self.assertEqual(self._calls("architect"), 1, "the loop ends at once")
        self.assertEqual(self._calls("tester"), 0)

    def test_a_dropped_story_is_out_of_what_the_builders_read(self):
        self.build(analysis="PROPOSED CHANGES:\n"
                            "app/items.py: page the list (S1)\n"
                            "app/items.py: message for an empty page (S2)\n"
                            "STORIES: approved S1")
        asyncio.run(self._dropped_story_out_of_scope())

    async def _dropped_story_out_of_scope(self):
        L = self.logic
        gate = self._pending_gate(await self._start())
        events = await self._answer(gate, True, {"decisions": [{"id": "S2", "decision": "drop"}],
                                                 "comment": ""})
        design_gate = self._pending_gate(events)
        self.assertIsNotNone(design_gate, "the run goes on to the architecture review")
        state = await self._state()
        # The analysis the builders read lost the line about the dropped story only.
        self.assertIn("page the list (S1)", state["analysis"])
        self.assertNotIn("empty page", state["analysis"])
        self.assertIn("BUILD ONLY: S1.", state[L.BUILD_SCOPE])
        self.assertIn("- S2: Empty page", state[L.BUILD_SCOPE])
        # The Architecture agent was given the scope, and not the dropped story's line.
        told = self.models["architect"].instructions[-1]
        self.assertIn("NOT TO BUILD", told)
        self.assertIn("- S2: Empty page", told)
        self.assertNotIn("message for an empty page", told)
        # So was the Testing agent, once the design was approved.
        await self._answer(design_gate, True, {"comment": ""})
        self.assertEqual(self._calls("tester"), 1)
        self.assertIn("- S2: Empty page", self.models["tester"].instructions[-1])

    def test_rejecting_the_whole_set_stops_the_run(self):
        self.build()
        asyncio.run(self._reject_all())

    async def _reject_all(self):
        gate = self._pending_gate(await self._start())
        events = await self._answer(gate, False, {"decisions": [], "comment": ""})
        self.assertIsNone(self._pending_gate(events))
        self.assertEqual(self.recorded, [("story", "rejected", "")])
        self.assertEqual((self._calls("architect"), self._calls("tester")), (0, 0))


if __name__ == "__main__":
    unittest.main()
