"""Dev team: the multi-agent version of the Fix Agent.

    Orchestrator -> Code Analysis -> [ Coding -> Testing -> Code Review ] x up to 2

The order and the retry cap are fixed here in code (SequentialAgent and LoopAgent), not
left to a model. Every agent uses the same guarded tools as fix_agent; what differs is
which tools each one is given:

- only the Orchestrator can create the branch;
- only the Coding and Testing agents can write files; Testing can only add new test files
  and fix the ones it added in this run;
- the Code Review agent cannot write anything, so whoever writes code never approves it;
- only the Code Review agent can reach GitHub, behind a human confirmation and its own
  approval in this run (approval re-runs the tests and is refused if they fail).

SequentialAgent and LoopAgent are deprecated in ADK 2.15 in favour of Workflow, and still
fully supported there. Moving to Workflow is a later change; see docs/ARCHITECTURE.md.

Resumability is switched on so that approving the pull request resumes at the Code Review
agent instead of restarting the whole team. Without it, the approval would re-run every agent.
"""

import os
import warnings

from google.adk.agents import Agent, LoopAgent, SequentialAgent
from google.adk.apps import App, ResumabilityConfig
from google.adk.models import Gemini
from google.adk.tools import FunctionTool
from google.genai import types

from fix_agent import tools

from . import prompts
from .review_tools import (
    approve_changes,
    end_loop_if_approved,
    request_changes,
    require_review_approval,
)

# Every agent runs on the cheaper model except the Code Review agent, which judges the
# change and opens the PR. Measured on this repo (docs/STATE.md): flash-lite sometimes
# takes a shortcut that flash catches.
TEAM_MODEL = os.getenv("TEAM_MODEL", "gemini-3.5-flash-lite")
REVIEW_MODEL = os.getenv("REVIEW_MODEL", "gemini-3.5-flash")
MAX_REVIEW_ROUNDS = 2

# Vertex AI can briefly refuse a call (429 RESOURCE_EXHAUSTED) when shared capacity is
# busy. Without retry options the client makes exactly one attempt, so one refusal ends
# a run that may be minutes long. This retries each model call up to 4 times.
# `attempts` counts the first call, so 4 retries means 5 attempts. The wait before
# retry n is min(2 * 2**(n-1) + random 0..1 s, 30 s): about 2, 4, 8 and 16 seconds.
# Only transient HTTP codes are retried; a bad request (400) or a permission error
# (403) fails at once, as it should.
MODEL_RETRY = types.HttpRetryOptions(
    attempts=5,
    initial_delay=2.0,
    exp_base=2.0,
    max_delay=30.0,
    jitter=1.0,
    http_status_codes=[408, 429, 500, 502, 503, 504],
)


def _model(name: str) -> Gemini:
    """A Gemini model on Vertex AI with the retry policy above."""
    return Gemini(model=name, retry_options=MODEL_RETRY)

READ_TOOLS = [tools.list_files, tools.search_code, tools.read_file]

orchestrator = Agent(
    name="orchestrator",
    model=_model(TEAM_MODEL),
    description="Turns the request into a plan and creates the working branch.",
    instruction=prompts.ORCHESTRATOR,
    tools=[tools.create_branch, *READ_TOOLS],
    output_key="plan",
)

analyst = Agent(
    name="code_analysis",
    model=_model(TEAM_MODEL),
    description="Finds root causes and proposes changes. Read-only.",
    instruction=prompts.ANALYST,
    tools=[*READ_TOOLS, tools.run_tests],
    output_key="analysis",
)

developer = Agent(
    name="coding",
    model=_model(TEAM_MODEL),
    description="Implements the planned change and runs the tests.",
    instruction=prompts.DEVELOPER,
    tools=[*READ_TOOLS, tools.edit_file, tools.create_file, tools.run_tests, tools.show_changes],
    output_key="implementation",
)

tester = Agent(
    name="testing",
    model=_model(TEAM_MODEL),
    description="Runs the suite and adds new tests for uncovered behaviour. Cannot edit tests.",
    instruction=prompts.TESTER,
    tools=[*READ_TOOLS, tools.create_file, tools.edit_new_test, tools.run_tests],
    output_key="test_report",
)

reviewer = Agent(
    name="code_review",
    model=_model(REVIEW_MODEL),
    description="Reviews the diff and approves it or sends it back, then opens the pull "
                "request after human approval. Cannot change files.",
    instruction=prompts.REVIEWER,
    tools=[
        *READ_TOOLS, tools.show_changes, tools.run_tests, approve_changes, request_changes,
        # Human gate: ADK pauses for confirmation before pushing and opening the PR.
        FunctionTool(tools.commit_and_open_pr, require_confirmation=True),
    ],
    output_key="review",
    # Code-level rule: no PR unless this agent approved in this run.
    before_tool_callback=require_review_approval,
    # Ends the loop once the turn is over, including a turn resumed after the PR gate.
    after_agent_callback=end_loop_if_approved,
)

with warnings.catch_warnings():
    # Expected and documented above; keep the console readable during demos.
    warnings.filterwarnings("ignore", message=r".*(SequentialAgent|LoopAgent) is deprecated.*",
                            category=DeprecationWarning)
    build_and_verify = LoopAgent(
        name="build_and_verify",
        max_iterations=MAX_REVIEW_ROUNDS,
        sub_agents=[developer, tester, reviewer],
    )
    root_agent = SequentialAgent(
        name="dev_team",
        description="Orchestrator, analysis, coding, testing and review, then a human-approved PR.",
        sub_agents=[orchestrator, analyst, build_and_verify],
    )

app = App(
    name="dev_team",
    root_agent=root_agent,
    resumability_config=ResumabilityConfig(is_resumable=True),
)
