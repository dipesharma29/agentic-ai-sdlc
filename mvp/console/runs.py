"""Audit trails and ADK sessions turned into what the console shows: run summaries, the
pipeline, the timeline, tests, token usage and estimated cost, story versions and the
human decisions. Also the mapping from a console gate action to ADK's answer.

Pure functions over records (the dicts in mvp/runs/<session_id>.jsonl, written by
dev_team/audit.py) and over ADK session dicts. Standard library only, so CI tests it
with nothing installed. The record format is documented in console/SPEC.md.
"""

import importlib.util
import json
import os
from collections import defaultdict, deque
from datetime import UTC, datetime
from pathlib import Path

MVP = Path(__file__).resolve().parents[1]
DEFAULT_AUDIT_DIR = MVP / "runs"
PRICES_PATH = Path(__file__).resolve().parent / "prices.json"


def _load(name: str, path: Path):
    """A module loaded from its file, so importing it never pulls in its package (dev_team's
    __init__ imports ADK)."""
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


gate_logic = _load("console_gate_logic", MVP / "dev_team" / "gate_logic.py")
audit_log = _load("console_audit_log", MVP / "dev_team" / "audit_log.py")
run_report = _load("console_run_report", MVP / "run_report.py")

# The fixed pipeline, in order. Gates are human steps, not agents.
STAGES = (
    ("orchestrator", "Orchestrator"),
    ("code_analysis", "Code Analysis"),
    ("story_gate", "Story gate"),
    ("architecture", "Architecture"),
    ("coding", "Coding"),
    ("testing", "Testing"),
    ("code_review", "Code Review"),
    ("pr_gate", "PR gate"),
)
LEAF_AGENTS = ("orchestrator", "code_analysis", "architecture", "coding", "testing", "code_review")
# Workflow agents that wrap the others; their start and end say nothing a person needs.
CONTAINER_AGENTS = ("dev_team", "define_story", "build_and_verify")
# The loop each looping agent runs in (topology.STATIC_GRAPH's parents).
AGENT_LOOP = {"code_analysis": "define_story", "coding": "build_and_verify",
              "testing": "build_and_verify", "code_review": "build_and_verify"}
GATE_TOOLS = {"submit_story": "story", "commit_and_open_pr": "pr"}
CONFIRMATION = "adk_request_confirmation"
TERMINAL = ("pr_opened", "committed", "stopped", "failed", "finished")
DETAIL_CHARS = 300
GRAPH_DETAIL_CHARS = 600

count = run_report._count  # an int token count, or 0 for a masked or missing one
MAX_BUILD_ROUNDS = gate_logic.MAX_REVIEW_ROUNDS
MAX_STORY_ROUNDS = gate_logic.MAX_STORY_ROUNDS


def tokens_of(record: dict) -> tuple[int, int]:
    """(prompt, output) tokens of a model_call, output including thinking tokens.

    The trail's output_tokens is Gemini's candidates_token_count, which leaves out the
    thinking tokens that Gemini 3.x models spend by default and that are billed at the
    output rate. total_tokens counts them, so output is billed as
    max(output_tokens, total_tokens - prompt_tokens) when both counts are real ints.
    Masked or missing counts are 0.
    """
    raw_prompt, total = record.get("prompt_tokens"), count(record.get("total_tokens"))
    prompt, output = count(raw_prompt), count(record.get("output_tokens"))
    if total and isinstance(raw_prompt, int) and not isinstance(raw_prompt, bool):
        output = max(output, total - prompt)
    return prompt, output


# ---------------------------------------------------------------- loading


_cache: dict[str, tuple[tuple, list[dict]]] = {}


def audit_dir() -> Path:
    """Where the trails are: AUDIT_DIR, else mvp/runs."""
    return Path(os.getenv("AUDIT_DIR") or DEFAULT_AUDIT_DIR)


def load_trail(path: str | os.PathLike) -> list[dict]:
    """One trail's records ordered by seq; lines that are not JSON objects are skipped.
    Cached by file size and modification time, because the UI polls every two seconds."""
    path = Path(path)
    stat = path.stat()
    key = (stat.st_mtime_ns, stat.st_size)
    cached = _cache.get(str(path))
    if cached and cached[0] == key:
        return cached[1]
    records = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(record, dict) and isinstance(record.get("event"), str):
            records.append(record)
    records.sort(key=lambda r: r.get("seq") if isinstance(r.get("seq"), int) else 0)
    _cache[str(path)] = (key, records)
    return records


def trails(directory: str | os.PathLike | None = None) -> dict[str, Path]:
    """Every trail in the directory, by session id. A missing directory has none."""
    folder = Path(directory) if directory else audit_dir()
    if not folder.is_dir():
        return {}
    return {p.stem: p for p in sorted(folder.glob("*.jsonl"))}


def load_prices(path: str | os.PathLike | None = None) -> dict:
    """prices.json: {"models": {name: {input_per_m, output_per_m}}, "currency", "as_of"}."""
    return json.loads(Path(path or PRICES_PATH).read_text(encoding="utf-8"))


# ---------------------------------------------------------------- cost


def model_price(prices: dict, model) -> dict | None:
    """The price entry for a model name as the trail records it, or None if unknown.

    The trail may carry a version suffix or a resource path ("gemini-3.5-flash-001",
    "projects/.../models/gemini-3.5-flash"), so the longest priced name that the bare
    model name starts with wins: "gemini-3.5-flash-lite-001" is flash-lite, not flash.
    """
    if not isinstance(model, str) or not model:
        return None
    name = model.rsplit("/", 1)[-1].lower()
    models = prices.get("models") or {}
    matches = [key for key in models if name == key or name.startswith(key + "-")
               or name.startswith(key + "@")]
    return models[max(matches, key=len)] if matches else None


