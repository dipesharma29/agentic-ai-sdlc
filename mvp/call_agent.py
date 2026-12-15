"""Send a task to the dev team over ADK's REST API and print what it did.

Usage:
  python call_agent.py "The About link on the home page is broken. Fix it."
  python call_agent.py --approve <session_id>   # approve what is pending (every story,
                                               # the design or the PR)
  python call_agent.py --reject  <session_id>   # reject it: the run stops
  python call_agent.py --reject  <session_id> --comment "Also handle paging"
                                               # send it back to revise (at the story gate:
                                               # every open story, or only --story S2)
  python call_agent.py --approve <session_id> --story S2 --edit "As a ..., I want ..."
                                               # story gate: approve S2 with edited text;
                                               # --story may be left out if one story is open
  python call_agent.py --approve <session_id> --edit-file story.txt
  python call_agent.py --reject  <session_id> --comment-file comment.txt
                                               # the same, with the text read from a file:
                                               # no quoting problems for long or quoted text

Each agent step is printed as it happens. A run takes minutes; leave it running.
Pressing Ctrl+C disconnects, and ADK then stops the run.

Optional environment variables:
  AGENT_APP  which ADK app to use (default dev_team)
  AGENT_URL  where ADK is running (default http://localhost:8000)
  AGENT_USER the ADK user the session belongs to (default dipesh). Sessions started in the
             ADK web UI belong to "user"; set AGENT_USER=user to answer their gates here,
             e.g. with --comment or --edit, which the web UI cannot send.
"""

import json
import os
import sys
import urllib.request
import uuid
from pathlib import Path

BASE = os.getenv("AGENT_URL", "http://localhost:8000").rstrip("/")
APP, USER = os.getenv("AGENT_APP", "dev_team"), os.getenv("AGENT_USER", "dipesh")

# Windows consoles default to cp1252, which cannot print characters such as the rupee sign.
sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def post(path, body):
    req = urllib.request.Request(BASE + path, method="POST", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as r:
        return json.loads(r.read() or b"null")


def stream(session_id, parts):
    """Run the team and yield each event as ADK produces it (server-sent events)."""
    body = {"app_name": APP, "user_id": USER, "session_id": session_id,
            "new_message": {"role": "user", "parts": parts}}
    req = urllib.request.Request(BASE + "/run_sse", method="POST", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json",
                                          "Accept": "text/event-stream"})
    # The timeout is per read: the longest silence allowed, e.g. a slow test run.
    with urllib.request.urlopen(req, timeout=900) as r:
        for raw in r:
            line = raw.decode("utf-8", "replace").strip()
            if line.startswith("data:"):
                yield json.loads(line[5:])


def run(session_id, parts):
    """Run the team, printing each step. Returns the approval it stops for, if any."""
    pending = None
    for e in stream(session_id, parts):
        if e.get("error"):
            print(f"\n[error] {e['error']}")
        for p in (e.get("content") or {}).get("parts", []):
            if p.get("functionCall"):
                fc = p["functionCall"]
                if fc["name"] == "adk_request_confirmation":
                    pending = fc
                    original = fc["args"].get("originalFunctionCall", {})
                    hint = (fc["args"].get("toolConfirmation") or {}).get("hint", "")
                    print(f"\n>>> APPROVAL NEEDED for {original.get('name')}:")
                    # The story gate's hint holds the story itself; the PR gate's is generic.
                    if original.get("name") in ("submit_story", "submit_stories") and hint:
                        print(hint)
                    else:
                        print(json.dumps(original.get("args", {}))[:600])
                else:
                    print(f"[tool call] {fc['name']}({json.dumps(fc.get('args', {}))[:200]})")
            elif p.get("functionResponse"):
                resp = json.dumps(p["functionResponse"].get("response", {}))
                print(f"   -> {p['functionResponse']['name']}: {resp[:200]}")
            elif p.get("text"):
                print(f"\n[agent] {p['text']}")
    return pending


def pending_approval(session: dict) -> dict | None:
    """The latest approval request in a session that nobody has answered yet, or None."""
    asked, answered = [], set()
    for e in session.get("events", []):
        for p in (e.get("content") or {}).get("parts", []):
            call, response = p.get("functionCall") or {}, p.get("functionResponse") or {}
            if call.get("name") == "adk_request_confirmation":
                asked.append(call)
            if response.get("name") == "adk_request_confirmation":
                answered.add(response.get("id"))
    waiting = [c for c in asked if c.get("id") not in answered]
    return waiting[-1] if waiting else None


OPTIONS = {"--comment": "comment", "--edit": "edited_story",
           "--comment-file": "comment", "--edit-file": "edited_story", "--story": "story"}


