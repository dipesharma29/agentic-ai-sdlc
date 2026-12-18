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
import re
from collections import defaultdict, deque
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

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
    ("design_gate", "Architecture review (you)"),
    ("coding", "Coding"),
    ("testing", "Testing"),
    ("code_review", "Code Review"),
    ("pr_gate", "PR gate"),
)
LEAF_AGENTS = ("orchestrator", "code_analysis", "architecture", "coding", "testing", "code_review")
# Workflow agents that wrap the others; their start and end say nothing a person needs.
CONTAINER_AGENTS = ("dev_team", "define_story", "define_design", "build_and_verify")
# The loop each looping agent runs in (topology.STATIC_GRAPH's parents).
AGENT_LOOP = {"code_analysis": "define_story", "architecture": "define_design",
              "coding": "build_and_verify", "testing": "build_and_verify",
              "code_review": "build_and_verify"}
# submit_story is the single-story gate of older trails; they must still show.
GATE_TOOLS = {"submit_stories": "story", "submit_story": "story",
              "submit_architecture": "architecture", "commit_and_open_pr": "pr"}
GATE_STAGE = {"story": "story_gate", "architecture": "design_gate", "pr": "pr_gate"}
WAITING = {"story": "waiting_story", "architecture": "waiting_design", "pr": "waiting_pr"}
GATE_AGENT = {"story": "code_analysis", "architecture": "architecture", "pr": "code_review"}
EDIT_TOOLS = ("edit_file", "create_file", "edit_new_test")
CONFIRMATION = "adk_request_confirmation"
TERMINAL = ("pr_opened", "committed", "stopped", "failed", "finished")
DETAIL_CHARS = 300
GRAPH_DETAIL_CHARS = 600

count = run_report._count  # an int token count, or 0 for a masked or missing one
# The build loop's size, and the PR review's own rounds: a human's send-backs are counted
# apart from Code Review's rounds (gate_logic), so the PR review shows "round 1 of 3" and
# offers a send-back while one is left, however many rounds Code Review used.
MAX_BUILD_ROUNDS = getattr(gate_logic, "MAX_BUILD_ROUNDS", gate_logic.MAX_REVIEW_ROUNDS)
MAX_PR_SEND_BACKS = getattr(gate_logic, "MAX_PR_SEND_BACKS", 2)
MAX_PR_ROUNDS = MAX_PR_SEND_BACKS + 1
MAX_STORY_ROUNDS = gate_logic.MAX_STORY_ROUNDS
MAX_DESIGN_ROUNDS = getattr(gate_logic, "MAX_DESIGN_ROUNDS", 2)
_items = gate_logic._items


def rounds_left(round_, cap: int) -> bool:
    """Whether a send-back in this round still has a round to go to. An unknown round
    (None) allows it. The same rule as gate_logic.rounds_left."""
    if not isinstance(round_, int) or isinstance(round_, bool):
        return True
    return round_ < cap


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


STORY_CHOICES = ("approve", "edit", "send_back", "drop")
# What a per-story decision may be called in a payload or in human_decision.stories.
_CHOICE_NAMES = {"approve": "approve", "approved": "approve", "edit": "edit", "edited": "edit",
                 "approved_edited": "edit", "send_back": "send_back", "sent_back": "send_back",
                 "changes_requested": "send_back", "drop": "drop", "dropped": "drop",
                 "reject": "drop", "rejected": "drop"}


def _text(value) -> str:
    if isinstance(value, (list, tuple)):
        return "\n".join(str(v).strip() for v in value if str(v).strip())
    return str(value or "").strip()


def story_item(raw, index: int) -> dict:
    """One story of a submit_stories call in the console's shape. A missing id is S<n>."""
    raw = raw if isinstance(raw, dict) else {}
    return {"id": str(raw.get("id") or "").strip().upper() or f"S{index + 1}",
            "title": " ".join(_items(raw.get("title"))),
            "user_story": " ".join(_items(raw.get("user_story"))),
            "acceptance_criteria": _items(raw.get("acceptance_criteria")),
            "out_of_scope": "; ".join(_items(raw.get("out_of_scope"))),
            "technical_notes": _text(raw.get("technical_notes")),
            "locked": bool(raw.get("locked"))}


def story_items(value, from_args: bool = False) -> list[dict]:
    """The stories of a submit_stories call, gate payload or pending result (a list, or that
    list as JSON text). Only story objects count, so a list of ids gives nothing; in a call's
    arguments (from_args) a plain string is a story's text, as for the dev team. Ids are filled
    in as the dev team does (gate_logic.normalize_stories): upper case, gaps take the first
    free S<n>, never a repeat."""
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            return []
    if not isinstance(value, list):
        return []
    raws = [s if isinstance(s, dict) else {"user_story": str(s)} for s in value
            if isinstance(s, dict) or from_args]
    out = [story_item(s, i) for i, s in enumerate(raws)]
    used = {s["id"] for s, raw in zip(out, raws, strict=True) if str(raw.get("id") or "").strip()}
    n = 0
    for s, raw in zip(out, raws, strict=True):
        if not str(raw.get("id") or "").strip():
            n += 1
            while f"S{n}" in used:
                n += 1
            s["id"] = f"S{n}"
            used.add(s["id"])
    return out


def _old_story(args: dict) -> dict:
    """A submit_story call (the single-story gate) as story S1, with no technical notes."""
    return story_item({"id": "S1", "user_story": args.get("user_story"),
                       "acceptance_criteria": args.get("acceptance_criteria"),
                       "out_of_scope": args.get("out_of_scope")}, 0)


