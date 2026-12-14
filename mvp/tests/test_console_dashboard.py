"""Tests for what the dashboard reads from a run (mvp/console/runs.py: graph_state, the
usage series, messages, max_seq and replay up to a seq) and its API (?upto=, the ADK
fallback for messages).

The runs tests are standard library only and run in CI. The API tests need fastapi and
httpx and skip cleanly without them. Run from the repository root::

    python -m unittest discover -s mvp/tests -q
"""

import importlib.util
import sys
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

MVP = Path(__file__).resolve().parents[1]
if str(MVP) not in sys.path:
    sys.path.insert(0, str(MVP))

from console import demo_data, runs  # noqa: E402  after the path is set

PRICES = runs.load_prices()
LITE = "gemini-3.5-flash-lite"


def _have(module: str) -> bool:
    try:
        return importlib.util.find_spec(module) is not None
    except ModuleNotFoundError:
        return False


HAVE_FASTAPI = all(_have(m) for m in ("fastapi", "httpx"))


def rec(seq, event, **fields):
    return {"seq": seq, "ts": f"2026-12-08T10:{seq // 60:02d}:{seq % 60:02d}+00:00", "event": event, **fields}


def model(seq, agent, prompt, output, text=None):
    extra = {"text": text} if text is not None else {}
    return rec(seq, "model_call", agent=agent, model=LITE, prompt_tokens=prompt, output_tokens=output,
               total_tokens=prompt + output, **extra)


def running_trail() -> list[dict]:
    """Orchestrator done; Code Analysis under way with a read_file call still out."""
    return [
        rec(1, "run_start", task="Add paging"),
        rec(2, "agent_start", agent="dev_team"),
        rec(3, "agent_start", agent="orchestrator"),
        model(4, "orchestrator", 1000, 100, text="Plan: page the list."),
        rec(5, "tool_call", agent="orchestrator", tool="create_branch", args={"name": "agent/x"}),
        rec(6, "tool_result", agent="orchestrator", tool="create_branch", status="success",
            result={"status": "success", "branch": "agent/x"}),
        rec(7, "agent_end", agent="orchestrator", duration_ms=5000),
        rec(8, "agent_start", agent="define_story"),
        rec(9, "agent_start", agent="code_analysis"),
        model(10, "code_analysis", 2000, 200),
        rec(11, "tool_call", agent="code_analysis", tool="read_file", args={"path": "a.py" + "x" * 900}),
        rec(12, "tool_result", agent="code_analysis", tool="read_file", status="success",
            result={"status": "success"}),
        rec(13, "tool_call", agent="code_analysis", tool="read_file", args={"path": "b.py"}),
    ]


