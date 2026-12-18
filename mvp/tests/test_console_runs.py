"""Tests for the console's reading of audit trails and ADK sessions (mvp/console/runs.py)
and its demo data (mvp/console/demo_data.py).

Standard library only, so CI runs them with nothing installed. Run from the repository root::

    python -m unittest discover -s mvp/tests -q
"""

import json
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


def rec(seq, event, **fields):
    return {"seq": seq, "ts": f"2026-12-08T10:{seq // 60:02d}:{seq % 60:02d}+00:00", "event": event, **fields}


STORY = {"user_story": "As a clerk, I want paging, so that lists load fast.",
         "acceptance_criteria": ["Given 120 rows, when I ask for 50, then I get 50"],
         "out_of_scope": "Other endpoints"}
STORY_2 = {**STORY, "acceptance_criteria": [*STORY["acceptance_criteria"], "Given limit=0, then 422"]}


def story_trail(*decisions_after) -> list[dict]:
    """A trail with a story proposed (asked, then answered on resume) and the given decisions."""
    out = [rec(1, "run_start", task="Add paging"),
           rec(2, "agent_start", agent="code_analysis"),
           rec(3, "tool_call", agent="code_analysis", tool="submit_story", args=STORY),
           rec(4, "tool_result", agent="code_analysis", tool="submit_story", status="pending", result={}),
           rec(5, "agent_end", agent="code_analysis", duration_ms=1000),
           rec(6, "run_end")]
    seq = 7
    for decision in decisions_after:
        out.append(rec(seq, "run_start", task=""))
        out.append(rec(seq + 1, "tool_call", agent="code_analysis", tool="submit_story", args=STORY))
        out.append(rec(seq + 2, "tool_result", agent="code_analysis", tool="submit_story", status="x", result={}))
        out.append(rec(seq + 3, "human_decision", agent="code_analysis", gate="story", **decision))
        out.append(rec(seq + 4, "run_end"))
        seq += 5
    return out


class Cost(unittest.TestCase):

    def test_known_models_cost_list_price_per_million(self):
        self.assertAlmostEqual(runs.cost(PRICES, "gemini-3.5-flash-lite", 1_000_000, 1_000_000), 2.80)
        self.assertAlmostEqual(runs.cost(PRICES, "gemini-3.5-flash", 1_000_000, 0), 1.50)
        self.assertAlmostEqual(runs.cost(PRICES, "gemini-3.1-pro", 0, 1_000_000), 12.00)

    def test_version_suffixes_and_paths_match_the_longest_priced_name(self):
        lite = runs.model_price(PRICES, "gemini-3.5-flash-lite-001")
        self.assertEqual(lite["input_per_m"], 0.30)
        self.assertEqual(runs.model_price(PRICES, "gemini-3.5-flash-002")["input_per_m"], 1.50)
        self.assertEqual(runs.model_price(PRICES, "projects/p/locations/global/publishers/google/models/"
                                                  "gemini-3.1-pro")["output_per_m"], 12.00)

    def test_unknown_models_cost_nothing_and_are_flagged(self):
        self.assertIsNone(runs.model_price(PRICES, "gemini-3.5-flashy"))
        self.assertIsNone(runs.model_price(PRICES, None))
        self.assertEqual(runs.cost(PRICES, "gpt-x", 1000, 1000), 0.0)
        usage = runs.usage([rec(1, "model_call", agent="coding", model="gpt-x", prompt_tokens=10,
                                output_tokens=5)], PRICES)
        self.assertFalse(usage["by_model"][0]["priced"])
        self.assertFalse(usage["by_agent"][0]["priced"])

    def test_prices_file_has_currency_and_date(self):
        self.assertEqual(PRICES["currency"], "USD")
        self.assertEqual(PRICES["as_of"], "2026-12")
        self.assertIn("estimate", PRICES["note"])


