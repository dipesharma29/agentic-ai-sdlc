"""Decisions behind the dev team's gates, with no ADK in sight.

The callbacks and tools in gates.py are thin: they read ADK's context, call these
functions, and write the result back. Keeping the logic here, on the standard library
alone, lets CI test it without installing ADK.
"""

import re
from datetime import UTC, datetime

STORY_VERDICT = "story_verdict"
REVIEW_VERDICT = "review_verdict"
APPROVED = "approved"
REJECTED = "rejected"
CHANGES_REQUESTED = "changes_requested"
# A human's reason for sending the pull request back. The Coding, Testing and Code Review
# prompts read it for the rest of the run.
PR_FEEDBACK = "pr_feedback"
# Set when the human sends the PR back; cleared when the next Coding round starts. While
# set, the Code Review agent cannot approve again in the turn the human just answered.
PR_SENT_BACK = "pr_sent_back"
# The number of the build round under way (1, 2, ...), set when each Coding turn starts.
BUILD_ROUND = "build_round"
# Build rounds (Coding -> Testing -> Code Review) have two limits, counted apart, so the
# Code Review agent can never use up the human's send-backs:
# - MAX_REVIEW_ROUNDS: rounds that start without a human send-back (the first round, and
#   each one after Code Review asked for changes). One more is refused: the run stops.
# - MAX_PR_SEND_BACKS: a human's send-backs at the PR review. One more is a rejection.
# The build LoopAgent's max_iterations is their sum, so ADK never ends a round code allows.
MAX_REVIEW_ROUNDS = 3
MAX_PR_SEND_BACKS = 2
MAX_BUILD_ROUNDS = MAX_REVIEW_ROUNDS + MAX_PR_SEND_BACKS
# How many build rounds of each kind have started, and how many times a human sent the
# pull request back.
REVIEW_ROUNDS = "review_rounds"
PR_SEND_BACKS = "pr_send_backs"
REVIEW_ROUNDS_USED = (f"Code Review did not approve the change in {MAX_REVIEW_ROUNDS} rounds, "
                      "so the run stops. Nothing was pushed.")
# Story rounds: how many times the story gate opened for a human in this run. Counted
# when submit_stories opens the gate, not per Code Analysis turn: a send-back is often
# revised inside the same turn, and counting turns left it in round 1 for ever.
STORY_ROUND = "story_round"
# Set while submit_stories waits for a human; cleared when the answer comes back.
STORY_ASKED = "story_asked"
# The story LoopAgent's max_iterations, and the cap on story rounds: a human can send
# stories back twice, and the third version can only be approved, edited or dropped. A
# send-back in the last round has no round left: the stories sent back are dropped.
MAX_STORY_ROUNDS = 3
STORY_DIR = "docs/stories"
# 1 to MAX_STORIES small stories per request.
MAX_STORIES = 5
# Times per story round that submit_stories refuses stories for technical wording. After
# that it accepts them and shows the findings to the human as warnings.
MAX_JARGON_REFUSALS = 2
JARGON_REFUSALS = "jargon_refusals"
# At most this many acceptance criteria per story, so each story is small enough for a
# product owner to accept on its own. 1, as the product owner asked on 15 December: every
# rule is a story with its own acceptance criterion ("a pet that does not exist gives a
# clear not-found message" is a story of its own, not a second criterion of a bigger one).
# submit_stories refuses a bigger story up to MAX_SPLIT_REFUSALS times per story round;
# after that it lets it through and shows the human a size warning, so a run can never be
# stuck on it (a request with more rules than MAX_STORIES cannot meet both limits).
MAX_CRITERIA_PER_STORY = 1
MAX_SPLIT_REFUSALS = 2
SPLIT_REFUSALS = "split_refusals"
# Every story approved so far (a list of story dicts). Approved stories are locked: a later
# round puts them back with their approved text, whatever the agent sends.
APPROVED_STORIES = "approved_stories"
STORY_IDS_LOCKED = "story_ids_locked"
# Stories a human dropped in this run. A later submit_stories leaves them out.
STORY_IDS_DROPPED = "story_ids_dropped"
# The same stories as {id, title, acceptance_criteria}, for the build scope and the PR body.
DROPPED_STORIES = "dropped_stories"
# What the builders may build, written by code when the story loop ends approved: the
# approved story ids, and every dropped story they must leave out. The plan and the
# analysis are model text written before the human decided, so they can still name a
# dropped story; this block is the record that settles it.
BUILD_SCOPE = "build_scope"
# The architecture review: same shape as the story gate, one design per run.
DESIGN_VERDICT = "design_verdict"
DESIGN_FEEDBACK = "design_feedback"
DESIGN_ROUND = "design_round"
DESIGN_ASKED = "design_asked"
APPROVED_DESIGN = "approved_design"
MAX_DESIGN_ROUNDS = 2
# The last run_tests result of the run, for the PR body's test section.
LAST_TESTS = "last_tests"
# The pull request this run opened ({branch, pr_url}). A second commit_and_open_pr in the
# same run (ADK can run an approved tool twice) returns it instead of touching GitHub.
PR_OPENED = "pr_opened"
DESIGN_NOT_SUBMITTED = "The Architecture agent did not submit its design for review."
# The agent/ branch this run works on, recorded by code once the Orchestrator is done. Every
# agent after it may touch the clone only on this branch: all runs share one clone, and a
# run paused at a gate must never read, change or push another run's work.
RUN_BRANCH = "run_branch"
# Per agent turn (an agent within one round), counted in code, never left to the prompt:
# model calls and test runs. Measured on every recorded run to 18 December 2026, a normal
# turn used at most 32 model calls and 7 test runs (Coding); one stuck turn used 137 and
# 40, about 12M prompt tokens. The limits are about twice the normal maximum.
MAX_MODEL_CALLS_PER_TURN = 60
MAX_TEST_RUNS_PER_TURN = 10
MODEL_CALLS = "model_calls"
TEST_RUNS = "test_runs"
# The round each agent's turn belongs to. Agents not listed have one turn per run.
_TURN_ROUND = {"code_analysis": STORY_ROUND, "architecture": DESIGN_ROUND,
               "coding": BUILD_ROUND, "testing": BUILD_ROUND, "code_review": BUILD_ROUND}