def cost(prices: dict, model, prompt: int, output: int) -> float:
    """Estimated USD for one model's tokens at list price; 0 for an unknown model."""
    price = model_price(prices, model)
    if not price:
        return 0.0
    return (prompt * float(price.get("input_per_m", 0)) + output * float(price.get("output_per_m", 0))) / 1e6


# ---------------------------------------------------------------- helpers


def _payload(record: dict) -> dict:
    return record.get("payload") if isinstance(record.get("payload"), dict) else {}


def _result(record: dict) -> dict:
    return record.get("result") if isinstance(record.get("result"), dict) else {}


def _args(record: dict) -> dict:
    return record.get("args") if isinstance(record.get("args"), dict) else {}


def _parse_ts(ts) -> datetime | None:
    try:
        value = datetime.fromisoformat(str(ts))
    except (TypeError, ValueError):
        return None
    return value if value.tzinfo else value.replace(tzinfo=UTC)


def _ms_between(start, end) -> int | None:
    a, b = _parse_ts(start), _parse_ts(end)
    return None if a is None or b is None else max(0, round((b - a).total_seconds() * 1000))


def _short(value, limit: int = DETAIL_CHARS) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def verdict(record: dict) -> str:
    """A human decision in the console's terms: approved, approved_edited, sent_back or
    rejected. A rejection with a comment sends the work back (story: to be revised; PR: to
    Coding); one without a comment stops the run."""
    payload = _payload(record)
    if record.get("confirmed"):
        return "approved_edited" if str(payload.get("edited_story") or "").strip() else "approved"
    return "sent_back" if str(payload.get("comment") or "").strip() else "rejected"


def _last_run(records: list[dict]) -> list[dict]:
    """The records from the last run_start on (a gate answer starts a new run)."""
    starts = [i for i, r in enumerate(records) if r["event"] == "run_start"]
    return records[starts[-1]:] if starts else records


def task(records: list[dict]) -> str:
    """The task the run was started with: the first run_start that carries text."""
    for r in records:
        if r["event"] == "run_start" and str(r.get("task") or "").strip():
            return str(r["task"]).strip()
    return ""


# ---------------------------------------------------------------- stories


def stories(records: list[dict]) -> list[dict]:
    """Every story version Code Analysis proposed, with the human's verdict.

    Each submit_story tool_call is a proposed version; the next story-gate human_decision is
    its verdict. A gated tool is called twice for one proposal (once to ask, once on the
    answer), so a call that repeats the still-pending version's arguments is the same version.
    """
    versions: list[dict] = []
    verdicts = _decision_verdicts(records)
    for r in records:
        if r["event"] == "tool_call" and r.get("tool") == "submit_story":
            args = _args(r)
            fields = {
                "user_story": " ".join(gate_logic._items(args.get("user_story"))),
                "acceptance_criteria": gate_logic._items(args.get("acceptance_criteria")),
                "out_of_scope": "; ".join(gate_logic._items(args.get("out_of_scope"))),
            }
            last = versions[-1] if versions else None
            if last and last["verdict"] == "pending" and all(last[k] == v for k, v in fields.items()):
                continue
            versions.append({
                "version": len(versions) + 1, "proposed_at": r.get("ts"), **fields,
                "verdict": "pending", "comment": "", "decided_at": None,
                "final_text": gate_logic.format_story(args.get("user_story"),
                                                      args.get("acceptance_criteria"),
                                                      args.get("out_of_scope")),
            })
        elif r["event"] == "human_decision" and r.get("gate") == "story":
            pending = [v for v in versions if v["verdict"] == "pending"]
            if not pending:
                continue
            version = pending[-1]
            payload = _payload(r)
            version["verdict"] = verdicts[id(r)]
            version["comment"] = str(payload.get("comment") or "").strip()
            version["decided_at"] = r.get("ts")
            if version["verdict"] == "approved_edited":
                version["final_text"] = str(payload.get("edited_story")).strip()
    return versions


def _is_new_task(record: dict) -> bool:
    """A run_start that starts a task (a gate answer starts a run with no task text)."""
    return record["event"] == "run_start" and bool(str(record.get("task") or "").strip())


def _rounds(records: list[dict]):
    """Each record with the (build, story) rounds under way once it is read, in the
    session's current task (a new task starts both again from 0).

    A build round is a Coding turn: Coding runs once per round, and a resumed run never
    restarts it. A story round is a Code Analysis turn, except the start that resumes the
    turn paused at the story gate (ADK starts the paused agent again with the answer): the
    same rule as gates.start_story_round, with a pending submit_story result for its
    story_asked.
    """
    build = story = 0
    asked = False
    for r in records:
        if _is_new_task(r):
            build = story = 0
            asked = False
        elif r["event"] == "agent_start" and r.get("agent") == "coding":
            build += 1
        elif r["event"] == "agent_start" and r.get("agent") == "code_analysis":
            story = gate_logic.next_story_round(story, asked)
            asked = False
        elif r["event"] == "tool_result" and r.get("tool") == "submit_story":
            asked = str(r.get("status")) == "pending"
        yield r, build, story


def _current_rounds(records: list[dict]) -> tuple[int, int]:
    """(build, story) rounds under way after the last record."""
    last = deque(_rounds(records), maxlen=1)
    return (last[0][1], last[0][2]) if last else (0, 0)


def build_round(records: list[dict]) -> int:
    """The build round under way in the session's current task: how many Coding turns
    started since the task began. 0 before the first round."""
    return _current_rounds(records)[0]


def story_round(records: list[dict]) -> int:
    """The story round under way in the session's current task: how many Code Analysis
    turns started since the task began, a resumed turn not counted. 0 before the first."""
    return _current_rounds(records)[1]


