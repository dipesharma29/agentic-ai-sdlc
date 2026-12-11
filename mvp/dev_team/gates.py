"""The dev team's run guards and its first human gate, the user story.

Everything here is enforced in code, not asked for in a prompt:
- a new run starts with no verdicts left over from an earlier run in the same session;
- after the Orchestrator, the work is on an agent/ branch, or the run stops;
- Code Analysis proposes a user story with submit_story, and a human approves it,
  edits it, sends it back with a comment, or rejects it; a send-back in the last story
  round has no round left, so it stops the run;
- no agent after the gate runs unless the story was approved;
- an approved story is written to the target repo as docs/stories/<session_id>.md, so
  the pull request carries it;
- a human who rejects the pull request with a reason sends the work back to Coding for
  another round; with no reason, or with no build round left, the run stops;
- every human decision, at either gate, is saved to the feedback store, and past
  decisions for the same repository are given to the next run as lessons.

The decisions themselves live in gate_logic.py (standard library only, tested in CI).
"""

import functools
import logging
import os
from datetime import UTC, datetime

from google.adk.agents.callback_context import CallbackContext
from google.adk.tools import ToolContext
from google.adk.tools.base_tool import BaseTool
from google.genai import types

from feedback.store import Decision, SqliteFeedbackStore

from . import gate_logic as logic
from . import tools

log = logging.getLogger(__name__)
LESSONS_PER_RUN = 5


@functools.cache
def _feedback_store() -> SqliteFeedbackStore:
    """One SQLite store per process, at FEEDBACK_DB (default mvp/data/feedback.db)."""
    return SqliteFeedbackStore()


def _repo() -> str:
    """The repository the decisions are about: GITHUB_REPO, else the clone's folder name."""
    return os.getenv("GITHUB_REPO") or tools.REPO.name


def _record(stage: str, decision: str, comment: str, story: str, run_id: str) -> bool:
    """Save one human decision. A failure is logged and reported, never raised: losing a
    feedback row must not lose the run."""
    head = tools._git("rev-parse", "--short", "HEAD").stdout.strip()
    try:
        _feedback_store().record(Decision(
            repo=_repo(), stage=stage, decision=decision, comment=comment, story=story,
            run_id=run_id, commit=head,
            agent_models={"team": os.getenv("TEAM_MODEL", "gemini-3.5-flash-lite"),
                          "review": os.getenv("REVIEW_MODEL", "gemini-3.5-flash")}))
        return True
    except Exception:  # noqa: BLE001 - any store failure; the run goes on
        log.exception("Could not record the %s decision", stage)
        return False


# ---------- run guards ----------

def start_run(callback_context: CallbackContext) -> None:
    """before_agent_callback for the Orchestrator: clear the previous run's state and load
    lessons from past human decisions on this repository.

    The Orchestrator runs only at the start of a run, never when a paused run resumes, so
    this never clears an approval the resumed run still needs.
    """
    state = callback_context.state
    for key in logic.RUN_KEYS:
        if state.get(key) is not None:
            state[key] = None
    task = ""
    if callback_context.user_content and callback_context.user_content.parts:
        task = " ".join(p.text or "" for p in callback_context.user_content.parts)
    try:
        past = _feedback_store().recent(_repo(), task, LESSONS_PER_RUN)
    except Exception:  # noqa: BLE001 - no lessons is better than no run
        log.exception("Could not read past feedback")
        past = []
    state["lessons"] = logic.format_lessons(past) or "none yet"


def ensure_branch(callback_context: CallbackContext) -> None:
    """after_agent_callback for the Orchestrator: make sure the work is on an agent/ branch.

    The prompt asks the Orchestrator to create one; this does not rely on it. If it did
    not, a branch is created here, and if that fails the run is stopped.
    """
    branch = tools._current_branch()
    if branch.startswith(tools.BRANCH_PREFIX):
        return None
    created = tools.create_branch(f"task-{callback_context.invocation_id[-8:]}")
    if created.get("status") != "success":
        callback_context.state["run_blocked"] = (
            f"No agent/ branch (on '{branch}'), and creating one failed: "
            f"{created.get('message')}. A human must clean up the clone.")
    return None


def _skip(agent: str, reason: str) -> types.Content:
    return types.Content(role="model", parts=[types.Part(text=f"{agent} did not run. {reason}")])


def require_story_approved(callback_context: CallbackContext) -> types.Content | None:
    """before_agent_callback for every agent after the story gate. Returning content skips
    the agent: no code is changed unless a human approved the story."""
    reason = logic.blocked_reason(callback_context.state.to_dict(), needs_story=True)
    return _skip(callback_context.agent_name, reason) if reason else None