# State keys that belong to one run. Cleared when a new run starts, so an approval left
# in a reused session can never satisfy a gate in the next run.
RUN_KEYS = (STORY_VERDICT, REVIEW_VERDICT, "story_feedback", "approved_story",
            "run_blocked", "lessons", PR_FEEDBACK, PR_SENT_BACK, BUILD_ROUND,
            STORY_ROUND, STORY_ASKED, APPROVED_STORIES, STORY_IDS_LOCKED, STORY_IDS_DROPPED,
            DROPPED_STORIES, BUILD_SCOPE,
            JARGON_REFUSALS, SPLIT_REFUSALS,
            DESIGN_VERDICT, DESIGN_FEEDBACK, DESIGN_ROUND, DESIGN_ASKED, APPROVED_DESIGN,
            LAST_TESTS, RUN_BRANCH, MODEL_CALLS, TEST_RUNS, REVIEW_ROUNDS, PR_SEND_BACKS,
            PR_OPENED)


def branch_action(run_branch, current: str, clean: bool) -> tuple[str, str | None]:
    """What to do before an agent touches the clone: ("ok", None) on the run's own branch;
    ("switch", None) when another branch is checked out but nothing is uncommitted, so the
    run's branch can be checked out again; ("refuse", why) otherwise.

    Args:
        run_branch: state RUN_BRANCH; anything but a non-empty string means none recorded.
        current: the branch the clone is on.
        clean: whether the clone has no uncommitted changes.
    """
    if not isinstance(run_branch, str) or not run_branch:
        return "refuse", ("This run has no recorded working branch: it started before runs "
                          "were tied to their own branch, or its branch was never created. "
                          "Nothing in the clone may be read, changed or pushed for it. Stop "
                          "and report that a new run must be started.")
    if current == run_branch:
        return "ok", None
    if clean:
        return "switch", None
    return "refuse", (f"The clone is on '{current}' with uncommitted changes from another run, "
                      f"not on this run's branch '{run_branch}'. Another run is using the "
                      "clone. Stop and report that this run must wait until that run is done.")


def turn_key(agent: str, state: dict) -> str:
    """The key of an agent's current turn for MODEL_CALLS and TEST_RUNS: the agent and the
    round it is in, e.g. "coding:2". Agents with no round use round 0."""
    value = state.get(_TURN_ROUND.get(agent, ""))
    round_no = value if isinstance(value, int) and not isinstance(value, bool) else 0
    return f"{agent}:{round_no}"


def count_turn(counts, key: str, limit: int) -> tuple[dict, bool]:
    """(updated counts, allowed) for one more call in the turn named key. A call over the
    limit is not counted and not allowed.

    Args:
        counts: the state dict of counts per turn; anything but a dict counts as empty.
        key: from turn_key.
        limit: the most calls allowed in one turn.
    """
    counts = dict(counts) if isinstance(counts, dict) else {}
    used = counts.get(key)
    used = used if isinstance(used, int) and not isinstance(used, bool) else 0
    if used >= limit:
        return counts, False
    counts[key] = used + 1
    return counts, True


def pr_outcome(confirmed: bool, payload) -> tuple[str, str]:
    """Turn a human's answer at the pull-request gate into (verdict, comment).

    Approve to push and open the PR. Reject with a comment to send the work back to the
    Coding agent for another round. Reject with no comment to stop the run.

    Args:
        confirmed: whether the human approved.
        payload: the dict the human sent back; may hold "comment".
    """
    data = payload if isinstance(payload, dict) else {}
    comment = str(data.get("comment") or "").strip()
    if confirmed:
        return APPROVED, comment
    if comment:
        return CHANGES_REQUESTED, comment
    return REJECTED, comment