class Usage(unittest.TestCase):

    def test_tokens_cost_and_time_per_agent_and_model(self):
        trail = [
            rec(1, "agent_start", agent="coding"),
            rec(2, "model_call", agent="coding", model="gemini-3.5-flash-lite", prompt_tokens=1_000_000,
                output_tokens=0),
            rec(3, "model_call", agent="coding", model="gemini-3.5-flash-lite-001", prompt_tokens=0,
                output_tokens=1_000_000),
            rec(4, "agent_end", agent="coding", duration_ms=5000),
            rec(5, "model_call", agent="code_review", model="gemini-3.5-flash", prompt_tokens=1_000_000,
                output_tokens=0),
            rec(6, "agent_end", agent="build_and_verify", duration_ms=9000),
        ]
        u = runs.usage(trail, PRICES)
        coding = u["by_agent"][0]
        self.assertEqual((coding["agent"], coding["prompt"], coding["output"], coding["turns"]),
                         ("coding", 1_000_000, 1_000_000, 1))
        self.assertAlmostEqual(coding["cost_usd"], 2.80)
        self.assertEqual(coding["duration_ms"], 5000)
        self.assertNotIn("build_and_verify", [a["agent"] for a in u["by_agent"]])
        self.assertEqual(u["total"], {"prompt": 2_000_000, "output": 1_000_000, "cost_usd": 4.3})
        self.assertEqual(len(u["by_model"]), 3)

    def test_thinking_tokens_are_billed_as_output(self):
        # Gemini 3.x thinks by default: total = prompt + candidates + thoughts, and thoughts
        # are billed at the output rate. candidates (output_tokens) alone under-counts.
        trail = [rec(1, "model_call", agent="coding", model="gemini-3.5-flash-lite",
                     prompt_tokens=1_000_000, output_tokens=200_000, total_tokens=2_000_000)]
        u = runs.usage(trail, PRICES)
        self.assertEqual(u["total"]["output"], 1_000_000)
        self.assertAlmostEqual(u["total"]["cost_usd"], 0.30 + 2.50)
        self.assertEqual(runs.tokens_of(trail[0]), (1_000_000, 1_000_000))
        self.assertIn("2,000,000 tokens", runs.timeline(trail)[0]["detail"])
        # A total that is masked, or no larger, changes nothing; a masked prompt cannot be
        # subtracted, so the total is not used then.
        for fields in ({"total_tokens": "***"}, {"total_tokens": 900}, {"prompt_tokens": "***"}):
            r = {"event": "model_call", "prompt_tokens": 700, "output_tokens": 200,
                 "total_tokens": 5000, **fields}
            self.assertEqual(runs.tokens_of(r)[1], 200, fields)

    def test_masked_and_missing_token_counts_count_as_zero(self):
        trail = [rec(1, "model_call", agent="orchestrator", model="gemini-3.5-flash-lite",
                     prompt_tokens="***", output_tokens=None),
                 rec(2, "model_call", agent="orchestrator", model="gemini-3.5-flash-lite",
                     prompt_tokens=100, output_tokens=True)]
        self.assertEqual(runs.usage(trail, PRICES)["total"]["prompt"], 100)
        self.assertEqual(runs.usage(trail, PRICES)["total"]["output"], 0)


class Stories(unittest.TestCase):

    def test_a_proposal_asked_then_answered_is_one_version(self):
        versions = runs.stories(story_trail({"confirmed": True, "payload": {"comment": "", "edited_story": ""}}))
        self.assertEqual(len(versions), 1)
        self.assertEqual(versions[0]["verdict"], "approved")
        self.assertIn("USER STORY: As a clerk", versions[0]["final_text"])

    def test_each_kind_of_verdict(self):
        cases = [
            ({"confirmed": True, "payload": {"edited_story": "As a clerk, edited"}}, "approved_edited"),
            ({"confirmed": False, "payload": {"comment": "Add limits"}}, "sent_back"),
            ({"confirmed": False, "payload": {"comment": ""}}, "rejected"),
            ({"confirmed": False, "payload": None}, "rejected"),
        ]
        for decision, expected in cases:
            with self.subTest(expected=expected):
                version = runs.stories(story_trail(decision))[0]
                self.assertEqual(version["verdict"], expected)
        edited = runs.stories(story_trail(cases[0][0]))[0]
        self.assertEqual(edited["final_text"], "As a clerk, edited")
        self.assertEqual(runs.stories(story_trail(cases[1][0]))[0]["comment"], "Add limits")

    def test_a_sent_back_story_and_its_revision_are_two_versions(self):
        trail = story_trail({"confirmed": False, "payload": {"comment": "Add limits"}})
        trail += [rec(20, "tool_call", agent="code_analysis", tool="submit_story", args=STORY_2),
                  rec(21, "tool_result", agent="code_analysis", tool="submit_story", status="pending")]
        versions = runs.stories(trail)
        self.assertEqual([(v["version"], v["verdict"]) for v in versions], [(1, "sent_back"), (2, "pending")])
        self.assertEqual(len(versions[1]["acceptance_criteria"]), 2)

    def test_criteria_sent_as_text_become_a_list(self):
        trail = [rec(1, "tool_call", tool="submit_story",
                     args={"user_story": "As a", "acceptance_criteria": "- one\n- two", "out_of_scope": ""})]
        self.assertEqual(runs.stories(trail)[0]["acceptance_criteria"], ["one", "two"])

    def test_stories_across_runs_newest_first(self):
        older = story_trail({"confirmed": True, "payload": {}})
        newer = [{**r, "ts": r["ts"].replace("2026-12-08", "2026-12-09")} for r in older]
        out = runs.all_stories({"s-old": older, "s-new": newer})
        self.assertEqual([s["run_id"] for s in out], ["s-new", "s-old"])
        self.assertEqual(out[0]["task"], "Add paging")