def _decision_verdicts(records: list[dict]) -> dict[int, str]:
    """The console verdict of each human_decision record, by id(record).

    A send-back in the last round of its loop (build rounds for the PR gate, story rounds
    for the story gate) has no round left, so the dev team treats it as a rejection
    (gate_logic.pr_send_back_outcome, story_send_back_outcome): it is "rejected" here as well.
    """
    out = {}
    for r, build, story in _rounds(records):
        if r["event"] != "human_decision":
            continue
        v = verdict(r)
        rounds, cap = (story, MAX_STORY_ROUNDS) if r.get("gate") == "story" else (build, MAX_BUILD_ROUNDS)
        if v == "sent_back" and not gate_logic.rounds_left(rounds or None, cap):
            v = "rejected"
        out[id(r)] = v
    return out


def decisions(records: list[dict]) -> list[dict]:
    """The human decisions of one run, in order."""
    verdicts = _decision_verdicts(records)
    return [{"ts": r.get("ts"), "gate": r.get("gate"), "verdict": verdicts[id(r)],
             "comment": str(_payload(r).get("comment") or "").strip()}
            for r in records if r["event"] == "human_decision"]


# ---------------------------------------------------------------- tests, PR, changes


def tests(records: list[dict]) -> list[dict]:
    """Every run_tests result, with per-test counts and failures when the repo reports them."""
    out = []
    for r in records:
        if r["event"] != "tool_result" or r.get("tool") != "run_tests":
            continue
        result = _result(r)
        counts = result.get("tests") if isinstance(result.get("tests"), dict) else {}
        failures = counts.get("failures") if isinstance(counts.get("failures"), list) else []
        out.append({
            "ts": r.get("ts"), "agent": r.get("agent"),
            "status": result.get("status") or r.get("status"),
            "total": counts.get("total"), "passed": counts.get("passed"),
            "failed": counts.get("failed"), "skipped": counts.get("skipped"),
            "failures": [{"test": str(f.get("test", "")), "message": str(f.get("message", ""))}
                         for f in failures if isinstance(f, dict)],
            "duration_ms": r.get("duration_ms"),
        })
    return out


def tests_summary(runs: list[dict]) -> dict | None:
    """The latest run_tests counts as {passed, failed, total}, or None if none reported them."""
    for t in reversed(runs):
        if isinstance(t.get("total"), int):
            return {"passed": count(t.get("passed")), "failed": count(t.get("failed")),
                    "total": t["total"]}
    return None


def pr_info(records: list[dict]) -> dict:
    """What commit_and_open_pr achieved: {pr_url, branch, committed_locally}."""
    info = {"pr_url": None, "branch": None, "committed_locally": False}
    for r in records:
        if r["event"] == "tool_result" and r.get("tool") == "commit_and_open_pr":
            result = _result(r)
            if result.get("pr_url"):
                info["pr_url"] = result["pr_url"]
            if result.get("branch"):
                info["branch"] = result["branch"]
            if result.get("committed_locally") or result.get("pr_url"):
                info["committed_locally"] = True
    return info


def changes(records: list[dict]) -> dict | None:
    """The last show_changes result: {branch, new_files, files, stat, diff, truncated}."""
    for r in reversed(records):
        if r["event"] == "tool_result" and r.get("tool") == "show_changes":
            result = _result(r)
            return {"branch": result.get("branch"), "new_files": result.get("new_files") or [],
                    "files": result.get("files") or [], "stat": result.get("stat") or "",
                    "diff": result.get("diff") or "", "truncated": bool(result.get("truncated"))}
    return None


# ---------------------------------------------------------------- usage


def usage(records: list[dict], prices: dict) -> dict:
    """Tokens and estimated cost per agent, per model and in total, and "series": the
    running totals after each model call, for the dashboard's line. Masked counts are 0."""
    by_agent: dict[str, dict] = {}
    by_model: dict[str, dict] = {}
    series: list[dict] = []
    for r in records:
        if r["event"] == "agent_end" and r.get("agent") not in CONTAINER_AGENTS:
            a = by_agent.setdefault(r.get("agent") or "?", _agent_row(r.get("agent")))
            a["turns"] += 1
            a["duration_ms"] += count(r.get("duration_ms"))
        if r["event"] != "model_call":
            continue
        prompt, output = tokens_of(r)
        model = r.get("model") if isinstance(r.get("model"), str) else "unknown"
        spent = cost(prices, model, prompt, output)
        priced = model_price(prices, model) is not None
        a = by_agent.setdefault(r.get("agent") or "?", _agent_row(r.get("agent")))
        a["model"] = model
        a["prompt"] += prompt
        a["output"] += output
        a["cost_usd"] += spent
        a["calls"] += 1
        a["priced"] = a["priced"] and priced
        m = by_model.setdefault(model, {"model": model, "prompt": 0, "output": 0, "cost_usd": 0.0,
                                        "calls": 0, "priced": priced})
        m["prompt"] += prompt
        m["output"] += output
        m["cost_usd"] += spent
        m["calls"] += 1
        last = series[-1] if series else {"prompt": 0, "output": 0, "cost_usd": 0.0}
        series.append({"seq": r.get("seq"), "ts": r.get("ts"), "agent": r.get("agent"),
                       "prompt": last["prompt"] + prompt, "output": last["output"] + output,
                       "cost_usd": last["cost_usd"] + spent})
    for point in series:
        point["cost_usd"] = round(point["cost_usd"], 6)
    agents = [by_agent[name] for name in LEAF_AGENTS if name in by_agent]
    agents += [row for name, row in by_agent.items() if name not in LEAF_AGENTS]
    for row in [*agents, *by_model.values()]:
        row["cost_usd"] = round(row["cost_usd"], 6)
    total = {"prompt": sum(a["prompt"] for a in agents), "output": sum(a["output"] for a in agents),
             "cost_usd": round(sum(a["cost_usd"] for a in agents), 6)}
    return {"by_agent": agents,
            "by_model": sorted(by_model.values(), key=lambda m: -m["cost_usd"]),
            "total": total, "series": series}


