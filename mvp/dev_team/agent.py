"""Dev team: the AI SDLC MVP, a team of agents that turns a task into a reviewed pull request.

    Orchestrator -> [ Code Analysis + story review ] x up to 3
                 -> [ Architecture + architecture review ] x up to 2
                 -> [ Coding -> Testing -> Code Review + PR review ] x up to 3

The order and the retry cap are fixed here in code (SequentialAgent and LoopAgent), not
left to a model. Every agent uses the same guarded tools (tools.py); what differs is
which tools each one is given:

- only the Orchestrator can create the branch;
- only the Coding and Testing agents can write files; Testing can only add new test files
  and fix the ones it added in this run;
- the Architecture agent can write only Markdown documents under the repo's doc_paths
  (its architecture document and decision records), never code;
- the Code Review agent cannot write anything, so whoever writes code never approves it;
- only the Code Review agent can reach GitHub, behind a human confirmation and its own
  approval in this run (approval re-runs the tests and is refused if they fail);
- Code Analysis proposes 1 to 5 plain-language stories, and a human decides on each;
- the Architecture agent always submits its design, with the document diff, for a human;
- no code is changed unless a human approved both the stories and the design (gates.py),
  and every human decision is saved to the feedback store;
- a human who rejects the pull request with a reason sends the work back for another
  build round, with the reason in the Coding, Testing and Code Review prompts.

SequentialAgent and LoopAgent are deprecated in ADK 2.15 in favour of Workflow, and still
fully supported there. Moving to Workflow is a later change; see docs/ARCHITECTURE.md.

Resumability is switched on so that answering a human gate resumes at the agent that
paused (Code Analysis, Architecture or Code Review) instead of restarting the whole team.
"""

import os
import warnings

from google.adk.agents import Agent, LoopAgent, SequentialAgent
from google.adk.apps import App, ResumabilityConfig
from google.adk.models import Gemini
from google.adk.tools import FunctionTool
from google.genai import types

from . import gate_logic, gates, prompts, tools
from .audit import AuditPlugin
from .review_tools import (
    approve_changes,
    commit_and_open_pr,
    end_loop_if_approved,
    request_changes,
    require_review_approval,
)
from .search_tools import semantic_search

# Every agent runs on the cheaper model except the Code Review agent, which judges the
# change and opens the PR. Measured on this repo (docs/STATE.md): flash-lite sometimes
# takes a shortcut that flash catches.
TEAM_MODEL = os.getenv("TEAM_MODEL", "gemini-3.5-flash-lite")
REVIEW_MODEL = os.getenv("REVIEW_MODEL", "gemini-3.5-flash")
# Build rounds: a review's request for changes, or a human sending the PR back with a
# reason, starts another. The two are limited apart, in code (gate_logic): Code Review
# gets MAX_REVIEW_ROUNDS rounds, and a human MAX_PR_SEND_BACKS send-backs that Code Review
# can never use up. The loop's max_iterations is their sum (MAX_BUILD_ROUNDS). A send-back
# past the human's limit is a rejection (record_pr_decision), and the console offers no
# send-back then. The numbers live in gate_logic so the console reads the same ones.
MAX_REVIEW_ROUNDS = gate_logic.MAX_REVIEW_ROUNDS
MAX_PR_SEND_BACKS = gate_logic.MAX_PR_SEND_BACKS
MAX_BUILD_ROUNDS = gate_logic.MAX_BUILD_ROUNDS
# Story and design rounds count gate openings (gate_logic). A send-back in the last round
# has none left, and the console offers no send-back there.
MAX_STORY_ROUNDS = gate_logic.MAX_STORY_ROUNDS
MAX_DESIGN_ROUNDS = gate_logic.MAX_DESIGN_ROUNDS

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

# search_code finds exact words; semantic_search finds code by meaning (hybrid index).
READ_TOOLS = [tools.list_files, tools.search_code, semantic_search, tools.read_file]

orchestrator = Agent(
    name="orchestrator",
    model=_model(TEAM_MODEL),
    description="Turns the request into a plan and creates the working branch.",
    instruction=prompts.ORCHESTRATOR,
    tools=[tools.create_branch, *READ_TOOLS],
    output_key="plan",
    # Code-level rules: a new run never inherits an old verdict, and always has a branch.
    before_agent_callback=gates.start_run,
    after_agent_callback=gates.ensure_branch,
    before_model_callback=gates.limit_model_calls,
)

# Every agent after the Orchestrator touches the clone only on its run's own branch, and
# runs the tests a limited number of times per turn. Both are checks in code.
OWN_BRANCH_AND_TEST_LIMIT = [gates.require_own_branch, gates.limit_test_runs]