class Tests(unittest.TestCase):

    def test_every_run_tests_result_with_failures(self):
        trail = [
            rec(1, "tool_result", agent="coding", tool="run_tests", status="passed", result={"status": "passed"}),
            rec(2, "tool_result", agent="testing", tool="run_tests", status="failed", result={
                "status": "failed", "tests": {"total": 3, "passed": 2, "failed": 1, "skipped": 0,
                                              "failures": [{"test": "t::x", "message": "boom"}]}}),
            rec(3, "tool_result", agent="coding", tool="read_file", status="success", result={}),
        ]
        out = runs.tests(trail)
        self.assertEqual(len(out), 2)
        self.assertIsNone(out[0]["total"])
        self.assertEqual(out[1]["failures"], [{"test": "t::x", "message": "boom"}])
        self.assertEqual(runs.tests_summary(out), {"passed": 2, "failed": 1, "total": 3})
        self.assertIsNone(runs.tests_summary(out[:1]))


def full_trail() -> list[dict]:
    return [
        rec(1, "run_start", task="Fix the link"),
        rec(2, "agent_start", agent="dev_team"),
        rec(3, "agent_start", agent="orchestrator"),
        rec(4, "model_call", agent="orchestrator", model="gemini-3.5-flash-lite", prompt_tokens=10, output_tokens=2),
        rec(5, "model_call", agent="orchestrator", model="gemini-3.5-flash-lite", prompt_tokens=10, output_tokens=2),
        rec(6, "agent_end", agent="orchestrator", duration_ms=1500),
        rec(7, "agent_start", agent="code_review"),
        rec(8, "tool_call", agent="code_review", tool="show_changes", args={}),
        rec(9, "tool_result", agent="code_review", tool="show_changes", status="success",
            result={"branch": "agent/x", "new_files": ["t.py"], "diff": "diff --git a b"}),
        rec(10, "tool_call", agent="code_review", tool="commit_and_open_pr", args={"title": "T", "body": "B"}),
        rec(11, "tool_result", agent="code_review", tool="commit_and_open_pr", status="success",
            result={"status": "success", "branch": "agent/x", "pr_url": "https://github.com/o/r/pull/3"}),
        rec(12, "human_decision", agent="code_review", gate="pr", confirmed=True, payload={"comment": ""}),
        rec(13, "agent_end", agent="code_review", duration_ms=2000),
        rec(14, "run_end"),
    ]


class Status(unittest.TestCase):

    def test_an_open_gate_wins(self):
        self.assertEqual(runs.status(full_trail(), {"kind": "story"}), "waiting_story")
        self.assertEqual(runs.status([], {"kind": "pr"}, driving=True), "waiting_pr")

    def test_driving_is_running(self):
        self.assertEqual(runs.status(full_trail(), None, driving=True), "running")

    def test_pr_opened_committed_stopped_failed_finished(self):
        self.assertEqual(runs.status(full_trail()), "pr_opened")
        committed = [r if r["seq"] != 11 else {**r, "result": {"status": "success", "committed_locally": True}}
                     for r in full_trail()]
        self.assertEqual(runs.status(committed), "committed")
        stopped = story_trail({"confirmed": False, "payload": {"comment": ""}})
        self.assertEqual(runs.status(stopped), "stopped")
        sent_back = story_trail({"confirmed": False, "payload": {"comment": "more"}})
        self.assertEqual(runs.status(sent_back), "finished")
        failed = [*full_trail()[:7], rec(8, "run_error", error="ServerError: 503")]
        self.assertEqual(runs.status(failed), "failed")
        agent_error = [*full_trail()[:7], rec(8, "agent_error", agent="code_review", error="boom")]
        self.assertEqual(runs.status(agent_error), "failed")

    def test_a_run_with_no_end_yet_is_running(self):
        self.assertEqual(runs.status(full_trail()[:5]), "running")

    def test_the_trail_shows_a_waiting_gate_when_adk_cannot_be_asked(self):
        self.assertEqual(runs.trail_gate(story_trail()), "story")
        self.assertIsNone(runs.trail_gate(story_trail({"confirmed": True, "payload": {}})))
        pr_wait = [*full_trail()[:10], rec(11, "tool_result", agent="code_review", tool="commit_and_open_pr",
                                           status="error", result={"error": "This tool call requires "
                                                                   "confirmation, please approve or reject."}),
                   rec(12, "run_end")]
        self.assertEqual(runs.trail_gate(pr_wait), "pr")
        gate = runs.gate_from_trail(pr_wait)
        self.assertEqual((gate["kind"], gate["call_id"], gate["pr"]["title"]), ("pr", None, "T"))
        self.assertEqual(runs.gate_from_trail(story_trail())["story"]["user_story"], STORY["user_story"])
        self.assertIsNone(runs.trail_gate(full_trail()))