def _agent_row(agent) -> dict:
    return {"agent": agent or "?", "model": None, "prompt": 0, "output": 0, "cost_usd": 0.0,
            "duration_ms": 0, "turns": 0, "calls": 0, "priced": True}


# ---------------------------------------------------------------- gates


def trail_gate(records: list[dict]) -> str | None:
    """Which gate the trail itself shows waiting ("story", "pr" or None), for when ADK
    cannot be asked: a story version with no verdict yet, or a PR call that asked for
    confirmation and got no answer, with nothing run since (no run started after it)."""
    last = _last_run(records)
    if any(r["event"] in ("run_error",) for r in last):
        return None
    for r in reversed(records):
        event = r["event"]
        if event in ("human_decision", "run_start"):
            # A run_start after the gate's pending result: the answer was sent and the run
            # resumed (a gate answer starts a run), or a new task began.
            return None
        if event == "tool_result" and r.get("tool") == "submit_story":
            return "story" if str(r.get("status")) == "pending" else None
        if event == "tool_result" and r.get("tool") == "commit_and_open_pr":
            text = json.dumps(_result(r)).lower()
            return "pr" if "confirmation" in text and not _result(r).get("pr_url") else None
        if event in ("tool_call", "tool_result") and r.get("tool") not in GATE_TOOLS:
            return None
    return None


def pending_confirmation(session: dict) -> dict | None:
    """The latest adk_request_confirmation call in an ADK session that has no answer yet.
    The same rule as call_agent.pending_approval."""
    asked, answered = [], set()
    for event in session.get("events") or []:
        for part in (event.get("content") or {}).get("parts") or []:
            call, response = part.get("functionCall") or {}, part.get("functionResponse") or {}
            if call.get("name") == CONFIRMATION:
                asked.append(call)
            if response.get("name") == CONFIRMATION:
                answered.add(response.get("id"))
    waiting = [c for c in asked if c.get("id") not in answered]
    return waiting[-1] if waiting else None


def _story_text(hint: str) -> str:
    """The story block of the story gate's hint: the hint is an instruction, a blank line,
    then the story."""
    hint = str(hint or "")
    return hint.split("\n\n", 1)[1].strip() if "\n\n" in hint else hint.strip()


def gate_from_session(session: dict) -> dict | None:
    """The open gate of an ADK session: {kind, call_id, story, pr}, or None."""
    call = pending_confirmation(session)
    if not call:
        return None
    args = call.get("args") or {}
    original = args.get("originalFunctionCall") or {}
    kind = GATE_TOOLS.get(original.get("name"))
    if kind is None:
        return None
    oargs = original.get("args") or {}
    hint = (args.get("toolConfirmation") or {}).get("hint") or ""
    story = pr = None
    if kind == "story":
        story = {"user_story": " ".join(gate_logic._items(oargs.get("user_story"))),
                 "acceptance_criteria": gate_logic._items(oargs.get("acceptance_criteria")),
                 "out_of_scope": "; ".join(gate_logic._items(oargs.get("out_of_scope"))),
                 "text": _story_text(hint) or gate_logic.format_story(
                     oargs.get("user_story"), oargs.get("acceptance_criteria"), oargs.get("out_of_scope"))}
    else:
        pr = {"title": str(oargs.get("title") or ""), "body": str(oargs.get("body") or "")}
    return {"kind": kind, "call_id": call.get("id"), "story": story, "pr": pr}


def gate_from_trail(records: list[dict]) -> dict | None:
    """The open gate as the trail shows it, for when ADK cannot be asked. It has no
    call_id, so it cannot be answered until ADK is reachable."""
    kind = trail_gate(records)
    if kind is None:
        return None
    story = pr = None
    if kind == "story":
        versions = stories(records)
        if versions:
            v = versions[-1]
            story = {"user_story": v["user_story"], "acceptance_criteria": v["acceptance_criteria"],
                     "out_of_scope": v["out_of_scope"], "text": v["final_text"]}
    else:
        calls = [r for r in records if r["event"] == "tool_call" and r.get("tool") == "commit_and_open_pr"]
        args = _args(calls[-1]) if calls else {}
        pr = {"title": str(args.get("title") or ""), "body": str(args.get("body") or "")}
    return {"kind": kind, "call_id": None, "story": story, "pr": pr}


def with_rounds(gate: dict | None, records: list[dict]) -> dict | None:
    """The gate with the round it is in: "round", "max_rounds" and "can_send_back", and for
    the story gate "version", the story version waiting in the current task.

    The PR gate counts build rounds, the story gate story rounds. can_send_back is False in
    the last round: a send-back there has no round to go to (no Coding round for the PR, no
    revision for the story), so the console offers approve (or edit) and reject only. An
    unknown round (no trail) is None and allows a send-back."""
    if not gate:
        return gate
    extra = {}
    if gate.get("kind") == "story":
        rounds, cap = story_round(records) or None, MAX_STORY_ROUNDS
        # A send-back is revised in the same Code Analysis turn, so version 2 can wait in
        # round 1: the card says both ("version 2, round 1 of 2").
        starts = [i for i, r in enumerate(records) if _is_new_task(r)]
        extra["version"] = len(stories(records[starts[-1] if starts else 0:])) or None
    else:
        rounds, cap = build_round(records) or None, MAX_BUILD_ROUNDS
    return {**gate, "round": rounds, "max_rounds": cap,
            "can_send_back": gate_logic.rounds_left(rounds, cap), **extra}