def start_build_round(callback_context: CallbackContext) -> types.Content | None:
    """before_agent_callback for the Coding agent, the first of each build round.

    Applies require_story_approved, counts the round (state build_round, which the PR gate
    reads to know whether a send-back can still get a round), then lifts the hold a PR
    send-back put on approval: from here on, the new round's review may approve again.
    """
    skipped = require_story_approved(callback_context)
    if skipped is None:
        state = callback_context.state
        done = state.get(logic.BUILD_ROUND)
        state[logic.BUILD_ROUND] = (done if isinstance(done, int) else 0) + 1
        if state.get(logic.PR_SENT_BACK):
            state[logic.PR_SENT_BACK] = None
    return skipped


def require_not_blocked(callback_context: CallbackContext) -> types.Content | None:
    """before_agent_callback for Code Analysis: skip it if the run was stopped."""
    reason = logic.blocked_reason(callback_context.state.to_dict(), needs_story=False)
    return _skip(callback_context.agent_name, reason) if reason else None


def start_story_round(callback_context: CallbackContext) -> types.Content | None:
    """before_agent_callback for Code Analysis, the only agent of each story round.

    Applies require_not_blocked, then counts the round (state story_round, which the story
    gate reads to know whether a send-back can still be revised). Unlike Coding, Code
    Analysis is the agent that pauses, so ADK starts it again to resume the paused turn
    with the human's answer; that start is not a new round (state story_asked says so).
    """
    skipped = require_not_blocked(callback_context)
    if skipped is None:
        state = callback_context.state
        resuming = bool(state.get(logic.STORY_ASKED))
        state[logic.STORY_ROUND] = logic.next_story_round(state.get(logic.STORY_ROUND), resuming)
        if resuming:
            state[logic.STORY_ASKED] = None
    return skipped


# ---------- gate 1: the user story ----------

def submit_story(user_story: str, acceptance_criteria: list[str], out_of_scope: str,
                 tool_context: ToolContext) -> dict:
    """Submit the user story for human approval. Call it once, after your analysis. The run
    pauses until a person approves it, edits it, sends it back with a comment, or rejects it.

    Args:
        user_story: one sentence, "As a <role>, I want <capability>, so that <benefit>".
        acceptance_criteria: testable criteria, one per item, in Given/When/Then form.
        out_of_scope: what this change must not touch.
    """
    story = logic.format_story(user_story, acceptance_criteria, out_of_scope)
    confirmation = tool_context.tool_confirmation
    if confirmation is None and tool_context.state.get(logic.STORY_VERDICT) == logic.REJECTED:
        # A rejected story stopped the run; a new proposal must not reopen the gate.
        return {"status": "error", "message": "The story was rejected and the run has stopped. "
                                              "Do not submit another story; end your turn."}
    if confirmation is None:
        tool_context.request_confirmation(
            hint=("Approve this user story before any code is changed. To change it, approve "
                  "with an edited_story. To have it revised, reject with a comment. To stop "
                  "the run, reject with no comment.\n\n" + story),
            payload={"comment": "", "edited_story": ""})
        tool_context.state[logic.STORY_ASKED] = True
        return {"status": "pending", "message": "Waiting for a human to review the story."}

    asked, final_story, comment = logic.story_outcome(
        confirmation.confirmed, confirmation.payload, story)
    # In the last story round there is no round left to revise the story in: the send-back
    # is a rejection, so the run stops instead of skipping every later agent and "finishing".
    verdict, comment = logic.story_send_back_outcome(asked, comment,
                                                     tool_context.state.get(logic.STORY_ROUND))
    recorded = _record("story", verdict, comment, final_story, tool_context.invocation_id)
    state = tool_context.state
    state[logic.STORY_VERDICT] = verdict
    state["story_feedback"] = comment or None
    story_file = None
    if verdict == logic.APPROVED:
        state["approved_story"] = final_story
        edited = final_story if final_story != story else ""
        story_file = _write_story_file(
            logic.format_story_file({"user_story": user_story,
                                     "acceptance_criteria": acceptance_criteria,
                                     "out_of_scope": out_of_scope},
                                    session_id=tool_context.session.id,
                                    run_id=tool_context.invocation_id,
                                    approved_at=datetime.now(UTC), edited_story=edited),
            tool_context.session.id)
    messages = {
        logic.APPROVED: "Approved. This story is now the requirement of record.",
        logic.CHANGES_REQUESTED: "Sent back. Revise the analysis and the story to address "
                                 "the comment, then call submit_story again.",
        logic.REJECTED: "Rejected. Stop: no code will be changed in this run.",
    }
    if verdict != asked:
        messages[logic.REJECTED] = (
            "A human sent this story back, but this was the last story round "
            f"({logic.MAX_STORY_ROUNDS} of {logic.MAX_STORY_ROUNDS}), so no revision round is "
            "left and the run stops: no code will be changed in this run. Do not call "
            "submit_story again. Reply with one line saying the story was not approved and "
            "the run stops, and end your turn.")
    result = {"status": verdict, "message": messages[verdict], "comment": comment,
              "story": final_story, "feedback_recorded": recorded}
    if story_file is not None:
        result["story_file"] = story_file
    return result