def format_stories(feature_summary, stories: list[dict]) -> str:
    """Every story as one block of text: the feature, then each story under its id."""
    blocks = [f"FEATURE: {feature_summary}"] if str(feature_summary or "").strip() else []
    for s in stories:
        head = f"{s['id']}: {s['title']}" if s.get("title") else s["id"]
        if s.get("locked"):
            head += " (approved in an earlier round)"
        blocks.append(head + "\n" + gate_logic.format_story(s["user_story"], s["acceptance_criteria"],
                                                            s["out_of_scope"]))
    return "\n\n".join(blocks)


def _id_key(story_id: str):
    found = re.fullmatch(r"[A-Za-z]*(\d+)", story_id)
    return (0, int(found.group(1)), story_id) if found else (1, 0, story_id)


def _with_locked(stories: list[dict], locked: dict[str, dict]) -> list[dict]:
    """The stories with those approved earlier put back as approved, missing ones added, as
    the dev team does when the tool's result does not list them."""
    if not locked:
        return stories
    out = [{**locked[s["id"]], "locked": True} if s["id"] in locked else s for s in stories]
    out += [{**s, "locked": True} for sid, s in locked.items() if sid not in {o["id"] for o in out}]
    return sorted(out, key=lambda s: _id_key(s["id"]))


def _proposal(args: dict, result: dict, locked: dict[str, dict]) -> dict:
    """What one opening of the stories gate showed: from the tool's result when it lists the
    stories as objects (with their locks), else from the call's arguments. Older pending
    results list only the ids, so they fall back to the arguments."""
    from_result = story_items(result.get("stories"))
    stories = from_result or _with_locked(story_items(args.get("stories"), from_args=True), locked)
    warnings, sizes = result.get("plain_language_warnings"), result.get("size_warnings")
    return {"feature_summary": _text(result.get("feature_summary") or args.get("feature_summary")),
            "stories": stories,
            "plain_language_warnings": [str(w) for w in warnings] if isinstance(warnings, list) else [],
            "size_warnings": [str(w) for w in sizes] if isinstance(sizes, list) else []}


def _choices(record: dict) -> dict[str, dict]:
    """{story id: {decision, comment, edited}} of a stories-gate answer: payload.decisions,
    with human_decision.stories (the audit's copy) filling in."""
    found: dict[str, dict] = {}
    rows = [*(_payload(record).get("decisions") or []), *(record.get("stories") or [])]
    for d in rows:
        if not isinstance(d, dict) or not str(d.get("id") or "").strip():
            continue
        entry = found.setdefault(str(d["id"]).strip(), {"decision": "approve", "comment": "", "edited": ""})
        if str(d.get("decision") or "").strip():
            # As the dev team does: an unknown decision word is a send-back, never an approval.
            entry["decision"] = _CHOICE_NAMES.get(str(d["decision"]).strip().lower(), "send_back")
        for key in ("comment", "edited"):
            if str(d.get(key) or "").strip() and not entry[key]:
                entry[key] = str(d[key]).strip()
    return found


def stories_outcome(record: dict, stories: list[dict], can_send_back: bool) -> dict:
    """The console's reading of a stories-gate answer (gate_logic.stories_outcome's rules).

    Returns {"verdict", "stories": [{id, decision, verdict, comment, edited}]}. The verdict
    is sent_back if any story was sent back with a round left, else rejected if no story
    was approved (or the whole set was rejected), else approved_edited or approved. A story
    with no decision is approved; edit with no text is approve; a send-back in the last
    round is a drop. Per story: approved, approved_edited, sent_back or dropped.
    """
    confirmed = bool(record.get("confirmed"))
    choices = _choices(record)
    out = []
    for s in stories:
        c = choices.get(s["id"], {"decision": "approve", "comment": "", "edited": ""})
        decision = "approve" if s.get("locked") else c["decision"]
        if not confirmed:
            verdict = "rejected"
        elif decision == "edit":
            verdict = "approved_edited" if c["edited"] else "approved"
        elif decision == "send_back":
            verdict = "sent_back" if can_send_back else "dropped"
        elif decision == "drop":
            verdict = "dropped"
        else:
            verdict = "approved"
        out.append({"id": s["id"], "decision": decision, "verdict": verdict, "locked": bool(s.get("locked")),
                    "comment": c["comment"], "edited": c["edited"] if verdict == "approved_edited" else ""})
    verdicts = {o["verdict"] for o in out}
    if not confirmed:
        overall = "rejected"
    elif "sent_back" in verdicts:
        overall = "sent_back"
    elif not out and not choices:
        overall = "approved"  # a plain confirmation of a gate whose stories are unknown
    elif not verdicts & {"approved", "approved_edited"}:
        overall = "rejected"
    else:
        overall = "approved_edited" if "approved_edited" in verdicts else "approved"
    return {"verdict": overall, "stories": out}


def _is_new_task(record: dict) -> bool:
    """A run_start that starts a task (a gate answer starts a run with no task text)."""
    return record["event"] == "run_start" and bool(str(record.get("task") or "").strip())


def _pending(record: dict, tool: str) -> bool:
    return (record["event"] == "tool_result" and record.get("tool") == tool
            and str(record.get("status")) == "pending")