class Pipeline(unittest.TestCase):

    def test_stages_follow_the_fixed_pipeline(self):
        stages = runs.stages(full_trail(), "pr_opened")
        self.assertEqual([s["key"] for s in stages], [k for k, _ in runs.STAGES])
        by_key = {s["key"]: s for s in stages}
        self.assertEqual(by_key["orchestrator"]["state"], "done")
        self.assertEqual(by_key["orchestrator"]["duration_ms"], 1500)
        self.assertEqual(by_key["coding"]["state"], "skipped")
        self.assertEqual(by_key["pr_gate"]["state"], "done")
        self.assertTrue(by_key["pr_gate"]["human"])

    def test_active_waiting_and_failed_stages(self):
        running = runs.stages(full_trail()[:8], "running")
        self.assertEqual({s["key"]: s["state"] for s in running}["code_review"], "active")
        self.assertEqual({s["key"]: s["state"] for s in running}["coding"], "pending")
        waiting = runs.stages(story_trail(), "waiting_story")
        self.assertEqual({s["key"]: s["state"] for s in waiting}["story_gate"], "waiting")
        rejected = runs.stages(story_trail({"confirmed": False, "payload": {}}), "stopped")
        self.assertEqual({s["key"]: s["state"] for s in rejected}["story_gate"], "failed")

    def test_current_agent_is_the_open_one(self):
        self.assertEqual(runs.current_agent(full_trail()[:8]), "code_review")
        self.assertEqual(runs.current_agent(full_trail()), "code_review")
        self.assertIsNone(runs.current_agent([]))

    def test_timeline_summarises_model_calls_and_skips_wrapper_agents(self):
        rows = runs.timeline(full_trail())
        kinds = [r["kind"] for r in rows]
        self.assertEqual(kinds.count("model"), 1)
        model = next(r for r in rows if r["kind"] == "model")
        self.assertEqual(model["title"], "2 model calls")
        self.assertIn("24 tokens", model["detail"])
        self.assertNotIn("dev_team started", [r["title"] for r in rows])
        self.assertIn("https://github.com/o/r/pull/3", [r["detail"] for r in rows])
        self.assertEqual(next(r for r in rows if r["kind"] == "decision")["status"], "approved")

    def test_detail_has_every_section(self):
        out = runs.detail("s-1", full_trail(), PRICES)
        for key in ("stages", "gate", "timeline", "tests", "usage", "stories", "decisions", "changes",
                    "tokens", "cost_usd", "pr_url", "duration_ms"):
            self.assertIn(key, out)
        self.assertEqual(out["changes"]["branch"], "agent/x")
        self.assertEqual(out["decisions"], [{"ts": full_trail()[11]["ts"], "gate": "pr", "verdict": "approved",
                                             "comment": ""}])
        self.assertEqual(out["duration_ms"], 13000)
        self.assertEqual(out["task"], "Fix the link")

    def test_a_run_with_no_trail_uses_the_fallbacks(self):
        out = runs.summary("s-2", [], PRICES, {"driving": True, "task": "Do it",
                                               "started_at": "2026-12-08T10:00:00+00:00"})
        self.assertEqual((out["status"], out["task"], out["tests"]), ("running", "Do it", None))


def session_with_gate(name: str, answered: bool = False) -> dict:
    hint = "Approve this user story before any code is changed.\n\nUSER STORY: As a clerk"
    args = STORY if name == "submit_story" else {"title": "Fix", "body": "Body"}
    events = [
        {"author": "user", "content": {"parts": [{"text": "Add paging"}]}, "timestamp": 1765188000.0},
        {"author": "code_analysis", "content": {"parts": [{"functionCall": {
            "id": "adk-1", "name": "adk_request_confirmation",
            "args": {"originalFunctionCall": {"name": name, "args": args},
                     "toolConfirmation": {"hint": hint}}}}]}},
    ]
    if answered:
        events.append({"author": "user", "content": {"parts": [{"functionResponse": {
            "id": "adk-1", "name": "adk_request_confirmation", "response": {"confirmed": True}}}]}})
    return {"id": "s-1", "events": events}