def rounds_left(build_round, max_rounds: int = MAX_REVIEW_ROUNDS) -> bool:
    """Whether another build round can still run after the current one.

    Args:
        build_round: the round under way (state BUILD_ROUND). Unknown (None or not an int)
            counts as rounds left, the behaviour before rounds were counted.
        max_rounds: the build loop's max_iterations.
    """
    if not isinstance(build_round, int) or isinstance(build_round, bool):
        return True
    return build_round < max_rounds


def pr_send_back_outcome(verdict: str, comment: str, send_backs,
                         max_send_backs: int = MAX_PR_SEND_BACKS) -> tuple[str, str]:
    """(verdict, comment) for a PR-gate answer, given how many times a human already sent
    this run's pull request back.

    A send-back beyond max_send_backs is a rejection: the run stops, and the human's reason
    is kept as the rejection's comment. Code Review's own rounds do not count here. Every
    other answer is returned unchanged.
    """
    if verdict == CHANGES_REQUESTED and not rounds_left(send_backs, max_send_backs):
        return REJECTED, comment
    return verdict, comment


def next_build_round(state: dict) -> tuple[dict, bool]:
    """(the state changes for a build round that is starting, whether it may run).

    A round that follows a human's send-back is the human's round; any other is a Code
    Review round, and one beyond MAX_REVIEW_ROUNDS may not run. BUILD_ROUND counts every
    round either way.
    """
    done = state.get(BUILD_ROUND)
    updates = {BUILD_ROUND: (done if isinstance(done, int) else 0) + 1}
    if state.get(PR_SENT_BACK):
        updates[PR_SENT_BACK] = None
        return updates, True
    reviews = state.get(REVIEW_ROUNDS)
    reviews = (reviews if isinstance(reviews, int) else 0) + 1
    if reviews > MAX_REVIEW_ROUNDS:
        return {"run_blocked": REVIEW_ROUNDS_USED}, False
    updates[REVIEW_ROUNDS] = reviews
    return updates, True


def pr_state_updates(verdict: str, comment: str) -> dict:
    """The state changes a PR-gate verdict makes.

    Only a send-back changes anything. Setting the review verdict to changes requested is
    what keeps the build loop going: end_loop_if_approved escalates (ends the loop) only on
    an approved verdict, so the LoopAgent starts another Coding -> Testing -> Code Review
    round. An approval or a plain rejection leaves the verdict approved, so the loop ends
    as before: with the PR opened, or with nothing pushed.

    Args:
        verdict: from pr_outcome.
        comment: the human's reason.
    """
    if verdict != CHANGES_REQUESTED:
        return {}
    return {REVIEW_VERDICT: CHANGES_REQUESTED, PR_FEEDBACK: comment, PR_SENT_BACK: True}


def _items(value) -> list[str]:
    """A model may send a list where a string was asked for, or the other way round."""
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [str(v).strip() for v in value if str(v).strip()]
    return [line.strip(" -*\t") for line in str(value).splitlines() if line.strip(" -*\t")]


def format_story(user_story, acceptance_criteria, out_of_scope) -> str:
    """The story as one block of text, the form stored, shown and handed to later agents.
    Accepts a string or a list for every field, because a model may send either.

    Args:
        user_story: "As a ..., I want ..., so that ...".
        acceptance_criteria: one testable criterion per item.
        out_of_scope: what this change must not touch.
    """
    story = " ".join(_items(user_story))
    criteria = "\n".join(f"- {c}" for c in _items(acceptance_criteria))
    scope = "; ".join(_items(out_of_scope))
    return (f"USER STORY: {story or 'not given'}\n"
            f"ACCEPTANCE CRITERIA:\n{criteria or '- none given'}\n"
            f"OUT OF SCOPE: {scope or 'nothing stated'}")


def blocked_reason(state: dict, needs_story: bool, needs_design: bool = False) -> str | None:
    """Why a later agent must not run, or None if it may.

    Args:
        state: the session state.
        needs_story: True for every agent after the story gate.
        needs_design: True for every agent after the architecture review.
    """
    if state.get("run_blocked"):
        return str(state["run_blocked"])
    if needs_story and state.get(STORY_VERDICT) != APPROVED:
        verdict = state.get(STORY_VERDICT) or "no decision"
        return f"The user stories were not approved ({verdict}), so no code may be changed."
    if needs_design and state.get(DESIGN_VERDICT) != APPROVED:
        verdict = state.get(DESIGN_VERDICT) or "no decision"
        return f"The design was not approved ({verdict}), so no code may be changed."
    return None


# ---------- the architecture diagram ----------

