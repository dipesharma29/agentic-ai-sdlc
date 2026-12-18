"""Tools that only the Code Review agent has, plus the rule that guards the pull request.

These need ADK's tool context (to end the review loop and to read shared state), so they
live here and not in tools.py, which must stay standard-library only.

Two limits are enforced here in code rather than asked for in a prompt:
- approval is refused while the test suite is failing;
- approval is refused in the turn a human sent the pull request back (the next Coding
  round lifts that hold, gates.start_build_round);
- no pull request can be opened unless the reviewer approved in this run;
- the PR body ends with a "## Test results" section written from the last test run, after
  a "## Not built" section listing any story a human dropped at the story review;
- a run opens at most one pull request: a second call returns the one already opened.
"""

from typing import Any

from google.adk.agents.callback_context import CallbackContext
from google.adk.tools import ToolContext
from google.adk.tools.base_tool import BaseTool

from . import gate_logic, tools

VERDICT_KEY = gate_logic.REVIEW_VERDICT
APPROVED = gate_logic.APPROVED
CHANGES_REQUESTED = gate_logic.CHANGES_REQUESTED


def approve_changes(summary: str, tool_context: ToolContext) -> dict:
    """Approve the current changes. The test suite is re-run first; approval is refused if
    it fails. Once approved, commit_and_open_pr is allowed, and no further review round runs.

    Args:
        summary: what you checked and why the change is acceptable, in two or three sentences.
    """
    if tool_context.state.get(gate_logic.PR_SENT_BACK):
        return {"status": "error",
                "message": "Cannot approve: a human just sent this pull request back. The Coding "
                           "agent addresses the comment in the next round. End your turn."}
    result = tools.run_tests()
    tool_context.state[gate_logic.LAST_TESTS] = result
    if result.get("status") != "passed":
        tool_context.state[VERDICT_KEY] = CHANGES_REQUESTED
        return {"status": "error",
                "message": "Cannot approve: the test suite is not passing. Request changes instead.",
                "tests": result}
    tool_context.state[VERDICT_KEY] = APPROVED
    # The loop is ended by end_loop_if_approved once this agent's turn is over, not here:
    # the agent still has to open the pull request after approving.
    return {"status": "approved", "summary": summary, "tests": "passed"}


def request_changes(reasons: list[str], tool_context: ToolContext) -> dict:
    """Send the work back to the Coding agent with specific, actionable reasons.

    Args:
        reasons: each item one concrete problem and what to do about it, naming the file.
    """
    if not reasons:
        return {"status": "error", "message": "Give at least one specific reason."}
    tool_context.state[VERDICT_KEY] = CHANGES_REQUESTED
    return {"status": CHANGES_REQUESTED, "reasons": reasons}


def commit_and_open_pr(title: str, body: str, tool_context: ToolContext) -> dict:
    """Commit all changes on the current agent/ branch, push it, and open a pull request.
    Only call this after run_tests passed. A human reviews and merges the PR; you never merge.

    Args:
        title: short PR title.
        body: PR description: the task, root cause, what changed, test result.
    """
    state = tool_context.state
    # ADK can run an approved tool twice (google/adk-python#8429); the pull request this
    # run already opened is returned, and GitHub is not asked again.
    opened = state.get(gate_logic.PR_OPENED)
    if isinstance(opened, dict) and opened.get("pr_url"):
        return {"status": "success", **opened, "already_open": True,
                "message": "This run already opened this pull request; it was not opened again."}
    # Both sections are written by code, never by the model: the dropped stories from the
    # human's decisions, the test results from the last real test run.
    sections = [gate_logic.format_dropped_section(state.get(gate_logic.DROPPED_STORIES)),
                gate_logic.format_test_section(state.get(gate_logic.LAST_TESTS))]
    result = tools.commit_and_open_pr(
        title, "\n\n".join([str(body or "").rstrip(), *(s for s in sections if s)]))
    if result.get("status") == "success" and result.get("pr_url"):
        state[gate_logic.PR_OPENED] = {"branch": result.get("branch"), "pr_url": result["pr_url"]}
    return result


def require_review_approval(tool: BaseTool, args: dict[str, Any],
                            tool_context: ToolContext) -> dict | None:
    """before_tool_callback for the Code Review agent: block the PR unless it approved.

    Returning a dict skips the tool and hands that dict to the model as the result.
    """
    if tool.name == "commit_and_open_pr" and tool_context.state.get(VERDICT_KEY) != APPROVED:
        return {"status": "error",
                "message": "Blocked: these changes have not been approved with approve_changes, "
                           "so no pull request may be opened. Report the outcome instead."}
    return None


def end_loop_if_approved(callback_context: CallbackContext) -> None:
    """after_agent_callback for the Code Review agent: end the build-and-verify loop if
    the verdict is approved.

    This runs at the end of the agent's turn rather than inside approve_changes, because
    the agent opens the pull request after approving, and that call pauses for a human.
    The LoopAgent forgets an escalation made before such a pause, so without this, the
    resumed run would start another Coding round after the pull request was opened.

    When the human sends the pull request back with a reason, gates.record_pr_decision sets
    the verdict to changes requested, so this does not escalate. LoopAgent (ADK 2.15) keeps
    times_looped in its saved agent state across the pause, resumes at this agent, and,
    with no escalation, starts the next iteration at Coding, if max_iterations allows.
    """
    if callback_context.state.get(VERDICT_KEY) == APPROVED:
        callback_context.actions.escalate = True
        # ADK only emits the callback's event (and so the escalation) when state changed.
        callback_context.state[VERDICT_KEY] = APPROVED