class Gates(unittest.TestCase):

    def test_story_gate_from_an_adk_session(self):
        gate = runs.gate_from_session(session_with_gate("submit_story"))
        self.assertEqual((gate["kind"], gate["call_id"]), ("story", "adk-1"))
        self.assertEqual(gate["story"]["text"], "USER STORY: As a clerk")
        self.assertEqual(gate["story"]["acceptance_criteria"], STORY["acceptance_criteria"])
        self.assertIsNone(gate["pr"])

    def test_pr_gate_and_answered_gates(self):
        gate = runs.gate_from_session(session_with_gate("commit_and_open_pr"))
        self.assertEqual((gate["kind"], gate["pr"]), ("pr", {"title": "Fix", "body": "Body"}))
        self.assertIsNone(runs.gate_from_session(session_with_gate("submit_story", answered=True)))
        self.assertIsNone(runs.gate_from_session({"events": []}))

    def test_session_task_and_start(self):
        session = session_with_gate("submit_story")
        self.assertEqual(runs.session_task(session), "Add paging")
        self.assertTrue(runs.session_started(session).startswith("2025-12-08"))

    def test_story_gate_answers(self):
        gate = {"kind": "story", "call_id": "adk-1"}
        cases = [
            (("approve", "looks good", ""), True, {"comment": "looks good", "edited_story": ""}),
            (("edit", "", " As a clerk, edited "), True, {"comment": "", "edited_story": "As a clerk, edited"}),
            (("send_back", "Add limits", ""), False, {"comment": "Add limits", "edited_story": ""}),
            (("reject", "ignored", "ignored"), False, {"comment": "", "edited_story": ""}),
        ]
        for (action, comment, edited), confirmed, payload in cases:
            with self.subTest(action=action):
                part = runs.answer_part(gate, action, comment, edited)["functionResponse"]
                self.assertEqual((part["id"], part["name"]), ("adk-1", "adk_request_confirmation"))
                self.assertEqual(part["response"], {"confirmed": confirmed, "payload": payload})

    def test_pr_gate_answers(self):
        gate = {"kind": "pr", "call_id": "adk-2"}
        self.assertTrue(runs.answer_part(gate, "approve")["functionResponse"]["response"]["confirmed"])
        back = runs.answer_part(gate, "send_back", "Handle the empty list")["functionResponse"]["response"]
        self.assertEqual(back, {"confirmed": False, "payload": {"comment": "Handle the empty list",
                                                                "edited_story": ""}})
        reject = runs.answer_part(gate, "reject", "why")["functionResponse"]["response"]
        self.assertEqual(reject, {"confirmed": False, "payload": {"comment": "", "edited_story": ""}})

    def test_invalid_answers_are_refused(self):
        story, pr = {"kind": "story", "call_id": "a"}, {"kind": "pr", "call_id": "b"}
        for gate, action, comment, edited in [(story, "edit", "", "  "), (story, "send_back", " ", ""),
                                              (pr, "edit", "", "x"), (pr, "send_back", "", ""),
                                              (story, "merge", "", "")]:
            with self.subTest(gate=gate["kind"], action=action), self.assertRaises(ValueError):
                runs.answer_part(gate, action, comment, edited)


def build_trail(rounds: int, *answers) -> list[dict]:
    """A task, `rounds` Coding turns, each review asking at the PR gate, then the answers
    (confirmed, comment) given on resume, the last one in the last round."""
    out = [rec(1, "run_start", task="Add paging", invocation="e-1")]
    for _ in range(rounds):
        for agent in ("coding", "testing", "code_review"):
            out.append(rec(len(out) + 1, "agent_start", agent=agent))
    for confirmed, comment in answers:
        out.append(rec(len(out) + 1, "run_start", task=""))
        out.append(rec(len(out) + 1, "human_decision", agent="code_review", gate="pr",
                       confirmed=confirmed, payload={"comment": comment}))
        out.append(rec(len(out) + 1, "run_end"))
    return out


