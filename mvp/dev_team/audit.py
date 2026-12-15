"""AuditPlugin: a complete, redacted trail of every run, one JSONL file per session.

Registered on the App, so it sees every agent without any agent knowing about it. It
records:
- each run's start (the task) and end;
- each agent's start and end, with its duration;
- each tool call, with its arguments, status and duration (run_tests also carries the
  per-test counts when the repo writes a JUnit report);
- each model call's token counts and reply text;
- each human decision at a gate (story, architecture or pr);
- every error.

It only observes: every callback returns None, so it can never change what an agent does.
Storage and redaction live in audit_log.py (standard library, tested in CI);
`python run_report.py <session_id>` turns a log into a readable timeline.
"""

import time

from google.adk.agents.base_agent import BaseAgent
from google.adk.agents.callback_context import CallbackContext
from google.adk.agents.invocation_context import InvocationContext
from google.adk.models.llm_response import LlmResponse
from google.adk.plugins.base_plugin import BasePlugin
from google.adk.tools import ToolContext
from google.adk.tools.base_tool import BaseTool
from google.genai import types

from .audit_log import TRAIL_FORMAT, AuditLog, reply_text

# Gate tool -> gate. submit_story is the single-story gate of older runs.
GATE_TOOLS = {"submit_stories": "story", "submit_story": "story",
              "submit_architecture": "architecture", "commit_and_open_pr": "pr"}


def _text(content: types.Content | None) -> str:
    if not content or not content.parts:
        return ""
    return " ".join(p.text for p in content.parts if p.text)


def decision_fields(gate: str, tool_args: dict, result) -> dict:
    """The gate-specific fields of a human_decision record: the per-story decisions at the
    story gate, design_impact and files at the architecture review."""
    fields = {"gate": gate}
    result = result if isinstance(result, dict) else {}
    if gate == "story" and "decisions" in result:
        fields["stories"] = [{"id": d.get("id"), "decision": d.get("decision"),
                              "comment": d.get("comment", "")} for d in result["decisions"]]
    elif gate == "architecture":
        fields["design_impact"] = bool((tool_args or {}).get("design_impact"))
        fields["files"] = list(result.get("files") or [])
    return fields


def _ms(started: float | None) -> int | None:
    return None if started is None else round((time.monotonic() - started) * 1000)


class AuditPlugin(BasePlugin):
    """Writes the audit trail. See the module docstring."""

    def __init__(self, log: AuditLog | None = None):
        super().__init__(name="audit")
        self.log = log or AuditLog()
        self._started: dict[tuple, float] = {}

    # ---------- runs ----------

    async def before_run_callback(self, *, invocation_context: InvocationContext) -> None:
        self.log.write(invocation_context.session.id, "run_start",
                       invocation=invocation_context.invocation_id,
                       task=_text(invocation_context.user_content), trail_format=TRAIL_FORMAT)

    async def after_run_callback(self, *, invocation_context: InvocationContext) -> None:
        self.log.write(invocation_context.session.id, "run_end",
                       invocation=invocation_context.invocation_id)

    async def on_run_error_callback(self, *, invocation_context: InvocationContext,
                                    error: Exception) -> None:
        self.log.write(invocation_context.session.id, "run_error",
                       error=f"{type(error).__name__}: {error}")

    # ---------- agents ----------

    async def before_agent_callback(self, *, agent: BaseAgent,
                                    callback_context: CallbackContext) -> None:
        key = (callback_context.invocation_id, agent.name)
        self._started[key] = time.monotonic()
        self.log.write(callback_context.session.id, "agent_start", agent=agent.name)

    async def after_agent_callback(self, *, agent: BaseAgent,
                                   callback_context: CallbackContext) -> None:
        key = (callback_context.invocation_id, agent.name)
        self.log.write(callback_context.session.id, "agent_end", agent=agent.name,
                       duration_ms=_ms(self._started.pop(key, None)))

    async def on_agent_error_callback(self, *, agent: BaseAgent, callback_context: CallbackContext,
                                      error: Exception) -> None:
        self.log.write(callback_context.session.id, "agent_error", agent=agent.name,
                       error=f"{type(error).__name__}: {error}")

    # ---------- models ----------

    async def after_model_callback(self, *, callback_context: CallbackContext,
                                   llm_response: LlmResponse) -> None:
        usage = llm_response.usage_metadata
        if usage is None:
            return
        text = reply_text(llm_response.content.parts if llm_response.content else None)
        self.log.write(callback_context.session.id, "model_call", agent=callback_context.agent_name,
                       model=llm_response.model_version,
                       prompt_tokens=usage.prompt_token_count,
                       output_tokens=usage.candidates_token_count,
                       total_tokens=usage.total_token_count,
                       **({"text": text} if text else {}))

    async def on_model_error_callback(self, *, callback_context: CallbackContext, llm_request,
                                      error: Exception) -> None:
        self.log.write(callback_context.session.id, "model_error", agent=callback_context.agent_name,
                       error=f"{type(error).__name__}: {error}")

    # ---------- tools ----------

    async def before_tool_callback(self, *, tool: BaseTool, tool_args: dict,
                                   tool_context: ToolContext) -> None:
        self._started[("tool", tool_context.function_call_id)] = time.monotonic()
        self.log.write(tool_context.session.id, "tool_call", agent=tool_context.agent_name,
                       tool=tool.name, args=tool_args)

    async def after_tool_callback(self, *, tool: BaseTool, tool_args: dict,
                                  tool_context: ToolContext, result: dict) -> None:
        session = tool_context.session.id
        status = result.get("status") if isinstance(result, dict) else None
        if status is None and isinstance(result, dict) and "error" in result:
            status = "error"
        self.log.write(session, "tool_result", agent=tool_context.agent_name, tool=tool.name,
                       status=status,
                       duration_ms=_ms(self._started.pop(("tool", tool_context.function_call_id), None)),
                       result=result)
        confirmation = tool_context.tool_confirmation
        if tool.name in GATE_TOOLS and confirmation is not None:
            self.log.write(session, "human_decision", agent=tool_context.agent_name,
                           **decision_fields(GATE_TOOLS[tool.name], tool_args, result),
                           confirmed=confirmation.confirmed, payload=confirmation.payload)

    async def on_tool_error_callback(self, *, tool: BaseTool, tool_args: dict,
                                     tool_context: ToolContext, error: Exception) -> None:
        self.log.write(tool_context.session.id, "tool_error", agent=tool_context.agent_name,
                       tool=tool.name, error=f"{type(error).__name__}: {error}")
