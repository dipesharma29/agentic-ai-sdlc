"""The PR gate's send-back, run through ADK's real LoopAgent with a scripted model.

What is proven here, with the dev team's own Coding, Testing and Code Review agents
(cloned from agent.py: same prompts, callbacks and tools, only the model is a fake):
- a human who rejects commit_and_open_pr with a comment gets another
  Coding -> Testing -> Code Review round in the same run, with the comment in all three
  prompts, and the decision is recorded as changes_requested;
- the resumed run does not replay the paused round and does not end the loop;
- in the turn the human answered, the reviewer cannot approve again;
- a rejection with no comment stops the run, as before;
- the human gets MAX_PR_SEND_BACKS send-backs, and Code Review's own requests for changes
  never use them up; Code Review gets MAX_REVIEW_ROUNDS rounds, then the run stops.

The decisions themselves are tested without ADK in test_gate_logic.py. This file needs
google-adk and skips cleanly without it (CI installs nothing); it runs in the Docker
image. No network and no Vertex AI: the model is a local fake, the feedback store and the
test run are patched out, and commit_and_open_pr is replaced by a recorder with the same
name and the same require_confirmation wiring, so nothing is committed or pushed.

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
    from google.adk.tools import FunctionTool
    from google.genai import types

COMMENT = "Keep the old /api/items endpoint working; add the new one beside it."


RUN_BRANCH = "agent/test-run"


@unittest.skipUnless(HAS_ADK, "google-adk is not installed (runs in the Docker image)")
class PrSendBackThroughTheLoop(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        if str(MVP) not in sys.path:
            sys.path.insert(0, str(MVP))
        cls.agent = importlib.import_module("dev_team.agent")
        cls.gates = importlib.import_module("dev_team.gates")
        cls.review_tools = importlib.import_module("dev_team.review_tools")
        cls.logic = importlib.import_module("dev_team.gate_logic")

        class ScriptedLlm(BaseLlm):
            """Answers like the agent would, decided from the last part of the request."""

            model: str = "scripted"
            role: str = ""
            instructions: list = []
            rejects: int = 0  # new review turns that request changes before approving

            async def generate_content_async(self, llm_request, stream=False):
                self.instructions.append(str(llm_request.config.system_instruction or ""))
                yield LlmResponse(
                    content=types.Content(role="model", parts=[self._next(llm_request)]),
                    usage_metadata=types.GenerateContentResponseUsageMetadata(
                        prompt_token_count=1, candidates_token_count=1, total_token_count=2))

            def _next(self, llm_request):
                if self.role != "reviewer":
                    return types.Part(text=f"{self.role} done")
                last = llm_request.contents[-1].parts[-1] if llm_request.contents else None
                response = last.function_response if last is not None else None

                def call(name, args):
                    return types.Part(function_call=types.FunctionCall(name=name, args=args))

                if response is None:  # a new review turn: request changes, or approve
                    if self.rejects > 0:
                        self.rejects -= 1
                        return call("request_changes", {"reasons": ["Name the helper."]})
                    return call("approve_changes", {"summary": "Looks right."})
                if response.name == "request_changes":
                    return types.Part(text="Changes requested.")
                result = response.response or {}
                if response.name == "approve_changes":
                    if result.get("status") == "approved":
                        return call("commit_and_open_pr", {"title": "Paging", "body": "Body"})
                    return types.Part(text="Approval refused: " + str(result.get("message")))
                if response.name == "commit_and_open_pr" and result.get("status") == "changes_requested":
                    # A careless model approves again at once; the hold must refuse it.
                    return call("approve_changes", {"summary": "Again."})
                return types.Part(text="Review over.")

        cls.ScriptedLlm = ScriptedLlm

    def setUp(self):
        self.recorded = []
        self.commits = []
        for patch in (
                mock.patch.object(self.gates, "_record", side_effect=self._record),
                mock.patch.object(self.review_tools.tools, "run_tests",
                                  return_value={"status": "passed"}),
                # The run's own branch, as the Orchestrator records it (gates.ensure_branch);
                # the clone itself is never touched.
                mock.patch.object(self.gates.tools, "_current_branch", return_value=RUN_BRANCH),
                mock.patch.object(self.gates.tools, "is_clean", return_value=True)):
            patch.start()
            self.addCleanup(patch.stop)
        self.models = {role: self.ScriptedLlm(role=role, instructions=[])
                       for role in ("developer", "tester", "reviewer")}

        def commit_and_open_pr(title: str, body: str) -> dict:
            """Records the call instead of committing."""
            self.commits.append(title)
            return {"status": "success", "committed_locally": True, "branch": "agent/x"}

        a = self.agent
        reviewer_tools = [t for t in a.reviewer.tools
                          if getattr(t, "name", "") != "commit_and_open_pr"]
        self.assertEqual(len(reviewer_tools), len(a.reviewer.tools) - 1)
        reviewer_tools.append(FunctionTool(commit_and_open_pr, require_confirmation=True))
        subs = [a.developer.clone({"model": self.models["developer"]}),
                a.tester.clone({"model": self.models["tester"]}),
                a.reviewer.clone({"model": self.models["reviewer"], "tools": reviewer_tools})]
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            loop = LoopAgent(name="build_and_verify", max_iterations=a.MAX_BUILD_ROUNDS,
                                  sub_agents=subs)
            root = SequentialAgent(name="dev_team", sub_agents=[loop])
        app = App(name="sendback_test", root_agent=root,
                       resumability_config=ResumabilityConfig(is_resumable=True))
        self.runner = InMemoryRunner(app=app)

    def _record(self, stage, decision, comment, story, run_id):
        self.recorded.append((stage, decision, comment))
        return True

    async def _start(self) -> list:
        state = {"plan": "GOAL: paging", "analysis": "ROOT CAUSES: none",
                 self.logic.STORY_VERDICT: self.logic.APPROVED, "approved_story": "As a clerk...",
                 self.logic.DESIGN_VERDICT: self.logic.APPROVED, self.logic.RUN_BRANCH: RUN_BRANCH}
        session = await self.runner.session_service.create_session(
            app_name="sendback_test", user_id="u", state=state)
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
            app_name="sendback_test", user_id="u", session_id=self.session_id)
        return session.state

    def _calls(self, role: str) -> int:
        return len(self.models[role].instructions)

    def test_send_back_with_a_comment_runs_another_round_with_the_comment(self):
        asyncio.run(self._send_back_with_a_comment_runs_another_round_with_the_comment())

    async def _send_back_with_a_comment_runs_another_round_with_the_comment(self):
        gate1 = self._pending_gate(await self._start())
        self.assertIsNotNone(gate1, "round 1 should pause at the PR gate")
        self.assertEqual((self._calls("developer"), self._calls("tester")), (1, 1))

        events = await self._answer(gate1, confirmed=False, comment=COMMENT)
        gate2 = self._pending_gate(events)
        self.assertIsNotNone(gate2, "round 2 should reach the PR gate again")
        self.assertNotEqual(gate1, gate2)
        # Exactly one more Coding and Testing turn: no replay of round 1, loop not ended.
        self.assertEqual((self._calls("developer"), self._calls("tester")), (2, 2))
        self.assertEqual(self.commits, [], "a send-back must not commit")
        self.assertEqual(self.recorded, [("pr", "changes_requested", COMMENT)])
        self.assertNotIn(COMMENT, self.models["developer"].instructions[0])
        for role in ("developer", "tester"):
            self.assertIn(COMMENT, self.models[role].instructions[-1], role)
        self.assertIn(COMMENT, self.models["reviewer"].instructions[-1])
        # The reviewer's attempt to re-approve in the answered turn was refused.
        refused = [r for e in events for r in e.get_function_responses()
                   if r.name == "approve_changes" and r.response.get("status") == "error"]
        self.assertEqual(len(refused), 1)
        self.assertIn("sent this pull request back", refused[0].response["message"])

        await self._answer(gate2, confirmed=True)
        self.assertEqual(self.commits, ["Paging"])
        self.assertEqual(self.recorded[-1], ("pr", "approved", ""))
        self.assertEqual(self._calls("developer"), 2, "an approved PR ends the loop")
        state = await self._state()
        self.assertEqual(state[self.logic.REVIEW_VERDICT], self.logic.APPROVED)
        self.assertEqual(state[self.logic.PR_FEEDBACK], COMMENT)
        self.assertFalse(state.get(self.logic.PR_SENT_BACK))

    def test_reject_without_a_comment_stops_the_run(self):
        asyncio.run(self._reject_without_a_comment_stops_the_run())

    async def _reject_without_a_comment_stops_the_run(self):
        gate1 = self._pending_gate(await self._start())
        events = await self._answer(gate1, confirmed=False)
        self.assertIsNone(self._pending_gate(events))
        self.assertEqual(self._calls("developer"), 1, "no new round after a plain rejection")
        self.assertEqual(self.commits, [])
        self.assertEqual(self.recorded, [("pr", "rejected", "")])
        state = await self._state()
        self.assertEqual(state[self.logic.REVIEW_VERDICT], self.logic.APPROVED)
        self.assertIsNone(state.get(self.logic.PR_FEEDBACK))

    def test_send_backs_stop_at_the_human_limit(self):
        asyncio.run(self._send_backs_stop_at_the_human_limit())

    async def _send_backs_stop_at_the_human_limit(self):
        self.assertEqual((self.agent.MAX_PR_SEND_BACKS, self.agent.MAX_BUILD_ROUNDS), (2, 5))
        gate = self._pending_gate(await self._start())
        events = []
        for answer_no in range(1, self.agent.MAX_PR_SEND_BACKS + 2):
            self.assertIsNotNone(gate, f"review {answer_no} should reach the PR gate")
            self.assertEqual((await self._state())[self.logic.BUILD_ROUND], answer_no)
            events = await self._answer(gate, False, f"{COMMENT} ({answer_no})")
            gate = self._pending_gate(events)
        self.assertIsNone(gate, "no round after the human's last send-back")
        self.assertEqual(self._calls("developer"), 3)
        self.assertEqual((await self._state())[self.logic.PR_SEND_BACKS], 2)
        # The third send-back has no round to go to: it is recorded, and told, as a stop.
        self.assertEqual([d[1] for d in self.recorded], ["changes_requested"] * 2 + ["rejected"])
        self.assertEqual(self.recorded[-1][2], f"{COMMENT} (3)")
        told = [r.response for e in events for r in e.get_function_responses()
                if r.name == "commit_and_open_pr"]
        self.assertEqual(told[-1]["status"], self.logic.REJECTED)
        self.assertIn("no send-back was left (2 of 2 used)", told[-1]["message"])
        self.assertEqual(self.commits, [])

    def test_code_review_rounds_never_use_up_the_humans_send_backs(self):
        asyncio.run(self._code_review_rounds_never_use_up_the_humans_send_backs())

    async def _code_review_rounds_never_use_up_the_humans_send_backs(self):
        self.models["reviewer"].rejects = 2  # Code Review sends the work back twice by itself
        gate = self._pending_gate(await self._start())
        self.assertIsNotNone(gate, "round 3 reaches the PR gate")
        state = await self._state()
        self.assertEqual((state[self.logic.BUILD_ROUND], state[self.logic.REVIEW_ROUNDS]), (3, 3))
        # The human's first review: both send-backs are still there.
        for n in (1, 2):
            events = await self._answer(gate, False, f"{COMMENT} ({n})")
            gate = self._pending_gate(events)
            self.assertIsNotNone(gate, f"send-back {n} gets its own round")
        state = await self._state()
        self.assertEqual((state[self.logic.BUILD_ROUND], state[self.logic.REVIEW_ROUNDS],
                          state[self.logic.PR_SEND_BACKS]), (5, 3, 2))
        self.assertEqual(self._calls("developer"), 5)
        await self._answer(gate, True)
        self.assertEqual(self.commits, ["Paging"])

    def test_code_review_alone_stops_after_its_rounds(self):
        asyncio.run(self._code_review_alone_stops_after_its_rounds())

    async def _code_review_alone_stops_after_its_rounds(self):
        self.models["reviewer"].rejects = 3  # never approves within its rounds
        events = await self._start()
        self.assertIsNone(self._pending_gate(events), "no PR gate without an approval")
        self.assertEqual(self._calls("developer"), self.agent.MAX_REVIEW_ROUNDS)
        state = await self._state()
        self.assertEqual(state["run_blocked"], self.logic.REVIEW_ROUNDS_USED)
        self.assertEqual(self.commits, [])


if __name__ == "__main__":
    unittest.main()