class BuildRounds(unittest.TestCase):
    """The PR review has its own rounds: a human's send-backs are counted apart from Code
    Review's rounds, so Code Review can never use them up. A send-back past the human's
    limit has no round to go to."""

    def test_rounds_count_coding_turns_of_the_current_task(self):
        self.assertEqual(runs.build_round([]), 0)
        self.assertEqual(runs.build_round(build_trail(2)), 2)
        # A resumed review is not a new round; a new task starts again from 0.
        trail = build_trail(1) + [rec(90, "agent_start", agent="code_review")]
        self.assertEqual(runs.build_round(trail), 1)
        self.assertEqual(runs.build_round(trail + [rec(91, "run_start", task="Next task")]), 0)

    def test_code_review_rounds_never_use_up_the_human_send_backs(self):
        gate = {"kind": "pr", "call_id": "c", "story": None, "pr": {"title": "t", "body": ""}}
        self.assertEqual((runs.MAX_PR_SEND_BACKS, runs.MAX_PR_ROUNDS), (2, 3))
        # Code Review sent the work back twice by itself: the human's first review is round 1.
        first = runs.with_rounds(gate, build_trail(3))
        self.assertEqual((first["round"], first["max_rounds"], first["can_send_back"]), (1, 3, True))

    def test_the_pr_gate_says_whether_it_can_still_be_sent_back(self):
        gate = {"kind": "pr", "call_id": "c", "story": None, "pr": {"title": "t", "body": ""}}
        second = runs.with_rounds(gate, build_trail(2, (False, "Cover the empty list")))
        self.assertEqual((second["round"], second["can_send_back"]), (2, True))
        last = runs.with_rounds(gate, build_trail(3, (False, "Cover the empty list"), (False, "Name it")))
        self.assertEqual((last["round"], last["max_rounds"], last["can_send_back"]), (3, 3, False))
        self.assertTrue(runs.with_rounds(gate, [])["can_send_back"], "unknown round: allowed")
        self.assertTrue(runs.with_rounds({"kind": "story", "call_id": "s"}, build_trail(3))["can_send_back"])
        self.assertIsNone(runs.with_rounds(None, build_trail(3)))
        with self.assertRaises(ValueError) as caught:
            runs.answer_part(last, "send_back", "one more round please")
        self.assertIn("No PR review round is left (3 of 3 used)", str(caught.exception))
        self.assertFalse(runs.answer_part(last, "reject")["functionResponse"]["response"]["confirmed"])

    def test_a_rejection_without_a_reason_is_not_a_send_back(self):
        gate = {"kind": "pr", "call_id": "c", "story": None, "pr": {"title": "t", "body": ""}}
        self.assertEqual(runs.with_rounds(gate, build_trail(1, (False, "")))["round"], 1)

    def test_a_send_back_past_the_limit_is_a_stop_not_finished(self):
        two = build_trail(3, (False, "Cover the empty list"), (False, "Name it"))
        self.assertEqual([d["verdict"] for d in runs.decisions(two)], ["sent_back", "sent_back"])
        last = build_trail(5, (False, "Cover the empty list"), (False, "Name it"), (False, "Again"))
        self.assertEqual(runs.decisions(last)[-1],
                         {"ts": last[-2]["ts"], "gate": "pr", "verdict": "rejected", "comment": "Again"})
        self.assertEqual(runs.status(last), "stopped")
        self.assertEqual({s["key"]: s["state"] for s in runs.stages(last, "stopped")}["pr_gate"], "failed")
        self.assertEqual([r["status"] for r in runs.timeline(last) if r["kind"] == "decision"],
                         ["sent_back", "sent_back", "rejected"])

    def test_the_build_loop_shows_its_full_size(self):
        self.assertEqual(runs.MAX_BUILD_ROUNDS, 5)


def story_rounds_trail(*answers) -> list[dict]:
    """A task whose story gate is answered with each (confirmed, comment) in turn, as the dev
    team writes it: each answer resumes the paused Code Analysis turn (an agent_start that is
    not a new round), and each send-back with a round left starts a new turn that asks again."""
    out = [rec(1, "run_start", task="Add paging"),
           rec(2, "agent_start", agent="code_analysis"),
           rec(3, "tool_call", agent="code_analysis", tool="submit_story", args=STORY),
           rec(4, "tool_result", agent="code_analysis", tool="submit_story", status="pending", result={}),
           rec(5, "run_end")]

    def add(event, **fields):
        out.append(rec(len(out) + 1, event, **fields))

    asked, story_round = STORY, 1
    for confirmed, comment in answers:
        add("run_start", task="")
        add("agent_start", agent="code_analysis")
        add("tool_call", agent="code_analysis", tool="submit_story", args=asked)
        add("tool_result", agent="code_analysis", tool="submit_story", status="x", result={})
        add("human_decision", agent="code_analysis", gate="story", confirmed=confirmed,
            payload={"comment": comment, "edited_story": ""})
        add("agent_end", agent="code_analysis")
        if not confirmed and comment and story_round < runs.MAX_STORY_ROUNDS:
            story_round += 1
            add("agent_start", agent="code_analysis")
            asked = STORY_2 if asked is STORY else STORY
            add("tool_call", agent="code_analysis", tool="submit_story", args=asked)
            add("tool_result", agent="code_analysis", tool="submit_story", status="pending", result={})
        add("run_end")
    return out


