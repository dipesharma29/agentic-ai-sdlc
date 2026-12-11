"""The story gate's send-back, run through ADK's real LoopAgent with a scripted model.

What is proven here, with the dev team's own Code Analysis and Architecture agents
(cloned from agent.py: same prompts, callbacks and tools, only the model is a fake):
- a human who sends the story back with a comment gets another Code Analysis round, with
  the comment in its prompt; the turn resumed with the answer is not counted as a round;
- a send-back in the last story round has no round left: it is recorded as rejected with
  the comment kept, the agent is told the run stops, no gate opens again and no later
  agent runs;
- a story approved in round 2 lets the later agents run.

The decisions themselves are tested without ADK in test_gate_logic.py. This file needs
google-adk and skips cleanly without it (CI installs nothing); it runs in the Docker
image. No network and no Vertex AI: the model is a local fake, and the feedback store and
the story file are patched out.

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

STORY = {"user_story": "As a clerk, I want paging, so that lists load fast.",
         "acceptance_criteria": ["Given 120 rows, when I ask for 50, then I get 50"],
         "out_of_scope": "Other endpoints"}


@unittest.skipUnless(HAS_ADK, "google-adk is not installed (runs in the Docker image)")
class StorySendBackThroughTheLoop(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        if str(MVP) not in sys.path:
            sys.path.insert(0, str(MVP))
        cls.agent = importlib.import_module("dev_team.agent")
        cls.gates = importlib.import_module("dev_team.gates")
        cls.logic = importlib.import_module("dev_team.gate_logic")

        class ScriptedLlm(BaseLlm):
            """Proposes a story in a new turn and ends the turn once submit_story answers."""

            model: str = "scripted"
            role: str = ""
            instructions: list = []

            async def generate_content_async(self, llm_request, stream=False):
                self.instructions.append(str(llm_request.config.system_instruction or ""))
                yield LlmResponse(
                    content=types.Content(role="model", parts=[self._next(llm_request)]),
                    usage_metadata=types.GenerateContentResponseUsageMetadata(
                        prompt_token_count=1, candidates_token_count=1, total_token_count=2))

            def _next(self, llm_request):
                if self.role != "analyst":
                    return types.Part(text=f"{self.role} done")
                last = llm_request.contents[-1].parts[-1] if llm_request.contents else None
                response = last.function_response if last is not None else None
                if response is None or response.name != "submit_story":
                    return types.Part(function_call=types.FunctionCall(name="submit_story", args=STORY))
                return types.Part(text=f"STORY: {(response.response or {}).get('status')}")

        cls.ScriptedLlm = ScriptedLlm

    def setUp(self):
        self.recorded = []
        for patch in (
                mock.patch.object(self.gates, "_record", side_effect=self._record),
                mock.patch.object(self.gates, "_write_story_file",
                                  return_value={"status": "written", "path": "docs/stories/x.md"})):
            patch.start()
            self.addCleanup(patch.stop)
        self.models = {role: self.ScriptedLlm(role=role, instructions=[])
                       for role in ("analyst", "architect")}
        a = self.agent
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            loop = LoopAgent(name="define_story", max_iterations=a.MAX_STORY_ROUNDS,
                             sub_agents=[a.analyst.clone({"model": self.models["analyst"]})])
            root = SequentialAgent(name="dev_team", sub_agents=[
                loop, a.architect.clone({"model": self.models["architect"]})])
        app = App(name="story_test", root_agent=root,
                  resumability_config=ResumabilityConfig(is_resumable=True))
        self.runner = InMemoryRunner(app=app)

    def _record(self, stage, decision, comment, story, run_id):
        self.recorded.append((stage, decision, comment))
        return True

    async def _start(self) -> list:
        session = await self.runner.session_service.create_session(
            app_name="story_test", user_id="u", state={"plan": "GOAL: paging", "lessons": "none yet"})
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

    async def _answer(self, call_id: str, confirmed: bool, comment: str = "") -> list:
        part = types.Part(function_response=types.FunctionResponse(
            id=call_id, name="adk_request_confirmation",
            response={"confirmed": confirmed, "payload": {"comment": comment, "edited_story": ""}}))
        return await self._run(types.Content(role="user", parts=[part]))

    async def _state(self) -> dict:
        session = await self.runner.session_service.get_session(
            app_name="story_test", user_id="u", session_id=self.session_id)
        return session.state

    def _calls(self, role: str) -> int:
        return len(self.models[role].instructions)

    def test_a_send_back_in_the_last_story_round_stops_the_run(self):
        asyncio.run(self._a_send_back_in_the_last_story_round_stops_the_run())

    async def _a_send_back_in_the_last_story_round_stops_the_run(self):
        self.assertEqual(self.agent.MAX_STORY_ROUNDS, 2)
        gate1 = self._pending_gate(await self._start())
        self.assertIsNotNone(gate1, "round 1 should pause at the story gate")
        state = await self._state()
        self.assertEqual((state[self.logic.STORY_ROUND], state[self.logic.STORY_ASKED]), (1, True))

        events = await self._answer(gate1, False, "Cover limit=0 too")
        gate2 = self._pending_gate(events)
        self.assertIsNotNone(gate2, "round 2 should reach the story gate again")
        self.assertNotEqual(gate1, gate2)
        # The resumed turn was round 1 still; the revision is round 2.
        self.assertEqual((await self._state())[self.logic.STORY_ROUND], 2)
        self.assertEqual(self.recorded, [("story", "changes_requested", "Cover limit=0 too")])
        self.assertIn("Cover limit=0 too", self.models["analyst"].instructions[-1])

        events = await self._answer(gate2, False, "Still missing the empty page")
        self.assertIsNone(self._pending_gate(events), "no round after the last one")
        self.assertEqual(self.recorded[-1], ("story", "rejected", "Still missing the empty page"))
        told = [r.response for e in events for r in e.get_function_responses()
                if r.name == "submit_story"]
        self.assertEqual(told[-1]["status"], self.logic.REJECTED)
        self.assertEqual(told[-1]["comment"], "Still missing the empty page")
        self.assertIn("last story round", told[-1]["message"])
        self.assertEqual(self._calls("architect"), 0, "no later agent runs after a stop")
        state = await self._state()
        self.assertEqual(state[self.logic.STORY_VERDICT], self.logic.REJECTED)
        self.assertEqual(state[self.logic.STORY_ROUND], 2)
        self.assertFalse(state.get(self.logic.STORY_ASKED))

    def test_a_story_approved_in_round_two_lets_the_run_go_on(self):
        asyncio.run(self._a_story_approved_in_round_two_lets_the_run_go_on())

    async def _a_story_approved_in_round_two_lets_the_run_go_on(self):
        gate1 = self._pending_gate(await self._start())
        gate2 = self._pending_gate(await self._answer(gate1, False, "Cover limit=0 too"))
        events = await self._answer(gate2, True)
        self.assertIsNone(self._pending_gate(events))
        self.assertEqual([d[1] for d in self.recorded], ["changes_requested", "approved"])
        self.assertEqual(self._calls("architect"), 1)
        state = await self._state()
        self.assertEqual((state[self.logic.STORY_VERDICT], state[self.logic.STORY_ROUND]),
                         (self.logic.APPROVED, 2))


if __name__ == "__main__":
    unittest.main()