def _rounds(records: list[dict]):
    """Each record with the (build, story, design) rounds under way once it is read, in the
    session's current task (a new task starts them all again from 0).

    A build round is a Coding turn. A design round is an opening of the architecture gate
    (a pending submit_architecture result). A story round is an opening of the stories gate
    (a pending submit_stories result); for an older trail with the single-story gate
    (submit_story) it stays what it was: a Code Analysis turn, not counting the turn
    resumed with the gate's answer.
    """
    build = turns = opens = design = 0
    asked = False
    for r in records:
        if _is_new_task(r):
            build = turns = opens = design = 0
            asked = False
        elif r["event"] == "agent_start" and r.get("agent") == "coding":
            build += 1
        elif r["event"] == "agent_start" and r.get("agent") == "code_analysis":
            turns = turns if asked and turns else turns + 1
            asked = False
        elif r["event"] == "tool_result" and r.get("tool") == "submit_story":
            asked = str(r.get("status")) == "pending"
        elif _pending(r, "submit_stories"):
            opens += 1
        elif _pending(r, "submit_architecture"):
            design += 1
        yield r, build, opens or turns, design


def pr_round(records: list[dict]) -> int:
    """The PR review round of the session's current task: 1 + the human's PR send-backs
    so far. Code Review's own rounds do not count."""
    current = _current_task(records)
    outcomes = _decision_outcomes(current)
    return 1 + sum(1 for r in current if r["event"] == "human_decision" and r.get("gate") == "pr"
                   and outcomes[id(r)]["verdict"] == "sent_back")


def _current_rounds(records: list[dict]) -> tuple[int, int, int]:
    """(build, story, design) rounds under way after the last record."""
    last = deque(_rounds(records), maxlen=1)
    return tuple(last[0][1:]) if last else (0, 0, 0)


def build_round(records: list[dict]) -> int:
    """The build round under way in the session's current task: how many Coding turns
    started since the task began. 0 before the first round."""
    return _current_rounds(records)[0]


def story_round(records: list[dict]) -> int:
    """The story round under way in the session's current task: how many times the stories
    gate opened (older trails: Code Analysis turns, a resumed turn not counted). 0 before."""
    return _current_rounds(records)[1]


def design_round(records: list[dict]) -> int:
    """How many times the architecture gate opened in the session's current task."""
    return _current_rounds(records)[2]


def _cap(gate) -> int:
    return {"story": MAX_STORY_ROUNDS, "architecture": MAX_DESIGN_ROUNDS}.get(gate, MAX_PR_ROUNDS)


def _decision_outcomes(records: list[dict]) -> dict[int, dict]:
    """The console's reading of each human_decision record, by id(record): {"verdict"}, plus
    "stories" (per-story outcomes) for an answer at the stories gate.

    A send-back in the last round of its gate (story rounds for the story gate, design
    rounds for the architecture gate, the human's own PR send-backs for the PR gate) has no
    round left, so the dev team treats it as a rejection (gate_logic's *_send_back_outcome):
    "rejected" here.
    """
    out = {}
    shown: list[dict] = []  # the stories the stories gate showed last
    locked: dict[str, dict] = {}
    args: dict = {}
    multi = False  # the story gate of the current task is submit_stories
    pr_backs = 0  # the human's PR send-backs so far in the current task
    for r, _build, story, design in _rounds(records):
        if _is_new_task(r):
            shown, locked, multi, pr_backs = [], {}, False, 0
        if r["event"] == "tool_call" and r.get("tool") in ("submit_stories", "submit_story"):
            args = _args(r)
            multi = r.get("tool") == "submit_stories"
        elif _pending(r, "submit_stories"):
            shown = _proposal(args, _result(r), locked)["stories"]
        if r["event"] != "human_decision":
            continue
        gate = r.get("gate")
        # The PR gate's round is the human's: 1 + their send-backs so far.
        rounds = {"story": story, "architecture": design}.get(gate, pr_backs + 1)
        if gate == "story" and multi:
            outcome = stories_outcome(r, shown, rounds_left(rounds or None, MAX_STORY_ROUNDS))
            for s, o in zip(shown, outcome["stories"], strict=True):
                if o["verdict"] in ("approved", "approved_edited"):
                    locked[s["id"]] = s
            out[id(r)] = outcome
            continue
        v = verdict(r)
        if v == "sent_back" and not rounds_left(rounds or None, _cap(gate)):
            v = "rejected"
        if v == "sent_back" and gate not in ("story", "architecture"):
            pr_backs += 1
        out[id(r)] = {"verdict": v}
    return out


def _decision_verdicts(records: list[dict]) -> dict[int, str]:
    """The console verdict of each human_decision record, by id(record)."""
    return {k: v["verdict"] for k, v in _decision_outcomes(records).items()}


def _multi_version(number: int, ts, shown: dict) -> dict:
    """A story version from one opening of the stories gate."""
    first = shown["stories"][0] if shown["stories"] else story_item({}, 0)
    return {"version": number, "proposed_at": ts,
            "user_story": first["user_story"], "acceptance_criteria": first["acceptance_criteria"],
            "out_of_scope": first["out_of_scope"], "verdict": "pending", "comment": "",
            "decided_at": None, "final_text": format_stories(shown["feature_summary"], shown["stories"]),
            "feature_summary": shown["feature_summary"],
            "stories": [{**s, "decision": None, "verdict": "pending", "comment": "", "edited": ""}
                        for s in shown["stories"]],
            "plain_language_warnings": shown["plain_language_warnings"],
            "size_warnings": shown["size_warnings"], "multi": True}