class GraphState(unittest.TestCase):

    def test_active_agent_and_tool_while_running(self):
        records = running_trail()
        state = runs.graph_state(records, runs.status(records), None, PRICES)
        self.assertEqual(state["active_agent"], "code_analysis")
        self.assertEqual(state["active_tool"], "code_analysis/read_file")
        self.assertTrue(state["tools"]["code_analysis/read_file"]["active"])
        self.assertFalse(state["tools"]["orchestrator/create_branch"]["active"])
        agents = {k: v["state"] for k, v in state["agents"].items()}
        self.assertEqual(agents, {"orchestrator": "done", "code_analysis": "active", "architecture": "pending",
                                  "coding": "pending", "testing": "pending", "code_review": "pending"})
        orch = state["agents"]["orchestrator"]
        self.assertEqual((orch["calls"], orch["tokens"], orch["duration_ms"], orch["rounds"]),
                         (1, {"prompt": 1000, "output": 100}, 5000, 1))
        self.assertGreater(orch["cost_usd"], 0)

    def test_tool_rows_keep_the_last_call_short(self):
        records = running_trail()
        tools = runs.graph_state(records, "running", None, PRICES)["tools"]
        read = tools["code_analysis/read_file"]
        self.assertEqual((read["calls"], read["last_status"], read["last_ts"]), (2, "running", records[-1]["ts"]))
        self.assertEqual(read["last_args"], '{"path": "b.py"}')
        first = runs.graph_state(records[:12], "running", None, PRICES)["tools"]["code_analysis/read_file"]
        self.assertLessEqual(len(first["last_args"]), 600)
        self.assertTrue(first["last_args"].endswith("…"))
        self.assertEqual(first["last_status"], "success")
        self.assertIsNone(runs.graph_state(records[:12], "running", None, PRICES)["active_tool"])

    def test_nothing_is_active_once_the_run_is_not_running(self):
        records = [*running_trail(), rec(14, "run_error", error="boom")]
        state = runs.graph_state(records, runs.status(records), None, PRICES)
        self.assertEqual(runs.status(records), "failed")
        self.assertIsNone(state["active_agent"])
        self.assertIsNone(state["active_tool"])

    def test_a_crash_in_an_earlier_run_leaves_nothing_active(self):
        # A run that died with an agent and a tool open, then a new run resumed the session.
        records = [*running_trail(), rec(14, "run_start", task=""), rec(15, "agent_start", agent="dev_team")]
        state = runs.graph_state(records, "running", None, PRICES)
        self.assertIsNone(state["active_agent"])
        self.assertIsNone(state["active_tool"])

    def test_the_agent_at_a_gate_is_waiting_and_a_failed_agent_is_failed(self):
        trails = _demo_trails()
        story = trails["s-demo0002"]
        state = runs.graph_state(story, "waiting_story", runs.gate_from_trail(story), PRICES)
        self.assertEqual(state["agents"]["code_analysis"]["state"], "waiting")
        self.assertEqual(state["loops"]["define_story"], {"round": 1, "max_rounds": runs.MAX_STORY_ROUNDS})
        pr = trails["s-demo0003"]
        self.assertEqual(runs.graph_state(pr, "waiting_pr", None, PRICES)["agents"]["code_review"]["state"],
                         "waiting")
        failed = trails["s-demo0004"]
        state = runs.graph_state(failed, runs.status(failed), None, PRICES)
        self.assertEqual(state["agents"]["coding"]["state"], "failed")
        self.assertEqual(state["agents"]["testing"]["state"], "pending")
        done = trails["s-demo0001"]
        state = runs.graph_state(done, runs.status(done), None, PRICES)
        self.assertEqual({s["state"] for s in state["agents"].values()}, {"done"})
        self.assertEqual(state["agents"]["coding"]["rounds"], 2)
        self.assertEqual(state["loops"]["build_and_verify"]["round"], 2)

    def test_agent_rounds_agree_with_the_loop_and_turns_count_every_start(self):
        done = _demo_trails()["s-demo0001"]
        state = runs.graph_state(done, runs.status(done), None, PRICES)
        loops, agents = state["loops"], state["agents"]
        # Code Review resumed after the PR gate: three turns, still build round 2.
        self.assertEqual((agents["code_review"]["rounds"], agents["code_review"]["turns"]),
                         (loops["build_and_verify"]["round"], 3))
        self.assertEqual(agents["code_analysis"]["rounds"], loops["define_story"]["round"])
        self.assertEqual(agents["code_analysis"]["turns"], 2)
        self.assertEqual(agents["orchestrator"]["rounds"], agents["orchestrator"]["turns"])
        story = _demo_trails()["s-demo0002"]
        state = runs.graph_state(story, "waiting_story", runs.gate_from_trail(story), PRICES)
        self.assertEqual(state["agents"]["code_analysis"]["rounds"], state["loops"]["define_story"]["round"])
        self.assertEqual(state["agents"]["code_analysis"]["turns"], 2)

    def test_the_story_gate_says_which_version_waits(self):
        story = _demo_trails()["s-demo0002"]
        gate = runs.with_rounds(runs.gate_from_trail(story), story)
        self.assertEqual((gate["version"], gate["round"], gate["max_rounds"]), (2, 1, runs.MAX_STORY_ROUNDS))
        self.assertNotIn("version", runs.with_rounds({"kind": "pr", "call_id": "p"}, story))


