"""Tools that only the Code Review agent has, plus the rule that guards the pull request.

These need ADK's tool context (to end the review loop and to read shared state), so they
live here and not in poc/fix_agent/tools.py, which must stay standard-library only.

Two limits are enforced here in code rather than asked for in a prompt:
- approval is refused while the test suite is failing;
- no pull request can be opened unless the reviewer approved in this run.
"""

from typing import Any

from google.adk.agents.callback_context import CallbackContext
from google.adk.tools import ToolContext
from google.adk.tools.base_tool import BaseTool

from fix_agent import tools

VERDICT_KEY = "review_verdict"
APPROVED = "approved"
CHANGES_REQUESTED = "changes_requested"


def approve_changes(summary: str, tool_context: ToolContext) -> dict:
    """Approve the current changes. The test suite is re-run first; approval is refused if
    it fails. Once approved, commit_and_open_pr is allowed, and no further review round runs.

    Args:
        summary: what you checked and why the change is acceptable, in two or three sentences.
    """
    result = tools.run_tests()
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
    """
    if callback_context.state.get(VERDICT_KEY) == APPROVED:
        callback_context.actions.escalate = True
        # ADK only emits the callback's event (and so the escalation) when state changed.
        callback_context.state[VERDICT_KEY] = APPROVED