# What the Architecture agent sends with its design: the application's parts and the links
# between them, each part marked new, changed or existing. The console draws it at the
# architecture review. It is a picture for the reviewer, not a guardrail: anything that
# cannot be drawn is dropped with a warning, and never stops a run.
DIAGRAM_STATUSES = ("new", "changed", "existing")
MAX_DIAGRAM_PARTS = 20
MAX_DIAGRAM_LINKS = 40
_DIAGRAM_ID = re.compile(r"[^a-z0-9_-]+")


def _clip(value, limit: int) -> str:
    return " ".join(_items(value))[:limit].strip()


def normalize_diagram(diagram) -> tuple[dict | None, list[str]]:
    """(the diagram as {"parts": [...], "links": [...]}, warnings), or (None, warnings) when
    there is nothing to draw.

    A part is {id, name, kind, status}; a link is {source, target, label}. Accepts pydantic
    models or dicts. A part without a name, a repeated id, a link to an unknown part or to
    itself, and anything past the size limits is dropped, with a warning; an unknown status
    is "existing".
    """
    data = diagram.model_dump() if hasattr(diagram, "model_dump") else diagram
    if not isinstance(data, dict):
        return None, ([] if data is None else ["The diagram was not an object, so it was left out."])
    warnings, parts, ids = [], [], set()
    for item in data.get("parts") or []:
        raw = item.model_dump() if hasattr(item, "model_dump") else item
        if not isinstance(raw, dict):
            continue
        name = _clip(raw.get("name"), 60)
        if not name:
            warnings.append("A part without a name was left out.")
            continue
        pid = _DIAGRAM_ID.sub("_", _clip(raw.get("id"), 40).lower()).strip("_") or \
            _DIAGRAM_ID.sub("_", name.lower()).strip("_")[:40]
        if pid in ids:
            warnings.append(f"Part id {pid!r} was used twice; the second was left out.")
            continue
        if len(parts) >= MAX_DIAGRAM_PARTS:
            warnings.append(f"Only the first {MAX_DIAGRAM_PARTS} parts are drawn.")
            break
        status = _clip(raw.get("status"), 20).lower() or "existing"
        if status not in DIAGRAM_STATUSES:
            warnings.append(f"Part {pid!r} had an unknown status {status!r}; shown as existing.")
            status = "existing"
        ids.add(pid)
        parts.append({"id": pid, "name": name, "kind": _clip(raw.get("kind"), 20).lower(),
                      "status": status})
    links, seen = [], set()
    for item in data.get("links") or []:
        raw = item.model_dump() if hasattr(item, "model_dump") else item
        if not isinstance(raw, dict):
            continue
        source = _DIAGRAM_ID.sub("_", _clip(raw.get("source"), 40).lower()).strip("_")
        target = _DIAGRAM_ID.sub("_", _clip(raw.get("target"), 40).lower()).strip("_")
        if source not in ids or target not in ids or source == target:
            warnings.append(f"A link from {source or '?'} to {target or '?'} does not join two "
                            "different parts; it was left out.")
            continue
        label = _clip(raw.get("label"), 40)
        if (source, target, label) in seen:
            continue
        if len(links) >= MAX_DIAGRAM_LINKS:
            warnings.append(f"Only the first {MAX_DIAGRAM_LINKS} links are drawn.")
            break
        seen.add((source, target, label))
        links.append({"source": source, "target": target, "label": label})
    return ({"parts": parts, "links": links} if parts else None), warnings


# ---------- the architecture review ----------

def design_outcome(confirmed: bool, payload, design_round,
                   max_rounds: int = MAX_DESIGN_ROUNDS) -> tuple[str, str]:
    """(verdict, comment) for a human's answer at the architecture review.

    Approve; send back with a comment while a round is left; reject with no comment to
    stop the run. A send-back in the last round is a rejection that keeps the comment.
    """
    verdict, comment = pr_outcome(confirmed, payload)
    return pr_send_back_outcome(verdict, comment, design_round, max_rounds)


def design_turn_end(state: dict) -> tuple[bool, str | None]:
    """What happens when an Architecture turn ends: (end the design loop, run_blocked).

    A turn paused for the human changes nothing. A turn that ends with no verdict never
    called submit_architecture, so the run is blocked (unless it already was, or the
    story was never approved). The loop goes on only after a send-back.
    """
    if state.get(DESIGN_ASKED):
        return False, None
    verdict = state.get(DESIGN_VERDICT)
    blocked = None
    if verdict is None and blocked_reason(state, needs_story=True) is None:
        blocked = DESIGN_NOT_SUBMITTED
    return verdict != CHANGES_REQUESTED, blocked


# ---------- several small stories ----------

STORY_FIELDS = ("id", "title", "user_story", "acceptance_criteria", "out_of_scope",
                "technical_notes")
_ID_NUMBER = re.compile(r"^S(\d+)$")