class SeriesAndMessages(unittest.TestCase):

    def test_the_series_is_cumulative_one_point_per_model_call(self):
        records = [*running_trail(), model(14, "code_analysis", 500, 50)]
        u = runs.usage(records, PRICES)
        series = u["series"]
        self.assertEqual([p["seq"] for p in series], [4, 10, 14])
        self.assertEqual([(p["prompt"], p["output"]) for p in series], [(1000, 100), (3000, 300), (3500, 350)])
        self.assertEqual([p["agent"] for p in series], ["orchestrator", "code_analysis", "code_analysis"])
        costs = [p["cost_usd"] for p in series]
        self.assertEqual(costs, sorted(costs))
        self.assertAlmostEqual(costs[-1], u["total"]["cost_usd"], places=6)

    def test_messages_are_the_replies_with_text_in_order(self):
        records = [*running_trail(), model(14, "code_analysis", 1, 1, text="Second."),
                   model(15, "code_analysis", 1, 1, text="   ")]
        self.assertEqual(runs.messages(records), [
            {"seq": 4, "ts": records[3]["ts"], "agent": "orchestrator", "text": "Plan: page the list."},
            {"seq": 14, "ts": records[-2]["ts"], "agent": "code_analysis", "text": "Second."}])
        self.assertTrue(runs.has_message_text(records))
        self.assertFalse(runs.has_message_text([model(1, "coding", 1, 1)]))

    def test_a_new_trail_is_known_before_its_first_reply_with_text(self):
        marked = [rec(1, "run_start", task="Add paging", trail_format=runs.audit_log.TRAIL_FORMAT),
                  model(2, "orchestrator", 1, 1)]
        self.assertTrue(runs.has_message_text(marked))
        self.assertTrue(runs.has_message_text(marked[:1]))
        self.assertFalse(runs.has_message_text([rec(1, "run_start", task="x"), model(2, "orchestrator", 1, 1)]))
        self.assertFalse(runs.has_message_text([rec(1, "run_start", task="x", trail_format=True)]))
        self.assertEqual(demo_data.TRAIL_FORMAT, runs.audit_log.TRAIL_FORMAT)

    def test_adk_messages_are_masked_like_the_trail(self):
        token = "ghp_" + "B" * 36
        session = {"events": [{"author": "coding", "timestamp": 1765188000.0, "content": {"parts": [
            {"text": f"Pushed with {token}."}]}}, {"author": "coding", "timestamp": 1765188001.0,
                                                    "content": {"parts": [{"text": "y" * 5000}]}}]}
        first, long = runs.session_messages(session)
        self.assertEqual(first["text"], "Pushed with ***.")
        self.assertEqual(len(long["text"]), runs.audit_log.MAX_REPLY)
        self.assertTrue(long["text"].endswith("…"))

    def test_messages_until_keeps_those_sent_by_then(self):
        found = [{"seq": None, "ts": "2026-12-08T10:00:01.000+00:00", "agent": "a", "text": "1"},
                 {"seq": None, "ts": "2026-12-08T10:00:05.000+00:00", "agent": "a", "text": "2"},
                 {"seq": None, "ts": None, "agent": "a", "text": "?"}]
        self.assertEqual([m["text"] for m in runs.messages_until(found, "2026-12-08T10:00:03+00:00")], ["1"])
        self.assertEqual(len(runs.messages_until(found, None)), 3)

    def test_messages_from_an_adk_session_skip_the_user_and_thoughts(self):
        session = {"events": [
            {"author": "user", "content": {"parts": [{"text": "task"}]}},
            {"author": "orchestrator", "timestamp": 1765188000.0, "content": {"parts": [
                {"text": "thinking", "thought": True}, {"text": "Plan."}, {"functionCall": {"name": "x"}}]}},
            {"author": "coding", "content": {"parts": [{"functionCall": {"name": "edit_file"}}]}},
        ]}
        self.assertEqual(runs.session_messages(session), [
            {"seq": None, "ts": "2025-12-08T10:00:00.000+00:00", "agent": "orchestrator", "text": "Plan."}])

    def test_detail_carries_the_dashboard_fields(self):
        records = running_trail()
        out = runs.detail("s-1", records, PRICES)
        self.assertEqual(out["max_seq"], 13)
        self.assertEqual(out["messages_source"], "trail")
        self.assertEqual(out["graph_state"]["active_agent"], "code_analysis")
        self.assertEqual(len(out["usage"]["series"]), 2)
        self.assertEqual(runs.max_seq([]), 0)