def _old_version(number: int, ts, args: dict) -> dict:
    """A story version from a submit_story call (the single-story gate)."""
    return {"version": number, "proposed_at": ts,
            "user_story": " ".join(_items(args.get("user_story"))),
            "acceptance_criteria": _items(args.get("acceptance_criteria")),
            "out_of_scope": "; ".join(_items(args.get("out_of_scope"))),
            "verdict": "pending", "comment": "", "decided_at": None,
            "final_text": gate_logic.format_story(args.get("user_story"), args.get("acceptance_criteria"),
                                                  args.get("out_of_scope")),
            "feature_summary": "", "stories": [_old_story(args)], "plain_language_warnings": [],
            "size_warnings": [], "multi": False}


def _decide(version: dict, record: dict, outcome: dict, locked: dict[str, dict]) -> None:
    """Puts a story-gate answer on its version, and locks the stories it approved."""
    payload = _payload(record)
    version["verdict"] = outcome["verdict"]
    version["comment"] = str(payload.get("comment") or "").strip()
    version["decided_at"] = record.get("ts")
    if version["multi"] and "stories" in outcome:
        for s, o in zip(version["stories"], outcome["stories"], strict=True):
            s.update(decision=o["decision"], verdict=o["verdict"], comment=o["comment"], edited=o["edited"])
            if o["verdict"] in ("approved", "approved_edited"):
                locked[s["id"]] = {k: v for k, v in s.items()
                                   if k not in ("decision", "verdict", "comment", "edited")}
    elif version["verdict"] == "approved_edited":
        version["final_text"] = str(payload.get("edited_story")).strip()


def stories(records: list[dict]) -> list[dict]:
    """Every story version Code Analysis proposed, with the human's verdict.

    Stories gate (submit_stories): each opening (a pending result) is a version with its
    "stories"; the next story-gate human_decision decides each story. Older trails
    (submit_story): each call is a version of one story, S1; a gated tool is called twice
    for one proposal (once to ask, once on the answer), so a call that repeats the
    still-pending version's arguments is the same version. "user_story",
    "acceptance_criteria" and "out_of_scope" are the first story's, for older clients.
    """
    versions: list[dict] = []
    outcomes = _decision_outcomes(records)
    args: dict = {}
    call_ts = None
    locked: dict[str, dict] = {}
    for r in records:
        if _is_new_task(r):
            locked = {}
        if r["event"] == "tool_call" and r.get("tool") == "submit_stories":
            args, call_ts = _args(r), r.get("ts")
        elif _pending(r, "submit_stories"):
            versions.append(_multi_version(len(versions) + 1, call_ts or r.get("ts"),
                                           _proposal(args, _result(r), locked)))
        elif r["event"] == "tool_call" and r.get("tool") == "submit_story":
            version = _old_version(len(versions) + 1, r.get("ts"), _args(r))
            last = versions[-1] if versions else None
            same = last and all(last[k] == version[k] for k in ("user_story", "acceptance_criteria",
                                                                "out_of_scope"))
            if same and not last["multi"] and last["verdict"] == "pending":
                continue
            versions.append(version)
        elif r["event"] == "human_decision" and r.get("gate") == "story":
            pending = [v for v in versions if v["verdict"] == "pending"]
            if pending:
                _decide(pending[-1], r, outcomes[id(r)], locked)
    for v in versions:
        if not v.pop("multi"):
            s = v["stories"][0]
            s.update(decision=None, verdict=v["verdict"], comment=v["comment"],
                     edited=v["final_text"] if v["verdict"] == "approved_edited" else "")
    return versions


def decisions(records: list[dict]) -> list[dict]:
    """The human decisions of one run, in order. An answer at the stories gate also has
    "stories": [{id, decision, verdict, comment}]."""
    outcomes = _decision_outcomes(records)
    out = []
    for r in records:
        if r["event"] != "human_decision":
            continue
        o = outcomes[id(r)]
        row = {"ts": r.get("ts"), "gate": r.get("gate"), "verdict": o["verdict"],
               "comment": str(_payload(r).get("comment") or "").strip()}
        if "stories" in o:
            row["stories"] = [{k: s[k] for k in ("id", "decision", "verdict", "comment")}
                              for s in o["stories"]]
        out.append(row)
    return out


# ---------------------------------------------------------------- tests, PR, changes


def tests(records: list[dict]) -> list[dict]:
    """Every run_tests result, with per-test counts and failures when the repo reports them,
    and "cases" ([{test, outcome}]) when it reports each test case."""
    out = []
    for r in records:
        if r["event"] != "tool_result" or r.get("tool") != "run_tests":
            continue
        result = _result(r)
        counts = result.get("tests") if isinstance(result.get("tests"), dict) else {}
        failures = counts.get("failures") if isinstance(counts.get("failures"), list) else []
        row = {
            "ts": r.get("ts"), "agent": r.get("agent"),
            "status": result.get("status") or r.get("status"),
            "total": counts.get("total"), "passed": counts.get("passed"),
            "failed": counts.get("failed"), "skipped": counts.get("skipped"),
            "failures": [{"test": str(f.get("test", "")), "message": str(f.get("message", ""))}
                         for f in failures if isinstance(f, dict)],
            "duration_ms": r.get("duration_ms"),
        }
        if isinstance(counts.get("cases"), list):
            row["cases"] = [{"test": str(c.get("test", "")), "outcome": str(c.get("outcome", ""))}
                            for c in counts["cases"] if isinstance(c, dict)]
        out.append(row)
    return out