def _write_story_file(text: str, session_id: str) -> dict:
    """Write the approved story into the target repo, where commit_and_open_pr commits it
    with the change. Code does this, not an agent: no agent tool can write docs/stories.

    Never raises. A failure is reported in the tool result and logged; the gate goes on,
    because losing the file must not lose an approved run.
    """
    rel = logic.story_file_path(session_id)
    try:
        branch = tools._current_branch()
        if not branch.startswith(tools.BRANCH_PREFIX):
            # Never dirty the clone's base branch; ensure_branch normally prevents this.
            return {"status": "skipped", "path": rel,
                    "message": f"Not on an agent/ branch (on '{branch}'), so not written."}
        target = tools.REPO / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
    except OSError as e:
        log.exception("Could not write the story file %s", rel)
        return {"status": "error", "path": rel, "message": f"{type(e).__name__}: {e}"}
    return {"status": "written", "path": rel}


def end_story_loop(callback_context: CallbackContext) -> None:
    """after_agent_callback for Code Analysis: end the story loop unless the human asked
    for a revision. Like end_loop_if_approved, it acts after the agent's turn, because the
    turn pauses for a human in the middle."""
    if callback_context.state.get(logic.STORY_VERDICT) != logic.CHANGES_REQUESTED:
        callback_context.actions.escalate = True
        # ADK only emits the callback's event (and so the escalation) when state changed.
        callback_context.state["story_loop_done"] = True


# ---------- gate 2: record the pull-request decision ----------

def record_pr_decision(tool: BaseTool, args: dict, tool_context: ToolContext,
                       tool_response: dict) -> None:
    """after_tool_callback for Code Review: save the human's answer at the PR gate, and
    send the work back to Coding when the human rejected it with a reason.

    The gate itself stays FunctionTool(require_confirmation=True) in agent.py. An approval
    or a plain rejection is only recorded; the tool's result is left alone and the loop
    ends as before. A send-back sets the review verdict to changes requested and stores
    the reason as pr_feedback (see gate_logic.pr_state_updates), so end_loop_if_approved
    does not end the loop and the LoopAgent runs another round with the reason in the
    Coding, Testing and Code Review prompts. The tool's result is then replaced, so the
    reviewer knows to end its turn instead of approving again.
    """
    confirmation = tool_context.tool_confirmation
    if tool.name != "commit_and_open_pr" or confirmation is None:
        return None
    asked, comment = logic.pr_outcome(confirmation.confirmed, confirmation.payload)
    # In the last build round there is no round left to send the work back to: the
    # send-back is a rejection, so the run stops instead of claiming the team goes on.
    verdict, comment = logic.pr_send_back_outcome(asked, comment,
                                                  tool_context.state.get(logic.BUILD_ROUND))
    recorded = _record("pr", verdict, comment, str(tool_context.state.get("approved_story") or ""),
                       tool_context.invocation_id)
    if verdict != asked:
        return {"status": logic.REJECTED, "comment": comment, "feedback_recorded": recorded,
                "message": "A human sent this pull request back, but this was the last build "
                           f"round ({logic.MAX_REVIEW_ROUNDS} of {logic.MAX_REVIEW_ROUNDS}), so "
                           "no Coding round is left and the run stops. Nothing was committed or "
                           "pushed. Reply with one line saying the pull request was not opened, "
                           "and end your turn."}
    updates = logic.pr_state_updates(verdict, comment)
    if not updates:
        return None
    for key, value in updates.items():
        tool_context.state[key] = value
    return {"status": logic.CHANGES_REQUESTED, "comment": comment, "feedback_recorded": recorded,
            "message": "A human sent this pull request back with the comment above. Nothing was "
                       "committed or pushed. The Coding agent addresses the comment in the next "
                       "round. Do not approve or call commit_and_open_pr again now: reply with "
                       "one line saying the change was sent back, and end your turn."}
