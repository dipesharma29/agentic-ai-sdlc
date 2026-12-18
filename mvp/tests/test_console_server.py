"""Tests for the console's API (mvp/console/server.py) against a fake ADK and demo data.

They need fastapi and httpx (both ship in the image with google-adk) and skip cleanly
without them, as in CI. Run inside the container::

    python -m unittest discover -s mvp/tests -q
"""

import importlib.util
import json
import sys
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest import mock

MVP = Path(__file__).resolve().parents[1]
if str(MVP) not in sys.path:
    sys.path.insert(0, str(MVP))

HAVE_FASTAPI = all(importlib.util.find_spec(m) for m in ("fastapi", "httpx"))

if HAVE_FASTAPI:
    from console import demo_data, server
    from console.adk_client import AdkClient, AdkError
    from fastapi.testclient import TestClient


def confirmation_event(call_id: str, tool: str, args: dict) -> dict:
    return {"author": "code_analysis", "content": {"parts": [{"functionCall": {
        "id": call_id, "name": "adk_request_confirmation",
        "args": {"originalFunctionCall": {"name": tool, "args": args},
                 "toolConfirmation": {"hint": "Approve this.\n\nUSER STORY: As a vet"}}}}]}}


class FakeAdk:
    """The AdkClient calls the server makes, over in-memory sessions."""

    base = "http://fake-adk:8000"

    def __init__(self, up: bool = True):
        self.up = up
        self.users = ["console", "user"]
        self.sessions: dict[tuple[str, str], dict] = {}
        self.runs: list[tuple[str, str, list]] = []
        self.stream: list[dict] = [{"content": {"parts": [{"text": "working"}]}}]
        self.refuse: str | None = None  # /run_sse fails before ADK takes the message

    @property
    def user(self):
        return self.users[0]

    def _check(self):
        if not self.up:
            raise AdkError("ADK unreachable at http://fake-adk:8000: refused")

    def health(self):
        return self.up

    def list_sessions(self):
        self._check()
        return [(user, {"id": sid}) for (user, sid) in self.sessions]

    def find_session(self, session_id):
        self._check()
        for (user, sid), session in self.sessions.items():
            if sid == session_id:
                return user, session
        return None

    def create_session(self, session_id, user=None):
        self._check()
        self.sessions[(user or self.user, session_id)] = {"id": session_id, "events": []}
        return {"id": session_id}

    def run_sse(self, user, session_id, parts):
        self._check()
        self.runs.append((user, session_id, parts))
        if self.refuse:
            raise AdkError(self.refuse)
        session = self.sessions[(user, session_id)]
        session["events"].append({"author": "user", "content": {"parts": parts}})
        yield from self.stream