def gate_payload(options: list[str]) -> dict:
    """The payload a gate answer carries, from the options after the session id.

    --comment and --edit take the text itself; --comment-file and --edit-file read it from a
    UTF-8 file, which avoids shell quoting (Windows PowerShell 5.1 splits arguments that
    contain double quotes).

    Raises:
        ValueError: an unknown option, a missing value, or the same field given twice.
        OSError: a file that cannot be read.
    """
    if len(options) % 2 or any(o not in OPTIONS for o in options[::2]):
        raise ValueError("Options are --comment, --edit, --comment-file, --edit-file and "
                         "--story, each followed by one value")
    payload = {"comment": "", "edited_story": ""}
    seen = set()
    for option, value in zip(options[::2], options[1::2], strict=True):
        field = OPTIONS[option]
        if field in seen:
            raise ValueError(f"The {field} was given twice")
        seen.add(field)
        text = Path(value).read_text(encoding="utf-8-sig") if option.endswith("-file") else value
        payload[field] = text.strip()
    return payload


def stories_answer(confirmed: bool, options: dict, call: dict) -> tuple[bool, dict]:
    """(confirmed, payload) for the stories gate (submit_stories), which decides per story.

    --approve approves every open story; with --edit, the story in --story (or the only
    open one) is approved with that text. --reject with a comment sends every open story
    back, or only the one in --story. --reject alone rejects the whole set: the run stops.

    Raises:
        ValueError: an option the gate cannot use, or an unknown or missing story id.
    """
    shown = ((call.get("args") or {}).get("toolConfirmation") or {}).get("payload") or {}
    open_ids = [str(s.get("id")) for s in shown.get("stories") or []
                if isinstance(s, dict) and s.get("id") and not s.get("locked")]
    story = options.get("story", "").upper()
    comment, edited = options.get("comment", ""), options.get("edited_story", "")
    if story and story not in open_ids:
        raise ValueError(f"No open story {story} at this gate; open: {', '.join(open_ids) or 'none'}")
    if not confirmed:
        if edited:
            raise ValueError("--edit goes with --approve")
        if not comment:
            if story:
                raise ValueError("--story with --reject needs --comment: it sends that story back")
            return False, {"decisions": [], "comment": ""}
        targets = [story] if story else open_ids
        decisions = [{"id": i, "decision": "send_back" if i in targets else "approve",
                      "comment": comment if i in targets else "", "edited": ""} for i in open_ids]
        return True, {"decisions": decisions, "comment": ""}
    if edited and not story:
        if len(open_ids) != 1:
            raise ValueError("--edit needs --story when more than one story is open: "
                             + ", ".join(open_ids))
        story = open_ids[0]
    if story and not edited:
        raise ValueError("--story with --approve needs --edit")
    decisions = [{"id": i, "decision": "edit" if i == story else "approve", "comment": "",
                  "edited": edited if i == story else ""} for i in open_ids]
    return True, {"decisions": decisions, "comment": comment}


def answer_payload(confirmed: bool, options: dict, call: dict) -> tuple[bool, dict]:
    """(confirmed, payload) for the gate in call. Only the stories gate uses --story."""
    tool = ((call.get("args") or {}).get("originalFunctionCall") or {}).get("name")
    if tool == "submit_stories":
        return stories_answer(confirmed, options, call)
    if options.get("story"):
        raise ValueError("--story is only for the stories gate")
    return confirmed, {"comment": options.get("comment", ""),
                       "edited_story": options.get("edited_story", "")}


def print_next_steps(session_id: str) -> None:
    """The commands that answer the gate the run stopped at: bare, one per line, so a whole
    line can be copied into a terminal and run."""
    print("\nTo approve, run:")
    print(f"python call_agent.py --approve {session_id}")
    print("To reject and stop the run, run (add --comment \"...\" to send it back instead):")
    print(f"python call_agent.py --reject {session_id}")


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__.strip())
    if sys.argv[1] in ("--approve", "--reject"):
        if len(sys.argv) < 3:
            sys.exit(f"{sys.argv[1]} needs a session id. See: python call_agent.py")
        session_id = sys.argv[2]
        with urllib.request.urlopen(f"{BASE}/apps/{APP}/users/{USER}/sessions/{session_id}") as r:
            session = json.loads(r.read())
        call = pending_approval(session)
        if not call:
            sys.exit("No approval is waiting in that session: it was already answered, or the "
                     "run is still going. Answering twice would replay the run.")
        confirmed = sys.argv[1] == "--approve"
        try:
            confirmed, payload = answer_payload(confirmed, gate_payload(sys.argv[3:]), call)
        except (ValueError, OSError) as e:
            sys.exit(f"{e}. See: python call_agent.py")
        answer = {"functionResponse": {"id": call["id"], "name": "adk_request_confirmation",
                                       "response": {"confirmed": confirmed, "payload": payload}}}
        if run(session_id, [answer]):
            print_next_steps(session_id)
        return

    session_id = "s-" + uuid.uuid4().hex[:8]
    post(f"/apps/{APP}/users/{USER}/sessions/{session_id}", {})
    print(f"session: {session_id}\ntask: {sys.argv[1]}\n")
    if run(session_id, [{"text": sys.argv[1]}]):
        print_next_steps(session_id)


if __name__ == "__main__":
    main()