ACTIONS = ("approve", "edit", "send_back", "reject")


def answer_part(gate: dict, action: str, comment: str = "", edited_story: str = "") -> dict:
    """The functionResponse part that answers an open gate.

    Story gate: approve -> confirmed; edit -> confirmed with edited_story (required);
    send_back -> not confirmed with comment (required); reject -> not confirmed, no comment.
    PR gate: approve -> confirmed; send_back -> not confirmed with comment (required, it goes
    to Coding); reject -> not confirmed, no comment (stops the run); edit is not allowed.

    Raises:
        ValueError: an unknown action, a missing required field, or edit at the PR gate.
    """
    comment, edited = str(comment or "").strip(), str(edited_story or "").strip()
    if action not in ACTIONS:
        raise ValueError(f"action must be one of {', '.join(ACTIONS)}")
    if gate.get("kind") == "pr" and action == "edit":
        raise ValueError("The PR gate cannot be edited: approve, send back with a reason, or reject")
    if action == "edit" and not edited:
        raise ValueError("edited_story is required to edit and approve")
    if action == "send_back" and not comment:
        raise ValueError("A comment is required to send it back")
    if action == "send_back" and gate.get("can_send_back") is False:
        used = f"{gate.get('round')} of {gate.get('max_rounds')} used"
        if gate.get("kind") == "story":
            raise ValueError(f"No story round is left ({used}), so the story cannot be sent back "
                             "for revision: approve, edit and approve, or reject")
        raise ValueError(f"No build round is left ({used}), so it cannot be sent back to Coding: "
                         "approve or reject")
    confirmed = action in ("approve", "edit")
    payload = {"comment": "" if action == "reject" else comment,
               "edited_story": edited if action == "edit" else ""}
    return {"functionResponse": {"id": gate.get("call_id"), "name": CONFIRMATION,
                                 "response": {"confirmed": confirmed, "payload": payload}}}


# ---------------------------------------------------------------- status, stages, timeline


def _failed(records: list[dict]) -> bool:
    """The last run ended in an error: run_error, or an agent or model error with no
    run_end after it."""
    last = _last_run(records)
    if any(r["event"] == "run_error" for r in last):
        return True
    errors = [i for i, r in enumerate(last) if r["event"] in ("agent_error", "model_error")]
    return bool(errors) and not any(r["event"] == "run_end" for r in last[errors[-1]:])


def status(records: list[dict], gate: dict | None = None, driving: bool = False) -> str:
    """The run's status; see SPEC.md "Status of a run"."""
    if gate:
        return f"waiting_{gate['kind']}"
    if driving:
        return "running"
    if not records:
        return "finished"
    pr = pr_info(records)
    if pr["pr_url"]:
        return "pr_opened"
    if _failed(records):
        return "failed"
    last = _last_run(records)
    if last and last[0]["event"] == "run_start" and not any(r["event"] == "run_end" for r in last):
        return "running"
    if pr["committed_locally"]:
        return "committed"
    made = decisions(records)
    if made and made[-1]["verdict"] == "rejected":
        return "stopped"
    return "finished"


def _open_agents(records: list[dict]) -> tuple[list[str], str | None]:
    """(pipeline agents started and not yet ended, oldest first; the last one started)."""
    open_agents: list[str] = []
    last = None
    for r in records:
        agent = r.get("agent")
        if agent not in LEAF_AGENTS:
            continue
        if r["event"] == "agent_start":
            open_agents.append(agent)
            last = agent
        elif r["event"] in ("agent_end", "agent_error") and agent in open_agents:
            open_agents.remove(agent)
    return open_agents, last


def current_agent(records: list[dict]) -> str | None:
    """The pipeline agent that started last and has not ended, else the last one started."""
    open_agents, last = _open_agents(records)
    return open_agents[-1] if open_agents else last


def _gate_state(made: list[dict], waiting: bool, terminal: bool) -> str:
    if waiting:
        return "waiting"
    if made:
        return "failed" if made[-1]["verdict"] == "rejected" else "done"
    return "skipped" if terminal else "pending"


def _agent_state(key: str, ran: bool, failed: bool, active: str | None, terminal: bool) -> str:
    if failed:
        return "failed"
    if key == active:
        return "active"
    if ran:
        return "done"
    return "skipped" if terminal else "pending"


def stages(records: list[dict], run_status: str) -> list[dict]:
    """The fixed pipeline, each stage with its state, rounds and time."""
    started, durations, errored = defaultdict(int), defaultdict(int), set()
    for r in records:
        if r["event"] == "agent_start":
            started[r.get("agent")] += 1
        elif r["event"] == "agent_end":
            durations[r.get("agent")] += count(r.get("duration_ms"))
        elif r["event"] == "agent_error":
            errored.add(r.get("agent"))
    made = {"story_gate": [], "pr_gate": []}
    for d in decisions(records):
        made["pr_gate" if d["gate"] == "pr" else "story_gate"].append(d)
    active = current_agent(records) if run_status == "running" else None
    terminal = run_status in TERMINAL
    out = []
    for key, label in STAGES:
        if key in made:
            state = _gate_state(made[key], run_status == f"waiting_{key.split('_')[0]}", terminal)
            out.append({"key": key, "label": label, "state": state, "rounds": len(made[key]),
                        "duration_ms": None, "human": True})
        else:
            state = _agent_state(key, bool(started[key]), key in errored and run_status == "failed",
                                 active, terminal)
            out.append({"key": key, "label": label, "state": state, "rounds": started[key],
                        "duration_ms": durations[key] or None, "human": False})
    return out