def normalize_stories(stories) -> list[dict]:
    """The agent's stories as plain dicts with every field, ids filled in ("S1", "S2", ...).

    Accepts pydantic models or dicts, and a string or a list for any text field, because a
    model may send either.
    """
    out = []
    for item in stories or []:
        data = item.model_dump() if hasattr(item, "model_dump") else item
        data = data if isinstance(data, dict) else {"user_story": str(data)}
        out.append({
            "id": str(data.get("id") or "").strip().upper(),
            "title": " ".join(_items(data.get("title"))),
            "user_story": " ".join(_items(data.get("user_story"))),
            "acceptance_criteria": _items(data.get("acceptance_criteria")),
            "out_of_scope": "; ".join(_items(data.get("out_of_scope"))),
            "technical_notes": "\n".join(_items(data.get("technical_notes"))),
        })
    used = {s["id"] for s in out if s["id"]}
    n = 0
    for story in out:
        if not story["id"]:
            n += 1
            while f"S{n}" in used:
                n += 1
            story["id"] = f"S{n}"
            used.add(story["id"])
    return out


def _id_key(story: dict) -> tuple:
    m = _ID_NUMBER.match(story["id"])
    return (0, int(m.group(1)), "") if m else (1, 0, story["id"])


def apply_locks(stories: list[dict], locked: list[dict]) -> list[dict]:
    """The stories with every locked (already approved) one put back as approved, added
    back if the agent left it out. Each story gets "locked": bool. Sorted by id."""
    by_id = {s["id"]: {**s, "locked": True} for s in locked or []}
    merged = [by_id.pop(s["id"], None) or {**s, "locked": False} for s in stories]
    return sorted([*merged, *by_id.values()], key=_id_key)


def without_dropped(stories: list[dict], dropped) -> tuple[list[dict], list[str]]:
    """(the stories without those a human dropped earlier in the run, the ids left out)."""
    gone = {str(i).upper() for i in dropped or []}
    return [s for s in stories if s["id"] not in gone], [s["id"] for s in stories if s["id"] in gone]


def check_stories(stories: list[dict], max_stories: int = MAX_STORIES) -> str | None:
    """Why this set of stories cannot go to a human, or None if it can."""
    if stories and all(s.get("locked") for s in stories):
        return ("Every story you sent was already approved, so there is nothing for a human "
                "to decide. Send the stories that were sent back, revised, with their ids.")
    if not 1 <= len(stories) <= max_stories:
        return (f"Send 1 to {max_stories} stories, not {len(stories)}. Split or merge them "
                "so each is small and independent.")
    ids = [s["id"] for s in stories]
    dupes = sorted({i for i in ids if ids.count(i) > 1})
    if dupes:
        return f"Each story needs its own id; repeated: {', '.join(dupes)}."
    empty = [s["id"] for s in stories if not s["user_story"]]
    if empty:
        return f"Stories with no user_story: {', '.join(empty)}."
    return None


# A 3-digit number is a status code only when it is a common one or sits next to a status
# word, and never when it is money, a quantity with a unit, or part of a larger number.
_STATUS_CODES = {"200", "201", "204", "301", "302", "400", "401", "403", "404", "409", "422",
                 "500", "502", "503"}
_NUMBER = re.compile(r"(?<![\w.,$\u20ac\u00a3\u00a5\u20b9])[1-5]\d\d(?!\w|[.,]\d)")
_STATUS_BEFORE = re.compile(r"\b(?:status|code|error|response|returns?|returned|http)\W{1,3}$",
                            re.IGNORECASE)
_STATUS_AFTER = re.compile(r"^\W{1,3}(?:status|code|error|response)\b", re.IGNORECASE)
_UNIT_AFTER = re.compile(
    r"^\s?(?:%|percent\b|ms\b|milliseconds?\b|s\b|secs?\b|seconds?\b|mins?\b|minutes?\b"
    r"|hours?\b|days?\b|weeks?\b|months?\b|years?\b|kb\b|mb\b|gb\b|euros?\b|dollars?\b"
    r"|pounds?\b|rupees?\b|eur\b|usd\b|gbp\b|inr\b)", re.IGNORECASE)
_JARGON = (
    re.compile(r"\b(?:GET|POST|PUT|PATCH|DELETE)\b"),
    re.compile(r"\b(?:https?|status codes?|endpoints?|json|apis?|payloads?|query parameters?)\b",
               re.IGNORECASE),
    re.compile(r"`"),
    re.compile(r"\b\w+\.(?:py|js|ts|json|md|yaml|yml|toml)\b"),
    re.compile(r"\b[A-Za-z][A-Za-z0-9]*(?:_[A-Za-z0-9]+)+\b"),
    re.compile(r"\b[a-z]{2,}[A-Z][A-Za-z0-9]*\b"),  # camelCase, but not iPhone or eBay
    re.compile(r"(?<![\w/])/[a-z0-9_{}-]+/[\w{}/-]*"),  # URL paths such as /pets/7
)


