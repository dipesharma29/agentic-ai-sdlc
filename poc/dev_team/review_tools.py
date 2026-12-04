"""Tools that only the Code Review agent has, plus the rule that guards the pull request.

These need ADK's tool context (to end the review loop and to read shared state), so they
live here and not in poc/fix_agent/tools.py, which must stay standard-library only.

Two limits are enforced here in code rather than asked for in a prompt:
- approval is refused while the test suite is failing;
- no pull request can be opened unless the reviewer approved in this run.
"""

from typing import Any

from google.adk.tools import ToolContext
from google.adk.tools.base_tool import BaseTool

from fix_agent import tools

VERDICT_KEY = "review_verdict"
APPROVED = "approved"
CHANGES_REQUESTED = "changes_requested"


def approve_changes(summary: str, tool_context: ToolContext) -> dict:
    """Approve the current changes and end the build-and-verify loop. The test suite is
    re-run first; approval is refused if it fails.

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
    tool_context.actions.escalate = True  # ends the LoopAgent early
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
    """before_tool_callback for the Reporter: block the PR unless the reviewer approved.

    Returning a dict skips the tool and hands that dict to the model as the result.
    """
    if tool.name == "commit_and_open_pr" and tool_context.state.get(VERDICT_KEY) != APPROVED:
        return {"status": "error",
                "message": "Blocked: the Code Review agent did not approve these changes, so no "
                           "pull request may be opened. Report the outcome instead."}
    return None