def _tool_detail(tool, result: dict, args: dict) -> str:
    if tool == "run_tests":
        return run_report._tests_line(result)
    if tool == "commit_and_open_pr" and result.get("pr_url"):
        return str(result["pr_url"])
    if result.get("message"):
        return _short(result["message"])
    return _short(args or "")


def _row(r: dict, args_by_tool: dict) -> dict | None:
    """One timeline row for a record other than a model call, or None to skip it."""
    event, agent = r["event"], r.get("agent")
    base = {"seq": r.get("seq"), "ts": r.get("ts"), "agent": agent, "status": None, "duration_ms": None}
    if event == "tool_call":
        args_by_tool[(agent, r.get("tool"))] = _args(r)
        return None
    if event == "tool_result":
        detail = _tool_detail(r.get("tool"), _result(r), args_by_tool.pop((agent, r.get("tool")), {}))
        return {**base, "kind": "tool", "title": r.get("tool") or "tool", "detail": detail,
                "status": r.get("status"), "duration_ms": r.get("duration_ms")}
    if event in ("agent_start", "agent_end") and agent not in CONTAINER_AGENTS:
        begun = event == "agent_start"
        return {**base, "kind": "agent", "title": f"{agent} {'started' if begun else 'finished'}",
                "detail": "", "status": "started" if begun else "done", "duration_ms": r.get("duration_ms")}
    if event == "human_decision":
        return {**base, "kind": "decision", "title": f"Human: {r.get('gate')} gate",
                "detail": str(_payload(r).get("comment") or "").strip(), "status": verdict(r)}
    if event.endswith("_error"):
        title = f"{r.get('tool')} failed" if event == "tool_error" else event.replace("_", " ")
        return {**base, "kind": "error", "title": title, "detail": _short(r.get("error", "")),
                "status": "error"}
    if event in ("run_start", "run_end"):
        return {**base, "kind": "run", "title": "Run started" if event == "run_start" else "Run ended",
                "detail": _short(r.get("task") or "")}
    return None


def timeline(records: list[dict]) -> list[dict]:
    """The run as rows a person reads: agents, tools, model calls (consecutive calls by one
    agent summarised as one row), human decisions, errors and run boundaries."""
    rows: list[dict] = []
    args_by_tool: dict[tuple, dict] = {}
    verdicts = _decision_verdicts(records)
    calls = tokens = 0
    for r in records:
        if r["event"] != "model_call":
            row = _row(r, args_by_tool)
            if row:
                if row["kind"] == "decision":
                    row["status"] = verdicts.get(id(r), row["status"])
                rows.append(row)
            continue
        model = r.get("model") or "unknown model"
        spent = sum(tokens_of(r))
        prev = rows[-1] if rows else None
        if prev and prev["kind"] == "model" and prev["agent"] == r.get("agent"):
            calls, tokens = calls + 1, tokens + spent
            prev.update(title=f"{calls} model calls", detail=f"{tokens:,} tokens, {model}")
            continue
        calls, tokens = 1, spent
        rows.append({"seq": r.get("seq"), "ts": r.get("ts"), "agent": r.get("agent"), "kind": "model",
                     "title": "1 model call", "detail": f"{tokens:,} tokens, {model}",
                     "status": None, "duration_ms": None})
    return rows


# ---------------------------------------------------------------- dashboard


def max_seq(records: list[dict]) -> int:
    """The highest seq in the trail, 0 for none."""
    return max((r["seq"] for r in records if isinstance(r.get("seq"), int)), default=0)


def upto(records: list[dict], seq: int) -> list[dict]:
    """The records with seq <= seq: the trail as it stood at that point, for a replay."""
    return [r for r in records if isinstance(r.get("seq"), int) and r["seq"] <= seq]


def messages(records: list[dict]) -> list[dict]:
    """The agents' text replies in order: the text that model_call records carry."""
    return [{"seq": r.get("seq"), "ts": r.get("ts"), "agent": r.get("agent"), "text": r["text"]}
            for r in records
            if r["event"] == "model_call" and isinstance(r.get("text"), str) and r["text"].strip()]


def has_message_text(records: list[dict]) -> bool:
    """True for a trail written since model_call records carried the reply's text: its first
    run_start has trail_format 2 or more (audit_log.TRAIL_FORMAT), or, for a trail written
    before that marker, any model_call has text. A new trail is known as new from its first
    record, before any reply with text: the Orchestrator's first replies are often function
    calls only."""
    first = next((r for r in records if r["event"] == "run_start"), None)
    fmt = (first or {}).get("trail_format")
    if isinstance(fmt, int) and not isinstance(fmt, bool) and fmt >= 2:
        return True
    return any(r["event"] == "model_call" and "text" in r for r in records)


def session_messages(session: dict) -> list[dict]:
    """The agents' text replies from an ADK session's events, for a trail written before
    model_call records carried text. Thoughts and the user's own messages are left out.
    Each text is masked and cut as the trail's own text is (audit_log.reply_text's rules),
    so the two sources show the same thing."""
    out = []
    for event in session.get("events") or []:
        author = event.get("author")
        if not author or author == "user":
            continue
        parts = (event.get("content") or {}).get("parts") or []
        text = "\n".join(str(p["text"]) for p in parts
                         if isinstance(p, dict) and p.get("text") and not p.get("thought")).strip()
        text = audit_log.mask(text)
        if len(text) > audit_log.MAX_REPLY:
            text = text[:audit_log.MAX_REPLY - 1] + "…"
        if not text:
            continue
        stamp = event.get("timestamp")
        ts = (datetime.fromtimestamp(stamp, UTC).isoformat(timespec="milliseconds")
              if isinstance(stamp, (int, float)) else None)
        out.append({"seq": None, "ts": ts, "agent": author, "text": text})
    return out