class Replay(unittest.TestCase):

    def test_upto_truncates_status_stages_and_tokens(self):
        records = _demo_trails()["s-demo0001"]
        full = runs.detail("s-demo0001", records, PRICES)
        self.assertEqual(full["status"], "pr_opened")
        # Midway through the first run: Code Analysis has started, the story is not yet asked.
        seq = next(r["seq"] for r in records if r["event"] == "agent_start" and r.get("agent") == "code_analysis")
        part = runs.upto(records, seq + 1)
        self.assertEqual(part[-1]["seq"], seq + 1)
        mid = runs.detail("s-demo0001", part, PRICES, {"now": part[-1]["ts"]})
        self.assertEqual(mid["status"], "running")
        stages = {s["key"]: s["state"] for s in mid["stages"]}
        self.assertEqual((stages["orchestrator"], stages["code_analysis"], stages["coding"]),
                         ("done", "active", "pending"))
        spent = [runs.tokens_of(r) for r in part if r["event"] == "model_call"]
        self.assertEqual(mid["tokens"], {"prompt": sum(p for p, _ in spent), "output": sum(o for _, o in spent)})
        self.assertLess(mid["tokens"]["prompt"], full["tokens"]["prompt"])
        self.assertIsNone(mid["pr_url"])
        self.assertEqual(mid["stories"], [])
        self.assertEqual(mid["max_seq"], seq + 1)
        self.assertEqual(mid["graph_state"]["active_agent"], "code_analysis")
        # The clock of a replayed running run stops at its last record.
        self.assertEqual(mid["duration_ms"], runs._ms_between(part[0]["ts"], part[-1]["ts"]))


_TRAILS: dict = {}


def _demo_trails() -> dict[str, list[dict]]:
    if not _TRAILS:
        out = demo_data.build(Path(tempfile.mkdtemp(prefix="console-dash-")),
                              now=datetime(2026, 12, 11, 12, 0, tzinfo=UTC))
        _TRAILS.update({k: runs.load_trail(v) for k, v in runs.trails(out["audit_dir"]).items()})
    return _TRAILS


class TrailGate(unittest.TestCase):

    def test_a_resumed_run_after_a_gate_is_no_longer_waiting(self):
        story = _demo_trails()["s-demo0002"]
        resume = next(i for i, r in enumerate(story) if r["event"] == "run_start" and r["seq"] > 1)
        self.assertEqual(runs.trail_gate(story[:resume]), "story")
        for end in range(resume + 1, resume + 4):  # run_start, then dev_team, define_story...
            part = story[:end]
            self.assertIsNone(runs.trail_gate(part), part[-1])
            self.assertEqual(runs.status(part, runs.gate_from_trail(part)), "running")
        self.assertEqual(runs.trail_gate(story), "story")  # version 2 waits


class DemoMessages(unittest.TestCase):

    def test_demo_trails_carry_text_except_the_one_for_the_fallback(self):
        trails = _demo_trails()
        for run_id in ("s-demo0001", "s-demo0002", "s-demo0003"):
            self.assertTrue(runs.messages(trails[run_id]), run_id)
        self.assertFalse(runs.has_message_text(trails["s-demo0004"]))


if HAVE_FASTAPI:
    from console import server
    from fastapi.testclient import TestClient


class StubAdk:
    """Just enough of AdkClient: one known session, or ADK down."""

    base = "http://fake-adk:8000"
    users = ["console"]
    user = "console"

    def __init__(self, sessions=None, up=True):
        self.sessions, self.up, self.asked = sessions or {}, up, 0

    def _check(self):
        if not self.up:
            from console.adk_client import AdkError  # noqa: PLC0415
            raise AdkError("down")

    def health(self):
        return self.up

    def list_sessions(self):
        self._check()
        return [("console", {"id": sid}) for sid in self.sessions]

    def find_session(self, session_id):
        self.asked += 1
        self._check()
        return ("console", self.sessions[session_id]) if session_id in self.sessions else None