def _status_codes(text: str) -> list[str]:
    """3-digit numbers that read as status codes."""
    found = []
    for m in _NUMBER.finditer(text):
        before, after = text[:m.start()], text[m.end():]
        if _UNIT_AFTER.match(after):
            continue
        if m.group(0) in _STATUS_CODES or _STATUS_BEFORE.search(before) or _STATUS_AFTER.match(after):
            found.append(m.group(0))
    return found


def jargon(text: str) -> list[str]:
    """Technical terms a product owner should not have to read, each once."""
    text = str(text or "")
    found = []
    for term in [*(m.group(0) for pattern in _JARGON for m in pattern.finditer(text)),
                 *_status_codes(text)]:
        if term not in found:
            found.append(term)
    return found


def stories_jargon(stories: list[dict]) -> list[str]:
    """Findings like "S2: 'endpoint'" for every story that is not locked. Technical notes
    are never checked: that is where technical detail belongs."""
    findings = []
    for s in stories:
        if s.get("locked"):
            continue
        text = "\n".join([s["title"], s["user_story"], *s["acceptance_criteria"],
                          s["out_of_scope"]])
        findings += [f"{s['id']}: '{term}'" for term in jargon(text)]
    return findings


def criteria_limit(max_criteria: int = MAX_CRITERIA_PER_STORY) -> str:
    """The size limit in words: "one acceptance criterion", or "at most 3 acceptance
    criteria". The tool's docstring and the Code Analysis prompt state it in these words."""
    if max_criteria == 1:
        return "one acceptance criterion"
    return f"at most {max_criteria} acceptance criteria"


def stories_too_big(stories: list[dict], max_criteria: int = MAX_CRITERIA_PER_STORY) -> list[str]:
    """Findings like "S1: 3 acceptance criteria" for every story that is not locked and has
    more than max_criteria acceptance criteria. A locked story was already approved by a
    human, so it is never flagged."""
    return [f"{s['id']}: {len(s['acceptance_criteria'])} acceptance criteria"
            for s in stories
            if not s.get("locked") and len(s["acceptance_criteria"]) > max_criteria]


def add_dropped(dropped: list[dict] | None, ids: list[str], by_id: dict[str, dict]) -> list[dict]:
    """The run's dropped stories ({id, title, acceptance_criteria}) with those in ids added,
    each id once, in the order they were dropped. An id with no story keeps only its id."""
    out = [dict(d) for d in dropped or [] if isinstance(d, dict) and d.get("id")]
    seen = {d["id"] for d in out}
    for i in ids:
        if i in seen:
            continue
        s = by_id.get(i) or {}
        out.append({"id": i, "title": str(s.get("title") or "").strip(),
                    "acceptance_criteria": list(s.get("acceptance_criteria") or [])})
        seen.add(i)
    return out


def _dropped_line(d: dict) -> str:
    line = f"- {d['id']}: {d.get('title') or 'untitled'}"
    criteria = "; ".join(str(c) for c in d.get("acceptance_criteria") or [] if str(c).strip())
    return line + (f" (its criterion: {criteria})" if criteria else "")


def format_build_scope(approved: list[dict], dropped: list[dict] | None) -> str:
    """The build scope the builders read: which story ids to build and, if any, which
    dropped stories to leave out. Written by code from the human's decisions."""
    ids = ", ".join(s["id"] for s in approved) or "none"
    text = f"BUILD ONLY: {ids}. Written by the system from the story review."
    if not dropped:
        return text + "\nNOT TO BUILD: nothing was dropped."
    return (text + "\nNOT TO BUILD: the product owner dropped these stories. Leave them out, "
            "even where the plan or the analysis still mentions them:\n"
            + "\n".join(_dropped_line(d) for d in dropped))


_STORY_ID = re.compile(r"\bS(\d+)\b", re.IGNORECASE)


def without_dropped_lines(text: str, dropped_ids, kept_ids) -> tuple[str, int]:
    """(text without the lines that name a dropped story and no kept one, how many lines
    were taken out). A line that names no story, or also names a kept story, stays: it may
    serve an approved story. Used on the analysis once the stories are decided."""
    gone = {str(i).upper() for i in dropped_ids or []}
    kept = {str(i).upper() for i in kept_ids or []}
    if not gone or not text:
        return text or "", 0
    out, removed = [], 0
    for line in str(text).splitlines():
        named = {f"S{n}" for n in _STORY_ID.findall(line)}
        if named & gone and not named & kept:
            removed += 1
            continue
        out.append(line)
    return "\n".join(out), removed


def format_dropped_section(dropped: list[dict] | None) -> str:
    """The PR body's "Not built" section, or "" if no story was dropped."""
    if not dropped:
        return ""
    return ("## Not built\n\nThe product owner dropped these stories at the story review. "
            "This change must not include them:\n\n"
            + "\n".join(_dropped_line(d) for d in dropped))