def _current_task(records: list[dict]) -> list[dict]:
    """The records from the last run_start that started a task."""
    starts = [i for i, r in enumerate(records) if _is_new_task(r)]
    return records[starts[-1]:] if starts else records


def _is_test_path(path: str) -> bool:
    return any(part.lower().startswith("test") for part in PurePosixPath(path.replace("\\", "/")).parts)


def pr_tests(records: list[dict]) -> dict:
    """The PR gate's "tests" block for the current task: "latest" (the last run_tests result,
    as tests() gives it, or None), "fresh" (no edit_file, create_file or edit_new_test call
    after it) and "new_test_files" (files create_file made whose path has a test part)."""
    current = _current_task(records)
    ran = [i for i, r in enumerate(current) if r["event"] == "tool_result" and r.get("tool") == "run_tests"]
    latest = tests(current[ran[-1]:ran[-1] + 1])[0] if ran else None
    fresh = bool(ran) and not any(r["event"] == "tool_call" and r.get("tool") in EDIT_TOOLS
                                  for r in current[ran[-1] + 1:])
    created, asked = [], ""
    for r in current:
        if r.get("tool") != "create_file":
            continue
        if r["event"] == "tool_call":
            asked = str(_args(r).get("path") or "")
        elif r["event"] == "tool_result" and str(r.get("status")) == "success":
            path = str(_result(r).get("path") or asked)
            if path and _is_test_path(path) and path not in created:
                created.append(path)
    return {"latest": latest, "fresh": fresh, "new_test_files": created}


def dropped_stories(records: list[dict]) -> list[dict]:
    """Every story a human dropped at the story review in the current task, as
    [{id, title}], each id once, in the order dropped (a send-back in the last round is a
    drop). The PR review shows them so the reviewer can check they are not in the change."""
    out: dict[str, dict] = {}
    for v in stories(_current_task(records)):
        for s in v["stories"]:
            if s.get("verdict") == "dropped" and s["id"] not in out:
                out[s["id"]] = {"id": s["id"], "title": str(s.get("title") or "")}
    return list(out.values())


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
    """Which gate the trail itself shows waiting ("story", "architecture", "pr" or None),
    for when ADK cannot be asked: a gate tool's pending result, or a PR call that asked for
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
        kind = GATE_TOOLS.get(r.get("tool"))
        if event == "tool_result" and kind in ("story", "architecture"):
            return kind if str(r.get("status")) == "pending" else None
        if event == "tool_result" and kind == "pr":
            text = json.dumps(_result(r)).lower()
            return "pr" if "confirmation" in text and not _result(r).get("pr_url") else None
        if event in ("tool_call", "tool_result") and kind is None:
            return None
    return None


# A gate nobody answered for this long is expired: it cannot be answered, and it does not
# keep a new run from starting. A paused run holds the team's one clone, and an answer days
# later would act on a clone other runs have used since. GATE_TTL_HOURS overrides it.
GATE_TTL_HOURS = 24.0


def last_activity(records: list[dict], session: dict | None) -> datetime | None:
    """When the run last did anything: the later of the trail's last record and the ADK
    session's lastUpdateTime (epoch seconds). None when neither says."""
    times = []
    for r in reversed(records):
        try:
            when = datetime.fromisoformat(str(r.get("ts")))
        except ValueError:
            continue
        times.append(when if when.tzinfo else when.replace(tzinfo=UTC))
        break
    stamp = (session or {}).get("lastUpdateTime")
    if isinstance(stamp, (int, float)) and not isinstance(stamp, bool) and stamp > 0:
        times.append(datetime.fromtimestamp(stamp, UTC))
    return max(times) if times else None


def gate_expired(records: list[dict], session: dict | None, now: datetime,
                 ttl_hours: float = GATE_TTL_HOURS) -> bool:
    """Whether an open gate has waited longer than ttl_hours. Unknown age is not expired:
    without a time to go by, the gate stays answerable as before."""
    since = last_activity(records, session)
    return since is not None and (now - since).total_seconds() > ttl_hours * 3600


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
    then the story (or stories)."""
    hint = str(hint or "")
    return hint.split("\n\n", 1)[1].strip() if "\n\n" in hint else hint.strip()


def story_gate(feature_summary: str, stories: list[dict], warnings: list[str], text: str,
               size_warnings: list[str] | None = None) -> dict:
    """The gate's "story" object. user_story, acceptance_criteria and out_of_scope are the
    first story's, for older clients. size_warnings name stories that still have more
    acceptance criteria than gate_logic.MAX_CRITERIA_PER_STORY ("S1: 3 acceptance criteria")."""
    first = stories[0] if stories else story_item({}, 0)
    return {"feature_summary": feature_summary, "stories": stories,
            "plain_language_warnings": warnings, "size_warnings": list(size_warnings or []),
            "text": text,
            "user_story": first["user_story"], "acceptance_criteria": first["acceptance_criteria"],
            "out_of_scope": first["out_of_scope"]}


def _diagram(*candidates) -> dict | None:
    """The first candidate that is a drawable architecture diagram, checked by the dev team's
    own rule (gate_logic.normalize_diagram), or None. An older trail has none."""
    if not hasattr(gate_logic, "normalize_diagram"):
        return None
    for value in candidates:
        drawn, _ = gate_logic.normalize_diagram(value)
        if drawn:
            return drawn
    return None


def _architecture(design_impact, summary, files, docs_diff, diagram=None) -> dict:
    return {"design_impact": bool(design_impact), "summary": _text(summary),
            "files": [str(f) for f in files] if isinstance(files, list) else [],
            "docs_diff": str(docs_diff or ""), "diagram": diagram}


def _gate(kind: str, tool: str, call_id, **parts) -> dict:
    """A gate object with its "story", "architecture" or "pr" part (the others None);
    "tool" is the gate tool's name (submit_story marks an older gate)."""
    return {"kind": kind, "tool": tool, "call_id": call_id, "story": parts.get("story"),
            "architecture": parts.get("architecture"), "pr": parts.get("pr")}