def messages_until(found: list[dict], ts) -> list[dict]:
    """The messages sent at or before ts, for a replay of messages with no seq (from ADK).
    A message with no time is kept only when ts is None."""
    cut = _parse_ts(ts)
    if cut is None:
        return list(found)
    out = []
    for m in found:
        at = _parse_ts(m.get("ts"))
        if at is not None and at <= cut:
            out.append(m)
    return out


def _gate_agent(records: list[dict], kind: str) -> str:
    """The agent that called the gate tool of this kind last."""
    for r in reversed(records):
        if r["event"] == "tool_call" and GATE_TOOLS.get(r.get("tool")) == kind and r.get("agent"):
            return r["agent"]
    return "code_analysis" if kind == "story" else "code_review"


def _tools_state(records: list[dict]) -> tuple[dict, str | None]:
    """({"<agent>/<tool>": calls and last call}, the active tool in the current run)."""
    tools: dict[str, dict] = {}
    pending: list[str] = []
    current_run_starts = len(records) - len(_last_run(records))
    for i, r in enumerate(records):
        if r["event"] not in ("tool_call", "tool_result", "tool_error"):
            continue
        key = f"{r.get('agent') or '?'}/{r.get('tool') or '?'}"
        row = tools.setdefault(key, {"calls": 0, "last_status": None, "active": False,
                                     "last_args": "", "last_result": "", "last_ts": None})
        row["last_ts"] = r.get("ts")
        if r["event"] == "tool_call":
            row["calls"] += 1
            row["last_args"] = _short(_args(r), GRAPH_DETAIL_CHARS)
            row["last_status"] = "running"
            if i >= current_run_starts:
                pending.append(key)
            continue
        if r["event"] == "tool_error":
            row["last_status"] = "error"
            row["last_result"] = _short(r.get("error", ""), GRAPH_DETAIL_CHARS)
        else:
            result = _result(r)
            row["last_status"] = r.get("status") or result.get("status") or ("error" if "error" in result
                                                                             else "success")
            row["last_result"] = _short(result, GRAPH_DETAIL_CHARS)
        if key in pending:  # the latest call of this tool has its result
            del pending[len(pending) - 1 - pending[::-1].index(key)]
    return tools, (pending[-1] if pending else None)


def graph_state(records: list[dict], run_status: str, gate: dict | None = None,
                prices: dict | None = None) -> dict:
    """What the dashboard's node graph lights up: each agent's state, calls, tokens, cost,
    time, rounds and turns; each tool's calls and last call; the active agent and tool.

    The active agent is the latest agent_start of the current run with no agent_end, the
    active tool the latest tool_call of the current run with no tool_result after it; both
    only while the run is running. The waiting agent is the one whose gate tool is pending.
    "loops" gives the round each loop is in, as the gates count them. An agent inside a
    loop has that loop's round as its "rounds", so the drawer and the loop frame agree;
    "turns" counts every start, a turn resumed after a gate included. An agent outside the
    loops has rounds == turns.
    """
    running = run_status == "running"
    open_agents, _ = _open_agents(_last_run(records))
    active_agent = open_agents[-1] if running and open_agents else None
    tools, active_tool = _tools_state(records)
    build, story = _current_rounds(records)
    if not running:
        active_tool = None
    if active_tool:
        tools[active_tool]["active"] = True
    kind = (gate or {}).get("kind") or (run_status.removeprefix("waiting_")
                                        if run_status.startswith("waiting_") else None)
    waiting = _gate_agent(records, kind) if kind else None
    spent = {row["agent"]: row for row in usage(records, prices or {})["by_agent"]}
    started, errored = defaultdict(int), set()
    for r in records:
        if r["event"] == "agent_start":
            started[r.get("agent")] += 1
        elif r["event"] == "agent_error":
            errored.add(r.get("agent"))
    names = [*LEAF_AGENTS, *(a for a in started if a and a not in LEAF_AGENTS and a not in CONTAINER_AGENTS)]
    agents = {}
    for name in names:
        if name in errored and run_status == "failed":
            state = "failed"
        elif name == waiting:
            state = "waiting"
        elif name == active_agent:
            state = "active"
        else:
            state = "done" if started[name] else "pending"
        row = spent.get(name) or _agent_row(name)
        loop = AGENT_LOOP.get(name)
        agents[name] = {"state": state, "calls": row["calls"],
                        "tokens": {"prompt": row["prompt"], "output": row["output"]},
                        "cost_usd": row["cost_usd"], "duration_ms": row["duration_ms"],
                        "rounds": ({"define_story": story, "build_and_verify": build}[loop]
                                   if loop and started[name] else started[name]),
                        "turns": started[name]}
    return {"agents": agents, "tools": tools, "active_agent": active_agent, "active_tool": active_tool,
            "loops": {"define_story": {"round": story, "max_rounds": MAX_STORY_ROUNDS},
                      "build_and_verify": {"round": build, "max_rounds": MAX_BUILD_ROUNDS}}}


