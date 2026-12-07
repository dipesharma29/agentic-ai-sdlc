"""Send a task to the Fix Agent over ADK's REST API and print what it did.

Usage:
  python call_agent.py "The About link on the home page is broken. Fix it."
  python call_agent.py --approve <session_id>   # approve what is pending (story or PR)
  python call_agent.py --reject  <session_id>   # reject it
  python call_agent.py --reject  <session_id> --comment "Also handle paging"
                                               # dev_team story: send it back to revise
  python call_agent.py --approve <session_id> --edit "As a ..., I want ..."
                                               # dev_team story: approve an edited story

Optional environment variables:
  AGENT_APP  which agent to use (default fix_agent; e.g. fix_agent_flash)
  AGENT_URL  where ADK is running (default http://localhost:8000)
"""

import json
import os
import sys
import urllib.request
import uuid

BASE = os.getenv("AGENT_URL", "http://localhost:8000").rstrip("/")
APP, USER = os.getenv("AGENT_APP", "fix_agent"), "dipesh"

# Windows consoles default to cp1252, which cannot print characters such as the rupee sign.
sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def post(path, body):
    req = urllib.request.Request(BASE + path, method="POST", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=600) as r:
        return json.loads(r.read() or b"null")


def run(session_id, parts):
    events = post("/run", {"app_name": APP, "user_id": USER, "session_id": session_id,
                           "new_message": {"role": "user", "parts": parts}})
    pending = None
    for e in events:
        for p in (e.get("content") or {}).get("parts", []):
            if p.get("functionCall"):
                fc = p["functionCall"]
                if fc["name"] == "adk_request_confirmation":
                    pending = fc
                    original = fc["args"].get("originalFunctionCall", {})
                    hint = (fc["args"].get("toolConfirmation") or {}).get("hint", "")
                    print(f"\n>>> APPROVAL NEEDED for {original.get('name')}:")
                    # The story gate's hint holds the story itself; the PR gate's is generic.
                    if original.get("name") == "submit_story" and hint:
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


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__.strip())
    if sys.argv[1] in ("--approve", "--reject"):
        if len(sys.argv) < 3:
            sys.exit(f"{sys.argv[1]} needs a session id. See: python call_agent.py")
        session_id = sys.argv[2]
        # Find the pending confirmation call id from the session history.
        with urllib.request.urlopen(f"{BASE}/apps/{APP}/users/{USER}/sessions/{session_id}") as r:
            session = json.loads(r.read())
        call = None
        for e in session.get("events", []):
            for p in (e.get("content") or {}).get("parts", []):
                if (p.get("functionCall") or {}).get("name") == "adk_request_confirmation":
                    call = p["functionCall"]
        if not call:
            sys.exit("No pending approval found in that session.")
        confirmed = sys.argv[1] == "--approve"
        options = sys.argv[3:]
        if len(options) % 2 or any(o not in ("--comment", "--edit") for o in options[::2]):
            sys.exit("Options are --comment \"text\" and --edit \"story\". See: python call_agent.py")
        extra = dict(zip(options[::2], options[1::2], strict=True))
        payload = {"comment": extra.get("--comment", ""), "edited_story": extra.get("--edit", "")}
        run(session_id, [{"functionResponse": {"id": call["id"], "name": "adk_request_confirmation",
                                               "response": {"confirmed": confirmed,
                                                            "payload": payload}}}])
        return

    session_id = "s-" + uuid.uuid4().hex[:8]
    post(f"/apps/{APP}/users/{USER}/sessions/{session_id}", {})
    print(f"session: {session_id}\ntask: {sys.argv[1]}\n")
    if run(session_id, [{"text": sys.argv[1]}]):
        print(f"\nApprove:  python call_agent.py --approve {session_id}")
        print(f"Reject:   python call_agent.py --reject {session_id}")


if __name__ == "__main__":
    main()
