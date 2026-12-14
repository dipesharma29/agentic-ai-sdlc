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
# Build rounds (Coding -> Testing -> Code Review): the build LoopAgent's max_iterations. A
# review's request for changes, or a human sending the PR back with a reason, starts
# another; a send-back in the last round has no round left, so it stops the run instead.
MAX_REVIEW_ROUNDS = 3
# The number of the story round under way (1, 2, ...): how many Code Analysis turns have
# started in this run, not counting a turn resumed after the story gate's answer.
STORY_ROUND = "story_round"
# Set while submit_story waits for a human. The next Code Analysis start is that paused turn
# resuming with the answer, not a new round; the start clears it.
STORY_ASKED = "story_asked"
# Story rounds (Code Analysis + story gate): the story LoopAgent's max_iterations. A human
# sending the story back with a comment starts another; a send-back in the last round has
# no round left, so it stops the run instead.
MAX_STORY_ROUNDS = 2
STORY_DIR = "docs/stories"

# State keys that belong to one run. Cleared when a new run starts, so an approval left
# in a reused session can never satisfy a gate in the next run.
RUN_KEYS = (STORY_VERDICT, REVIEW_VERDICT, "story_feedback", "approved_story",
            "run_blocked", "lessons", PR_FEEDBACK, PR_SENT_BACK, BUILD_ROUND,
            STORY_ROUND, STORY_ASKED)


def story_outcome(confirmed: bool, payload, story: str) -> tuple[str, str, str]:
    """Turn a human's answer at the story gate into (verdict, story, comment).

    Approve as is, approve an edited story, send it back with a comment to revise, or
    reject it with no comment to stop the run.

    Args:
        confirmed: whether the human approved.
        payload: the dict the human sent back; may hold "comment" and "edited_story".
        story: the story the agent proposed.
    """
    data = payload if isinstance(payload, dict) else {}
    comment = str(data.get("comment") or "").strip()
    edited = str(data.get("edited_story") or "").strip()
    if confirmed:
        return APPROVED, edited or story, comment
    if comment:
        return CHANGES_REQUESTED, story, comment
    return REJECTED, story, comment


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


def pr_send_back_outcome(verdict: str, comment: str, build_round,
                         max_rounds: int = MAX_REVIEW_ROUNDS) -> tuple[str, str]:
    """(verdict, comment) for a PR-gate answer, given the build round it came in.

    A send-back in the last build round cannot get another round (the LoopAgent has no
    iterations left), so it is a rejection: the run stops, and the human's reason is kept
    as the rejection's comment. Every other answer is returned unchanged.
    """
    if verdict == CHANGES_REQUESTED and not rounds_left(build_round, max_rounds):
        return REJECTED, comment
    return verdict, comment


def story_send_back_outcome(verdict: str, comment: str, story_round,
                            max_rounds: int = MAX_STORY_ROUNDS) -> tuple[str, str]:
    """(verdict, comment) for a story-gate answer, given the story round it came in.

    The story's twin of pr_send_back_outcome: a send-back in the last story round cannot be
    revised (the story LoopAgent has no iterations left), so it is a rejection that keeps
    the human's comment. Every other answer is returned unchanged.
    """
    return pr_send_back_outcome(verdict, comment, story_round, max_rounds)


def next_story_round(story_round, resuming: bool) -> int:
    """The story round once Code Analysis starts: the same round when the start is the
    paused turn resuming with the gate's answer (state STORY_ASKED), else the next one.

    Args:
        story_round: state STORY_ROUND; anything but an int counts as no round yet.
        resuming: whether the story gate was waiting for a human (STORY_ASKED).
    """
    done = story_round if isinstance(story_round, int) and not isinstance(story_round, bool) else 0
    return done if resuming and done else done + 1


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


def blocked_reason(state: dict, needs_story: bool) -> str | None:
    """Why a later agent must not run, or None if it may.

    Args:
        state: the session state.
        needs_story: True for every agent after the story gate.
    """
    if state.get("run_blocked"):
        return str(state["run_blocked"])
    if needs_story and state.get(STORY_VERDICT) != APPROVED:
        verdict = state.get(STORY_VERDICT) or "no decision"
        return f"The user story was not approved ({verdict}), so no code may be changed."
    return None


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


def format_story_file(story: dict, *, session_id: str, run_id: str, approved_at: datetime,
                      edited_story: str = "") -> str:
    """The approved story as a Markdown file, committed to the target repo with the change.

    Args:
        story: submit_story's arguments as Code Analysis sent them: user_story,
            acceptance_criteria, out_of_scope; a string or a list for each, like format_story.
        session_id: the ADK session the run belongs to.
        run_id: the invocation id, the same run id the feedback store keeps.
        approved_at: when the human approved; written in UTC.
        edited_story: the human's edited story, if they edited it. It is then the story
            of record, and the proposal is kept below it for reference.
    """
    when = approved_at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    edited = str(edited_story or "").strip()
    text = " ".join(_items(story.get("user_story"))) or "not given"
    criteria = "\n".join(f"- {c}" for c in _items(story.get("acceptance_criteria"))) or "- none given"
    scope = "\n".join(f"- {s}" for s in _items(story.get("out_of_scope"))) or "- nothing stated"
    h = "###" if edited else "##"
    proposal = (f"{h} User story\n\n{text}\n\n{h} Acceptance criteria\n\n{criteria}\n\n"
                f"{h} Out of scope\n\n{scope}\n")
    head = (f"# User story for session {session_id}\n\n"
            "Approved by a human at the story gate of the AI SDLC dev team. Written by the "
            "system, not by an agent.\n\n"
            f"- Approved at: {when}\n"
            f"- Run id: {run_id}\n"
            f"- Session id: {session_id}\n"
            f"- Edited by the human: {'yes' if edited else 'no'}\n\n")
    if not edited:
        return head + proposal
    # The edit is free text; a fence keeps it verbatim whatever Markdown it holds.
    fence = "~~~~" if "```" in edited else "```"
    return (head + f"## Approved story (edited by the human)\n\n{fence}text\n{edited}\n"
            f"{fence}\n\n## As proposed by Code Analysis\n\n{proposal}")