analyst = Agent(
    name="code_analysis",
    model=_model(TEAM_MODEL),
    description="Finds root causes, proposes changes and small plain-language user stories "
                "for human review. Read-only.",
    instruction=prompts.ANALYST,
    # Human gate 1: submit_stories pauses the run until a person decides on each story.
    # InlineSchemaTool: the declaration shows each story's fields in place (no "$ref").
    tools=[*READ_TOOLS, tools.run_tests, gates.InlineSchemaTool(gates.submit_stories)],
    output_key="analysis",
    before_agent_callback=gates.require_not_blocked,
    before_tool_callback=OWN_BRANCH_AND_TEST_LIMIT,
    before_model_callback=gates.limit_model_calls,
    after_tool_callback=gates.remember_tests,
    after_agent_callback=gates.end_story_loop,
)

architect = Agent(
    name="architecture",
    model=_model(TEAM_MODEL),
    description="Decides whether the approved change affects the architecture and, if so, "
                "writes an ADR and updates the architecture document, then submits the "
                "design for human review. Cannot change code.",
    instruction=prompts.ARCHITECT,
    # Human gate 2: submit_architecture pauses the run until a person decides on the design.
    tools=[*READ_TOOLS, tools.write_doc, gates.InlineSchemaTool(gates.submit_architecture)],
    output_key="architecture",
    before_agent_callback=gates.start_design_round,
    before_tool_callback=gates.require_own_branch,
    before_model_callback=gates.limit_model_calls,
    # Ends the design loop, and blocks the run if no design was submitted.
    after_agent_callback=gates.end_design_loop,
)

developer = Agent(
    name="coding",
    model=_model(TEAM_MODEL),
    description="Implements the planned change and runs the tests.",
    instruction=prompts.DEVELOPER,
    # edit_new_test: Coding may create test files, so it must be able to fix one it created
    # (a lint error, say). Without it, one long line in its own test file could not be fixed
    # and Coding re-ran the tests 40 times. Committed tests stay protected.
    tools=[*READ_TOOLS, tools.edit_file, tools.create_file, tools.edit_new_test,
           tools.run_tests, tools.show_changes],
    output_key="implementation",
    before_tool_callback=OWN_BRANCH_AND_TEST_LIMIT,
    before_model_callback=gates.limit_model_calls,
    after_tool_callback=gates.remember_tests,
    # Also lifts the hold on approval that a PR send-back set (a new round has begun).
    before_agent_callback=gates.start_build_round,
)

tester = Agent(
    name="testing",
    model=_model(TEAM_MODEL),
    description="Runs the suite and adds new tests for uncovered behaviour. Cannot edit tests.",
    instruction=prompts.TESTER,
    tools=[*READ_TOOLS, tools.create_file, tools.edit_new_test, tools.run_tests],
    output_key="test_report",
    before_agent_callback=gates.require_approved,
    before_tool_callback=OWN_BRANCH_AND_TEST_LIMIT,
    before_model_callback=gates.limit_model_calls,
    after_tool_callback=gates.remember_tests,
)

reviewer = Agent(
    name="code_review",
    model=_model(REVIEW_MODEL),
    description="Reviews the diff and approves it or sends it back, then opens the pull "
                "request after human approval. Cannot change files.",
    instruction=prompts.REVIEWER,
    tools=[
        *READ_TOOLS, tools.show_changes, tools.run_tests, approve_changes, request_changes,
        # Human gate 3: ADK pauses for confirmation before pushing and opening the PR. The
        # PR body gets a test section written by code.
        FunctionTool(commit_and_open_pr, require_confirmation=True),
    ],
    output_key="review",
    before_agent_callback=gates.require_approved,
    # Code-level rules: its own branch, the test limit, and no PR unless this agent
    # approved in this run.
    before_tool_callback=[*OWN_BRANCH_AND_TEST_LIMIT, require_review_approval],
    before_model_callback=gates.limit_model_calls,
    # Saves the human's answer at the PR gate to the feedback store; a rejection with a
    # reason sends the work back to Coding (pr_feedback).
    after_tool_callback=[gates.remember_tests, gates.record_pr_decision],
    # Ends the loop once the turn is over, including a turn resumed after the PR gate.
    after_agent_callback=end_loop_if_approved,
)

with warnings.catch_warnings():
    # Expected and documented above; keep the console readable during demos.
    warnings.filterwarnings("ignore", message=r".*(SequentialAgent|LoopAgent) is deprecated.*",
                            category=DeprecationWarning)
    define_story = LoopAgent(
        name="define_story",
        max_iterations=MAX_STORY_ROUNDS,
        sub_agents=[analyst],
    )
    define_design = LoopAgent(
        name="define_design",
        max_iterations=MAX_DESIGN_ROUNDS,
        sub_agents=[architect],
    )
    build_and_verify = LoopAgent(
        name="build_and_verify",
        max_iterations=MAX_BUILD_ROUNDS,
        sub_agents=[developer, tester, reviewer],
    )
    root_agent = SequentialAgent(
        name="dev_team",
        description="Orchestrator, stories, design, coding, testing and review, then a "
                    "human-approved PR.",
        sub_agents=[orchestrator, define_story, define_design, build_and_verify],
    )

app = App(
    name="dev_team",
    root_agent=root_agent,
    resumability_config=ResumabilityConfig(is_resumable=True),
    # Observes every agent, tool, model call and human decision; never changes them.
    plugins=[AuditPlugin()],
)