def gate_from_session(session: dict) -> dict | None:
    """The open gate of an ADK session (see SPEC.md "The gate object"), or None."""
    call = pending_confirmation(session)
    if not call:
        return None
    args = call.get("args") or {}
    original = args.get("originalFunctionCall") or {}
    tool = original.get("name")
    kind = GATE_TOOLS.get(tool)
    if kind is None:
        return None
    oargs = original.get("args") or {}
    confirmation = args.get("toolConfirmation") or {}
    hint = confirmation.get("hint") or ""
    shown = confirmation.get("payload") if isinstance(confirmation.get("payload"), dict) else {}
    if tool == "submit_story":
        story = story_gate("", [_old_story(oargs)], [], _story_text(hint) or gate_logic.format_story(
            oargs.get("user_story"), oargs.get("acceptance_criteria"), oargs.get("out_of_scope")))
        return _gate(kind, tool, call.get("id"), story=story)
    if kind == "story":
        found = _proposal(oargs, shown, {})
        story = story_gate(found["feature_summary"], found["stories"], found["plain_language_warnings"],
                           _story_text(hint) or format_stories(found["feature_summary"], found["stories"]),
                           found["size_warnings"])
        return _gate(kind, tool, call.get("id"), story=story)
    if kind == "architecture":
        def pick(key):
            return shown.get(key) if key in shown else oargs.get(key)
        return _gate(kind, tool, call.get("id"), architecture=_architecture(
            pick("design_impact"), pick("summary"), shown.get("files"), shown.get("docs_diff"),
            _diagram(shown.get("diagram"), oargs.get("diagram"))))
    pr = {"title": str(oargs.get("title") or ""), "body": str(oargs.get("body") or "")}
    return _gate(kind, tool, call.get("id"), pr=pr)


def design(records: list[dict]) -> dict | None:
    """The latest design the Architecture agent submitted in the session's current task, for
    the Architecture drawer: {round, design_impact, summary, files, diagram, verdict}, where
    verdict is the human's answer (approved, sent_back, rejected) or "pending". None when
    no design was submitted."""
    current = _current_task(records)
    outcomes = _decision_outcomes(current)
    found, args, opened = None, {}, 0
    for r in current:
        if r["event"] == "tool_call" and r.get("tool") == "submit_architecture":
            args = _args(r)
        elif _pending(r, "submit_architecture"):
            opened += 1
            result = _result(r)
            found = {"round": opened, **_architecture(
                result.get("design_impact", args.get("design_impact")),
                result.get("summary") or args.get("summary"), result.get("files"),
                result.get("docs_diff"), _diagram(result.get("diagram"), args.get("diagram"))),
                "verdict": "pending"}
        elif r["event"] == "human_decision" and r.get("gate") == "architecture" and found:
            found["verdict"] = outcomes[id(r)]["verdict"]
    return found


def _last_call(records: list[dict], tool: str) -> dict:
    calls = [r for r in records if r["event"] == "tool_call" and r.get("tool") == tool]
    return _args(calls[-1]) if calls else {}


def gate_from_trail(records: list[dict]) -> dict | None:
    """The open gate as the trail shows it, for when ADK cannot be asked. It has no
    call_id, so it cannot be answered until ADK is reachable."""
    kind = trail_gate(records)
    if kind is None:
        return None
    if kind == "story":
        tool = next((r.get("tool") for r in reversed(records)
                     if r["event"] == "tool_result" and GATE_TOOLS.get(r.get("tool")) == "story"), None)
        versions = stories(records)
        story = None
        if versions:
            v = versions[-1]
            story = story_gate(v["feature_summary"],
                               [{k: s[k] for k in ("id", "title", "user_story", "acceptance_criteria",
                                                   "out_of_scope", "technical_notes", "locked")}
                                for s in v["stories"]],
                               v["plain_language_warnings"], v["final_text"], v["size_warnings"])
        return _gate(kind, tool, None, story=story)
    if kind == "architecture":
        result = next((_result(r) for r in reversed(records) if _pending(r, "submit_architecture")), {})
        args = _last_call(records, "submit_architecture")
        return _gate(kind, "submit_architecture", None, architecture=_architecture(
            result.get("design_impact", args.get("design_impact")),
            result.get("summary") or args.get("summary"), result.get("files"), result.get("docs_diff"),
            _diagram(result.get("diagram"), args.get("diagram"))))
    args = _last_call(records, "commit_and_open_pr")
    pr = {"title": str(args.get("title") or ""), "body": str(args.get("body") or ""),
          "tests": pr_tests(records)}
    return _gate(kind, "commit_and_open_pr", None, pr=pr)