def format_stories(feature_summary: str, stories: list[dict]) -> str:
    """Every story as one block of text: the gate's hint and, once approved, approved_story,
    which the later agents read."""
    blocks = [f"FEATURE: {str(feature_summary or '').strip() or 'not given'}"]
    for s in stories:
        block = f"{s['id']}: {s['title'] or 'untitled'}\n" + format_story(
            s["user_story"], s["acceptance_criteria"], s["out_of_scope"])
        if s.get("technical_notes"):
            block += f"\nTECHNICAL NOTES: {s['technical_notes']}"
        blocks.append(block)
    return "\n\n".join(blocks)


_DECISIONS = {"approve": "approve", "approved": "approve", "edit": "edit",
              "send_back": "send_back", "sent_back": "send_back",
              "changes_requested": "send_back", "drop": "drop", "dropped": "drop",
              "reject": "drop", "rejected": "drop"}


def _decision(answer: dict, last_round: bool) -> tuple[str, str, str]:
    """(decision, comment, edited) for one story's answer, after the rules: no decision is
    an approval, an empty edit is an approval, a last-round send-back is a drop. An unknown
    decision word is never an approval: it is a send-back that says so."""
    word = str(answer.get("decision") or "").strip()
    decision = _DECISIONS.get(word.lower(), "send_back") if word else "approve"
    comment = str(answer.get("comment") or "").strip()
    if word and word.lower() not in _DECISIONS:
        comment = "; ".join(x for x in (f"unrecognised decision '{word}'", comment) if x)
    edited = str(answer.get("edited") or "").strip()
    if decision == "edit" and not edited:
        decision = "approve"
    if decision == "send_back" and last_round:
        decision = "drop"
    return decision, comment, edited


def stories_outcome(confirmed: bool, payload, stories: list[dict], story_round,
                    max_rounds: int = MAX_STORY_ROUNDS) -> dict:
    """Turn a human's answer at the story gate into {verdict, approved, sent_back, dropped,
    comment, decisions}.

    Args:
        confirmed: False rejects the whole set and stops the run.
        payload: {"decisions": [{"id", "decision", "comment", "edited"}], "comment"}. A
            story with no decision is approved, so a plain confirmation approves all. An
            unknown decision word is a send-back. "edit" with an empty "edited" is an
            approval.
        stories: from apply_locks; locked stories stay approved whatever the payload says.
        story_round: the round this answer belongs to (state STORY_ROUND).
        max_rounds: a send-back in this round has no round left: it becomes a drop.

    approved holds story dicts (an edit replaces user_story and keeps the proposal as
    proposed_user_story); sent_back holds {"id", "comment"}; dropped holds ids; decisions
    holds {"id", "decision", "comment"} for each story the human decided on (not locked).
    """
    data = payload if isinstance(payload, dict) else {}
    comment = str(data.get("comment") or "").strip()
    if not confirmed:
        return {"verdict": REJECTED, "approved": [], "sent_back": [],
                "dropped": [s["id"] for s in stories], "comment": comment, "decisions": []}
    answers = {}
    for d in data.get("decisions") or []:
        if isinstance(d, dict) and d.get("id"):
            answers[str(d["id"]).strip().upper()] = d
    last_round = not rounds_left(story_round, max_rounds)
    approved, sent_back, dropped, decisions = [], [], [], []
    for s in stories:
        if s.get("locked"):
            approved.append(s)
            continue
        decision, note, edited = _decision(answers.get(s["id"], {}), last_round)
        decisions.append({"id": s["id"], "decision": decision, "comment": note})
        if decision == "approve":
            approved.append(s)
        elif decision == "edit":
            approved.append({**s, "user_story": edited, "proposed_user_story": s["user_story"]})
        elif decision == "send_back":
            sent_back.append({"id": s["id"], "comment": note})
        else:
            dropped.append(s["id"])
    if sent_back:
        verdict = CHANGES_REQUESTED
    elif approved:
        verdict = APPROVED
    else:
        verdict = REJECTED
        comment = comment or "no story was approved"
    return {"verdict": verdict, "approved": approved, "sent_back": sent_back,
            "dropped": dropped, "comment": comment, "decisions": decisions}


def format_test_section(result) -> str:
    """The PR body's "## Test results" section, from the last run_tests result of the run.
    Written by code, so the PR states what really ran."""
    head = "## Test results\n\nFrom the last test run, written by the system.\n\n"
    if not isinstance(result, dict) or not result.get("status"):
        return head + "No tests were run in this run.\n"
    lines = [f"- Result: {result['status']}"
             + (f" (exit code {result['exit_code']})" if "exit_code" in result else "")]
    tests = result.get("tests") if isinstance(result.get("tests"), dict) else {}
    if "total" in tests:
        lines.append(f"- Tests: {tests['total']} total, {tests.get('passed', 0)} passed, "
                     f"{tests.get('failed', 0)} failed, {tests.get('skipped', 0)} skipped")
        failures = tests.get("failures") or []
        if failures:
            lines.append("\nFailing tests:\n")
            lines += [f"- `{f.get('test')}`: {str(f.get('message') or '').splitlines()[0][:200]}"
                      if f.get("message") else f"- `{f.get('test')}`" for f in failures[:50]]
        cases = format_test_cases(tests.get("cases"), tests.get("total"))
        if cases:
            lines.append("\n" + cases)
    elif result.get("message"):
        lines.append(f"- {result['message']}")
    else:
        lines.append("- This repository does not report individual tests.")
    return head + "\n".join(lines) + "\n"


