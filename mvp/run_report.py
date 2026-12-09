"""Turn one run's audit trail into a readable report: what each agent did, in order, which
tests passed and failed, what the humans decided, and what it cost in tokens.

Usage, from mvp/:
  python run_report.py <session_id>             # reads runs/<session_id>.jsonl
  python run_report.py runs/s-1234abcd.jsonl --out report.md

The trail is written by dev_team/audit.py. Standard library only.
"""

import argparse
import json
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

RUNS = Path(__file__).resolve().parent / "runs"


def load(source: str) -> list[dict]:
    """Records from a session id or a .jsonl path, in order. Lines that are not JSON are skipped.

    Args:
        source: a session id (looked up in runs/) or a path to a .jsonl file.
    """
    path = Path(source)
    if not path.suffix:
        path = RUNS / f"{source}.jsonl"
    records = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            records.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return sorted(records, key=lambda r: r.get("seq", 0))


def _secs(ms) -> str:
    return "" if ms is None else f"{ms / 1000:.1f}s"


def _count(value) -> int:
    """A token count, or 0 for anything that is not one (missing, or masked by an older trail)."""
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def _clock(ts: str) -> str:
    try:
        return datetime.fromisoformat(ts).strftime("%H:%M:%S")
    except (TypeError, ValueError):
        return "?"


def _tests_line(result: dict) -> str:
    """One line for a run_tests result: per-test counts when the repo wrote a JUnit report,
    else the pass/fail status alone."""
    tests = result.get("tests") if isinstance(result, dict) else None
    status = result.get("status", "?") if isinstance(result, dict) else "?"
    if isinstance(tests, dict) and "total" in tests:
        return (f"{status}: {tests['passed']} passed, {tests['failed']} failed, "
                f"{tests['skipped']} skipped of {tests['total']}")
    return status


def _agents(records: list[dict]) -> list[str]:
    """Each agent: how many turns, how long, and its tokens."""
    durations, turns = defaultdict(int), defaultdict(int)
    tokens = defaultdict(lambda: [0, 0])
    for r in records:
        if r["event"] == "agent_end" and r.get("duration_ms") is not None:
            durations[r["agent"]] += r["duration_ms"]
            turns[r["agent"]] += 1
        elif r["event"] == "model_call":
            tokens[r.get("agent", "?")][0] += _count(r.get("prompt_tokens"))
            tokens[r.get("agent", "?")][1] += _count(r.get("output_tokens"))
    out = ["## Agents", "", "| Agent | Turns | Time | Prompt tokens | Output tokens |",
           "|---|---|---|---|---|"]
    for agent in dict.fromkeys(r["agent"] for r in records if r["event"] == "agent_start"):
        t = tokens.get(agent, [0, 0])
        out.append(f"| {agent} | {turns.get(agent, 0)} | {_secs(durations.get(agent))} | {t[0]} | {t[1]} |")
    out.append(f"| **total** | | | {sum(t[0] for t in tokens.values())} | "
               f"{sum(t[1] for t in tokens.values())} |")
    return out


def _verdict(record: dict) -> str:
    """What a human decision did, in the gate's own terms: a story rejected with a comment
    was sent back to be revised, not stopped, and an edited story was approved as edited."""
    payload = record.get("payload") if isinstance(record.get("payload"), dict) else {}
    if record.get("confirmed"):
        return "approved with an edited story" if payload.get("edited_story") else "approved"
    if record.get("gate") == "story" and payload.get("comment"):
        return "sent back"
    return "rejected"


def _decisions(records: list[dict]) -> list[str]:
    """Every human decision at either gate, with its comment."""
    out = ["## Human decisions", ""]
    decisions = [r for r in records if r["event"] == "human_decision"]
    if not decisions:
        out.append("None recorded.")
    for r in decisions:
        payload = r.get("payload") if isinstance(r.get("payload"), dict) else {}
        comment = payload.get("comment") or ""
        out.append(f"- {_clock(r['ts'])} **{r.get('gate')} gate: {_verdict(r)}**"
                   + (f": {comment}" if comment else ""))
    return out


def _test_runs(records: list[dict]) -> list[str]:
    """Every run_tests result, with each failing test named when the repo reports them."""
    out = ["## Test runs", ""]
    runs = [r for r in records if r["event"] == "tool_result" and r.get("tool") == "run_tests"]
    if not runs:
        out.append("None.")
    for r in runs:
        result = r.get("result") if isinstance(r.get("result"), dict) else {}
        out.append(f"- {_clock(r['ts'])} {r.get('agent')}: {_tests_line(result)}")
        tests = result.get("tests") if isinstance(result.get("tests"), dict) else {}
        for failure in tests.get("failures", []):
            out.append(f"  - FAILED `{failure.get('test')}`: {failure.get('message', '')}")
    return out


def _row(r: dict) -> tuple | None:
    """One timeline row (agent, what, result), or None for records the timeline skips."""
    event, agent = r["event"], r.get("agent", "")
    if event in ("agent_start", "agent_end"):
        what = "started" if event == "agent_start" else "finished"
        return agent, what, _secs(r.get("duration_ms"))
    if event == "tool_result":
        is_tests = r.get("tool") == "run_tests"
        result = _tests_line(r.get("result") or {}) if is_tests else (r.get("status") or "")
        return agent, f"`{r.get('tool')}`", f"{result} {_secs(r.get('duration_ms'))}".strip()
    if event == "human_decision":
        return agent, f"**human: {r.get('gate')} gate**", _verdict(r)
    if event.endswith("_error"):
        return agent, f"**{event}**", str(r.get("error", ""))[:200]
    if event in ("run_start", "run_end"):
        return "", event.replace("_", " "), ""
    return None


def render(records: list[dict]) -> str:
    """The Markdown report for one session's records.

    Args:
        records: the session's audit records, as load() returns them.
    """
    if not records:
        return "# Run report\n\nThe audit trail is empty.\n"
    tasks = [r.get("task", "") for r in records if r["event"] == "run_start" and r.get("task")]
    out = ["# Run report", "", f"**Task:** {tasks[0] if tasks else '(not recorded)'}",
           f"**From** {records[0].get('ts', '?')} **to** {records[-1].get('ts', '?')}", ""]
    out += _agents(records) + [""] + _decisions(records) + [""] + _test_runs(records)
    out += ["", "## Timeline", "", "| Time | Agent | What | Result |", "|---|---|---|---|"]
    for r in records:
        row = _row(r)
        if row:
            out.append(f"| {_clock(r['ts'])} | {row[0]} | {row[1]} | {row[2]} |".replace("\n", " "))
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Readable report of one dev_team run.")
    parser.add_argument("source", help="a session id (from runs/) or a path to a .jsonl file")
    parser.add_argument("--out", help="write the report here instead of printing it")
    args = parser.parse_args(argv)
    try:
        report = render(load(args.source))
    except FileNotFoundError as e:
        print(f"No audit trail: {e.filename}", file=sys.stderr)
        return 1
    if args.out:
        Path(args.out).write_text(report, encoding="utf-8")
        print(f"Wrote {args.out}")
    else:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        print(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