class StoryRounds(unittest.TestCase):
    """A story sent back in the last story round has no revision round to go to."""

    def test_rounds_count_code_analysis_turns_but_not_a_resumed_one(self):
        self.assertEqual(runs.story_round([]), 0)
        self.assertEqual(runs.story_round(story_rounds_trail()), 1)
        self.assertEqual(runs.story_round(story_rounds_trail((False, "Cover limit=0"))), 2)
        self.assertEqual(runs.story_round(story_trail()), 1)
        trail = story_rounds_trail((False, "Cover limit=0"))
        self.assertEqual(runs.story_round(trail + [rec(99, "run_start", task="Next task")]), 0)
        self.assertEqual(runs.build_round(trail), 0, "story turns are not build rounds")

    def test_the_story_gate_says_whether_it_can_still_be_sent_back(self):
        gate = {"kind": "story", "call_id": "s", "story": {}, "pr": None}
        first = runs.with_rounds(gate, story_rounds_trail())
        self.assertEqual((first["round"], first["max_rounds"], first["can_send_back"]), (1, 3, True))
        second = runs.with_rounds(gate, story_rounds_trail((False, "Cover limit=0")))
        self.assertEqual((second["round"], second["max_rounds"], second["can_send_back"]), (2, 3, True))
        last = runs.with_rounds(gate, story_rounds_trail((False, "Cover limit=0"), (False, "Plainer")))
        self.assertEqual((last["round"], last["max_rounds"], last["can_send_back"]), (3, 3, False))
        self.assertEqual(runs.with_rounds(gate, [])["round"], None)
        self.assertTrue(runs.with_rounds(gate, [])["can_send_back"], "unknown round: allowed")
        with self.assertRaises(ValueError) as caught:
            runs.answer_part(last, "send_back", "one more round please")
        self.assertIn("No story round is left", str(caught.exception))
        for action, edited in (("approve", ""), ("edit", "Better story"), ("reject", "")):
            runs.answer_part(last, action, "", edited)

    def test_a_send_back_in_the_last_story_round_is_a_stop_not_finished(self):
        early = story_rounds_trail((False, "Cover limit=0"))
        self.assertEqual(runs.decisions(early)[-1]["verdict"], "sent_back")
        last = story_rounds_trail((False, "Cover limit=0"), (False, "Plainer"),
                                  (False, "Still no empty page"))
        made = runs.decisions(last)
        self.assertEqual([d["verdict"] for d in made], ["sent_back", "sent_back", "rejected"])
        self.assertEqual(made[-1]["comment"], "Still no empty page")
        self.assertEqual(runs.status(last), "stopped")
        stages = {s["key"]: s["state"] for s in runs.stages(last, "stopped")}
        self.assertEqual((stages["story_gate"], stages["architecture"]), ("failed", "skipped"))
        self.assertEqual([r["status"] for r in runs.timeline(last) if r["kind"] == "decision"],
                         ["sent_back", "sent_back", "rejected"])
        self.assertEqual([v["verdict"] for v in runs.stories(last)],
                         ["sent_back", "sent_back", "rejected"])


class GateExpiry(unittest.TestCase):
    """last_activity and gate_expired: when an unanswered gate stops being answerable."""

    NOW = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)

    def test_the_later_of_trail_and_session_counts(self):
        records = [{"ts": "2026-12-17T10:00:00.000+00:00"}, {"ts": "2026-12-17T11:00:00.000+00:00"}]
        session = {"lastUpdateTime": datetime(2026, 12, 18, 9, 0, tzinfo=UTC).timestamp()}
        self.assertEqual(runs.last_activity(records, None), datetime(2026, 12, 17, 11, 0, tzinfo=UTC))
        self.assertEqual(runs.last_activity(records, session), datetime(2026, 12, 18, 9, 0, tzinfo=UTC))
        self.assertEqual(runs.last_activity([], session), datetime(2026, 12, 18, 9, 0, tzinfo=UTC))

    def test_a_gate_older_than_the_lifetime_has_expired(self):
        records = [{"ts": "2026-12-17T11:59:00+00:00"}]
        self.assertTrue(runs.gate_expired(records, None, self.NOW, ttl_hours=24))
        self.assertFalse(runs.gate_expired(records, None, self.NOW, ttl_hours=25))

    def test_unknown_age_never_expires(self):
        for records, session in (([], None), ([{"ts": "garbage"}], {}),
                                 ([], {"lastUpdateTime": "x"}), ([], {"lastUpdateTime": True})):
            with self.subTest(records=records, session=session):
                self.assertIsNone(runs.last_activity(records, session))
                self.assertFalse(runs.gate_expired(records, session, self.NOW, ttl_hours=1))

    def test_a_time_without_a_zone_is_utc(self):
        self.assertEqual(runs.last_activity([{"ts": "2026-12-18T10:00:00"}], None),
                         datetime(2026, 12, 18, 10, 0, tzinfo=UTC))