# The PR body's list of test cases stays well inside GitHub's 65,536-character body limit.
MAX_PR_CASES = 300
MAX_PR_CASES_CHARS = 20_000


def format_test_cases(cases, total=None) -> str:
    """Every test case of the last test run, folded, for the PR body: one line per test
    with its outcome, so a reviewer on GitHub sees which tests ran. "" when the repo did
    not report test cases."""
    rows = [c for c in cases or [] if isinstance(c, dict) and str(c.get("test") or "").strip()]
    if not rows:
        return ""
    lines, used = [], 0
    for c in rows[:MAX_PR_CASES]:
        name = str(c["test"]).replace("`", "'")[:300]
        line = f"- {str(c.get('outcome') or 'unknown')}: `{name}`"
        if used + len(line) > MAX_PR_CASES_CHARS:
            break
        lines.append(line)
        used += len(line) + 1
    counted = isinstance(total, int) and not isinstance(total, bool) and total >= len(rows)
    count = total if counted else len(rows)
    if len(lines) < count:
        lines.append(f"- and {count - len(lines)} more, not listed here")
    return ("<details>\n<summary>All " + str(count) + " test cases</summary>\n\n"
            + "\n".join(lines) + "\n\n</details>")


def format_lessons(decisions: list) -> str:
    """Past human decisions as short lines the agents read before planning.

    Args:
        decisions: feedback.store.Decision objects, most relevant first.
    """
    lines = []
    for d in decisions:
        if not d.comment:
            continue
        lines.append(f"- [{d.stage}, {d.decision}, {d.created_at[:10]}] {d.comment}")
    return "\n".join(lines)


def story_file_path(session_id: str) -> str:
    """Repo-relative path of the approved story's file, docs/stories/<session_id>.md.

    The session id comes from a client, so anything but letters, digits, dot, dash and
    underscore is replaced: the name can never leave docs/stories.
    """
    name = re.sub(r"[^A-Za-z0-9._-]", "-", str(session_id or "")).strip(".-") or "session"
    return f"{STORY_DIR}/{name}.md"


def format_story_file(feature_summary: str, stories: list[dict], *, session_id: str,
                      run_id: str, approved_at: datetime) -> str:
    """The approved stories as a Markdown file, committed to the target repo with the change.

    Args:
        feature_summary: what the stories add up to.
        stories: the approved story dicts (stories_outcome's "approved"). An edited one has
            proposed_user_story: the human's text is the story of record, the proposal is
            kept below it.
        session_id: the ADK session the run belongs to.
        run_id: the invocation id, the same run id the feedback store keeps.
        approved_at: when the human approved; written in UTC.
    """
    when = approved_at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    parts = [f"# User stories for session {session_id}\n\n"
             "Approved by a human at the story gate of the AI SDLC dev team. Written by the "
             "system, not by an agent.\n\n"
             f"- Approved at: {when}\n- Run id: {run_id}\n- Session id: {session_id}\n"
             f"- Stories: {', '.join(s['id'] for s in stories) or 'none'}\n\n"
             f"## Feature\n\n{str(feature_summary or '').strip() or 'not given'}\n"]
    for s in stories:
        text = " ".join(_items(s.get("user_story"))) or "not given"
        criteria = "\n".join(f"- {c}" for c in _items(s.get("acceptance_criteria"))) \
            or "- none given"
        scope = "\n".join(f"- {x}" for x in _items(s.get("out_of_scope"))) or "- nothing stated"
        proposed = str(s.get("proposed_user_story") or "").strip()
        block = f"\n## {s.get('id')}: {s.get('title') or 'untitled'}\n\n"
        if proposed:
            # The edit is free text; a fence keeps it verbatim whatever Markdown it holds.
            text = str(s.get("user_story") or "").strip() or "not given"
            fence = "~~~~" if "```" in text else "```"
            block += (f"### User story (edited by the human)\n\n{fence}text\n{text}\n{fence}\n\n"
                      f"As proposed by Code Analysis: {proposed}\n\n")
        else:
            block += f"### User story\n\n{text}\n\n"
        block += (f"### Acceptance criteria\n\n{criteria}\n\n### Out of scope\n\n{scope}\n\n"
                  "### Technical notes (for developers)\n\n"
                  f"{str(s.get('technical_notes') or '').strip() or 'none'}\n")
        parts.append(block)
    return "".join(parts)