@unittest.skipUnless(HAVE_FASTAPI, "fastapi and httpx are not installed (they ship with google-adk)")
class Api(unittest.TestCase):

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="console-dash-api-"))
        self.demo = demo_data.build(self.dir, now=datetime.now(UTC))
        self.adk = StubAdk({"s-demo0004": {"id": "s-demo0004", "events": [
            {"author": "orchestrator", "content": {"parts": [{"text": "Plan from ADK."}]}}]}})
        self.client = TestClient(server.create_app(self.adk, audit_dir=self.demo["audit_dir"],
                                                   feedback_db=self.demo["feedback_db"],
                                                   spawn=lambda f: f()))

    def test_detail_has_graph_state_series_messages_and_max_seq(self):
        body = self.client.get("/api/runs/s-demo0001").json()
        for key in ("graph_state", "messages", "messages_source", "max_seq"):
            self.assertIn(key, body)
        self.assertEqual(body["messages_source"], "trail")
        self.assertTrue(body["messages"])
        self.assertTrue(body["usage"]["series"])

    def test_an_old_trail_takes_its_messages_from_the_adk_session(self):
        body = self.client.get("/api/runs/s-demo0004").json()
        self.assertEqual(body["messages_source"], "adk")
        self.assertEqual([m["text"] for m in body["messages"]], ["Plan from ADK."])
        self.adk.up = False
        self.adk.sessions.clear()
        body = self.client.get("/api/runs/s-demo0004").json()
        self.assertEqual((body["messages_source"], body["messages"]), ("trail", []))

    def test_upto_replays_from_the_trail_alone(self):
        full = self.client.get("/api/runs/s-demo0002").json()
        self.assertEqual(full["status"], "waiting_story")
        asked = self.adk.asked
        mid = self.client.get("/api/runs/s-demo0002?upto=10").json()
        self.assertEqual(self.adk.asked, asked)  # no ADK lookup in a replay
        self.assertEqual((mid["upto"], mid["max_seq"]), (10, full["max_seq"]))
        self.assertIsNone(mid["gate"])
        self.assertEqual(mid["status"], "running")
        self.assertLess(mid["tokens"]["prompt"], full["tokens"]["prompt"])
        at_gate = self.client.get(f"/api/runs/s-demo0002?upto={full['max_seq']}").json()
        self.assertEqual(at_gate["status"], "waiting_story")  # the trail shows the gate waiting
        self.assertIsNone(at_gate["gate"])
        self.assertEqual(at_gate["graph_state"]["agents"]["code_analysis"]["state"], "waiting")

    def test_upto_past_the_end_is_the_whole_trail(self):
        full = self.client.get("/api/runs/s-demo0001").json()
        late = self.client.get("/api/runs/s-demo0001?upto=99999").json()
        self.assertEqual((late["upto"], late["max_seq"]), (full["max_seq"], full["max_seq"]))
        self.assertEqual(late["status"], full["status"])

    def test_a_replay_of_an_older_trail_shows_the_adk_messages_sent_by_then(self):
        records = runs.load_trail(runs.trails(self.demo["audit_dir"])["s-demo0004"])
        seqs = [r["seq"] for r in records]
        self.adk.sessions["s-demo0004"]["events"] = [
            {"author": "orchestrator", "timestamp": runs._parse_ts(records[2]["ts"]).timestamp(),
             "content": {"parts": [{"text": "Early."}]}},
            {"author": "coding", "timestamp": runs._parse_ts(records[-1]["ts"]).timestamp() + 1,
             "content": {"parts": [{"text": "Late."}]}}]
        asked = self.adk.asked
        early = self.client.get(f"/api/runs/s-demo0004?upto={seqs[3]}").json()
        self.assertEqual((early["messages_source"], [m["text"] for m in early["messages"]]), ("adk", ["Early."]))
        self.client.get(f"/api/runs/s-demo0004?upto={seqs[4]}")
        self.assertEqual(self.adk.asked, asked + 1, "the session is fetched once per trail")

    def test_a_driven_run_never_fetches_its_session_for_messages(self):
        console = self.client.app.state.console
        console.driving["s-demo0004"] = {"driving": True}
        asked = self.adk.asked
        body = self.client.get("/api/runs/s-demo0004").json()
        self.assertEqual(self.adk.asked, asked)
        self.assertEqual(body["messages_source"], "trail")

    def test_a_bad_upto_is_422_and_an_unknown_run_404(self):
        for bad in ("x", "-1", "0", "1.5", ""):
            response = self.client.get(f"/api/runs/s-demo0001?upto={bad}")
            self.assertEqual(response.status_code, 422, bad)
            self.assertIn("upto", response.json()["detail"])
        self.assertEqual(self.client.get("/api/runs/s-nope?upto=3").status_code, 404)


if __name__ == "__main__":
    unittest.main()