class Loading(unittest.TestCase):

    def test_trails_are_read_in_seq_order_skipping_bad_lines(self):
        folder = Path(tempfile.mkdtemp())
        lines = [json.dumps(r) for r in reversed(full_trail())] + ["not json", "[1, 2]", '{"no": "event"}']
        (folder / "s-1.jsonl").write_text("\n".join(lines), encoding="utf-8")
        (folder / "notes.txt").write_text("x", encoding="utf-8")
        self.assertEqual(list(runs.trails(folder)), ["s-1"])
        records = runs.load_trail(folder / "s-1.jsonl")
        self.assertEqual([r["seq"] for r in records], list(range(1, 15)))
        self.assertEqual(runs.trails(folder / "missing"), {})

    def test_the_cache_sees_a_trail_grow(self):
        path = Path(tempfile.mkdtemp()) / "s-1.jsonl"
        path.write_text(json.dumps(full_trail()[0]) + "\n", encoding="utf-8")
        self.assertEqual(len(runs.load_trail(path)), 1)
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(full_trail()[1]) + "\n")
        self.assertEqual(len(runs.load_trail(path)), 2)


class DemoData(unittest.TestCase):
    """The demo data covers every state the UI must show."""

    @classmethod
    def setUpClass(cls):
        cls.dir = Path(tempfile.mkdtemp(prefix="console-demo-"))
        cls.out = demo_data.build(cls.dir, now=datetime(2026, 12, 11, 12, 0, tzinfo=UTC))
        cls.trails = {k: runs.load_trail(v) for k, v in runs.trails(cls.out["audit_dir"]).items()}

    def summary(self, run_id):
        records = self.trails[run_id]
        return runs.detail(run_id, records, PRICES, {"gate": runs.gate_from_trail(records)})

    def test_the_finished_run_opened_a_pr_after_two_rounds(self):
        run = self.summary("s-demo0001")
        self.assertEqual(run["status"], "pr_opened")
        self.assertIn("/pull/", run["pr_url"])
        self.assertEqual([t["status"] for t in run["tests"]][-3:], ["failed", "passed", "passed"])
        self.assertEqual(run["stories"][0]["verdict"], "approved_edited")
        self.assertGreater(run["cost_usd"], 0)
        self.assertTrue(all(m["priced"] for m in run["usage"]["by_model"]))

    def test_the_waiting_runs_and_the_failed_one(self):
        story = self.summary("s-demo0002")
        self.assertEqual(story["status"], "waiting_story")
        self.assertEqual([v["verdict"] for v in story["stories"]], ["sent_back", "pending"])
        self.assertEqual(self.summary("s-demo0003")["status"], "waiting_pr")
        failed = self.summary("s-demo0004")
        self.assertEqual(failed["status"], "failed")
        self.assertEqual({s["key"]: s["state"] for s in failed["stages"]}["coding"], "failed")

    def test_the_feedback_store_is_written_and_rebuilt_the_same(self):
        first = feedback_view.decisions(self.out["feedback_db"])
        demo_data.build(self.dir, now=datetime(2026, 12, 11, 12, 0, tzinfo=UTC))
        self.assertEqual(len(feedback_view.decisions(self.out["feedback_db"])), len(first))
        self.assertGreaterEqual(len(first), 5)

    def test_every_demo_decision_with_a_trail_maps_to_its_session(self):
        rows = feedback_view.decisions(self.out["feedback_db"], runs=self.trails)
        linked = {r["run_id"]: r["session_id"] for r in rows if r["session_id"]}
        expected = {"e-8a02": "s-demo0001", "e-9b13": "s-demo0001", "e-6b71": "s-demo0004",
                    "e-2d31": "s-demo0002", "e-4f51": "s-demo0003", "e-7b21": "s-demo0005",
                    "e-7c32": "s-demo0005", "e-8b21": "s-demo0006"}
        if "architecture" in feedback_view.GATES and any(r["gate"] == "architecture" for r in rows):
            expected["e-7d43"] = "s-demo0005"
        self.assertEqual(linked, expected)
        self.assertTrue(all(r["task"] for r in rows if r["session_id"]))
        self.assertEqual(sorted(r["run_id"] for r in rows if not r["session_id"]), ["e-0a01", "e-0a02"])

    def test_usage_across_the_demo_runs(self):
        report = runs.usage_report(self.trails, PRICES)
        self.assertEqual(report["total"]["runs"], 6)
        self.assertEqual(sum(d["runs"] for d in report["by_day"]), 6)
        self.assertEqual(report["runs"][0]["id"], "s-demo0001")
        self.assertEqual(report["as_of"], "2026-12")


if __name__ == "__main__":
    unittest.main()