def with_rounds(gate: dict | None, records: list[dict]) -> dict | None:
    """The gate with what the trail adds: "round", "max_rounds" and "can_send_back"; for the
    story gate "version", the story version waiting in the current task; for the PR gate
    "pr.tests" (pr_tests) and "pr.dropped" (dropped_stories).

    The PR gate counts the human's own rounds (pr_round: Code Review's rounds never use
    them up), the story gate story rounds, the architecture gate design rounds.
    can_send_back is False in the last round: a send-back there has no round to go to, so
    the console offers approve (or edit) and reject only. An unknown round (no
    trail) is None and allows a send-back."""
    if not gate:
        return gate
    extra = {}
    kind = gate.get("kind")
    build, story, design = _current_rounds(records)
    if kind == "story":
        rounds, cap = story or None, MAX_STORY_ROUNDS
        extra["version"] = len(stories(_current_task(records))) or None
    elif kind == "architecture":
        rounds, cap = design or None, MAX_DESIGN_ROUNDS
    else:
        rounds, cap = pr_round(records), MAX_PR_ROUNDS
        if isinstance(gate.get("pr"), dict):
            extra["pr"] = {**gate["pr"], "tests": pr_tests(records),
                           "dropped": dropped_stories(records)}
    return {**gate, "round": rounds, "max_rounds": cap, "can_send_back": rounds_left(rounds, cap), **extra}


ACTIONS = ("approve", "edit", "send_back", "reject", "decide")
# The actions each gate accepts. "story_one" is the single-story gate of older runs
# (submit_story, or a gate with no "tool").
GATE_ACTIONS = {"story": ("decide", "approve", "reject"),
                "story_one": ("approve", "edit", "send_back", "reject"),
                "architecture": ("approve", "send_back", "reject"),
                "pr": ("approve", "send_back", "reject")}


def _response(gate: dict, confirmed: bool, payload: dict) -> dict:
    return {"functionResponse": {"id": gate.get("call_id"), "name": CONFIRMATION,
                                 "response": {"confirmed": confirmed, "payload": payload}}}


def _no_round(gate: dict, what: str, then: str) -> ValueError:
    used = f"{gate.get('round')} of {gate.get('max_rounds')} used"
    return ValueError(f"No {what} round is left ({used}), {then}")


def _story_decisions(gate: dict, decisions, comment: str) -> list[dict]:
    """The decisions for a stories-gate answer, checked: one per story that is not locked."""
    stories_ = (gate.get("story") or {}).get("stories") or []
    open_ids = [s["id"] for s in stories_ if not s.get("locked")]
    locked = {s["id"] for s in stories_ if s.get("locked")}
    if not isinstance(decisions, list) or (not decisions and (open_ids or not stories_)):
        raise ValueError("decisions is required: one per story that is not locked")
    out: dict[str, dict] = {}
    for d in decisions:
        if not isinstance(d, dict):
            raise ValueError("each decision must be an object: {id, decision, comment?, edited?}")
        sid, choice = str(d.get("id") or "").strip(), str(d.get("decision") or "").strip()
        note, edited = str(d.get("comment") or "").strip(), str(d.get("edited") or "").strip()
        if choice not in STORY_CHOICES:
            raise ValueError(f"{sid or 'a story'}: decision must be one of {', '.join(STORY_CHOICES)}")
        if sid in locked:
            raise ValueError(f"{sid} was approved in an earlier round and is locked: leave it out")
        if stories_ and sid not in open_ids:
            raise ValueError(f"No story {sid or '(no id)'} at this gate")
        if sid in out:
            raise ValueError(f"{sid} has more than one decision")
        if choice == "send_back" and not note:
            raise ValueError(f"{sid}: a comment is required to send it back")
        if choice == "send_back" and gate.get("can_send_back") is False:
            raise _no_round(gate, "story", f"so {sid} cannot be sent back: approve, edit or drop it")
        if choice == "edit" and not edited:
            raise ValueError(f"{sid}: edited text is required to edit it")
        out[sid] = {"id": sid, "decision": choice, "comment": note,
                    "edited": edited if choice == "edit" else ""}
    missing = [i for i in open_ids if i not in out]
    if missing:
        raise ValueError(f"A decision is missing for {', '.join(missing)}")
    return list(out.values())


