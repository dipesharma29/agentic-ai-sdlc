"""Decisions behind the dev team's gates, with no ADK in sight.

The callbacks and tools in gates.py are thin: they read ADK's context, call these
functions, and write the result back. Keeping the logic here, on the standard library
alone, lets CI test it without installing ADK.
"""

STORY_VERDICT = "story_verdict"
REVIEW_VERDICT = "review_verdict"
APPROVED = "approved"
REJECTED = "rejected"
CHANGES_REQUESTED = "changes_requested"

# State keys that belong to one run. Cleared when a new run starts, so an approval left
# in a reused session can never satisfy a gate in the next run.
RUN_KEYS = (STORY_VERDICT, REVIEW_VERDICT, "story_feedback", "approved_story",
            "run_blocked", "lessons")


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
