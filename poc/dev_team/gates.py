"""The dev team's run guards and its first human gate, the user story.

Everything here is enforced in code, not asked for in a prompt:
- a new run starts with no verdicts left over from an earlier run in the same session;
- after the Orchestrator, the work is on an agent/ branch, or the run stops;
- Code Analysis proposes a user story with submit_story, and a human approves it,
  edits it, sends it back with a comment, or rejects it;
- no agent after the gate runs unless the story was approved;
- every human decision, at either gate, is saved to the feedback store, and past
  decisions for the same repository are given to the next run as lessons.

The decisions themselves live in gate_logic.py (standard library only, tested in CI).
"""

import functools
import logging
import os

from feedback.store import Decision, SqliteFeedbackStore
from google.adk.agents.callback_context import CallbackContext
from google.adk.tools import ToolContext
from google.adk.tools.base_tool import BaseTool
from google.genai import types

from fix_agent import tools

from . import gate_logic as logic

log = logging.getLogger(__name__)
LESSONS_PER_RUN = 5


@functools.cache
def _feedback_store() -> SqliteFeedbackStore:
    """One SQLite store per process, at FEEDBACK_DB (default poc/data/feedback.db)."""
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


def require_not_blocked(callback_context: CallbackContext) -> types.Content | None:
    """before_agent_callback for Code Analysis: skip it if the run was stopped."""
    reason = logic.blocked_reason(callback_context.state.to_dict(), needs_story=False)
    return _skip(callback_context.agent_name, reason) if reason else None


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
    if confirmation is None:
        tool_context.request_confirmation(
            hint=("Approve this user story before any code is changed. To change it, approve "
                  "with an edited_story. To have it revised, reject with a comment. To stop "
                  "the run, reject with no comment.\n\n" + story),
            payload={"comment": "", "edited_story": ""})
        return {"status": "pending", "message": "Waiting for a human to review the story."}

    verdict, final_story, comment = logic.story_outcome(
        confirmation.confirmed, confirmation.payload, story)
    recorded = _record("story", verdict, comment, final_story, tool_context.invocation_id)
    state = tool_context.state
    state[logic.STORY_VERDICT] = verdict
    state["story_feedback"] = comment or None
    if verdict == logic.APPROVED:
        state["approved_story"] = final_story
    messages = {
        logic.APPROVED: "Approved. This story is now the requirement of record.",
        logic.CHANGES_REQUESTED: "Sent back. Revise the analysis and the story to address "
                                 "the comment, then call submit_story again.",
        logic.REJECTED: "Rejected. Stop: no code will be changed in this run.",
    }
    return {"status": verdict, "message": messages[verdict], "comment": comment,
            "story": final_story, "feedback_recorded": recorded}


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
    """after_tool_callback for Code Review: save the human's answer at the PR gate.

    The gate itself stays FunctionTool(require_confirmation=True) in agent.py. This only
    records the outcome; it never changes the tool's result.
    """
    confirmation = tool_context.tool_confirmation
    if tool.name != "commit_and_open_pr" or confirmation is None:
        return None
    payload = confirmation.payload if isinstance(confirmation.payload, dict) else {}
    _record("pr", logic.APPROVED if confirmation.confirmed else logic.REJECTED,
            str(payload.get("comment") or ""), str(tool_context.state.get("approved_story") or ""),
            tool_context.invocation_id)
    return None