@unittest.skipUnless(HAVE_FASTAPI, "fastapi and httpx are not installed (they ship with google-adk)")
class Api(unittest.TestCase):

    def setUp(self) -> None:
        self.dir = Path(tempfile.mkdtemp(prefix="console-api-"))
        self.demo = demo_data.build(self.dir, now=datetime.now(UTC))
        self.adk = FakeAdk()
        # Runs are driven synchronously here, so each request finishes its "run".
        self.app = server.create_app(self.adk, audit_dir=self.demo["audit_dir"],
                                     feedback_db=self.demo["feedback_db"], spawn=lambda f: f())
        self.client = TestClient(self.app)

    def open_gate(self, run_id="s-demo0002", tool="submit_story", call_id="adk-9", user="user"):
        args = {"user_story": "As a vet", "acceptance_criteria": ["one"], "out_of_scope": "none"}
        if tool == "commit_and_open_pr":
            args = {"title": "Sort pets", "body": "Body"}
        self.adk.sessions[(user, run_id)] = {"id": run_id, "events": [
            {"author": "user", "content": {"parts": [{"text": "task"}]}},
            confirmation_event(call_id, tool, args)]}

    # ------------------------------------------------------------ reads

    def test_health_reports_adk_and_paths(self):
        body = self.client.get("/api/health").json()
        self.assertEqual(body["adk"], "up")
        self.assertEqual(body["audit_dir"], self.demo["audit_dir"])
        self.adk.up = False
        self.assertEqual(self.client.get("/api/health").json()["adk"], "down")

    def test_runs_list_newest_first_with_statuses(self):
        rows = self.client.get("/api/runs").json()
        self.assertEqual({r["id"]: r["status"] for r in rows}, {
            "s-demo0001": "pr_opened", "s-demo0002": "waiting_story",
            "s-demo0003": "waiting_pr", "s-demo0004": "failed", "s-demo0005": "waiting_pr",
            "s-demo0006": "waiting_design"})
        starts = [r["started_at"] for r in rows]
        self.assertEqual(starts, sorted(starts, reverse=True))
        for key in ("task", "tokens", "cost_usd", "pr_url", "current_agent", "tests", "gate", "duration_ms"):
            self.assertIn(key, rows[0])

    def test_runs_still_list_when_adk_is_down(self):
        self.adk.up = False
        rows = self.client.get("/api/runs").json()
        self.assertEqual(len(rows), 6)
        self.assertEqual(self.client.get("/api/runs/s-demo0002").json()["status"], "waiting_story")

    def test_adk_is_the_truth_about_a_gate_when_it_knows_the_session(self):
        self.open_gate("s-demo0002", call_id="adk-9")
        detail = self.client.get("/api/runs/s-demo0002").json()
        self.assertEqual(detail["gate"]["call_id"], "adk-9")
        self.assertEqual(detail["gate"]["story"]["text"], "USER STORY: As a vet")
        for key in ("stages", "timeline", "tests", "usage", "stories", "decisions", "changes"):
            self.assertIn(key, detail)

    def test_a_decision_can_be_switched_off_as_a_lesson_and_back(self):
        row = next(r for r in self.client.get("/api/feedback").json() if r["decision"] != "approved"
                   and (r["comment"] or "").strip())
        self.assertTrue(row["used_as_lesson"])
        off = self.client.patch(f"/api/feedback/{row['id']}", json={"lesson": False})
        self.assertEqual(off.status_code, 200)
        self.assertEqual((off.json()["lesson"], off.json()["used_as_lesson"]), (False, False))
        again = next(r for r in self.client.get("/api/feedback").json() if r["id"] == row["id"])
        self.assertFalse(again["used_as_lesson"])
        on = self.client.patch(f"/api/feedback/{row['id']}", json={"lesson": True})
        self.assertTrue(on.json()["used_as_lesson"])

    def test_switching_a_lesson_refuses_bad_input_and_unknown_ids(self):
        row = self.client.get("/api/feedback").json()[0]
        for body in ({}, {"lesson": "no"}, {"lesson": 1}):
            with self.subTest(body=body):
                self.assertEqual(self.client.patch(f"/api/feedback/{row['id']}", json=body).status_code, 422)
        self.assertEqual(self.client.patch("/api/feedback/no-such-id", json={"lesson": False}).status_code, 404)

    def test_run_detail_404(self):
        response = self.client.get("/api/runs/s-nothing")
        self.assertEqual(response.status_code, 404)
        self.assertIn("No run", response.json()["detail"])

    def test_stories_feedback_usage_prices(self):
        stories = self.client.get("/api/stories").json()
        self.assertGreaterEqual(len(stories), 5)
        self.assertIn("verdict", stories[0])
        feedback = self.client.get("/api/feedback").json()
        self.assertEqual(len(feedback), len(demo_data.decisions(datetime.now(UTC))))
        # Links go to the session the decision's invocation belongs to, never to run_id.
        by_run = {r["run_id"]: r for r in feedback}
        self.assertEqual(by_run["e-4f51"]["session_id"], "s-demo0003")
        self.assertEqual(self.client.get(f"/api/runs/{by_run['e-4f51']['session_id']}").status_code, 200)
        self.assertTrue(by_run["e-4f51"]["task"].startswith("The pets list"))
        self.assertIsNone(by_run["e-0a01"]["session_id"])
        self.assertTrue(all(r["stage"] == "pr" for r in self.client.get("/api/feedback?gate=pr").json()))
        self.assertEqual(self.client.get("/api/feedback?gate=nope").status_code, 422)
        self.assertIn("used_as_lesson", feedback[0])
        usage = self.client.get("/api/usage").json()
        self.assertEqual(usage["total"]["runs"], 6)
        self.assertEqual(self.client.get("/api/prices").json()["as_of"], "2026-12")

    def test_unknown_api_paths_are_json_404(self):
        response = self.client.get("/api/nope")
        self.assertEqual(response.status_code, 404)
        self.assertIn("detail", response.json())

    # ------------------------------------------------------------ starting runs

    def test_a_new_task_starts_a_run_in_the_background(self):
        response = self.client.post("/api/runs", json={"task": "  Fix the About link  "})
        self.assertEqual(response.status_code, 201)
        run_id = response.json()["id"]
        user, session_id, parts = self.adk.runs[-1]
        self.assertEqual((user, session_id, parts), ("console", run_id, [{"text": "Fix the About link"}]))
        detail = self.client.get(f"/api/runs/{run_id}").json()
        self.assertEqual(detail["task"], "Fix the About link")
        self.assertEqual(detail["status"], "finished")
        self.assertIn(run_id, [r["id"] for r in self.client.get("/api/runs").json()])

    def test_an_empty_task_is_refused(self):
        for body in ({"task": "  "}, {}, {"task": 3}):
            with self.subTest(body=body):
                self.assertEqual(self.client.post("/api/runs", json=body).status_code, 422)

    def test_starting_with_adk_down_is_a_clear_502(self):
        self.adk.up = False
        response = self.client.post("/api/runs", json={"task": "x"})
        self.assertEqual(response.status_code, 502)
        self.assertIn("ADK unreachable", response.json()["detail"])

    def test_a_stream_error_is_kept_for_the_ui(self):
        self.adk.stream = [{"error": "429 RESOURCE_EXHAUSTED"}]
        run_id = self.client.post("/api/runs", json={"task": "x"}).json()["id"]
        detail = self.client.get(f"/api/runs/{run_id}").json()
        self.assertEqual(detail["last_error"], "429 RESOURCE_EXHAUSTED")
        self.assertEqual(detail["status"], "failed")

    # ------------------------------------------------------------ gates

    def test_story_gate_answers_reach_adk(self):
        cases = [
            ({"action": "approve"}, True, {"comment": "", "edited_story": ""}),
            ({"action": "edit", "edited_story": "As a vet, edited"}, True,
             {"comment": "", "edited_story": "As a vet, edited"}),
            ({"action": "send_back", "comment": "Add the 409 case"}, False,
             {"comment": "Add the 409 case", "edited_story": ""}),
            ({"action": "reject", "comment": "dropped"}, False, {"comment": "", "edited_story": ""}),
        ]
        for n, (body, confirmed, payload) in enumerate(cases):
            with self.subTest(action=body["action"]):
                self.open_gate(call_id=f"adk-{n}")
                response = self.client.post("/api/runs/s-demo0002/gate", json=body)
                self.assertEqual(response.status_code, 202, response.text)
                user, session_id, parts = self.adk.runs[-1]
                self.assertEqual((user, session_id), ("user", "s-demo0002"))
                answer = parts[0]["functionResponse"]
                self.assertEqual(answer["id"], f"adk-{n}")
                self.assertEqual(answer["response"], {"confirmed": confirmed, "payload": payload})

    def test_pr_gate_answers_and_refusals(self):
        self.open_gate("s-demo0003", tool="commit_and_open_pr", call_id="pr-1")
        edit = self.client.post("/api/runs/s-demo0003/gate", json={"action": "edit", "edited_story": "x"})
        self.assertEqual(edit.status_code, 422)
        no_reason = self.client.post("/api/runs/s-demo0003/gate", json={"action": "send_back"})
        self.assertEqual(no_reason.status_code, 422)
        self.assertIn("comment", no_reason.json()["detail"])
        back = self.client.post("/api/runs/s-demo0003/gate",
                                json={"action": "send_back", "comment": "Cover the empty list"})
        self.assertEqual(back.status_code, 202)
        self.assertEqual(self.adk.runs[-1][2][0]["functionResponse"]["response"],
                         {"confirmed": False, "payload": {"comment": "Cover the empty list", "edited_story": ""}})

    def test_a_gate_is_never_answered_twice(self):
        self.open_gate(call_id="once")
        self.assertEqual(self.client.post("/api/runs/s-demo0002/gate", json={"action": "approve"}).status_code, 202)
        # The fake session still shows the same call unanswered: the console must not resend.
        self.open_gate(call_id="once")
        again = self.client.post("/api/runs/s-demo0002/gate", json={"action": "approve"})
        self.assertEqual(again.status_code, 409)
        self.assertEqual(len(self.adk.runs), 1)

    def test_an_answer_adk_never_received_can_be_sent_again(self):
        self.open_gate(call_id="retry")
        self.adk.refuse = "ADK answered 503 for /run_sse: restarting"
        first = self.client.post("/api/runs/s-demo0002/gate", json={"action": "approve"})
        self.assertEqual(first.status_code, 202)
        detail = self.client.get("/api/runs/s-demo0002").json()
        self.assertIn("503", detail["last_error"])
        self.assertEqual(detail["gate"]["call_id"], "retry", "the gate is still open in ADK")
        self.adk.refuse = None
        again = self.client.post("/api/runs/s-demo0002/gate", json={"action": "approve"})
        self.assertEqual(again.status_code, 202, again.text)
        self.assertEqual(len(self.adk.runs), 2)
        self.assertEqual(self.adk.runs[-1][2][0]["functionResponse"]["id"], "retry")

    def test_the_last_pr_review_round_cannot_be_sent_back(self):
        # s-demo0003 is in PR review round 1: the PR gate offers a send-back.
        self.open_gate("s-demo0003", tool="commit_and_open_pr", call_id="pr-1")
        gate = self.client.get("/api/runs/s-demo0003").json()["gate"]
        self.assertEqual((gate["round"], gate["max_rounds"], gate["can_send_back"]), (1, 3, True))
        trail = Path(self.demo["audit_dir"]) / "s-demo0003.jsonl"

        def append(seq, **record):
            with trail.open("a", encoding="utf-8") as f:
                f.write(json.dumps({"seq": seq, "ts": "2099-01-01T00:00:00+00:00",
                                    "session": "s-demo0003", **record}) + "\n")

        # More Coding turns are Code Review's rounds: they do not use up the human's.
        for seq in (900, 901):
            append(seq, event="agent_start", agent="coding")
        gate = self.client.get("/api/runs/s-demo0003").json()["gate"]
        self.assertEqual((gate["round"], gate["can_send_back"]), (1, True))
        # Two send-backs by the human: round 3 of 3, nothing left to send it back to.
        for seq in (902, 903):
            append(seq, event="human_decision", agent="code_review", gate="pr", confirmed=False,
                   payload={"comment": "More"})
        gate = self.client.get("/api/runs/s-demo0003").json()["gate"]
        self.assertEqual((gate["round"], gate["can_send_back"]), (3, False))
        back = self.client.post("/api/runs/s-demo0003/gate", json={"action": "send_back", "comment": "More"})
        self.assertEqual(back.status_code, 422)
        self.assertIn("No PR review round is left", back.json()["detail"])
        self.assertEqual(self.adk.runs, [])
        self.assertEqual(self.client.post("/api/runs/s-demo0003/gate", json={"action": "reject"}).status_code, 202)

    def test_the_last_story_round_cannot_be_sent_back(self):
        # s-demo0002 is in story round 1 (its resumed turn is not a new round).
        self.open_gate(call_id="st-1")
        gate = self.client.get("/api/runs/s-demo0002").json()["gate"]
        self.assertEqual((gate["kind"], gate["round"], gate["max_rounds"], gate["can_send_back"]),
                         ("story", 1, 3, True))
        # The paused turn resumes, the story is sent back, and a new turn asks again. The
        # second round can still be sent back; the third (3 of 3) cannot.
        trail = Path(self.demo["audit_dir"]) / "s-demo0002.jsonl"

        def send_back_and_ask_again(seq: int) -> None:
            with trail.open("a", encoding="utf-8") as f:
                for n, (event, extra) in enumerate((
                        ("agent_start", {}),
                        ("tool_result", {"tool": "submit_story", "status": "changes_requested"}),
                        ("agent_start", {}),
                        ("tool_result", {"tool": "submit_story", "status": "pending"}))):
                    f.write(json.dumps({"seq": seq + n, "ts": "2099-01-01T00:00:00+00:00",
                                        "event": event, "session": "s-demo0002",
                                        "agent": "code_analysis", **extra}) + "\n")

        send_back_and_ask_again(900)
        gate = self.client.get("/api/runs/s-demo0002").json()["gate"]
        self.assertEqual((gate["round"], gate["max_rounds"], gate["can_send_back"]), (2, 3, True))
        send_back_and_ask_again(910)
        gate = self.client.get("/api/runs/s-demo0002").json()["gate"]
        self.assertEqual((gate["round"], gate["can_send_back"]), (3, False))
        back = self.client.post("/api/runs/s-demo0002/gate", json={"action": "send_back", "comment": "More"})
        self.assertEqual(back.status_code, 422)
        self.assertIn("No story round is left", back.json()["detail"])
        self.assertEqual(self.adk.runs, [])
        edit = self.client.post("/api/runs/s-demo0002/gate",
                                json={"action": "edit", "edited_story": "As a vet, I want X"})
        self.assertEqual(edit.status_code, 202)

    def open_v2_gate(self, run_id, tool, oargs, payload, call_id):
        event = confirmation_event(call_id, tool, oargs)
        event["content"]["parts"][0]["functionCall"]["args"]["toolConfirmation"]["payload"] = payload
        self.adk.sessions[("console", run_id)] = {"id": run_id, "events": [
            {"author": "user", "content": {"parts": [{"text": "task"}]}}, event]}

    def test_stories_gate_decisions_reach_adk_through_answer(self):
        stories = [{"id": "S1", "title": "One", "user_story": "As a vet", "acceptance_criteria": ["a"],
                    "out_of_scope": "", "technical_notes": "", "locked": True},
                   {"id": "S2", "title": "Two", "user_story": "As a vet", "acceptance_criteria": ["b"],
                    "out_of_scope": "", "technical_notes": "x", "locked": False}]
        self.open_v2_gate("s-demo0005", "submit_stories", {"stories": stories[1:]},
                          {"feature_summary": "F", "stories": stories, "plain_language_warnings": []}, "v2-1")
        gate = self.client.get("/api/runs/s-demo0005").json()["gate"]
        self.assertEqual((gate["kind"], [s["id"] for s in gate["story"]["stories"]]), ("story", ["S1", "S2"]))
        wrong = self.client.post("/api/runs/s-demo0005/answer", json={"action": "send_back", "comment": "x"})
        self.assertEqual(wrong.status_code, 422)
        missing = self.client.post("/api/runs/s-demo0005/answer", json={"action": "decide", "decisions": []})
        self.assertEqual(missing.status_code, 422)
        self.assertIn("decisions", missing.json()["detail"])
        body = {"action": "decide", "comment": "", "decisions": [{"id": "S2", "decision": "drop"}]}
        ok = self.client.post("/api/runs/s-demo0005/answer", json=body)
        self.assertEqual(ok.status_code, 202, ok.text)
        self.assertEqual(self.adk.runs[-1][2][0]["functionResponse"]["response"], {"confirmed": True, "payload": {
            "decisions": [{"id": "S2", "decision": "drop", "comment": "", "edited": ""}], "comment": ""}})

    def test_architecture_gate_answers_reach_adk(self):
        payload = {"design_impact": True, "summary": "ADR 4", "files": ["docs/adr/0004.md"], "docs_diff": "+x"}
        self.open_v2_gate("s-demo0006", "submit_architecture", {"design_impact": True, "summary": "ADR 4"},
                          payload, "arch-1")
        run = self.client.get("/api/runs/s-demo0006").json()
        self.assertEqual((run["status"], run["gate"]["architecture"], run["gate"]["round"]),
                         ("waiting_design", {**payload, "diagram": None}, 1))
        listed = {r["id"]: r for r in self.client.get("/api/runs").json()}
        self.assertEqual(listed["s-demo0006"]["status"], "waiting_design")
        self.assertEqual(self.client.post("/api/runs/s-demo0006/answer", json={"action": "decide"}).status_code, 422)
        self.assertEqual(self.client.post("/api/runs/s-demo0006/answer", json={"action": "send_back"}).status_code,
                         422)
        back = self.client.post("/api/runs/s-demo0006/answer", json={"action": "send_back", "comment": "Diagram"})
        self.assertEqual(back.status_code, 202, back.text)
        self.assertEqual(self.adk.runs[-1][2][0]["functionResponse"]["response"],
                         {"confirmed": False, "payload": {"comment": "Diagram"}})

    def test_the_feedback_filter_takes_architecture(self):
        self.assertEqual(self.client.get("/api/feedback?gate=architecture").status_code, 200)
        self.assertEqual(self.client.get("/api/feedback?gate=nope").status_code, 422)

    def test_409_when_no_gate_or_the_gate_changed_or_the_run_is_going(self):
        self.adk.sessions[("console", "s-demo0001")] = {"id": "s-demo0001", "events": []}
        self.assertEqual(self.client.post("/api/runs/s-demo0001/gate", json={"action": "approve"}).status_code, 409)
        self.open_gate(call_id="new")
        changed = self.client.post("/api/runs/s-demo0002/gate", json={"action": "approve", "call_id": "old"})
        self.assertEqual(changed.status_code, 409)
        self.app.state.console.driving["s-demo0002"] = {"driving": True}
        going = self.client.post("/api/runs/s-demo0002/gate", json={"action": "approve"})
        self.assertEqual(going.status_code, 409)
        self.assertEqual(self.adk.runs, [])

    # ------------------------------------------------------------ one clone, one open run

    @property
    def console(self):
        return self.app.state.console

    def later(self, hours: float) -> None:
        """Move the console's clock forward."""
        moved = datetime.now(UTC) + timedelta(hours=hours)
        self.console.clock = lambda: moved

    def test_no_new_run_while_another_waits_at_a_gate(self):
        self.open_gate("s-demo0002")
        response = self.client.post("/api/runs", json={"task": "x"})
        self.assertEqual(response.status_code, 409, response.text)
        self.assertIn("s-demo0002", response.json()["detail"])
        self.assertIn("story review", response.json()["detail"])
        self.assertEqual(self.adk.runs, [], "nothing was sent to ADK")

    def test_no_new_run_while_another_is_running(self):
        self.console.driving["s-busy"] = {"driving": True}
        response = self.client.post("/api/runs", json={"task": "x"})
        self.assertEqual(response.status_code, 409)
        self.assertIn("s-busy", response.json()["detail"])

    def test_a_gate_known_only_from_a_trail_does_not_hold_the_clone(self):
        # The demo trails show gates, but ADK has no session for them: none can resume.
        self.assertEqual(self.client.post("/api/runs", json={"task": "x"}).status_code, 201)

    def test_an_answered_gate_frees_the_clone(self):
        self.open_gate("s-demo0002")
        self.assertEqual(self.client.post("/api/runs/s-demo0002/gate",
                                          json={"action": "reject"}).status_code, 202)
        self.adk.sessions[("user", "s-demo0002")]["events"].append(
            {"author": "user", "content": {"parts": [{"functionResponse": {
                "id": "adk-9", "name": "adk_request_confirmation", "response": {"confirmed": False}}}]}})
        self.assertEqual(self.client.post("/api/runs", json={"task": "x"}).status_code, 201)

    def test_an_old_gate_expires(self):
        self.open_gate("s-demo0002")
        self.later(hours=self.console.gate_ttl_hours + 1)
        detail = self.client.get("/api/runs/s-demo0002").json()
        self.assertEqual(detail["status"], "expired")
        self.assertIsNone(detail["gate"])
        listed = {r["id"]: r["status"] for r in self.client.get("/api/runs").json()}
        self.assertEqual(listed["s-demo0002"], "expired")
        response = self.client.post("/api/runs/s-demo0002/gate", json={"action": "approve"})
        self.assertEqual(response.status_code, 409)
        self.assertIn("expired", response.json()["detail"])
        self.assertEqual(self.adk.runs, [], "the expired gate was never answered")

    def test_an_expired_gate_does_not_hold_the_clone(self):
        self.open_gate("s-demo0002")
        self.later(hours=self.console.gate_ttl_hours + 1)
        self.assertEqual(self.client.post("/api/runs", json={"task": "x"}).status_code, 201)

    def test_a_recent_gate_is_not_expired(self):
        self.open_gate("s-demo0002")
        self.later(hours=self.console.gate_ttl_hours - 22)
        self.assertEqual(self.client.get("/api/runs/s-demo0002").json()["status"], "waiting_story")

    def test_the_gate_lifetime_comes_from_the_environment(self):
        self.assertEqual(server._ttl_hours(None), 24.0)
        self.assertEqual(server._ttl_hours("2.5"), 2.5)
        for bad in ("", "x", "0", "-3"):
            with self.subTest(value=bad):
                self.assertEqual(server._ttl_hours(bad), 24.0)

    def test_gate_errors_for_unknown_runs_bad_actions_and_adk_down(self):
        self.assertEqual(self.client.post("/api/runs/s-none/gate", json={"action": "approve"}).status_code, 404)
        self.assertEqual(self.client.post("/api/runs/s-demo0002/gate", json={"action": "merge"}).status_code, 422)
        self.adk.up = False
        down = self.client.post("/api/runs/s-demo0002/gate", json={"action": "approve"})
        self.assertEqual(down.status_code, 502)
        self.assertIn("ADK unreachable", down.json()["detail"])

    # ------------------------------------------------------------ frontend

    def test_frontend_files_and_spa_fallback(self):
        web = self.dir / "web"
        (web / "assets").mkdir(parents=True)
        (web / "index.html").write_text("<html>console</html>", encoding="utf-8")
        (web / "assets" / "app.js").write_text("console.log(1)", encoding="utf-8")
        (self.dir / "secret.txt").write_text("no", encoding="utf-8")
        server_env = {"CONSOLE_WEB_DIR": str(web)}
        with mock.patch.dict("os.environ", server_env):
            self.assertIn("console", self.client.get("/").text)
            self.assertEqual(self.client.get("/assets/app.js").text, "console.log(1)")
            self.assertIn("console", self.client.get("/runs/s-demo0001").text)
            self.assertEqual(self.client.get("/..%2Fsecret.txt").text, "<html>console</html>")

    def test_without_a_build_the_root_says_how_to_build(self):
        with mock.patch.dict("os.environ", {"CONSOLE_WEB_DIR": str(self.dir / "none")}), \
                mock.patch.object(server, "IMAGE_WEB_DIR", self.dir / "none2"), \
                mock.patch.object(server, "LOCAL_WEB_DIR", self.dir / "none3"):
            self.assertIn("npm run build", self.client.get("/").text)


@unittest.skipUnless(HAVE_FASTAPI, "fastapi and httpx are not installed (they ship with google-adk)")
class RealClientOffline(unittest.TestCase):
    """The real client against an address where nothing listens fails fast and clearly."""

    def test_unreachable_adk_raises_adk_error_and_reports_down(self):
        client = AdkClient("http://127.0.0.1:9", users=["console"], timeout=1)
        self.assertFalse(client.health())
        with self.assertRaises(AdkError) as caught:
            client.list_sessions(max_age=0)
        self.assertIn("ADK unreachable", str(caught.exception))
        with self.assertRaises(AdkError):
            list(client.run_sse("console", "s-1", [{"text": "x"}]))


if __name__ == "__main__":
    unittest.main()