def answer_part(gate: dict, action: str, comment: str = "", edited_story: str = "",
                decisions=None) -> dict:
    """The functionResponse part that answers an open gate (SPEC.md "Answering").

    Stories gate: decide -> confirmed with {decisions, comment} (one decision per story
    that is not locked); approve -> decide with every story approved; reject -> not
    confirmed, no comment.
    Architecture gate: approve -> confirmed with {comment}; send_back -> not confirmed with
    comment (required, a round left); reject -> not confirmed, no comment.
    PR gate and the single-story gate of older runs: approve -> confirmed; edit (story
    only) -> confirmed with edited_story (required); send_back -> not confirmed with comment
    (required); reject -> not confirmed, no comment.

    Raises:
        ValueError: an unknown action or one the gate does not take, or a rule broken.
    """
    comment, edited = str(comment or "").strip(), str(edited_story or "").strip()
    if action not in ACTIONS:
        raise ValueError(f"action must be one of {', '.join(ACTIONS)}")
    kind = gate.get("kind")
    key = "story_one" if kind == "story" and gate.get("tool") != "submit_stories" else kind
    allowed = GATE_ACTIONS.get(key, GATE_ACTIONS["pr"])  # an unknown kind answers like the PR gate
    if kind == "pr" and action == "edit":
        raise ValueError("The PR gate cannot be edited: approve, send back with a reason, or reject")
    if action not in allowed:
        name = {"story": "stories", "story_one": "story", "architecture": "architecture"}.get(key, "PR")
        raise ValueError(f"The {name} gate does not take {action}: use {', '.join(allowed)}")
    if key == "story":
        if action == "reject":
            return _response(gate, False, {"decisions": [], "comment": ""})
        if action == "approve":
            shown = (gate.get("story") or {}).get("stories") or []
            open_ids = [s["id"] for s in shown if not s.get("locked")]
            decisions = [{"id": i, "decision": "approve", "comment": "", "edited": ""} for i in open_ids]
            return _response(gate, True, {"decisions": decisions, "comment": comment})
        return _response(gate, True, {"decisions": _story_decisions(gate, decisions, comment),
                                      "comment": comment})
    if action == "send_back" and not comment:
        raise ValueError("A comment is required to send it back")
    if action == "send_back" and gate.get("can_send_back") is False:
        if key == "story_one":
            raise _no_round(gate, "story", "so the story cannot be sent back for revision: approve, "
                                           "edit and approve, or reject")
        if key == "architecture":
            raise _no_round(gate, "design", "so the design cannot be sent back: approve or reject")
        raise _no_round(gate, "PR review", "so it cannot be sent back to Coding: approve or reject")
    if key == "architecture":
        return _response(gate, action == "approve", {"comment": "" if action == "reject" else comment})
    if action == "edit" and not edited:
        raise ValueError("edited_story is required to edit and approve")
    confirmed = action in ("approve", "edit")
    payload = {"comment": "" if action == "reject" else comment,
               "edited_story": edited if action == "edit" else ""}
    return _response(gate, confirmed, payload)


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
        return WAITING.get(gate["kind"], f"waiting_{gate['kind']}")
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
    made = {stage: [] for stage in GATE_STAGE.values()}
    for d in decisions(records):
        made[GATE_STAGE.get(d["gate"], "story_gate")].append(d)
    waiting = {GATE_STAGE[kind] for kind, name in WAITING.items() if run_status == name}
    active = current_agent(records) if run_status == "running" else None
    terminal = run_status in TERMINAL
    keys = [key for key, _ in STAGES]
    out = []
    for i, (key, label) in enumerate(STAGES):
        if key in made:
            # A gate with no answer that later agents ran past was skipped (an older run with
            # no architecture review).
            passed = any(started[k] for k in keys[i + 1:])
            state = _gate_state(made[key], key in waiting, terminal or passed)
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
    return GATE_AGENT.get(kind, "code_review")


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
    build, story, design = _current_rounds(records)
    if not running:
        active_tool = None
    if active_tool:
        tools[active_tool]["active"] = True
    by_status = {name: kind for kind, name in WAITING.items()}
    kind = (gate or {}).get("kind") or by_status.get(run_status) or (
        run_status.removeprefix("waiting_") if run_status.startswith("waiting_") else None)
    waiting = _gate_agent(records, kind) if kind else None
    spent = {row["agent"]: row for row in usage(records, prices or {})["by_agent"]}
    started, errored = defaultdict(int), set()
    for r in records:
        if r["event"] == "agent_start":
            started[r.get("agent")] += 1
        elif r["event"] == "agent_error":
            errored.add(r.get("agent"))
    names = [*LEAF_AGENTS, *(a for a in started if a and a not in LEAF_AGENTS and a not in CONTAINER_AGENTS)]
    loops = {"define_story": {"round": story, "max_rounds": MAX_STORY_ROUNDS},
             "define_design": {"round": design, "max_rounds": MAX_DESIGN_ROUNDS},
             "build_and_verify": {"round": build, "max_rounds": MAX_BUILD_ROUNDS}}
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
                        # An older trail has no design rounds: its architect's turns serve.
                        "rounds": ((loops[loop]["round"] or started[name]) if loop and started[name]
                                   else started[name]),
                        "turns": started[name]}
    return {"agents": agents, "tools": tools, "active_agent": active_agent, "active_tool": active_tool,
            "loops": loops}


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
        "design": design(records),
        "decisions": decisions(records),
        "changes": changes(records),
        "graph_state": graph_state(records, out["status"], live.get("gate"), prices),
        "messages": messages(records),
        "messages_source": "trail",
        "max_seq": max_seq(records),
    })
    return out


def all_stories(runs: dict[str, list[dict]]) -> list[dict]:
    """Every story version across runs, newest first, each with its "stories" (an older
    single-story version is a list of one)."""
    out = []
    for run_id, records in runs.items():
        run_task = task(records)
        for v in stories(records):
            out.append({"run_id": run_id, "task": run_task, "version": v["version"],
                        "verdict": v["verdict"], "user_story": v["user_story"],
                        "acceptance_criteria": v["acceptance_criteria"],
                        "out_of_scope": v["out_of_scope"], "comment": v["comment"],
                        "proposed_at": v["proposed_at"], "decided_at": v["decided_at"],
                        "final_text": v["final_text"], "feature_summary": v["feature_summary"],
                        "stories": v["stories"],
                        "plain_language_warnings": v["plain_language_warnings"],
                        "size_warnings": v["size_warnings"]})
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