def summary(run_id: str, records: list[dict], prices: dict, live: dict | None = None) -> dict:
    """One row of the runs table.

    Args:
        run_id: the session id.
        records: its trail, possibly empty (a run that has only just started).
        prices: prices.json.
        live: what the trail cannot know: "gate" (the open gate, from ADK or from the trail
            when ADK cannot be asked), "driving" (True while the console drives the run),
            "task" and "started_at" (used when the trail has none yet), and "now" (the
            clock a running run's duration is measured to; a replay passes its last record's
            time).
    """
    live = live or {}
    gate = live.get("gate")
    run_status = status(records, gate, bool(live.get("driving")))
    started = records[0].get("ts") if records else live.get("started_at")
    ended = None if run_status == "running" or not records else records[-1].get("ts")
    spent = usage(records, prices)["total"]
    return {
        "id": run_id,
        "task": task(records) or live.get("task") or "",
        "status": run_status,
        "started_at": started,
        "ended_at": ended,
        "duration_ms": (_ms_between(started, ended or live.get("now") or datetime.now(UTC).isoformat())
                        if started else None),
        "tokens": {"prompt": spent["prompt"], "output": spent["output"]},
        "cost_usd": spent["cost_usd"],
        "pr_url": pr_info(records)["pr_url"],
        "current_agent": current_agent(records),
        "tests": tests_summary(tests(records)),
        "gate": gate,
    }


def detail(run_id: str, records: list[dict], prices: dict, live: dict | None = None) -> dict:
    """Everything the run page and the dashboard show: the summary, with "tests" as every
    run_tests result (SPEC.md) and the summary's counts kept as "tests_summary", plus the
    graph state, the agents' messages and the highest seq (DASHBOARD_SPEC.md)."""
    live = live or {}
    out = summary(run_id, records, prices, live)
    pr = pr_info(records)
    out["tests_summary"] = out["tests"]
    out.update({
        "branch": pr["branch"],
        "committed_locally": pr["committed_locally"],
        "stages": stages(records, out["status"]),
        "timeline": timeline(records),
        "tests": tests(records),
        "usage": usage(records, prices),
        "stories": stories(records),
        "decisions": decisions(records),
        "changes": changes(records),
        "graph_state": graph_state(records, out["status"], live.get("gate"), prices),
        "messages": messages(records),
        "messages_source": "trail",
        "max_seq": max_seq(records),
    })
    return out


def all_stories(runs: dict[str, list[dict]]) -> list[dict]:
    """Every story version across runs, newest first."""
    out = []
    for run_id, records in runs.items():
        run_task = task(records)
        for v in stories(records):
            out.append({"run_id": run_id, "task": run_task, "version": v["version"],
                        "verdict": v["verdict"], "user_story": v["user_story"],
                        "acceptance_criteria": v["acceptance_criteria"],
                        "out_of_scope": v["out_of_scope"], "comment": v["comment"],
                        "proposed_at": v["proposed_at"], "decided_at": v["decided_at"],
                        "final_text": v["final_text"]})
    return sorted(out, key=lambda s: (str(s["proposed_at"] or ""), s["version"]), reverse=True)


def usage_report(runs: dict[str, list[dict]], prices: dict) -> dict:
    """Usage across runs: totals, per day (UTC date of the run's start), per model, per
    agent, and the runs by cost, most expensive first."""
    days: dict[str, dict] = {}
    models: dict[str, dict] = {}
    agents: dict[str, dict] = {}
    rows = []
    for run_id, records in runs.items():
        u = usage(records, prices)
        started = records[0].get("ts") if records else None
        parsed = _parse_ts(started)
        day = parsed.astimezone(UTC).date().isoformat() if parsed else "unknown"
        tokens = u["total"]["prompt"] + u["total"]["output"]
        d = days.setdefault(day, {"day": day, "runs": 0, "cost_usd": 0.0, "tokens": 0})
        d["runs"] += 1
        d["cost_usd"] += u["total"]["cost_usd"]
        d["tokens"] += tokens
        for m in u["by_model"]:
            row = models.setdefault(m["model"], {"model": m["model"], "prompt": 0, "output": 0,
                                                 "cost_usd": 0.0, "calls": 0, "priced": m["priced"]})
            for k in ("prompt", "output", "cost_usd", "calls"):
                row[k] += m[k]
        for a in u["by_agent"]:
            row = agents.setdefault(a["agent"], {"agent": a["agent"], "prompt": 0, "output": 0,
                                                 "cost_usd": 0.0, "duration_ms": 0, "turns": 0})
            for k in ("prompt", "output", "cost_usd", "duration_ms", "turns"):
                row[k] += a[k]
        rows.append({"id": run_id, "task": task(records), "started_at": started,
                     "cost_usd": u["total"]["cost_usd"], "tokens": tokens})
    for row in [*days.values(), *models.values(), *agents.values()]:
        row["cost_usd"] = round(row["cost_usd"], 6)
    total = {"runs": len(runs), "prompt": sum(m["prompt"] for m in models.values()),
             "output": sum(m["output"] for m in models.values()),
             "cost_usd": round(sum(r["cost_usd"] for r in rows), 6)}
    return {"total": total,
            "by_day": sorted(days.values(), key=lambda d: d["day"]),
            "by_model": sorted(models.values(), key=lambda m: -m["cost_usd"]),
            "by_agent": sorted(agents.values(), key=lambda a: -a["cost_usd"]),
            "runs": sorted(rows, key=lambda r: -r["cost_usd"]),
            "currency": prices.get("currency", "USD"), "as_of": prices.get("as_of"),
            "note": prices.get("note", "list prices, estimate")}


def session_task(session: dict) -> str:
    """The first user text of an ADK session, for a run that has no trail yet."""
    for event in session.get("events") or []:
        if event.get("author") != "user":
            continue
        for part in (event.get("content") or {}).get("parts") or []:
            if str(part.get("text") or "").strip():
                return part["text"].strip()
    return ""


def session_started(session: dict) -> str | None:
    """When an ADK session was last updated or first had an event, as ISO text."""
    events = session.get("events") or []
    stamp = events[0].get("timestamp") if events else session.get("lastUpdateTime")
    if isinstance(stamp, (int, float)):
        return datetime.fromtimestamp(stamp, UTC).isoformat(timespec="milliseconds")
    return None
